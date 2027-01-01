import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journal
import watch


@unittest.skipUnless(os.name == 'posix', 'POSIX file lock')
class WatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'sender.sqlite'
        self.events = []
        self.attempt = journal.begin(self.path, 'private-source', 'private-message', operation_id='private-key')

    def tick(self, now, **options):
        with watch.state(self.path) as db:
            m = watch.Monitor(self.path, db, grace=60, output=self.events.append, **options)
            return m.tick(now)

    def observe(self, status):
        journal.observe(self.path, self.attempt, {'task': {'id': 'private-task', 'status': {'state': status}}})

    def test_grace_restart_progress_and_clear(self):
        self.assertEqual(self.tick(0)[0], 1)
        self.observe('WORKING')
        self.tick(59)
        self.assertEqual(self.events, [])
        self.tick(60)
        self.tick(90)
        self.observe('COMPLETED')
        self.assertEqual(self.tick(120)[0], 0)
        self.tick(150)
        self.assertEqual([e['change'] for e in self.events], ['open', 'cleared'])
        self.assertNotIn('private', json.dumps(self.events))
        self.assertTrue(all(e['retry_authorized'] is False for e in self.events))

    def test_failure_is_not_recovery(self):
        self.tick(0)
        self.tick(60)
        self.observe('FAILED')
        self.assertEqual(self.tick(61)[0], 1)
        self.assertEqual([e['reason'] for e in self.events if e['change'] == 'open'],
                         ['missing_receipt', 'unsuccessful'])
        self.assertNotIn('cleared', [e['change'] for e in self.events])

    def test_distinct_postings_are_immediate(self):
        second = journal.begin(self.path, 'private-source', 'another', operation_id='private-key')
        for i, a in enumerate([self.attempt, second]):
            journal.observe(self.path, a, {'message': {'messageId': str(i)}}, effect_id='entry'+str(i))
        self.tick(0)
        self.tick(1)
        self.assertEqual(sorted(e['reason'] for e in self.events),
                         ['operation_multiple_effects', 'operation_multiple_results'])

    def test_no_false_closure_on_replacement(self):
        self.tick(0)
        self.tick(65)
        self.path.rename(self.path.with_suffix('.backup'))
        self.assertEqual(self.tick(70)[0], 2)
        other = journal.begin(self.path, 'another', 'message')
        journal.observe(self.path, other, {'message': {'messageId': 'reply'}})
        self.assertEqual(self.tick(80)[0], 2)
        self.assertEqual([e['reason'] for e in self.events], ['missing_receipt', 'unavailable'])
        self.path.with_suffix('.backup').replace(self.path)
        self.assertEqual(self.tick(90)[1]['alerted'], 1)
        self.assertEqual(self.events[-1]['change'], 'changed')

    def test_delivery_across_restarts_and_destination_change(self):
        attempts = []
        def post(url, event):
            attempts.append(event['event_id'])
            return len(attempts) > 1
        def run(now, url='https://alerts.invalid'):
            return self.tick(now, post=post, url=url)
        run(0)
        self.assertEqual(run(60)[1]['queued'], 1)
        self.observe('COMPLETED')
        self.assertEqual(run(65)[1]['queued'], 2)
        run(75, 'https://other.invalid')
        self.assertEqual(len(attempts), 1)
        self.assertEqual(run(80)[0], 0)
        self.assertEqual(len(attempts), 3)
        self.assertEqual(attempts[0], attempts[1])
        self.assertNotEqual(attempts[1], attempts[2])

    def test_repeated_polls_do_not_count_as_reuse(self):
        def days(now):
            return self.tick(now)[1]['days_with_new_sends']
        self.assertEqual(days(0), 0)
        self.assertEqual(days(86400), 0)
        for m in ['two', 'three']:
            journal.begin(self.path, 'test', m)
            self.assertEqual(days(90000), 1)
        self.observe('COMPLETED')
        self.assertEqual(days(200000), 1)
        journal.begin(self.path, 'test', 'four')
        self.assertEqual(days(200100), 2)

    def test_concurrent_and_batch(self):
        for i in range(20):
            journal.begin(self.path, 'test', str(i), operation_id=str(i))
        with watch.state(self.path):
            with self.assertRaises(BlockingIOError):
                self.tick(0)
        self.tick(10)
        self.tick(70)
        self.assertEqual(self.events[0]['count'], 21)
        self.assertEqual(len(self.events[0]['sample_rows']), 5)
        self.assertEqual(len(self.events), 1)

    def test_invalid_webhook_and_languages(self):
        def cli(*args):
            return subprocess.run([sys.executable, str(ROOT/'check.py'), 'watch', *args],
                                  capture_output=True, timeout=8,
                                  env=dict(os.environ, A2A_ALERT_URL='http://private.invalid/token'))
        for lang in ['zh-CN', 'en', 'es', 'pt-BR']:
            run = cli('--demo', '--lang', lang)
            self.assertEqual(run.returncode, 0)
            lines = [json.loads(s) for s in run.stdout.splitlines()]
            self.assertEqual(lines[-1]['status'], 'ok')
            self.assertIn(watch.texts(lang)['open'], lines[1]['text'])
        for bad in ['https://name@host/', 'http://localhost', 'https://host/#x', 'https://host/\n']:
            with self.assertRaises(ValueError):
                watch.target(bad)
        run = cli('--journal', str(self.path), '--webhook', '--once')
        self.assertEqual(run.returncode, 2)
        self.assertNotIn(b'private', run.stderr + run.stdout)
