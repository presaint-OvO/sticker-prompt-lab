"""SQLite is the authority for both gates. Only a committed approval opens child jobs."""
import contextlib
import hashlib
import sqlite3
import time
from render import DATA, ROOT, read

T = ROOT / 'templates'
SPEC = read(T/'expressions.json')
LABELS = {'neutral':'中性锚点', **{k:a[0] for k,a in SPEC['items'].items()}}
PILOT = read(T/'pilot.json')
BASE_RULE = '严格核对发型、肤色、衣领和辨识特征。'
BUSY = ('queued','drawing','vision','reviewing')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextlib.contextmanager
def db(write=False):
    DATA.mkdir(exist_ok=True,parents=True)
    conn = sqlite3.connect(DATA/'lab.sqlite',timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('pragma foreign_keys=on')
        conn.execute('begin immediate' if write else 'begin')
        yield conn
        conn.commit()
    finally:
        conn.close()


def init():
    with db(True) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS versions(
          kind TEXT, v INTEGER, prompt TEXT NOT NULL, criteria TEXT NOT NULL, note TEXT NOT NULL, prompt_sha TEXT NOT NULL,
          created INTEGER DEFAULT (unixepoch()), PRIMARY KEY(kind,v), UNIQUE(kind,prompt));
        CREATE TABLE IF NOT EXISTS jobs(
          id INTEGER PRIMARY KEY,person TEXT NOT NULL, kind TEXT NOT NULL,v INTEGER NOT NULL,
          cohort TEXT NOT NULL, parent INTEGER REFERENCES jobs(id), state TEXT DEFAULT 'queued',
          key TEXT, sha TEXT, code TEXT, evidence TEXT, fix TEXT, reason TEXT, tag TEXT,
          created INTEGER DEFAULT (unixepoch()), judged INTEGER, decided INTEGER, retry INTEGER DEFAULT 0,
          tries INTEGER DEFAULT 0,error TEXT, active INTEGER DEFAULT 1, used INTEGER DEFAULT 0,
          FOREIGN KEY(kind,v) REFERENCES versions(kind,v),
          CHECK((kind='neutral')=(parent IS NULL)));
        CREATE UNIQUE INDEX IF NOT EXISTS once_job ON jobs(person,kind,v,ifnull(parent,0));
        CREATE UNIQUE INDEX IF NOT EXISTS one_release ON jobs(person,kind) WHERE active=1 AND state='accepted';
        CREATE TRIGGER IF NOT EXISTS gate BEFORE INSERT ON jobs WHEN NEW.parent IS NOT NULL
         AND NOT EXISTS(SELECT 1 FROM jobs WHERE id=NEW.parent AND person=NEW.person
          AND kind='neutral' AND state='accepted' AND active=1 AND code='ok')
         BEGIN SELECT RAISE(ABORT,'Missing approved parent'); END;
        CREATE TABLE IF NOT EXISTS info(k TEXT PRIMARY KEY, val TEXT);
        """)
        for kind,(label,detail,rules) in SPEC['items'].items():
            add_version(c,kind,1,detail+' '+SPEC['common'],rules,'初版表情模板')
        for v,file,note in [(1,'neutral.txt','固定文字 · 外观要素枚举'),(2,'neutral-v2.txt','固定文字 · 去除胡须与发量暗示')]:
            add_version(c,'neutral',v,(T/file).read_text(encoding='utf8').strip(),BASE_RULE,note)
        add_version(c,'neutral',3,(T/'neutral-v3.txt').read_text(encoding='utf8').strip(),
                    BASE_RULE+'核对有无凭空胡茬或风格图双髻，避免按风格图替换人物。',
                    '恢复上游固定外观字段 · 保留原片身份特征并排除道具')


def add_version(c,k,v,prompt,criteria,note):
    literal=prompt.replace('{person}','')
    if '{' in literal or '}' in literal or prompt.count('{person}')!=int(k=='neutral' and v>=3):
        raise ValueError('Invalid appearance slot')
    c.execute('INSERT INTO versions(kind,v,prompt,criteria,note,prompt_sha) VALUES(?,?,?,?,?,?) ON CONFLICT(kind,v) DO NOTHING',
              (k,v,prompt,criteria,note,hashlib.sha256(prompt.encode('utf8')).hexdigest()))


def current(c,k):
    return c.execute('SELECT * FROM versions WHERE kind=? ORDER BY v DESC LIMIT 1',(k,)).fetchone()


def enqueue(c,person,k,cohort,parent=None,v=None):
    v = v or current(c,k)['v']
    c.execute('INSERT OR IGNORE INTO jobs(person,kind,v,cohort,parent) VALUES(?,?,?,?,?)',
              (person,k,v,cohort,parent))


def result_path(row):
    return DATA/'runs'/row['key']/(row['kind']+'.png')


def verify(row):
    if not row or not row['active'] or digest(result_path(row)) != row['sha']:
        raise ValueError('候选图已变更，无法使用')


def get(c,i):
    return c.execute('SELECT * FROM jobs WHERE id=?',(i,)).fetchone()


def anchor(c,row):
    if not row['parent']:
        return None
    parent = get(c,row['parent'])
    if not parent or parent['state']!='accepted' or parent['code']!='ok' or parent['person']!=row['person']:
        raise ValueError('尚无人工放行的锚点')
    verify(parent)
    return parent


def review_rows(c):
    return list(c.execute("""SELECT j.* FROM jobs j WHERE active=1 AND state='ready' AND code='ok'
      AND NOT EXISTS(SELECT 1 FROM jobs a WHERE a.person=j.person AND a.kind=j.kind AND a.active=1
        AND (a.state='accepted' OR (a.state='ready' AND a.v>j.v)))
      ORDER BY j.kind!='neutral', j.judged, j.id"""))


def invalidate(c,parent_id,reason):
    c.execute("UPDATE jobs SET active=0 WHERE id=? OR parent=?",(parent_id,parent_id))
    c.execute("UPDATE jobs SET reason=?,tag='inherited',used=0 WHERE id=?",(reason,parent_id))


def decide(job_id,sha,action,reason='',tag=''):
    reason = reason.strip()
    if action not in ('pass','reject') or len(reason)>800 or (action=='reject' and not reason):
        raise ValueError('退回时请说明原因，限 800 字')
    with db(True) as c:
        row=get(c,job_id)
        if not row or row['state']!='ready' or row['code']!='ok' or not row['active'] or sha!=row['sha']:
            raise ValueError('该候选已处理或已失效，请刷新')
        verify(row)
        parent=anchor(c,row)
        passed = action=='pass'
        c.execute('UPDATE jobs SET state=?,reason=?,tag=?,decided=unixepoch() WHERE id=?',
                  ('accepted' if passed else 'rejected','' if passed else reason,'' if passed else tag,job_id))
        c.execute("""UPDATE jobs SET active=0 WHERE person=? AND kind=? AND id!=?
                     AND state='ready' AND (v<=? OR ?)""",
                  (row['person'],row['kind'],job_id,row['v'],passed))
        if passed and parent is None:
            for k in SPEC['items']:
                enqueue(c,row['person'],k,row['cohort'],job_id)
        elif not passed and parent is not None and tag=='inherited':
            invalidate(c,parent['id'],reason)
            c.execute('UPDATE jobs SET used=1 WHERE id=?',(job_id,))


def grade(c,row,ans):
    code=ans['code']
    state='failed' if code!='ok' else 'ready'
    if state=='ready':
        prior=c.execute("""SELECT 1 FROM jobs WHERE person=? AND kind=? AND
            ((active=1 AND state='accepted') OR (state='rejected' AND sha=?)
              OR (active=1 AND state='ready' AND v>?))""",(row['person'],row['kind'],row['sha'],row['v'])).fetchone()
        if prior:
            state='probe'
    c.execute("""UPDATE jobs SET state=?,code=?,evidence=?,fix=?,judged=unixepoch(),error=NULL,retry=0
        WHERE id=? AND active=1""",(state,code,ans['evidence'],ans['fix'],row['id']))
    if code=='inherited' and row['parent'] and get(c,row['parent'])['active']:
        invalidate(c,row['parent'],'表情对照发现锚点遗留问题 · '+ans['evidence'])


def put(c,k,value):
    c.execute('INSERT OR REPLACE INTO info VALUES (?,?)',(k,str(value)))


def summary(c):
    stats=[dict(r) for r in c.execute("""SELECT kind,v,cohort,count(*) total,count(code) judged,
        sum(case when code='ok' then 1 else 0 end) ok,sum(state='accepted') accepted,
        sum(state='rejected') rejected FROM jobs GROUP BY kind,v,cohort ORDER BY kind,v DESC,cohort""")]
    return dict(stats=stats,versions=[dict(x) for x in c.execute('SELECT * FROM versions ORDER BY kind,v DESC')],
                info=dict(c.execute('SELECT k,val FROM info')), now=int(time.time()))
