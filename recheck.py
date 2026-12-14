"""Escalate a single unresolved lineage. Keep machine observations immutable."""
import store as s
import expression_review as er


def collect(c, row=None):
    scope='AND j.person=? AND j.kind=? AND j.parent IS ?' if row else ''
    args=(row['person'],row['kind'],row['parent']) if row else ()
    groups=list(c.execute(f"""
        SELECT j.person,j.kind,j.parent,max(j.id) tip,max(j.code='uncertain') unsure
        FROM jobs j WHERE j.active AND j.state IN ('failed','rejected') {scope}
          AND j.id>coalesce((SELECT max(r.tip) FROM rechecks r WHERE r.person=j.person
                AND r.kind=j.kind AND r.parent IS j.parent),0)
          AND NOT EXISTS(SELECT 1 FROM held h WHERE h.person=j.person AND h.kind=j.kind AND h.parent IS j.parent)
          AND NOT EXISTS(SELECT 1 FROM jobs a WHERE a.active AND a.person=j.person AND a.kind=j.kind
              AND a.parent IS j.parent AND a.state IN ('accepted','ready','drawing','reviewing','vision'))
        GROUP BY j.person,j.kind,j.parent
        HAVING unsure OR (count(*)>=3 AND sum(j.state='failed')>0)
        ORDER BY unsure DESC,count(*) DESC,tip""",args))
    for g in groups:
        key=(g['person'],g['kind'],g['parent'])
        c.execute("INSERT INTO rechecks(person,kind,parent,tip,cause) VALUES(?,?,?,?,?)",
                  (*key,g['tip'],'uncertain' if g['unsure'] else 'rounds'))
        # Retire only unstarted duplicates. Preserve every reviewed image and its verdict.
        c.execute("""UPDATE jobs SET active=0 WHERE person=? AND kind=? AND parent IS ?
                  AND active AND state='queued'""",key)
        c.execute("""UPDATE jobs SET used=1 WHERE person=? AND kind=? AND parent IS ?
                  AND active AND state='rejected'""",key)
    return len(groups)


def listing(c):
    return [dict(r) for r in c.execute("""SELECT h.id,h.person,h.kind,h.parent,h.cause,h.tip,
        h.opened,h.action,count(j.id) n FROM held h JOIN jobs j ON
        j.person=h.person AND j.kind=h.kind AND h.parent IS j.parent AND j.id<=h.tip
        AND j.active AND j.state IN ('failed','rejected')
        GROUP BY h.id ORDER BY h.cause='uncertain' DESC,h.id""")]


def attempts(c,ticket):
    return list(c.execute("""SELECT * FROM jobs WHERE person=? AND kind=? AND parent IS ?
        AND active AND state IN ('failed','rejected') AND id<=? ORDER BY id""",
        (ticket['person'],ticket['kind'],ticket['parent'],ticket['tip'])))


def detail(ticket_id):
    with s.db() as c:
        t=c.execute('SELECT * FROM rechecks WHERE id=? AND action IS NULL',(ticket_id,)).fetchone()
        if not t:
            raise ValueError('本组已处理或已停用，请刷新。')
        rows=attempts(c,t)
        fields=('id','v','sha','code','evidence','fix','state','reason','judged','policy')
        last=c.execute("""SELECT tip,direction FROM rechecks WHERE person=? AND kind=? AND parent IS ?
             AND action='guide' ORDER BY id DESC LIMIT 1""",(t['person'],t['kind'],t['parent'])).fetchone()
        return dict(ticket=dict(t),items=[{k:r[k] for k in fields} for r in rows],
                    last=dict(last) if last else None)


def log(c):
    return [dict(r) for r in c.execute("""SELECT h.*,j.v,j.code,j.evidence FROM rechecks h
        JOIN jobs j ON j.id=coalesce(h.choice,h.tip)
        WHERE h.action IN ('pick','guide') ORDER BY h.decided DESC,h.id DESC""")]


def latest_rule(c,kind):
    return c.execute("""SELECT id,rule FROM rechecks WHERE kind=? AND applied IS NOT NULL
        AND (kind='neutral' OR policy=?)
        ORDER BY applied DESC,id DESC LIMIT 1""",(kind,er.VERSION)).fetchone()


def decide(ticket_id,action,choice=None,sha=None,direction=''):
    if not isinstance(direction,str) or action not in ('pick','guide'):
        raise ValueError('复核操作无效')
    direction=direction.strip()
    if len(direction)>800 or (action=='guide' and not direction):
        raise ValueError('请说明修改方向，限 800 字')
    with s.db(True) as c:
        t=c.execute("SELECT * FROM rechecks WHERE id=? AND action IS NULL",(ticket_id,)).fetchone()
        if not t:
            raise ValueError('复核已提交或锚点已停用。')
        rows=attempts(c,t)
        if not rows or rows[-1]['id']!=t['tip']:
            raise ValueError('候选图已变更，请刷新。')
        s.anchor(c,rows[-1])
        if action=='pick':
            selected=next((r for r in rows if r['id']==choice and r['sha']==sha),None)
            if not selected:
                raise ValueError('请在同一组中选择有效版本。')
            s.verify(selected)
        elif choice is not None:
            raise ValueError('提交修改方向时不能同时选图')
        c.execute("""UPDATE rechecks SET action=?,choice=?,direction=?,decided=unixepoch()
            WHERE id=?""",(action,choice,direction,ticket_id))
        if action=='guide':
            return
        c.execute("""UPDATE jobs SET state='accepted',tag='override',used=1,decided=unixepoch()
            WHERE id=?""",(choice,))
        if selected['kind']=='neutral':
            cohort='feedback' if selected['cohort']=='check' else selected['cohort']
            for k in s.SPEC['items']:
                s.enqueue(c,selected['person'],k,cohort,choice)
