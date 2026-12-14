"""Rendering, vision review and tuning progress independently of the human queue."""
import logging
import threading
import time
import traceback
import os
import uuid
import agent
import render
import store as s
import recheck
import expression_review as er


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
        if (s.DATA/'stop-worker').exists():
            return False
        info=dict(c.execute("SELECT k,val FROM info"))
        tick=int(info.get('tick',0))
        # Four expression slots then one anchor slot, borrowing any unused slots.
        # Reserve every other retry slot for recurrent failures, otherwise FIFO.
        next_anchor=int(tick%5==4)
        want_retry=int(tick%2==0)
        row=c.execute("""SELECT j.*,v.prompt,v.prompt_sha FROM jobs j JOIN versions v USING(kind,v)
           WHERE j.state='queued' AND j.active=1 AND j.retry<=unixepoch()
           AND NOT EXISTS(SELECT 1 FROM jobs a WHERE a.active AND a.kind=j.kind
                  AND a.person=j.person AND a.state IN ('accepted','ready'))
           ORDER BY ((j.kind='neutral')=?) DESC, ((j.previous IS NOT NULL)=?) DESC,
             (? AND EXISTS(SELECT 1 FROM jobs p WHERE p.id=j.previous AND p.previous IS NOT NULL)) DESC,
             j.id LIMIT 1""",(next_anchor,want_retry,int(tick%4==0))).fetchone()
        if not row:
            return False
        s.put(c,'tick',tick+1)
        s.put(c,'last_draw',row['kind'])
        c.execute("UPDATE jobs SET state='drawing',began=unixepoch(),error=NULL WHERE id=?",(row['id'],))
    def on_key(key):
        with s.db(True) as c:
            c.execute("UPDATE jobs SET key=? WHERE id=?",(key,row['id']))
    try:
        with s.db() as c:
            parent=s.anchor(c,row)
            if parent:
                parent=dict(key=parent['key'],sha=parent['sha'])
        logging.info('render %s %s v%s',row['person'],row['kind'],row['v'])
        result=render.render(row['person'],row['kind'],row['prompt'],parent,expected=row['prompt_sha'],on_key=on_key)
        with s.db(True) as c:
            c.execute("""UPDATE jobs SET state='vision',key=?,sha=?,error=NULL,retry=0,tries=0,rendered=unixepoch()
                WHERE id=? AND active=1""",(result['key'],result['sha'],row['id']))
    except Exception as ex:
        retry([row],'queued',ex)
    return True


def retry(rows,state,ex):
    logging.exception('Retry %s',state)
    with s.db(True) as c:
        for row in rows:
            pause=min(600,30*2**min(5,row['tries']))
            c.execute('UPDATE jobs SET state=?,error=?,tries=tries+1,retry=unixepoch()+? WHERE id=? AND active',
                      (state,str(ex)[:500],pause,row['id']))


def review():
    with s.db(True) as c:
        rows=list(c.execute("""SELECT j.*,v.criteria,v.policy template_policy FROM jobs j JOIN versions v USING(kind,v)
          WHERE active=1 AND state='vision' AND retry<=unixepoch()
          ORDER BY coalesce(j.rendered,j.created),j.id LIMIT 30"""))
        if not rows:
            return False
        rows=[r for r in rows if (r['kind']=='neutral')==(rows[0]['kind']=='neutral') and r['tries']==rows[0]['tries']][:4]
        if rows[0]['tries']:
            rows=rows[:1]
        c.executemany("UPDATE jobs SET state='reviewing',seen=unixepoch(),error=NULL WHERE id=?",[(r['id'],) for r in rows])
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
                rule=recheck.latest_rule(c,r['kind'])
                criteria=er.criteria(dict(kind=r['kind'],policy=r['template_policy'],criteria=r['criteria']))
                batch.append(dict(id=r['id'],kind=r['kind'],label=s.LABELS[r['kind']],
                                  criteria=criteria,images=images,rule=dict(rule) if rule else None))
        answers=agent.review(batch)
        with s.db(True) as c:
            for row,ans,item in zip(rows,answers,batch,strict=True):
                if s.get(c,row['id'])['active']:
                    s.verify(row)
                    c.execute("UPDATE jobs SET review_rule=?,policy=? WHERE id=?",
                              (item['rule']['id'] if item['rule'] else None,
                               er.VERSION if row['parent'] else None,row['id']))
                    s.grade(c,row,ans)
                    logging.info('judge %s %s %s',row['person'],row['kind'],ans['code'])
    except Exception as ex:
        retry(rows,'vision',ex)
    return True


def cycle(fn):
    while not (s.DATA/'stop-worker').exists():
        try:
            if not fn():
                time.sleep(1.5)
        except Exception:
            logging.error(traceback.format_exc())
            time.sleep(30)


def run(tune=None):
    from renderer.storage import lock
    with lock(s.DATA/'worker.lock'):
        s.init()
        seed()
        if not (s.DATA/'instance.json').exists():
            from renderer.storage import write
            write(s.DATA/'instance.json',{'id':uuid.uuid4().hex[:12]})
        with s.db(True) as c:
            c.execute("UPDATE jobs SET state='queued' WHERE state='drawing'")
            c.execute("UPDATE jobs SET state='vision' WHERE state='reviewing'")
            recheck.collect(c)
            # The exclusive process lock guarantees old editing claims are orphaned.
            c.execute("DELETE FROM tuning WHERE retry=0")
            c.execute("""UPDATE jobs AS j SET active=0 WHERE state='queued' AND EXISTS(
                SELECT 1 FROM jobs a WHERE a.active AND a.kind=j.kind AND a.person=j.person
                AND a.state IN ('accepted','ready'))""")
            s.put(c,'deployed',int(time.time()))
        workers=[draw]*max(1,min(int(os.environ.get('LAB_RENDER_SLOTS','3')),5))+[review,review]
        if tune:
            workers.extend([tune,tune])
        for fn in workers:
            threading.Thread(target=cycle,args=(fn,),daemon=True).start()
        while not (s.DATA/'stop-worker').exists():
            with s.db(True) as c:
                s.put(c,'heartbeat',int(time.time()))
            time.sleep(3)
        with s.db(True) as c:
            s.put(c,'heartbeat',0)


if __name__=='__main__':
    s.DATA.mkdir(exist_ok=True,parents=True)
    logging.basicConfig(filename=s.DATA/'worker.log',encoding='utf8',level=logging.INFO,format='%(asctime)s %(message)s')
    from tune import advance
    run(advance)
