"""Isolated state. No production services, model calls or human decisions."""
import hashlib
import json
import threading
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
import agent
import drawing
import render
import server
import store as s
import tracking
import recheck
import repairs
import calibrate
import expression_review as er
import tune
import worker


class Lab(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for module in (s,render,agent):
            p=patch.object(module,'DATA',Path(tmp.name))
            p.start()
            self.addCleanup(p.stop)
        s.init()

    def fake(self,person='p0001',kind='neutral',code='ok',v=None):
        with s.db(True) as c:
            if kind=='neutral':
                s.enqueue(c,person,kind,'tune',v=v)
            row=c.execute('SELECT * FROM jobs WHERE person=? AND kind=? ORDER BY v DESC LIMIT 1',(person,kind)).fetchone()
            job_id=row['id']
            folder=s.DATA/'runs'/str(job_id)
            folder.mkdir(parents=True)
            path=folder/(kind+'.png')
            Image.new('RGB',(30,30),(1,2,job_id)).save(path)
            Image.new('RGB',(30,30),'white').save(folder/'input.png')
            sha=s.digest(path)
            c.execute('UPDATE jobs SET key=?,sha=? WHERE id=?',(str(job_id),sha,job_id))
            s.grade(c,s.get(c,job_id),dict(code=code,evidence='细节',fix='统一修正'))
        return job_id,sha

    def test_gate(self):
        i,sha=self.fake()
        with self.assertRaises(sqlite3.IntegrityError),s.db(True) as c:
            s.enqueue(c,'p0001','happy','tune',i)
        with self.assertRaises(ValueError):
            s.decide(i,'wrong','pass')
        s.decide(i,sha,'pass')
        with self.assertRaises(ValueError):
            s.decide(i,sha,'pass')
        with s.db() as c:
            rows=list(c.execute("select * from jobs where parent=?",(i,)))
            self.assertEqual(len(rows),15)
            self.assertEqual({r['kind'] for r in rows},set(s.SPEC['items']))
            self.assertEqual(s.anchor(c,rows[0])['sha'],sha)
        with self.assertRaises(sqlite3.IntegrityError),s.db(True) as c:
            s.enqueue(c,'p0002','happy','tune',i)

    def test_no_bypass_for_failed(self):
        i,sha=self.fake(code='prop')
        self.assertFalse(server.state()['queue'])
        self.assertEqual(server.state()['failures'][0]['id'],i)
        self.assertEqual(hashlib.sha256(tracking.picture(i,'result')).hexdigest(),sha)
        self.assertTrue(tracking.picture(i,'thumb').startswith(b'\xff\xd8'))
        with self.assertRaises(ValueError):
            server.media(i,'result')
        with self.assertRaises(ValueError):
            s.decide(i,sha,'pass')
        with s.db() as c:
            s.result_path(s.get(c,i)).write_bytes(b'bad')
        with self.assertRaises(ValueError):
            tracking.picture(i,'thumb')

    def test_human_feedback_chain_and_live_counts(self):
        anchor,sha=self.fake()
        s.decide(anchor,sha,'pass')
        first,h=self.fake(kind='happy')
        s.decide(first,h,'reject','气泡含义不明','symbol')
        for v in (2,3):
            with s.db(True) as c:
                last,feedback,_=tune.plan(c,'happy')
                tune.install(c,last,feedback,(f'new happy {v}','检查','调整符号'))
            current,_=self.fake(kind='happy',code='symbol' if v==2 else 'ok')
        trace=tracking.trace(first)
        a,b,z=trace['chain']
        self.assertEqual((a['id'],b['previous'],z['previous']),(first,first,b['id']))
        self.assertEqual([a['edit'],b['edit'],z['edit']],[2,3,None])
        self.assertEqual(b['edit_note'],'调整符号')
        self.assertEqual([a['state'],b['state'],z['state']],['rejected','failed','ready'])
        self.assertEqual(len(trace['related']),15)
        self.assertEqual(tracking.picture(first,'input'),server.media(anchor,'input'))
        self.assertEqual(hashlib.sha256(tracking.picture(first,'anchor')).hexdigest(),sha)
        h=next(r for r in tracking.history() if r['id']==first)
        self.assertEqual((h['reason'],h['after']['id'],h['latest']['id']),('气泡含义不明',b['id'],current))
        d=tracking.dashboard()
        self.assertEqual(d['waiting'],{})
        self.assertEqual(len(d['anchors'][0]['items']),15)
        self.assertEqual(d['anchors'][0]['items']['happy']['id'],current)
        self.assertEqual([r['id'] for r in server.state()['queue']],[current])

    def test_archived_anchor_retains_readonly_link(self):
        anchor,sha=self.fake()
        s.decide(anchor,sha,'pass')
        child,_=self.fake(kind='happy',code='inherited')
        self.assertEqual({r['id'] for r in tracking.history()},{anchor,child})
        self.assertEqual(tracking.picture(child,'anchor'),tracking.picture(anchor,'result'))
        self.assertFalse(tracking.dashboard()['anchors'])
        self.assertEqual([x['id'] for x in tracking.trace(anchor)['related']],[child])
        with self.assertRaises(ValueError):
            server.media(anchor,'result')

    def test_review_claim_and_finish(self):
        i,_=self.fake()
        with s.db(True) as c:
            c.execute("UPDATE jobs SET state='vision',code=NULL WHERE id=?",(i,))
        with patch.object(agent,'review',return_value=[dict(code='prop',evidence='多余道具',fix='移除')]):
            self.assertTrue(worker.review())
        with s.db() as c:
            self.assertEqual(s.get(c,i)['state'],'failed')
            self.assertIsNotNone(s.get(c,i)['seen'])
            self.assertEqual(tune.plan(c,'neutral')[1][0]['id'],i)

    def test_reject_feedback_is_global_and_no_expression(self):
        i,sha=self.fake()
        self.fake('p0002')
        with self.assertRaises(ValueError):
            s.decide(i,sha,'reject','  ')
        s.decide(i,sha,'reject','头发缺损','hair')
        with s.db(True) as c:
            last,feedback,human=tune.plan(c,'neutral')
            self.assertTrue(human)
            self.assertEqual(feedback[0]['reason'],'头发缺损')
            tune.install(c,last,feedback,('new {person}','强化边缘判定','人工反馈'))
            self.assertEqual(c.execute("SELECT count(*) FROM jobs WHERE v=4 AND state='queued'").fetchone()[0],1)
            self.assertEqual(s.review_rows(c)[0]['person'],'p0002')
            self.assertEqual(s.current(c,'neutral')['v'],4)
            self.assertFalse(c.execute('SELECT 1 FROM jobs WHERE parent IS NOT NULL').fetchone())
            self.assertFalse(tune.plan(c,'neutral'))

    def test_release_not_replaced(self):
        i,sha=self.fake()
        s.decide(i,sha,'pass')
        with s.db(True) as c:
            s.add_version(c,'neutral',4,'next {person}','review','test')
        n,_=self.fake(v=4)
        with s.db() as c:
            self.assertEqual(s.get(c,n)['state'],'probe')
            self.assertEqual(c.execute('SELECT count(*) FROM jobs WHERE parent=?',(i,)).fetchone()[0],15)
        self.assertFalse(server.state()['queue'])

    def test_targeted_rewrite(self):
        s.decide(*self.fake(),'pass')
        e=self.fake(kind='happy')
        s.decide(*e,'reject','笑意不够','emotion')
        with s.db(True) as c:
            last,feedback,human=tune.plan(c,'happy')
            tune.install(c,last,feedback,('new happy','笑眼','人工反馈'))
            self.assertEqual(s.current(c,'crying')['v'],1)
            self.assertEqual(s.current(c,'neutral')['v'],3)
            self.assertEqual(s.current(c,'happy')['v'],2)
            self.assertEqual(len(list(c.execute("SELECT * FROM jobs WHERE kind='happy' AND active AND state='queued'"))),1)

    def test_inherited_defect_invalidates_group(self):
        s.decide(*self.fake(),'pass')
        self.fake(kind='happy',code='inherited')
        with s.db() as c:
            self.assertFalse(c.execute('SELECT * FROM jobs WHERE active').fetchone())
            self.assertTrue(tune.plan(c,'neutral')[2])
            self.assertIsNone(tune.plan(c,'happy'))

    def test_tampering_and_pair(self):
        i,sha=self.fake()
        self.assertTrue(server.media(i,'pair').startswith(b'\x89PNG'))
        with s.db() as c:
            s.result_path(s.get(c,i)).write_bytes(b'bad')
        with self.assertRaises(ValueError):
            s.decide(i,sha,'pass')

    def test_prompt_integrity(self):
        with s.db(True) as c:
            with self.assertRaises(ValueError):
                s.add_version(c,'neutral',4,'custom {person} {other}','x','test')
            for k in s.LABELS:
                row=s.current(c,k)
                self.assertEqual(row['prompt_sha'],hashlib.sha256(row['prompt'].encode()).hexdigest())
            export=server.bundle(c)
            self.assertEqual(len(export['emotions']),15)
            self.assertEqual(export['neutral_prompt'].count('{person}'),1)

    def test_expression_profile_covers_all_targets_and_excludes_legacy_limits(self):
        self.assertEqual(set(er.CUES),set(s.LABELS)-{'neutral'})
        i,_=self.fake(code='uncertain')
        with s.db(True) as c:
            c.execute("""UPDATE versions SET criteria='仅一颗心且与嘴对齐',policy='expression-v2' WHERE kind='kissing'""")
            c.execute("""UPDATE rechecks SET kind='kissing',action='pick',applied=1,rule='只许一颗心'
                         WHERE tip=?""",(i,))
            self.assertIsNone(recheck.latest_rule(c,'kissing'))
            self.assertEqual(server.bundle(c)['versions']['kissing']['criteria'],er.CUES['kissing'])
            self.assertNotIn('仅一颗心',str(tune.editor_context(c,s.current(c,'kissing'))))
            self.assertIn('仅一颗心',s.current(c,'kissing')['criteria'])
            c.execute("UPDATE rechecks SET policy=?,rule='优先保留吻形' WHERE tip=?",(er.VERSION,i))
            self.assertEqual(recheck.latest_rule(c,'kissing')['rule'],'优先保留吻形')
        self.assertEqual(server.state()['expression_review']['version'],er.VERSION)

    def test_whole_expression_style_and_structural_review(self):
        base=dict(id='1',evidence='微皱眉配合问号，整体可以读出困惑。',reading='compatible',
                  problem='style',location='',change='',keep='')
        self.assertEqual(er.result(base)['code'],'ok')
        self.assertEqual(er.result(base)['fix'],'')
        with self.assertRaises(ValueError):
            er.result(dict(base,problem='edge'))
        fix=dict(base,location='左耳下方',change='沿相邻轮廓补齐白边',keep='微皱眉、问号与配饰')
        for reading,fault,expected in [('clear','edge','edge'),('compatible','anatomy','anatomy'),
                ('conflict','none','emotion'),('missing','style','emotion'),
                ('uncertain','none','uncertain'),('clear','uncertain','uncertain')]:
            item=er.result(dict(fix,reading=reading,problem=fault))
            self.assertEqual(item['code'],expected)
            self.assertIn('左耳下方',item['fix'])
            self.assertIn('保留微皱眉',item['fix'])

    def test_actual_profile_saved_and_anchor_review_unchanged(self):
        s.decide(*self.fake(),'pass')
        i,_=self.fake(kind='confused')
        with s.db(True) as c:
            c.execute("UPDATE jobs SET state='vision',code=NULL WHERE id=?",(i,))
        reply=dict(id=str(i),reading='compatible',problem='style',location='',change='',keep='',
                   evidence='有皱眉和问号，结合小嘴能读出困惑。')
        with patch.object(agent,'ask',return_value={'results':[reply]}) as call:
            self.assertTrue(worker.review())
            self.assertIn(er.CUES['confused'],call.call_args.args[0])
            self.assertIn('reading',call.call_args.args[2]['properties']['results']['items']['properties'])
        trace=tracking.trace(i)['chain'][0]
        self.assertEqual(trace['policy'],er.VERSION)
        self.assertEqual(trace['revision']['criteria'],er.CUES['confused'])
        self.assertEqual(trace['state'],'ready')
        self.assertIsNone(tracking.trace(trace['parent'])['chain'][0]['policy'])

    def test_committed_vote_still_calibrates_after_branch_retired(self):
        i,h=self.fake(code='uncertain')
        t=server.state()['rechecks'][0]['id']
        recheck.decide(t,'pick',i,h)
        with s.db(True) as c:
            s.invalidate(c,i,'表情对照发现锚点遗留问题 · 请核实')
        with patch.object(agent,'ask',return_value=dict(diagnosis='局部肤色变化符合画风',rule='允许小幅色差且保留身份特征')):
            self.assertTrue(calibrate.advance())
        with s.db() as c:
            self.assertIsNotNone(recheck.latest_rule(c,'neutral'))
            self.assertFalse(s.approved(c,s.get(c,i)))
            self.assertFalse(c.execute('SELECT 1 FROM jobs WHERE active').fetchone())

    def test_bad_vision_result(self):
        batch=[dict(id='1',kind='neutral',images=[],label='中性',criteria='')]
        with patch.object(agent,'ask',return_value={'results':[{'id':'2','code':'ok'}]}):
            with self.assertRaises(ValueError):
                agent.review(batch)

    def test_no_check_leak(self):
        self.fake('p0001',code='tone')
        self.fake('p0002',code='hair')
        with s.db(True) as c:
            c.execute("update jobs set cohort='check' where person='p0002'")
            _,rows,_=tune.plan(c,'neutral')
            self.assertEqual([r['person'] for r in rows],['p0001'])

    def test_only_approved_anchor_is_used(self):
        i,sha=self.fake()
        s.decide(i,sha,'pass')
        with patch.object(render,'render',return_value={'key':'test','sha':'test'}) as call:
            self.assertTrue(worker.draw())
            self.assertEqual(call.call_args.args[3],{'key':str(i),'sha':sha})
            self.assertEqual(call.call_args.kwargs['expected'],hashlib.sha256(call.call_args.args[2].encode()).hexdigest())

    def test_fresh_checkout_and_fair_queue(self):
        s.init()
        self.assertFalse(worker.draw())
        self.assertFalse(tune.advance())
        with s.db(True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
            for person in ('p0006','p0007'):
                s.enqueue(c,person,'neutral','tune')
        s.decide(*self.fake('p0006'),'pass')
        with patch.object(render,'render',return_value={'key':'test','sha':'test'}) as call:
            for _ in range(5):
                self.assertTrue(worker.draw())
            self.assertEqual([i.args[1] for i in call.call_args_list],['happy','crying','angry','loving','neutral'])

    def test_one_source_per_click_replay_and_manual_gate(self):
        root=s.DATA/'source'
        for folder in (root/'.work/selected',root/'.work/inputs',root/'appearances'):
            folder.mkdir(parents=True)
        for person,value in [('p0001',1),('p0002',1),('p0003',2)]:
            src=root/'.work/inputs'/(person+'.png')
            Image.new('RGB',(16,16),(value,20,50)).save(src)
            sha=s.digest(src)
            (root/'.work/selected'/(person+'.json')).write_text(json.dumps(dict(sha256=sha)))
            (root/'appearances'/(sha+'.json')).write_text(json.dumps(dict(source_sha256=sha,description='a portrait')))
        with s.db(True) as c:
            s.put(c,'paused',1)
        with patch.object(tune,'QA',root),server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http:
            origin='http://127.0.0.1:'+str(http.server_port)
            def click(expected):
                request=Request(origin+'/expand',json.dumps(dict(expected=expected,count=12)).encode(),
                                headers={'Origin':origin,'Content-Type':'application/json'})
                with urlopen(request,timeout=4) as r:
                    return json.load(r)
            with patch.object(server,'PORT',http.server_port):
                thread=threading.Thread(target=http.serve_forever,daemon=True)
                thread.start()
                try:
                    self.assertEqual(click(0),dict(added=1,person='p0001'))
                    with self.assertRaises(HTTPError) as stale:
                        click(0)
                    self.assertEqual(stale.exception.code,409)
                    s.init()
                    state=server.state()
                    self.assertEqual(state['info']['paused'],'0')
                    self.assertEqual(state['counts'],{'queued':1})
                    self.assertEqual(state['samples']['inputs'],1)
                    i,h=self.fake()
                    self.assertFalse(worker.draw())
                    s.decide(i,h,'pass')
                    self.assertEqual(server.state()['counts']['queued'],15)
                    self.assertEqual(server.state()['samples'],dict(start=0,inputs=1,approved=1))
                    self.assertEqual(click(1),dict(added=1,person='p0003'))
                    self.assertEqual(click(2)['added'],0)
                    self.assertEqual(tracking.dashboard()['people'],2)
                finally:
                    http.shutdown()
                    thread.join(2)

    def test_paused_and_archived_work_stays_idle_after_restart(self):
        i,_=self.fake()
        j,_=self.fake('p0002',code='uncertain')
        with s.db(True) as c:
            c.execute("UPDATE jobs SET active=0")
            c.execute("UPDATE rechecks SET action='archived'")
            s.put(c,'manual_start',j)
            s.put(c,'paused',1)
        s.init()
        state=server.state()
        self.assertFalse(state['queue'] or state['rechecks'])
        self.assertEqual(state['samples']['inputs'],0)
        with self.assertRaises(ValueError):
            server.media(i,'result')
        with s.db(True) as c:
            s.enqueue(c,'p0003','neutral','tune')
            s.enqueue(c,'p0004','neutral','tune')
            c.execute("UPDATE jobs SET state='vision' WHERE person='p0004'")
        self.assertFalse(worker.draw())
        self.assertFalse(worker.review())
        self.assertFalse(tune.advance())

    def test_no_auto_expansion_at_high_pass_rate(self):
        self.fake()
        i,_=self.fake('p0002')
        with s.db(True) as c:
            c.execute("UPDATE jobs SET cohort='check' WHERE id=?",(i,))
        with patch.object(tune,'expand') as expand:
            self.assertFalse(tune.advance())
            expand.assert_not_called()

    def test_style_migration_and_fixed_drawing_instructions(self):
        stamps={}
        with s.db(True) as c:
            for k in s.LABELS:
                row=s.current(c,k)
                prompt=row['prompt']
                self.assertEqual(prompt.count(drawing.fixed(k)),1)
                self.assertIn('narrower than one eye',prompt)
                self.assertIn('every separate symbol',prompt)
                self.assertLessEqual(len(prompt.split()),220)
                stamps[k]=row['v']
            self.assertIn("viewer's RIGHT only",s.current(c,'kissing')['prompt'])
            self.assertIn('no trail',s.current(c,'upset')['prompt'])
            self.assertIn('diagonally upward',s.current(c,'thinking')['prompt'])
            self.assertIn('No smile',s.current(c,'angry')['prompt'])
            c.execute("DELETE FROM info WHERE k='drawing'")
            c.execute("UPDATE versions SET prompt='old ' || prompt")
        s.init()
        s.init()
        with s.db() as c:
            self.assertEqual({k:s.current(c,k)['v'] for k in s.LABELS},{k:v+1 for k,v in stamps.items()})
            self.assertEqual(s.sample_counts(c)['inputs'],0)
        for target,body in [('happy','a broad open grin'),('angry','make a smile'),
                            ('kissing','hearts on both sides'),('upset','long tear trails'),
                            ('thinking','eyes forward')]:
            with self.assertRaises(ValueError):
                drawing.check(target,body)

    def test_four_repairs_then_escalate_without_blocking_others(self):
        with s.db(True) as c:
            s.enqueue(c,'p0020','neutral','tune')
        for v in range(3,7):
            i,_=self.fake(code='hair',v=v)
            with s.db(True) as c:
                last,signals,human=tune.plan(c,'neutral')
                self.assertFalse(human)
                self.assertEqual([r['id'] for r in signals],[i])
                tune.install(c,last,signals,('rev '+str(v)+' {person}','检查','机器拦截'))
                queued=list(c.execute("SELECT * FROM jobs WHERE state='queued' AND active"))
                self.assertEqual(len(queued),2)
                self.assertEqual({j['v'] for j in queued},{v+1})
                self.assertEqual(next(j for j in queued if j['person']=='p0001')['previous'],i)
                self.assertIsNone(tune.plan(c,'neutral'))
        last_id,_=self.fake(code='hair',v=7)
        with s.db() as c:
            self.assertFalse(tune.plan(c,'neutral'))
            case=recheck.listing(c)[0]
            self.assertEqual((case['cause'],case['n'],case['tip']),('rounds',5,last_id))
            self.assertEqual(c.execute("select count(*) from jobs where active and state='queued'").fetchone()[0],1)
        self.assertEqual(len(recheck.detail(case['id'])['items']),5)

    def test_resume_unvoted_three_round_cases_without_forgetting_attempts(self):
        with patch.object(recheck,'LIMIT',3):
            for v in range(3,6):
                i,_=self.fake(code='tone',v=v)
                if v<5:
                    with s.db(True) as c:
                        base,rows,_=tune.plan(c,'neutral')
                        tune.install(c,base,rows,(str(v)+' {person}','肤色','实验'))
            self.fake('p0002',code='uncertain')
            with s.db(True) as c:
                c.execute("DELETE FROM info WHERE k='repair_policy'")
                self.assertEqual(len(recheck.listing(c)),2)
        s.init()
        s.init()
        with s.db(True) as c:
            self.assertEqual([r['cause'] for r in recheck.listing(c)],['uncertain'])
            base,rows,_=tune.plan(c,'neutral')
            self.assertEqual([r['id'] for r in rows],[i])
            tune.install(c,base,rows,('6 {person}','检查','修复'))
        self.fake(code='tone',v=6)
        with s.db(True) as c:
            self.assertEqual(len(recheck.listing(c)),1)
            base,rows,_=tune.plan(c,'neutral')
            tune.install(c,base,rows,('7 {person}','检查','修复'))
        self.fake(code='tone',v=7)
        with s.db() as c:
            self.assertEqual(sorted(t['n'] for t in recheck.listing(c)),[1,5])

    def test_invalidated_manual_pick_starts_a_new_five_round_window(self):
        for v in range(3,8):
            i,h=self.fake(code='prop',v=v)
            if v==3:
                pick=(i,h)
            if v<7:
                with s.db(True) as c:
                    base,rows,_=tune.plan(c,'neutral')
                    tune.install(c,base,rows,(str(v)+' {person}','检查','试验'))
        ticket=server.state()['rechecks'][0]
        recheck.decide(ticket['id'],'pick',*pick)
        self.fake(kind='happy',code='inherited')
        with s.db(True) as c:
            recheck.collect(c)
            self.assertFalse(recheck.listing(c))
            base,rows,_=tune.plan(c,'neutral')
            tune.install(c,base,rows,('retry {person}','检查','试验'))
        i,_=self.fake(code='prop',v=8)
        self.assertEqual(tracking.trace(i)['chain'][-1]['rounds'],1)
        self.assertFalse(server.state()['rechecks'])

    def test_pinned_repairs_grouped_by_cause_and_no_late_evidence_consumed(self):
        a,_=self.fake(code='hair')
        b,_=self.fake('p0002',code='tone')
        with s.db() as c:
            base,rows,_=tune.plan(c,'neutral')
            self.assertEqual([r['id'] for r in rows],[a])
        late,_=self.fake('p0003',code='tone')
        with s.db(True) as c:
            s.enqueue(c,'p0004','neutral','tune')
            tune.install(c,base,rows,('hair {person}','检查','发型'))
            later,batch,_=tune.plan(c,'neutral')
            self.assertEqual({r['id'] for r in batch},{b,late})
            tune.install(c,later,batch,('tone {person}','检查','肤色'))
            result=dict(c.execute("SELECT person,v FROM jobs WHERE state='queued' AND active"))
            self.assertEqual(result,dict(p0001=4,p0002=5,p0003=5,p0004=5))
        with patch.object(render,'render',return_value={'key':'test','sha':'test'}) as call:
            worker.draw()
            self.assertEqual(call.call_args.args[2],'hair {person}')

    def test_repeated_error_requires_replacing_a_real_instruction(self):
        self.fake(code='hair')
        template=drawing.SPEC['bodies']['neutral']+' Match visible hair color, density, silhouette and hairline.'
        with s.db(True) as c:
            base,signals,_=tune.plan(c,'neutral')
            tune.install(c,base,signals,(template,'检查','发型'))
        i,_=self.fake(code='hair',v=4)
        with s.db() as c:
            base,signals,human=tune.plan(c,'neutral')
        plan=repairs.context(signals)
        self.assertTrue(plan['force'])
        sample=plan['cases'][0]
        self.assertEqual((sample['streak'],sample['change']['similar']),(2,True))
        self.assertEqual([a['v'] for a in sample['attempts']],[3,4])
        current=tracking.trace(i)['chain'][-1]
        self.assertEqual((current['rounds'],current['limit'],current['streak']),(2,5,2))
        self.assertTrue(current['comparison']['similar'])
        old='Match visible hair color, density, silhouette and hairline.'
        add='Reserve the exposed forehead before sketching locks outward along the parting.'
        good=dict(prompt=template.replace(old,add),criteria='核对发际线与额头的露出范围',note='删除笼统的发型要求，先保留额头再画发束',remove=old,replacement=add)
        for bad in [dict(good,prompt=template+' '+add),dict(good,remove='unknown fragment here'),
                    dict(good,replacement='new words that are missing from the final prompt'),
                    dict(good,prompt=template.replace('hairline','HAIRLINE!'))]:
            with self.assertRaises(ValueError):
                repairs.verify_edit(base,bad,plan)
        with patch.object(agent,'ask',side_effect=[bad,good]) as ask:
            new,_,note=tune.rewrite(base,signals,human)
            self.assertEqual(ask.call_count,2)
            self.assertIn('上次改写未通过',ask.call_args.args[0])
            self.assertNotIn('p0001',ask.call_args.args[0])
            self.assertIn('强化改写',note)
            self.assertIn(old,note)
            self.assertIn(add,new)
        with patch.object(agent,'ask',return_value=bad),self.assertLogs(level='ERROR'):
            self.assertTrue(tune.advance())
        with s.db() as c:
            self.assertEqual(s.current(c,'neutral')['v'],4)
            self.assertFalse(c.execute("SELECT 1 FROM jobs WHERE state='queued'").fetchone())
            self.assertTrue(c.execute("SELECT retry FROM tuning").fetchone()[0])

    def test_invented_objects_must_not_be_named_in_conditional_clauses(self):
        def issue(evidence):
            return repairs.invented(dict(evidence=evidence,reason=''))
        self.assertEqual(issue('候选却新增黑框眼镜'),{'眼镜'})
        self.assertEqual(issue('成图凭空增加黑框眼镜，泪流还跨过下框'),{'眼镜'})
        self.assertEqual(issue('锚点中完整的黑色方框眼镜消失'),set())
        self.assertEqual(issue('沿两颊至下巴新增明显胡茬'),{'胡茬'})
        self.assertEqual(issue('新增浓密齐眉刘海'),{'刘海'})
        for clause in ['If glasses are present','Never add eyewear','Retain the original lenses']:
            with self.assertRaisesRegex(ValueError,'眼镜'):
                repairs.verify_edit({},dict(prompt=clause),dict(suppress=['眼镜']))
        first,_=self.fake(code='accessory')
        with s.db(True) as c:
            base,signals,_=tune.plan(c,'neutral')
            tune.install(c,base,signals,('new {person}','检查','实验'))
        second,_=self.fake(code='accessory',v=4)
        with s.db(True) as c:
            c.execute("UPDATE jobs SET evidence='新增黑色镜框' WHERE id=?",(first,))
            c.execute("UPDATE jobs SET evidence='又凭空新增眼镜' WHERE id=?",(second,))
            rows=[s.get(c,second)]
        self.assertEqual(repairs.context(rows)['suppress'],['眼镜'])
        self.assertNotIn('suppress',repairs.context(rows,guide=True))
        with s.db(True) as c:
            c.execute("UPDATE jobs SET evidence='镜框消失' WHERE id=?",(second,))
        self.assertNotIn('suppress',repairs.context(rows))

    def test_validation_diagnosis_never_supplies_repeat_context(self):
        i,_=self.fake(code='hair')
        with s.db(True) as c:
            c.execute("UPDATE jobs SET cohort='check',evidence='不应泄漏' WHERE id=?",(i,))
            rows=[s.get(c,i)]
        self.assertEqual(repairs.context(rows),dict(force=False,cases=[]))

    def test_uncertain_old_anchor_pick_is_a_real_gate(self):
        a,sha=self.fake(code='uncertain')
        other,other_sha=self.fake('p0002',code='uncertain')
        ticket=server.state()['rechecks'][0]
        self.assertEqual((ticket['cause'],ticket['n']),('uncertain',1))
        t=ticket['id']
        for i,h in [(other,other_sha),(a,'bad')]:
            with self.assertRaises(ValueError):
                recheck.decide(t,'pick',i,h)
        with self.assertRaises(ValueError):
            s.decide(a,sha,'pass')
        recheck.decide(t,'pick',a,sha)
        with self.assertRaises(ValueError):
            recheck.decide(t,'pick',a,sha)
        self.assertTrue(server.media(a,'pair'))
        with s.db() as c:
            self.assertEqual(s.get(c,a)['code'],'uncertain')
            self.assertEqual(s.get(c,a)['state'],'accepted')
            children=list(c.execute("select * from jobs where parent=?",(a,)))
            self.assertEqual(len(children),15)
            self.assertEqual(s.anchor(c,children[0])['sha'],sha)
        with patch.object(agent,'ask',return_value=dict(diagnosis='先前把小幅色差当作改色',rule='轻微光照色差可接受，大幅改色仍应拦截')) as ask:
            self.assertTrue(tune.advance())
            self.assertEqual(len(ask.call_args.args[1]),2)
        with s.db() as c:
            self.assertIn('色差',server.bundle(c)['review_adjustments']['neutral'])
            self.assertEqual(s.current(c,'neutral')['v'],3)
            self.assertEqual(len(recheck.listing(c)),1)
            self.assertEqual(recheck.log(c)[0]['choice'],a)

    def test_previous_expression_can_win_and_no_redraw(self):
        a,sha=self.fake()
        s.decide(a,sha,'pass')
        for v in range(1,6):
            i,h=self.fake(kind='happy',code='symbol')
            if v==1:
                pick=(i,h)
            if v<5:
                with s.db(True) as c:
                    old,rows,_=tune.plan(c,'happy')
                    tune.install(c,old,rows,('smile '+str(v),'核对','修复'))
        ticket=server.state()['rechecks'][0]
        self.assertEqual(ticket['n'],5)
        self.assertEqual(tracking.trace(i)['recheck'],ticket['id'])
        recheck.decide(ticket['id'],'pick',*pick)
        panel=tracking.dashboard()
        self.assertEqual(panel['anchors'][0]['items']['happy']['id'],pick[0])
        self.assertEqual(panel['holds'],[])
        with s.db() as c:
            self.assertFalse(tune.plan(c,'happy'))
            self.assertEqual(c.execute("select count(*) from jobs where active and state='queued'").fetchone()[0],14)
            self.assertEqual(s.get(c,pick[0])['evidence'],'细节')

    def test_direction_updates_rules_before_requeue_then_starts_new_window(self):
        self.fake(code='uncertain')
        t=server.state()['rechecks'][0]['id']
        with self.assertRaises(ValueError):
            recheck.decide(t,'guide',direction=' ')
        recheck.decide(t,'guide',direction='注意嘴角的破损')
        with s.db() as c:
            self.assertIsNone(tune.plan(c,'neutral'))
        with patch.object(agent,'ask',return_value=dict(diagnosis='改查嘴部线条的连续性',rule='嘴角不可中断，但保留自然线条差异',
              prompt=drawing.SPEC['bodies']['neutral']+' Trace a continuous lower contour around the chin.',criteria='注意嘴角轮廓线条的完整性',note='恢复线条')) as ask:
            self.assertTrue(calibrate.advance())
            self.assertIn('注意嘴角的破损',ask.call_args.args[0])
        self.assertFalse(server.state()['rechecks'])
        with s.db() as c:
            self.assertEqual(s.current(c,'neutral')['v'],4)
            self.assertEqual(c.execute("select cohort from jobs where state='queued'").fetchone()[0],'feedback')
        i,_=self.fake(v=4,code='hair')
        self.assertEqual(tracking.dashboard()['waiting']['neutral'],[i])
        with s.db(True) as c:
            c.execute("update jobs set state='vision',code=null where id=?",(i,))
        with patch.object(agent,'review',return_value=[dict(code='uncertain',evidence='模糊',fix='核查')]) as call:
            self.assertTrue(worker.review())
            self.assertIn('嘴角',call.call_args.args[0][0]['rule']['rule'])
        new=server.state()['rechecks'][0]
        self.assertNotEqual(new['id'],t)
        self.assertEqual(recheck.detail(new['id'])['last']['direction'],'注意嘴角的破损')
        self.assertIn('嘴角',tracking.trace(i)['chain'][-1]['ruling'])

    def test_recheck_cancelled_on_inherited_issue(self):
        s.decide(*self.fake(),'pass')
        i,h=self.fake(kind='happy',code='uncertain')
        t=server.state()['rechecks'][0]['id']
        self.fake(kind='crying',code='inherited')
        self.assertFalse(server.state()['rechecks'])
        with self.assertRaises(ValueError):
            recheck.decide(t,'pick',i,h)

    def test_recheck_http_guard_and_restart(self):
        i,h=self.fake(code='uncertain')
        s.init()
        with server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http:
            port=http.server_port
            origin=f'http://127.0.0.1:{port}'
            with patch.object(server,'PORT',port):
                thread=threading.Thread(target=http.serve_forever,daemon=True)
                thread.start()
                try:
                    with urlopen(origin+'/state',timeout=3) as r:
                        tickets=json.load(r)['rechecks']
                    self.assertEqual(len(tickets),1)
                    ticket=tickets[0]['id']
                    with urlopen(origin+'/recheck/'+str(ticket),timeout=3) as r:
                        self.assertEqual(json.load(r)['items'][0]['sha'],h)
                    body=json.dumps(dict(id=ticket,action='pick',choice=i,sha=h)).encode()
                    def post(site):
                        req=Request(origin+'/recheck',body,headers={'Origin':site,'Content-Type':'application/json'})
                        with urlopen(req,timeout=3) as res:
                            return json.load(res)
                    with self.assertRaises(HTTPError) as wrong:
                        post('https://example.invalid')
                    self.assertEqual(wrong.exception.code,403)
                    self.assertTrue(post(origin)['ok'])
                    with self.assertRaises(HTTPError) as twice:
                        post(origin)
                    self.assertEqual(twice.exception.code,409)
                    with urlopen(origin+'/rechecks',timeout=3) as r:
                        self.assertEqual(json.load(r)[0]['choice'],i)
                finally:
                    http.shutdown()
                    thread.join(2)
        s.init()
        self.assertEqual(len(tracking.dashboard()['anchors'][0]['items']),15)

    def test_failed_calibration_keeps_direction_and_holds_only_one_group(self):
        self.fake(code='uncertain')
        t=server.state()['rechecks'][0]['id']
        recheck.decide(t,'guide',direction='保留原有衣领')
        with patch.object(agent,'ask',side_effect=TimeoutError),self.assertLogs(level='ERROR'):
            self.assertTrue(tune.advance())
        with s.db(True) as c:
            self.assertTrue(c.execute('SELECT retry FROM tuning').fetchone()[0])
            self.assertEqual(recheck.log(c)[0]['direction'],'保留原有衣领')
            self.assertFalse(s.blocked(c,'neutral'))
            self.assertIsNone(recheck.latest_rule(c,'neutral'))
            s.enqueue(c,'p0002','neutral','tune')
        with patch.object(render,'render',return_value={'key':'test','sha':'test'}) as call:
            self.assertTrue(worker.draw())
            self.assertEqual(call.call_args.args[0],'p0002')

    def test_validation_failure_retried_without_exposing_evidence(self):
        i,_=self.fake(code='tone')
        with s.db(True) as c:
            c.execute("UPDATE jobs SET cohort='check' WHERE id=?",(i,))
            last,signals,human=tune.plan(c,'neutral')
            self.assertEqual(signals,[])
            tune.install(c,last,signals,('v4 {person}','明暗','重试'))
            self.assertEqual(c.execute("select previous from jobs where state='queued'").fetchone()[0],i)

    def test_prompt_editor_is_scoped(self):
        self.fake(code='tone')
        with s.db() as c:
            last,rows,human=tune.plan(c,'neutral')
            candidate=s.read(s.T/'revision-v4.json')
            candidate['prompt']=drawing.SPEC['bodies']['neutral']+' Sample unlit skin from the jaw before highlighting.'
            with patch.object(agent,'ask',return_value=candidate) as call:
                new,criteria,note=tune.rewrite(last,rows,human)
                self.assertNotIn('p0001',call.call_args.args[0])
                self.assertEqual(new.count('{person}'),1)
                self.assertIn('机器拦截',note)
                self.assertTrue(criteria)
                candidate['prompt']=new+' For p0001 only.'
                with self.assertRaises(ValueError):
                    tune.rewrite(last,rows,human)

    def test_editor_memory_is_anonymous_and_excludes_validation(self):
        i,_=self.fake(code='tone')
        j,_=self.fake('p0002',code='age')
        with s.db(True) as c:
            c.execute("UPDATE jobs SET cohort='check',evidence='验证信息' WHERE id=?",(j,))
            last,signals,_=tune.plan(c,'neutral')
            tune.install(c,last,signals,('v4 {person}','明暗','修复'))
            ctx=tune.editor_context(c,s.current(c,'neutral'))
            self.assertEqual([r['code'] for r in ctx['past']],['tone'])
            self.assertNotIn('验证信息',str(ctx))
            self.assertNotIn('p0001',str(ctx))

    def test_identical_rejected_image_goes_back_for_revision(self):
        i,sha=self.fake()
        s.decide(i,sha,'reject','头发缺损','hair')
        with s.db(True) as c:
            last,signals,_=tune.plan(c,'neutral')
            tune.install(c,last,signals,('v4 {person}','发型','修复'))
            c.execute("UPDATE jobs SET sha=? WHERE state='queued'",(sha,))
            retry=c.execute("SELECT * FROM jobs WHERE state='queued'").fetchone()
            s.grade(c,retry,dict(code='ok',evidence='判断通过',fix=''))
            self.assertEqual(s.get(c,retry['id'])['code'],'duplicate')
            self.assertEqual(tune.plan(c,'neutral')[1][0]['id'],retry['id'])
            self.assertEqual(s.review_rows(c),[])


if __name__=='__main__':
    unittest.main()
