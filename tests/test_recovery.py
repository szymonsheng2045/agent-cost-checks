import concurrent.futures
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import heartbeat
import journal
import recovery
import watch
from reconcile import reconcile


def success(task='task'):
    return {'task':{'id':task,'status':{'state':'COMPLETED'}}}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sender=Path(folder.name)/'sender.sqlite'
        self.peer=Path(folder.name)/'app.sqlite'
        self.events=[]
        with sqlite3.connect(self.peer) as db:
            db.execute('CREATE TABLE ledger(id TEXT PRIMARY KEY)')
            recovery.init_receiver(db)

    def send(self,message='wire',operation='business',**kw):
        return journal.begin(self.sender,'private-scope',message,operation_id=operation,**kw)

    def apply(self,db):
        db.execute("INSERT INTO ledger VALUES('physical-effect')")
        return success(),'private-effect'

    def execute(self,ref,op='business',payload=None,callback=None):
        with sqlite3.connect(self.peer,timeout=10) as db:
            return recovery.execute_once(db,ref,op,{'amount':7} if payload is None else payload,
                                         callback or self.apply)

    def run_tick(self,now,enabled=True):
        with watch.state(self.sender) as db:
            return watch.Monitor(self.sender,db,grace=0,output=self.events.append,
                                 receipts_db=self.peer if enabled else None).tick(now)

    def report(self):
        return reconcile([journal.export(self.sender)],require_operations=True)

    def test_atomic_receiver_concurrency_reuse_conflict(self):
        refs=[self.send(str(i)) for i in range(8)]
        def work(ref):
            return self.execute(ref)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            results=list(executor.map(work,refs))
        self.assertEqual(sum(not r.reused for r in results),1)
        self.assertTrue(all(r.event==success() and r.effect_id=='private-effect' for r in results))
        with sqlite3.connect(self.peer) as db:
            self.assertEqual(db.execute('select count(*) from ledger').fetchone()[0],1)
            self.assertEqual(db.execute('select count(*) from a2a_receipts_v1').fetchone()[0],8)
        with self.assertRaises(ValueError):
            self.execute(self.send('changed'),payload={'amount':8})
        with self.assertRaises(ValueError):
            self.execute(dict(refs[0],messageId='new-wire'))
        with self.assertRaises(ValueError):
            self.execute(self.send(refs[0]['messageId'],'new-op'),op='new-op')

    @unittest.skipUnless(sys.version_info >= (3,12), 'sqlite autocommit option')
    def test_explicit_autocommit_connection(self):
        ref=self.send()
        with sqlite3.connect(self.peer,autocommit=True) as db:
            self.assertFalse(recovery.execute_once(db,ref,'business',{'amount':7},self.apply).reused)
            self.assertFalse(db.in_transaction)
        with sqlite3.connect(self.peer) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM ledger').fetchone()[0],1)

    def test_sender_guard_serializes_pre_dispatch(self):
        def work(i):
            try:
                self.send(str(i),hold_retries=True)
                return 1
            except journal.RetryHeld:
                return 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            self.assertEqual(sum(executor.map(work,range(8))),1)
        self.assertEqual(self.report()['attempts'],1)
        with self.assertRaises(journal.RetryHeld):
            self.send('again',hold_retries=True)

    def test_rollback_does_not_commit_effect_or_receipt(self):
        ref=self.send()
        def broken(db):
            db.execute("INSERT INTO ledger VALUES('physical-effect')")
            raise RuntimeError('injected')
        with self.assertRaises(RuntimeError):
            self.execute(ref,callback=broken)
        with sqlite3.connect(self.peer) as db:
            for table in ('ledger','a2a_receipts_v1','a2a_effects_v1'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertFalse(self.execute(ref).reused)

    def test_recover_after_restart_and_keep_unknown(self):
        ref=self.send()
        unknown=self.send('not-dispatched','another')
        self.assertEqual(self.run_tick(0)[1]['active'],2)
        self.execute(ref)
        retry=self.send('retry')
        self.assertTrue(self.execute(retry).reused)
        _,summary=self.run_tick(30)
        self.assertEqual((summary['recovered'],summary['active']),(2,1))
        self.assertEqual(self.run_tick(60)[1]['recovered'],0)
        report=self.report()
        self.assertEqual(report['unresolved'],1)
        self.assertEqual(report['operations']['with_multiple_effects'],0)
        self.assertIn('changed',[e['change'] for e in self.events])
        self.assertNotIn('private-',json.dumps(self.events))
        self.assertFalse(report['retry_authorized'])
        self.assertEqual(unknown['messageId'],'not-dispatched')

    def test_enrich_both_normal_results_detects_multiple_effects(self):
        # Normalized transport returns the same task ID for both attempts.
        # A receiver without idempotency produced two different durable IDs.
        refs=[self.send('first'),self.send('retry')]
        for ref, effect in zip(refs,['effect-A','effect-B']):
            journal.observe(self.sender,ref,success())
            scope,msg,aid=recovery.binding(ref)
            with sqlite3.connect(self.peer) as db:
                db.execute('INSERT INTO a2a_receipts_v1 VALUES(?,?,?,?,?,?)',
                           (scope,msg,aid,'business',json.dumps(success()),effect))
        self.assertEqual(self.report()['operations']['with_multiple_effects'],0)
        _,summary=self.run_tick(0)
        self.assertEqual(summary['recovered'],2)
        self.assertEqual(self.report()['operations']['with_multiple_effects'],1)
        self.assertIn('operation_multiple_effects',[e['reason'] for e in self.events])
        self.assertEqual(self.run_tick(30)[1]['recovered'],0)

    def test_pending_and_source_failure_do_not_hide_an_incident(self):
        ref=self.send()
        journal.observe(self.sender,ref,{'task':{'id':'task','status':{'state':'WORKING'}}})
        self.run_tick(0)
        self.peer.rename(self.peer.with_suffix('.bak'))
        _,s=self.run_tick(30)
        self.assertFalse(s['recovery_available'])
        self.assertEqual(s['status'],'unavailable')
        self.assertEqual(s['active'],2)
        self.peer.with_suffix('.bak').rename(self.peer)
        self.execute(ref)
        _,s=self.run_tick(60)
        self.assertEqual(s['active'],0)
        self.assertTrue(s['recovery_available'])

    def test_wrong_binding_and_ambiguous_view(self):
        ref=self.send()
        scope,msg,aid=recovery.binding(ref)
        with sqlite3.connect(self.peer) as db:
            db.execute('INSERT INTO a2a_receipts_v1 VALUES(?,?,?,?,?,?)',
                       (scope,msg,aid,'wrong-operation',json.dumps(success()),'effect'))
        self.assertFalse(self.run_tick(0)[1]['recovery_available'])
        self.assertEqual(self.report()['unresolved'],1)
        with sqlite3.connect(self.peer) as db:
            db.execute('ALTER TABLE a2a_receipts_v1 RENAME TO saved')
            db.execute('UPDATE saved SET operation_id=?',('business',))
            db.execute('CREATE VIEW a2a_receipts_v1 AS SELECT * FROM saved UNION ALL SELECT * FROM saved')
        self.assertFalse(self.run_tick(30)[1]['recovery_available'])
        self.assertEqual(self.report()['unresolved'],1)

    def test_cloud_profile_moves_from_review_to_online(self):
        ref=self.send()
        key=Path(str(self.sender)+'.watch.key')
        key.write_text('cw_'+'0'*64); key.chmod(0o600)
        with watch.state(self.sender) as db, patch.object(heartbeat,'send',return_value=204) as send:
            monitor=watch.Monitor(self.sender,db,grace=0,output=self.events.append,receipts_db=self.peer)
            beat=heartbeat.Heartbeat(self.sender,db,monitor.t)
            beat.tick(0,monitor.tick(0)[1])
            self.execute(ref)
            beat.tick(30,monitor.tick(30)[1])
            beat.tick(60,monitor.tick(60)[1])
            self.assertEqual(send.call_count,2)
            a,b=(c.args[1] for c in send.call_args_list)
            self.assertEqual(a['counts'],{'missing_receipt':1})
            self.assertEqual(b['counts'],{})
            self.assertNotIn('private',json.dumps([a,b]))
            self.assertNotEqual(a['revision'],b['revision'])

    def test_transport_binding_validates_scope_and_message(self):
        ref=self.send()
        value=recovery.encode_reference(ref,'business')
        self.assertEqual(recovery.decode_reference(value,scope='private-scope',message_id='wire'),(ref,'business'))
        for scope,msg in [('wrong','wire'),('private-scope','wrong')]:
            with self.assertRaises(ValueError):
                recovery.decode_reference(value,scope=scope,message_id=msg)

    def test_localized_demos(self):
        for lang in ('en','zh-CN','es','pt-BR'):
            p=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'check.py'),
                              'watch','--recovery-demo','--lang',lang],
                             capture_output=True,text=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)
            rows=[json.loads(line) for line in p.stdout.splitlines()]
            self.assertEqual(rows[-1]['writes'],1)
            self.assertEqual(sum(r.get('recovered',0) for r in rows),2)
            self.assertEqual(rows[-2]['active'],1)
            self.assertIn(watch.texts(lang)['recovered'].format(count=2),p.stdout)


if __name__=='__main__':
    unittest.main()
