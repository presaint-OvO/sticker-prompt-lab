"""Rendering, vision review and tuning progress independently of the human queue."""
import logging
import threading
import time
import traceback
import agent
import render
import store as s


def seed():
    with s.db(True) as c:
        if c.execute('select count(*) from jobs where v>=3 and kind="neutral"').fetchone()[0]:
            return
        meta=s.read(s.T/'revision-v4.json')
        s.add_version(c,'neutral',4,(s.T/'neutral-v4.txt').read_text(encoding='utf8').strip(),
                      meta['criteria'],meta['note'])
        if s.current(c,'neutral')['prompt_sha']!=meta['prompt_sha']:
            raise ValueError('v4 template checksum mismatch')
        for cohort,ids in s.PILOT.items():
            for person in ids:
                s.enqueue(c,person,'neutral',cohort)


def draw():
    with s.db(True) as c:
        last=c.execute("SELECT val FROM info WHERE k='last_draw'").fetchone()
        next_anchor=int(last is not None and last[0]!='neutral')
        row=c.execute("""SELECT j.*,v.prompt,v.prompt_sha FROM jobs j JOIN versions v USING(kind,v)
           WHERE j.state='queued' AND j.active=1 AND j.retry<=unixepoch()
           ORDER BY ((j.kind='neutral')=? ) DESC,
             CASE WHEN j.parent IS NULL THEN 0 ELSE
              (SELECT count(*) FROM jobs other WHERE other.parent=j.parent AND other.key IS NOT NULL) END,
             j.id LIMIT 1""",(next_anchor,)).fetchone()
        if not row:
            return False
        s.put(c,'last_draw',row['kind'])
        c.execute("UPDATE jobs SET state='drawing' WHERE id=?",(row['id'],))
    try:
        with s.db() as c:
            parent=s.anchor(c,row)
            if parent:
                parent=dict(key=parent['key'],sha=parent['sha'])
        logging.info('render %s %s v%s',row['person'],row['kind'],row['v'])
        result=render.render(row['person'],row['kind'],row['prompt'],parent,expected=row['prompt_sha'])
        with s.db(True) as c:
            c.execute("""UPDATE jobs SET state='vision',key=?,sha=?,error=NULL,retry=0,tries=0
                WHERE id=? AND active=1""",(result['key'],result['sha'],row['id']))
    except Exception as ex:
        retry([row],'queued',ex)
    return True


def retry(rows,state,ex):
    logging.exception('Retry %s',state)
    with s.db(True) as c:
        for row in rows:
            pause=min(600,30*2**min(5,row['tries']))
            c.execute('UPDATE jobs SET state=?,error=?,tries=tries+1,retry=unixepoch()+? WHERE id=?',
                      (state,str(ex)[:500],pause,row['id']))


def review():
    with s.db(True) as c:
        rows=list(c.execute("""SELECT j.*,v.criteria FROM jobs j JOIN versions v USING(kind,v)
          WHERE active=1 AND state='vision' AND retry<=unixepoch()
          ORDER BY id LIMIT 4"""))
        if not rows:
            return False
        rows=[r for r in rows if (r['kind']=='neutral')==(rows[0]['kind']=='neutral')]
        if rows[0]['tries']:
            rows=rows[:1]
        c.executemany("UPDATE jobs SET state='reviewing' WHERE id=?",[(r['id'],) for r in rows])
    try:
        batch=[]
        with s.db() as c:
            for r in rows:
                s.verify(r)
                parent=s.anchor(c,r)
                root=s.result_path(parent or r).parent
                images=[root/'input.png']
                if parent:
                    images.append(s.result_path(parent))
                images.append(s.result_path(r))
                batch.append(dict(id=r['id'],kind=r['kind'],label=s.LABELS[r['kind']],
                                  criteria=r['criteria'],images=images))
        answers=agent.review(batch)
        with s.db(True) as c:
            for row,ans in zip(rows,answers,strict=True):
                if s.get(c,row['id'])['active']:
                    s.verify(row)
                    s.grade(c,row,ans)
                    logging.info('judge %s %s %s',row['person'],row['kind'],ans['code'])
    except Exception as ex:
        retry(rows,'vision',ex)
    return True


def cycle(fn):
    while True:
        try:
            if not fn():
                time.sleep(3)
        except Exception:
            logging.error(traceback.format_exc())
            time.sleep(30)


def run(tune=None):
    from renderer.storage import lock
    with lock(s.DATA/'worker.lock'):
        s.init()
        seed()
        with s.db(True) as c:
            c.execute("UPDATE jobs SET state='queued' WHERE state='drawing'")
            c.execute("UPDATE jobs SET state='vision' WHERE state='reviewing'")
        workers=[draw,review,review]
        if tune:
            workers.append(tune)
        for fn in workers:
            threading.Thread(target=cycle,args=(fn,),daemon=True).start()
        while not (s.DATA/'stop-worker').exists():
            with s.db(True) as c:
                s.put(c,'heartbeat',int(time.time()))
            time.sleep(8)
        with s.db(True) as c:
            s.put(c,'heartbeat',0)


if __name__=='__main__':
    s.DATA.mkdir(exist_ok=True,parents=True)
    logging.basicConfig(filename=s.DATA/'worker.log',encoding='utf8',level=logging.INFO,format='%(asctime)s %(message)s')
    from tune import advance
    run(advance)
