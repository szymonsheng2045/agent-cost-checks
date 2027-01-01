import asyncio
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journal
from reconcile import reconcile

A = dict(kind='send', scope='PRIVATE', messageId='m', attemptId='a')
B = dict(A, attemptId='b')
R = dict(A, kind='receipt', state='COMPLETED', taskId='t')
S = dict(R, attemptId='b')
E = dict(A, kind='receipt', event={'statusUpdate': {'taskId': 't', 'contextId': 'c',
                                                    'status': {'state': 'TASK_STATE_WORKING'}}})


def encode(rows):
    return ''.join(json.dumps(r) + '\n' for r in rows).encode()


def check(*rows):
    return reconcile([encode(rows)])


def command(*args, data=None):
    return subprocess.run([sys.executable, str(ROOT/'check.py'), *args],
                          input=data, capture_output=True, timeout=8)


class Reconciliation(unittest.TestCase):
    def test_hidden_first_send(self):
        result = check(A, B, S)
        self.assertEqual(result['issues'], [dict(reason='missing_receipt', lines=['1:1'])])
        self.assertEqual((result['attempts'], result['matched'], result['unresolved']), (2, 1, 1))
        self.assertEqual(result['result'], 'review')
        self.assertNotIn('PRIVATE', json.dumps(result))

    def test_same_task_and_replay(self):
        r = check(A, B, S, R, R)
        self.assertEqual((r['result'], r['matched'], r['distinct_results'], r['repeated_observations']),
                         ('ok', 2, 1, 1))
        self.assertFalse(r['retry_authorized'])

    def test_late_and_out_of_order(self):
        self.assertEqual(check(R, dict(A, kind='unknown'), E, A)['result'], 'ok')
        self.assertEqual(check(A, E)['issues'][0]['reason'], 'pending')

    def test_no_fuzzy_joins(self):
        for key in ('attemptId', 'scope', 'messageId'):
            r = check(A, dict(R, **{key: 'other'}))
            self.assertEqual({x['reason'] for x in r['issues']}, {'missing_send', 'missing_receipt'})
        self.assertEqual(check(A, dict(R, attemptId=''))['unlinked'], 1)
        self.assertEqual(check(R)['result'], 'review')

    def test_two_senders(self):
        self.assertEqual(check(A, R, dict(A, scope='two'),
                               dict(R, scope='two', taskId='new'))['result'], 'ok')

    def test_duplicate_id_not_silent(self):
        self.assertEqual(check(A, A, R)['issues'][0]['reason'], 'duplicate_send_id')

    def test_split_and_conflicts(self):
        self.assertEqual(check(A, B, R, dict(S, taskId='different'))['issues'][0]['reason'], 'multiple_results')
        self.assertEqual(check(A, R, dict(R, taskId='different'))['unresolved'], 1)
        self.assertEqual(check(A, R, dict(R, state='FAILED'))['unresolved'], 1)
        self.assertEqual(check(A, dict(R, contextId='x'), dict(R, contextId='y'))['result'], 'review')
        self.assertEqual(check(A, dict(R, state='REJECTED'))['issues'][0]['reason'], 'unsuccessful')

    def test_csv_plus_event(self):
        sent = b'kind,scope,message_id,attempt_id\r\nsend,"shop,one",m,a\r\n'
        receipt = dict(A, scope='shop,one', kind='receipt', event={'task': {
            'id': 't', 'contextId': 'ctx', 'status': {'state': 'TASK_STATE_COMPLETED'}}})
        self.assertEqual(reconcile([sent, encode([receipt])])['result'], 'ok')
        self.assertEqual(check(A, dict(A, kind='receipt', replyId='reply'))['matched'], 1)

    def test_cli(self):
        self.assertEqual(command('reconcile', '--demo').returncode, 1)
        self.assertEqual(command('reconcile', '-', data=encode([A, R])).returncode, 0)
        for raw in [b'', b'{}', b'{"a":1,"a":2}', b'\xff', b'kind,scope,scope\na,b,c',
                    encode([dict(R, state='???')]), encode([dict(A, attemptId=1)]),
                    encode([dict(R, task_id='bad')]), encode([dict(R, taskId=None)])]:
            p = command('reconcile', '-', data=raw)
            self.assertEqual(p.returncode, 2)
            self.assertNotIn(b'PRIVATE', p.stderr)
            self.assertEqual(json.loads(p.stderr)['result'], 'invalid')

    def test_old_mode_explicitly_limited(self):
        row = dict(R, event={'task': {'id':'t', 'contextId':'c', 'status':{'state':'COMPLETED'}}})
        p = command('a2a', '-', data=encode([row]))
        self.assertEqual(p.returncode, 0)
        self.assertFalse(json.loads(p.stdout)['attempts_reconciled'])

    def test_journal_before_call(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / 'local.sqlite'
            calls = []
            async def send():
                calls.append(1)
                self.assertEqual(reconcile([journal.export(path)])['unresolved'], len(calls))
                if len(calls) == 1:
                    raise TimeoutError()
                return {'task': {'id':'two', 'contextId':'ctx','status':{'state':'COMPLETED'},
                                 'artifacts':['SENSITIVE']}}
            with self.assertRaises(TimeoutError):
                asyncio.run(journal.send(path, 's', 'm', send))
            asyncio.run(journal.send(path, 's', 'm', send))
            raw = journal.export(path)
            self.assertNotIn(b'SENSITIVE', raw)
            self.assertEqual(len(calls), 2)
            self.assertEqual(reconcile([raw])['unresolved'], 1)
            with self.assertRaises(ValueError):
                asyncio.run(journal.send(path, '', 'm', send))
            self.assertEqual(len(calls), 2)

    def test_receipt_error_does_not_retry(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / 'local.sqlite'
            async def odd():
                return {'message': {'body':'PRIVATE'}}
            with redirect_stderr(io.StringIO()) as msg:
                self.assertEqual(asyncio.run(journal.send(path, 's', 'm', odd)), {'message': {'body':'PRIVATE'}})
            self.assertNotIn('PRIVATE', msg.getvalue())
            self.assertEqual(reconcile([journal.export(path)])['unresolved'], 1)
