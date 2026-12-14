"""Escalate a single unresolved lineage. Keep machine observations immutable."""
import store as s
import expression_review as er

LIMIT=5


def boundary(historical=False):
    # A chosen historical anchor can later be invalidated by an expression.
    # Its original ticket (including newer rejected alternatives) is already closed.
    ticket_limit='AND r.tip<:tip' if historical else ''
    vote_limit='AND a.id<:tip' if historical else ''
    return f"""max(coalesce((SELECT max(r.tip) FROM rechecks r WHERE r.person=j.person
        AND r.kind=j.kind AND r.parent IS j.parent AND r.action IN ('guide','pick')
        {ticket_limit}),0),coalesce((SELECT max(a.id) FROM jobs a WHERE a.person=j.person
        AND a.kind=j.kind AND a.parent IS j.parent AND a.state='accepted' {vote_limit}),0))"""


def upgrade(c):
    """A resumed ticket does not reset the count. Never undo a committed vote."""
    migrated=c.execute("SELECT val FROM info WHERE k='repair_policy'").fetchone()
    if migrated and migrated[0]=='five-v2':
        return
    for t in list(c.execute("SELECT * FROM rechecks WHERE action IS NULL AND cause='rounds'")):
        rows=window(c,t)
        if 0<len(rows)<LIMIT and all(r['code']!='uncertain' for r in rows):
            c.execute("UPDATE rechecks SET action='resumed' WHERE id=?",(t['id'],))
            c.execute("UPDATE jobs SET used=0 WHERE id=? AND state='rejected'",(t['tip'],))
    s.put(c,'repair_policy','five-v2')
    if migrated:
        return
    # Before version pinning, unrelated publications changed the drawing queue.
    # Recover deliberate human edits. Replan unstarted automatic trials from evidence.
    queued=list(c.execute("""SELECT j.id,j.v,e.v intended,r.new_v guided,p.state,p.tag
        FROM jobs j JOIN jobs p ON p.id=j.previous LEFT JOIN edits e ON e.source=p.id
        LEFT JOIN rechecks r ON r.tip=p.id AND r.action='guide'
        WHERE j.active AND j.state='queued' AND j.tries=0 AND j.key IS NULL"""))
    for row in queued:
        pin=row['guided'] or (row['intended'] if row['state']=='rejected' or row['tag']=='inherited' else None)
        if pin:
            c.execute('UPDATE OR IGNORE jobs SET v=? WHERE id=?',(pin,row['id']))
        elif row['state']=='failed':
            c.execute('UPDATE jobs SET active=0 WHERE id=?',(row['id'],))


def window(c,t):
    """Current attempt cycle, excluding earlier adjudications on this anchor."""
    return list(c.execute(f"""SELECT j.*,v.prompt FROM jobs j JOIN versions v USING(kind,v)
        WHERE j.person=:person AND j.kind=:kind AND j.parent IS :parent AND j.active
        AND j.state IN ('failed','rejected') AND j.id<=:tip
        AND j.id>{boundary(historical=True)} ORDER BY j.id""",dict(t)))


def collect(c, row=None):
    scope='AND j.person=? AND j.kind=? AND j.parent IS ?' if row else ''
    args=(row['person'],row['kind'],row['parent']) if row else ()
    groups=list(c.execute(f"""
        SELECT j.person,j.kind,j.parent,max(j.id) tip,max(j.code='uncertain') unsure
        FROM jobs j WHERE j.active AND j.state IN ('failed','rejected') {scope}
          AND j.id>{boundary()}
          AND NOT EXISTS(SELECT 1 FROM held h WHERE h.person=j.person AND h.kind=j.kind AND h.parent IS j.parent)
          AND NOT EXISTS(SELECT 1 FROM jobs a WHERE a.active AND a.person=j.person AND a.kind=j.kind
              AND a.parent IS j.parent AND a.state IN ('accepted','ready','drawing','reviewing','vision'))
        GROUP BY j.person,j.kind,j.parent
        HAVING unsure OR (count(*)>={LIMIT} AND sum(j.state='failed')>0)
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
        start=window(c,t)[0]['id']
        return dict(ticket=dict(t),start=start,items=[{k:r[k] for k in fields} for r in rows],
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
