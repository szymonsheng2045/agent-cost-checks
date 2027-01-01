import hashlib
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import journal, watch, recovery, receipt_endpoint
from business_outcomes import outcome, file_outcome, waffo_outcome, stripe_outcome, resend_outcome
from provider_reader import make_resolver
from remote_receipts import wire_receipt
from test_remote_receipts import HTTPSFixtureBase


def succeed(task='gateway-task'):
    return {'task':{'id':task,'status':{'state':'COMPLETED'}}}


class CursorRegression(unittest.TestCase):
    def test_mikhail_fresh_process_ninth_and_seventeenth(self):
        for n in (8,9,17):
            with self.subTest(n=n), tempfile.TemporaryDirectory() as d:
                path=Path(d)/'sender.sqlite'
                for i in range(1,n+1):
                    ref=journal.begin(path,'demo',f'msg{i}',operation_id=f'op{i}')
                    journal.observe(path,ref,succeed(f'task{i}'))
                class Source:
                    def lookup(self, refs):
                        return [recovery.evidence_row(ref,op,succeed(f'task{n}'),'export:file')
                                for ref,op in refs if op==f'op{n}']
                counts=[]
                for i in range(4):
                    with watch.state(path) as db:
                        counts.append(watch.Monitor(path,db,grace=0,receipt_source=Source(),output=lambda _:None).tick(1+i*30)[1]['recovered'])
                self.assertEqual(counts[(n-1)//8],1,counts)
                self.assertEqual(sum(counts),1,counts)

    def test_missing_operation_even_when_journal_has_no_declared_operations(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'sender.sqlite'
            ref=journal.begin(path,'demo','first')
            journal.observe(path,ref,succeed(),effect_id='file:one')
            events=[]
            with watch.state(path) as db:
                summary=watch.Monitor(path,db,grace=0,business=True,output=events.append).tick(1)[1]
            self.assertEqual(summary['business']['missing_operation'],1)
            self.assertEqual(summary['business']['confirmed'],0)
            self.assertIn('missing_operation',[e['reason'] for e in events])


class BusinessTLS(HTTPSFixtureBase):
    def test_business_legacy(self):
        ref=self.send('gateway')
        with sqlite3.connect(self.db) as db:
            receipt_endpoint.remember(db,wire_receipt(ref,'op',succeed()))
        events=[]
        with watch.state(self.sender) as db:
            monitor=watch.Monitor(self.sender,db,grace=0,business=True,receipt_source=self.source,output=events.append)
            self.assertEqual(monitor.tick(10)[1]['business']['unconfirmed'],1)
            self.assertEqual(self.report()['unresolved'],0)
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember(peer,wire_receipt(ref,'op',succeed(),'export:file1'))
            self.assertEqual(monitor.tick(40)[1]['business']['confirmed'],1)
            self.assertEqual(monitor.tick(70)[1]['active'],0)
        self.assertEqual([(e['change'],e['reason']) for e in events if e['reason']=='business_unconfirmed'],
                         [('open','business_unconfirmed'),('cleared','business_unconfirmed')])

    def test_real_file_verification_with_gateway_and_later_corruption(self):
        root=self.db.parent
        artifact=root/'export.csv'
        raw=b'a,b\n1,2\n'
        ref=self.send('gateway')
        with sqlite3.connect(self.db) as db:
            receipt_endpoint.remember(db,wire_receipt(ref,'op',succeed()))
            receipt_endpoint.register_check(db,ref,'op','file',dict(id='file1',path=artifact.name,
                 size=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
        clock=int(time.time())
        resolve=make_resolver(file_root=root)
        def resolver(*args):
            return dict(resolve(*args),observedAt=clock)
        self.api=receipt_endpoint.application(self.db,['tenant'],'reader-token',resolver)
        events=[]
        with watch.state(self.sender) as db:
            monitor=watch.Monitor(self.sender,db,grace=0,business=True,receipt_source=self.source,output=events.append)
            summary=monitor.tick(clock)[1]
            self.assertEqual((summary['recovered'],summary['business']['unconfirmed']),(1,1))
            self.assertEqual(self.report()['unresolved'],0)
            artifact.write_bytes(raw)
            clock+=30
            self.assertEqual(monitor.tick(clock)[1]['business']['confirmed'],1)
            self.assertEqual(self.report()['operations']['with_effect_ids'],0)
            artifact.write_bytes(b'a,b\n2,2\n') # same length, wrong content
            clock+=30
            self.assertEqual(monitor.tick(clock)[1]['business']['failed'],1)
            artifact.unlink()
            clock+=30
            current=monitor.tick(clock)[1]
            self.assertEqual(current['business']['unconfirmed'],1)
            self.assertTrue(any(r[0]=='business_failed' for r in db.execute('SELECT reason FROM active')))
            artifact.write_bytes(raw)
            clock+=30
            self.assertEqual(monitor.tick(clock)[1]['active'],0)
        self.assertTrue(all(m=='GET' for _,m in self.requests))
        self.assertNotIn('file1',json.dumps(events))
        self.assertEqual(self.report()['operations']['with_multiple_results'],0)

    def test_independent_provider_effect_duplicate_and_refund_reversal(self):
        first=self.send('a')
        second=self.send('b')
        now=int(time.time())
        with sqlite3.connect(self.db) as db:
            for ref,effect in ((first,'waffo:payment1'),(second,'waffo:payment2')):
                receipt_endpoint.remember(db,wire_receipt(ref,'op',succeed()))
                receipt_endpoint.remember_outcome(db,outcome(ref,'op','confirmed',effect,now))
        events=[]
        with watch.state(self.sender) as db:
            monitor=watch.Monitor(self.sender,db,grace=0,business=True,receipt_source=self.source,output=events.append)
            s=monitor.tick(now)[1]
            self.assertEqual((s['business']['confirmed'],s['business']['duplicate_operations']),(2,1))
            self.assertEqual(s['active'],1)
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember_outcome(peer,outcome(first,'op','reversed','waffo:payment1',now+30))
            s=monitor.tick(now+30)[1]
            self.assertEqual((s['business']['reversed'],s['business']['duplicate_operations']),(1,1))
            self.override=(429,b'')
            s=monitor.tick(now+60)[1]
            self.assertFalse(s['recovery_available'])
            self.assertEqual(s['business']['reversed'],1)
            self.override=None
            self.assertEqual(monitor.tick(now+90)[1]['business']['reversed'],1)
        self.assertNotIn('payment1',json.dumps(events))

    def test_real_scheduled_once_cursor_and_shared_effect(self):
        import subprocess,sys,os
        root=Path(__file__).resolve().parents[1]
        for n in range(1,10):
            ref=self.send('wire-'+str(n),'op-'+str(n))
            journal.observe(self.sender,ref,succeed(str(n)))
        with sqlite3.connect(self.db) as db:
            receipt_endpoint.remember(db,wire_receipt(ref,'op-9',succeed('9'),'file:ninth'))
        recovered=[]
        bundle=os.getenv('A2A_QA_BUNDLE')
        runner=[sys.executable,'-m','a2a_crucible'] if bundle else [sys.executable,str(root/'check.py')]
        for _ in range(3):
            result=subprocess.run(runner+['watch','--journal',str(self.sender),'--once',
                                  '--receipt-url',self.url,'--receipt-token-file',str(self.token),
                                  '--receipt-ca-file',str(self.cert)],cwd=bundle,
                                  capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr+result.stdout)
            recovered.append(json.loads(result.stdout.splitlines()[-1])['recovered'])
        self.assertEqual(recovered,[0,1,0])

    def test_same_effect_reuse_and_unavailable_preserves_failure(self):
        refs=[self.send('a','same'),self.send('b','same'),self.send('c','different')]
        now=int(time.time())
        with sqlite3.connect(self.db) as db:
            for ref,op in zip(refs,('same','same','different')):
                receipt_endpoint.remember(db,wire_receipt(ref,op,succeed(op)))
                receipt_endpoint.remember_outcome(db,outcome(ref,op,'confirmed','file:one',now))
        events=[]
        with watch.state(self.sender) as db:
            m=watch.Monitor(self.sender,db,grace=0,business=True,business_max_age=60,receipt_source=self.source,output=events.append)
            s=m.tick(now)[1]
            self.assertEqual(s['business']['duplicate_operations'],0)
            self.assertEqual(s['business']['reused_effects'],1)
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember_outcome(peer,outcome(refs[0],'same','failed',None,now+30))
            m.tick(now+30)
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember_outcome(peer,outcome(refs[0],'same','unavailable',None,now+60))
            s=m.tick(now+60)[1]
            self.assertEqual(s['business']['unavailable'],1)
            self.assertTrue(db.execute("SELECT 1 FROM active WHERE reason='business_failed'").fetchone())
            self.override=(503,b'')
            self.assertEqual(m.tick(now+120)[1]['business']['unavailable'],3)
            self.assertTrue(db.execute("SELECT 1 FROM active WHERE reason='business_failed'").fetchone())

    def test_heartbeat_carries_only_business_counts(self):
        ref=self.send('first')
        jkey=Path(str(self.sender)+'.watch.key')
        jkey.write_text('cw_'+'0'*64);jkey.chmod(0o600)
        with sqlite3.connect(self.db) as db:
            receipt_endpoint.remember(db,wire_receipt(ref,'op',succeed()))
        now=int(time.time())
        payloads=[]
        import heartbeat
        with watch.state(self.sender) as db,patch.object(heartbeat,'send',side_effect=lambda _,b:payloads.append(b) or 204):
            m=watch.Monitor(self.sender,db,grace=0,business=True,receipt_source=self.source,output=lambda _:None)
            beat=heartbeat.Heartbeat(self.sender,db,m.t)
            beat.tick(now,m.tick(now)[1])
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember_outcome(peer,outcome(ref,'op','confirmed','secret-artifact',now+30))
            beat.tick(now+30,m.tick(now+30)[1])
            beat.tick(now+60,m.tick(now+60)[1])
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember_outcome(peer,outcome(ref,'op','reversed','secret-artifact',now+90))
            beat.tick(now+90,m.tick(now+90)[1])
        self.assertEqual([p['counts'] for p in payloads],[{'business_unconfirmed':1},{},{'business_reversed':1}])
        self.assertEqual([p.get('lastVerifiedAt') for p in payloads],[None,now+30,now+30])
        with watch.state(self.sender) as db:
            resumed=watch.Monitor(self.sender,db,grace=0,business=True,receipt_source=self.source,output=lambda _:None)
            self.assertEqual(resumed.tick(now+120)[1]['last_downstream_confirmed_at'],now+30)
        self.assertNotIn('secret-artifact',json.dumps(payloads))
        import os
        if os.getenv('A2A_EFFECT_PAYLOADS'):
            Path(os.environ['A2A_EFFECT_PAYLOADS']).write_text(json.dumps(payloads))


class ProjectionTests(unittest.TestCase):
    ref=dict(scope='s',messageId='m',attemptId='a')

    def test_payment_identity_refunds_and_email(self):
        exp=dict(id='PAY_test',orderId='ORD_test',orderMerchantExternalId='order-1',
                 currency='USD',total='9',periodNumber=1)
        response=dict(id='PAY_test',orderId='ORD_test',orderMerchantExternalId='order-1',
                      periodNumber=1,snapshotAmountDetails=dict(total='9.00',currency='USD'),status='succeeded',refundStatus='none')
        def w(**changes):
            return waffo_outcome(self.ref,'op',exp,dict(response,**changes))['status']
        self.assertEqual(w(),'confirmed')
        self.assertEqual(w(refundStatus='refunded'),'reversed')
        self.assertEqual(w(refundStatus='pending'),'pending')
        self.assertEqual(w(status='failed'),'failed')
        self.assertEqual(w(periodNumber=2),'unknown')
        self.assertEqual(waffo_outcome(self.ref,'op',dict(exp,periodNumber=None),dict(response,periodNumber=None))['status'],'confirmed')
        self.assertEqual(waffo_outcome(self.ref,'op',dict(exp,periodNumber=None),dict(response,periodNumber=1))['status'],'unknown')
        ex=dict(id='pi_1',amount_received=1500,currency='usd',livemode=False)
        intent=dict(ex,status='succeeded',latest_charge='ch_1')
        charge=dict(id='ch_1',payment_intent='pi_1',livemode=False,currency='usd',paid=True,captured=True,status='succeeded',amount_captured=1500,amount_refunded=0,refunded=False)
        self.assertEqual(stripe_outcome(self.ref,'op',ex,intent,charge)['status'],'confirmed')
        self.assertEqual(stripe_outcome(self.ref,'op',ex,intent,dict(charge,amount_refunded=500))['status'],'reversed')
        self.assertEqual(stripe_outcome(self.ref,'op',ex,intent,dict(charge,amount_refunded=1500,refunded=True))['status'],'reversed')
        self.assertEqual(stripe_outcome(self.ref,'op',ex,intent,dict(charge,id='ch_2'))['status'],'unknown')
        self.assertEqual(stripe_outcome(self.ref,'op',ex,intent)['status'],'unknown')
        for state,expected in [('sent','pending'),('bounce','unknown'),('bounced','failed'),('delivered','confirmed')]:
            self.assertEqual(resend_outcome(self.ref,'op',dict(id='mail1'),dict(id='mail1',last_event=state))['status'],expected)
        self.assertEqual(resend_outcome(self.ref,'op',dict(id='mail1'),dict(id='mail2',last_event='delivered'))['status'],'unknown')

    def test_file_cannot_escape_root_or_accept_wrong_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'real').write_bytes(b'yes')
            exp=dict(id='artifact',path='real',size=3,sha256=hashlib.sha256(b'yes').hexdigest())
            self.assertEqual(file_outcome(self.ref,'op',exp,root)['status'],'confirmed')
            (root/'real').write_bytes(b'bad')
            self.assertEqual(file_outcome(self.ref,'op',exp,root)['status'],'failed')
            (root/'link').symlink_to('/etc/passwd')
            self.assertEqual(file_outcome(self.ref,'op',dict(exp,path='link'),root)['status'],'unavailable')
            self.assertEqual(file_outcome(self.ref,'op',dict(exp,path='../real'),root)['status'],'unknown')


if __name__=='__main__':
    unittest.main()
