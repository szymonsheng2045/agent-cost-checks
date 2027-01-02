import json
import sqlite3
import time
import unittest
from unittest.mock import patch

import heartbeat
import journal
import receipt_endpoint
import watch
from business_outcomes import outcome
from retry_decisions import claim, request_binding, read_handoff
from test_remote_receipts import HTTPSFixtureBase


class RetryHandoffTLS(HTTPSFixtureBase):
    def test_exact_binding_durable_claim_absence_expiry_and_guard(self):
        now=int(time.time())
        wire=request_binding('local-export-api',b'{"invoice":7}','stable-7')
        ref=self.send('first',retry_binding=wire)
        # A real receiver-side transaction closes the original attempt before granting a candidate.
        with sqlite3.connect(self.db) as peer:
            peer.execute('CREATE TABLE closed(attempt TEXT PRIMARY KEY)')
            peer.execute('INSERT INTO closed VALUES(?)',(ref['attemptId'],))
            receipt_endpoint.remember_retry(peer,claim(ref,'op',wire,'closed_no_effect','fence-1',now,now+60))
        with watch.state(self.sender) as db:
            monitor=watch.Monitor(self.sender,db,grace=0,business=True,receipt_source=self.source,output=lambda _:None)
            summary=monitor.tick(now)[1]
            self.assertEqual(summary['retry_decisions'],dict(hold=0,suppress=0,candidate=1))
            report=read_handoff(self.sender,now)
            self.assertEqual(report['operations'][0]['reason'],'original_attempts_closed')
            self.assertFalse(report['retry_authorized'])
            self.assertFalse(report['operations'][0]['retry_authorized'])
            self.assertEqual(read_handoff(self.sender,now+61)['decision_counts']['hold'],1)
            with self.assertRaises(journal.RetryHeld):
                self.send('retry',retry_binding=wire)
            with sqlite3.connect(self.db) as peer:
                peer.execute('DELETE FROM a2a_retry_evidence_v1')
            self.assertEqual(monitor.tick(now+1)[1]['retry_decisions']['hold'],1)
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember_retry(peer,claim(ref,'op',wire,'closed_no_effect','fence-1',now,now+60))
            self.assertEqual(monitor.tick(now+2)[1]['retry_decisions']['hold'],1)
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember_retry(peer,claim(ref,'op',wire,'closed_no_effect','fence-2',now+3,now+90))
            self.assertEqual(monitor.tick(now+3)[1]['retry_decisions']['candidate'],1)
            self.override=(503,b'')
            self.assertEqual(monitor.tick(now+4)[1]['retry_decisions']['hold'],1)
        self.assertTrue(all(method=='GET' for _,method in self.requests))
        with sqlite3.connect(self.db) as peer:
            self.assertEqual(peer.execute('SELECT count(*) FROM business').fetchone()[0],0)

    def test_dedupe_guarantee_exact_payload_positive_and_old_endpoint(self):
        now=int(time.time())
        wire=request_binding('invoice-api',b'{"value":7}','same-key')
        wrong=request_binding('invoice-api',b'{"value":8}','same-key')
        first=self.send('one','operation-one',retry_binding=wire)
        second=self.send('two','operation-two',retry_binding=wire)
        third=self.send('three','operation-three',retry_binding=wire)
        with sqlite3.connect(self.db) as peer:
            for ref,op,b in [(first,'operation-one',wire),(second,'operation-two',wrong)]:
                receipt_endpoint.remember_retry(peer,claim(ref,op,b,'same_key_dedupe','lease',now,now+100))
            receipt_endpoint.remember_outcome(peer,outcome(third,'operation-three','confirmed','effect-1',now))
        with watch.state(self.sender) as db:
            monitor=watch.Monitor(self.sender,db,grace=0,business=True,receipt_source=self.source,output=lambda _:None)
            summary=monitor.tick(now)[1]
            self.assertEqual(summary['retry_decisions'],dict(hold=1,suppress=1,candidate=1))
            decisions={x['operation_id']:x for x in read_handoff(self.sender,now)['operations']}
            self.assertEqual(decisions['operation-one']['reason'],'same_key_deduplication')
            self.assertEqual(decisions['operation-two']['reason'],'no_authoritative_retry_proof')
            self.assertEqual(decisions['operation-three']['reason'],'confirmed_effect')
            # An additional journal write makes the previous sidecar stale immediately.
            self.send('four','operation-four',retry_binding=wire)
            self.assertEqual(read_handoff(self.sender,now)['decision_counts']['candidate'],0)
            payloads=[]
            key=self.sender.with_suffix('.sqlite.watch.key')
            key.write_text('cw_'+'a'*64);key.chmod(0o600)
            with patch.object(heartbeat,'send',side_effect=lambda _,b:payloads.append(b) or 204):
                beat=heartbeat.Heartbeat(self.sender,db,monitor.t)
                beat.tick(now+1,monitor.tick(now+1)[1])
            serialized=json.dumps(payloads)
            for secret in ('operation-one','same-key','invoice-api',first['attemptId'],wire['payloadSha256']):
                self.assertNotIn(secret,serialized)
            self.assertIn('retrySummary',payloads[0])
            self.override=(200,b'{"receipts":[],"outcomes":[]}')
            self.assertEqual(monitor.tick(now+2)[1]['retry_decisions']['candidate'],0)

    def test_legacy_moved_effect_is_not_permission_to_retry(self):
        now=int(time.time())
        wire=request_binding('invoice-api',b'{}','stable')
        ref=self.send('first',retry_binding=wire)
        with sqlite3.connect(self.db) as peer:
            receipt_endpoint.remember_outcome(peer,outcome(ref,'op','confirmed','original-effect',now))
        with watch.state(self.sender) as db:
            monitor=watch.Monitor(self.sender,db,grace=0,business=True,receipt_source=self.source,output=lambda _:None)
            self.assertEqual(monitor.tick(now)[1]['retry_decisions']['suppress'],1)
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember_outcome(peer,outcome(ref,'op','pending',None,now+1))
                receipt_endpoint.remember_retry(peer,claim(ref,'op',wire,'closed_no_effect','wrong-claim',now+1,now+60))
            self.assertEqual(monitor.tick(now+1)[1]['retry_decisions']['hold'],1)
            self.assertEqual(read_handoff(self.sender,now+1)['operations'][0]['reason'],'historical_effect')


if __name__=='__main__':
    unittest.main()
