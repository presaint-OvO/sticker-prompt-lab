"""Read-only, local history. Decisions remain exclusively on machine-approved items."""
import json
import time
from functools import lru_cache
from io import BytesIO
from PIL import Image
import store as s
import recheck
import repairs
import expression_review as er


def compact(r):
    return {k:r[k] for k in ('id','person','kind','v','parent','state','code','active',
                               'previous','created','began','rendered','seen','judged','decided','retry')}


def gpu_stages(rows):
    """Look up only our submitted IDs. No unrelated queue data is exposed."""
    if not rows:
        return
    try:
        from renderer.comfy import api
        q=api('/queue',timeout=1)
        running={e[1] for e in q['queue_running']}
        pending={e[1]:i+1 for i,e in enumerate(sorted(q['queue_pending'],key=lambda e:e[0]))}
    except Exception:
        running,pending=set(),{}
    for row in rows:
        key=row.pop('key',None)
        row['step']='准备输入'
        if not key:
            continue
        base=s.DATA/'runs'/key/'evidence'/row['kind']
        for stage,label in [('generation','绘制'),('cutout','抠图')]:
            try:
                job=s.read(base/(stage+'.json'))
            except (OSError,ValueError):
                break
            if job.get('status')=='success':
                row['step']='准备抠图' if stage=='generation' else '合成校验'
                continue
            ident=job.get('prompt_id')
            row['step']=label+'中' if ident in running else '等待'+label
            if ident in pending:
                row['position']=pending[ident]
            break


def dashboard():
    now=int(time.time())
    with s.db() as c:
        work=[dict(compact(r),key=r['key'],has_error=bool(r['error'])) for r in c.execute(
            """SELECT * FROM jobs WHERE active AND (state IN ('drawing','reviewing') OR
             (state IN ('queued','vision') AND error IS NOT NULL)) ORDER BY state,id""")]
        tuning=[dict(r) for r in c.execute('SELECT * FROM tuning ORDER BY started')]
        for t in tuning:
            t['ids']=json.loads(t['ids'])
            cal=c.execute("""SELECT action FROM rechecks WHERE kind=? AND applied IS NULL
                AND action IN ('pick','guide') AND coalesce(choice,tip)=?""",
                (t['kind'],t['ids'][0] if t['ids'] else None)).fetchone()
            t['calibration']=cal[0] if cal else None
        holds=recheck.listing(c)
        pending={k:[r['id'] for r in s.blocked(c,k)] for k in s.LABELS}
        pending={k:ids for k,ids in pending.items() if ids}
        anchors=[]
        for r in c.execute("SELECT * FROM jobs WHERE active AND state='accepted' AND kind='neutral' ORDER BY decided DESC"):
            units={}
            for job in c.execute("""SELECT * FROM jobs WHERE active AND parent=? ORDER BY id""",(r['id'],)):
                old=units.get(job['kind'])
                if not old or old['state'] not in ('accepted','ready') or job['state']=='accepted':
                    units[job['kind']]=compact(job)
            anchors.append({'person':r['person'],'id':r['id'],'items':units})
        recent=[compact(r) for r in c.execute("""SELECT * FROM jobs WHERE judged IS NOT NULL
                    ORDER BY judged DESC,id DESC LIMIT 16""")]
        spans=[dict(r) for r in c.execute("""SELECT kind,v,created,note FROM versions
                      ORDER BY created DESC,rowid DESC LIMIT 8""")]
        totals=dict(c.execute("""SELECT state,count(*) FROM jobs WHERE active GROUP BY state"""))
        health=dict(c.execute("SELECT k,val FROM info WHERE k IN ('heartbeat','deployed','paused')"))
        last=max(int(health.get('deployed',0)),now-900)
        done=c.execute("""SELECT COUNT(*) n, count(parent) expr FROM jobs
            WHERE rendered>=? AND sha IS NOT NULL""",(last,)).fetchone()
        n,expr=done
        people=c.execute("""SELECT count(DISTINCT person) FROM jobs WHERE kind='neutral'""").fetchone()[0]
        approved=c.execute("""SELECT count(*) FROM jobs WHERE active AND state='accepted'
                  AND kind='neutral'""").fetchone()[0]
    drawing=[r for r in work if r['state']=='drawing']
    reviewing=[r for r in work if r['state']=='reviewing']
    gpu_stages(drawing)
    return dict(now=now,health=health,counts=totals,tuning=tuning,waiting=pending,holds=holds,
                drawing=drawing,reviewing=reviewing,anchors=anchors,recent=recent,edits=spans,
                errors=[r for r in work if r['has_error']],people=people,approved=approved,
                rate=dict(start=last,images=n,expressions=expr))


def history():
    with s.db() as c:
        result=[]
        for r in c.execute("""SELECT j.*, (SELECT id FROM jobs x WHERE x.person=j.person
            AND x.kind=j.kind AND x.id>j.id AND (x.active OR x.code IS NOT NULL)
            ORDER BY x.id LIMIT 1) AS next, (SELECT id FROM jobs x WHERE x.person=j.person
            AND x.kind=j.kind AND x.id>j.id AND (x.active OR x.code IS NOT NULL)
            ORDER BY x.id DESC LIMIT 1) AS latest FROM jobs j WHERE state IN ('failed','rejected')
            OR (state='accepted' AND tag IN ('inherited','override'))
            ORDER BY coalesce(decided,judged) DESC,id DESC"""):
            successor=s.get(c,r['next']) if r['next'] else None
            latest=s.get(c,r['latest']) if r['latest'] else None
            result.append(dict(compact(r),reason=r['reason'] or r['evidence'],tag=r['tag'] or r['code'],
                               fix=r['fix'],after=compact(successor) if successor else None,
                               latest=compact(latest) if latest else None))
        return result


def trace(i):
    with s.db() as c:
        target=s.get(c,i)
        if not target or not (target['active'] or target['code']):
            raise ValueError('记录不存在')
        versions={(v['kind'],v['v']):dict(v) for v in c.execute(
             "SELECT * FROM versions WHERE kind=?",(target['kind'],))}
        chain=[]
        siblings=[]
        for r in c.execute("""SELECT * FROM jobs WHERE person=? AND (active OR code IS NOT NULL)
                            ORDER BY id""",(target['person'],)):
            data=compact(r)
            if r['kind']==target['kind']:
                edit=c.execute("SELECT v FROM edits WHERE source=?",(r['id'],)).fetchone()
                rule=c.execute('SELECT rule FROM rechecks WHERE id=?',(r['review_rule'],)).fetchone()
                version=versions[(r['kind'],r['v'])]
                if r['policy']==er.VERSION or (r['parent'] and not r['code']):
                    version=dict(version,criteria=er.criteria(version))
                if r['previous'] and r['sha'] and (r['id']==i or r['previous']==i):
                    data['comparison']=repairs.compare(s.get(c,r['previous']),r)
                if r['active'] and r['state'] in ('failed','rejected'):
                    cycle=recheck.window(c,dict(r,tip=r['id']))
                    data.update(rounds=len(cycle),limit=recheck.LIMIT,streak=repairs.streak(cycle))
                data.update(reason=r['reason'],tag=r['tag'],fix=r['fix'],evidence=r['evidence'],policy=r['policy'],
                            ruling=rule[0] if rule else None,sha=r['sha'],
                            revision=version,edit=edit[0] if edit else None,
                            edit_note=versions[(r['kind'],edit[0])]['note'] if edit else None)
                chain.append(data)
            else:
                siblings.append(data)
        current=s.current(c,target['kind'])
        case=c.execute("""SELECT id FROM rechecks WHERE person=? AND kind=? AND parent IS ?
               AND action IS NULL""",(target['person'],target['kind'],target['parent'])).fetchone()
        return dict(chain=chain,related=siblings,latest=current['v'],person=target['person'],kind=target['kind'],
                    recheck=case[0] if case else None)


@lru_cache(maxsize=192)
def thumbnail(path,digest):
    with Image.open(path) as im:
        im.thumbnail((240,240),Image.Resampling.LANCZOS)
        buf=BytesIO()
        im.convert('RGB').save(buf,format='JPEG',quality=88)
        return buf.getvalue()


def picture(i,part):
    with s.db() as c:
        r=s.get(c,i)
        if not r:
            raise ValueError('记录不存在')
        anchor=s.get(c,r['parent']) if r['parent'] else r
        if part=='input':
            source=anchor if anchor['sha'] else c.execute("""SELECT * FROM jobs WHERE person=?
                AND kind='neutral' AND sha IS NOT NULL ORDER BY id LIMIT 1""",(r['person'],)).fetchone()
            if not source:
                from render import QA
                src=QA/'.work/inputs'/(r['person']+'.png')
                meta=s.read(QA/'.work/selected'/(r['person']+'.json'))
                if s.digest(src)!=meta['sha256']:
                    raise ValueError('原图哈希不匹配')
                return src.read_bytes()
            return (s.result_path(source).parent/'input.png').read_bytes()
        if part=='anchor':
            r=anchor
        if not r['code'] or not r['sha']:
            raise ValueError('图片尚未评审')
        path=s.result_path(r)
        if s.digest(path)!=r['sha']:
            raise ValueError('文件哈希不匹配')
        return thumbnail(path,r['sha']) if part=='thumb' else path.read_bytes()
