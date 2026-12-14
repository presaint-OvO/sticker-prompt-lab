"""Isolated state. No production services, model calls or human decisions."""
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
import agent
import render
import server
import store as s
import tracking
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
        worker.seed()
        worker.seed()
        with s.db(True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],16)
            self.assertEqual(s.current(c,'neutral')['v'],4)
            self.assertEqual(s.current(c,'neutral')['prompt_sha'],s.read(s.T/'revision-v4.json')['prompt_sha'])
        s.decide(*self.fake('p0006'),'pass')
        with patch.object(render,'render',return_value={'key':'test','sha':'test'}) as call:
            for _ in range(5):
                self.assertTrue(worker.draw())
            self.assertEqual([i.args[1] for i in call.call_args_list],['happy','crying','angry','loving','neutral'])

    def test_continuous_repairs_while_other_jobs_wait(self):
        with s.db(True) as c:
            s.enqueue(c,'p0020','neutral','tune')
        for v in range(3,9):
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
            candidate['prompt']=(s.T/'neutral-v4.txt').read_text(encoding='utf8')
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
