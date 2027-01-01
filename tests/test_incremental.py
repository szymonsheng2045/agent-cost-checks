import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import heartbeat
import incremental
import journal
import watch


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)/'work.sqlite'
        self.a = journal.begin(self.p, 'scope', 'msg', operation_id='op')

    def monitor(self, db):
        return watch.Monitor(self.p, db, grace=0, output=lambda event: None)

    def test_replacement_heartbeat_and_scope(self):
        key = Path(str(self.p)+'.watch.key')
        key.write_text('cw_'+'0'*64)
        key.chmod(0o600)
        with watch.state(self.p) as db, patch.object(heartbeat, 'send', return_value=204) as send:
            m = self.monitor(db)
            beat = heartbeat.Heartbeat(self.p, db, m.t)
            beat.tick(10, m.tick(10)[1])
            beat.tick(40, m.tick(40)[1])
            self.assertEqual(send.call_count, 1)
            journal.observe(self.p, self.a, {'message': {'messageId': 'private'}})
            journal.begin(self.p, 'other', 'msg', operation_id='op')
            beat.tick(70, m.tick(70)[1])
            x, y = [call.args[1] for call in send.call_args_list]
            self.assertEqual(x['counts'], y['counts'])
            self.assertNotEqual(x['revision'], y['revision'])
            self.assertNotIn('private', json.dumps(y))
            self.assertEqual(db.execute('SELECT count(*) FROM cases').fetchone()[0], 2)

    def test_old_prefix_changes_do_not_clear(self):
        with watch.state(self.p) as db:
            m = self.monitor(db)
            self.assertEqual(m.tick(10)[1]['alerted'], 1)
            with sqlite3.connect(self.p) as s:
                s.execute("UPDATE a2a_events SET data=replace(data,'msg','bad')")
            journal.begin(self.p, 'scope','later',operation_id='op2')
            self.assertIsNone(m.tick(30)[1]['attempts'])
            self.assertTrue(db.execute("SELECT 1 FROM active WHERE reason='missing_receipt'").fetchone())
            self.assertEqual(db.execute("SELECT last FROM progress").fetchone()[0], 1)

    def test_only_related_recomputed_after_restart(self):
        journal.begin(self.p, 'scope', 'unrelated', operation_id='another')
        with watch.state(self.p) as db:
            self.assertEqual(self.monitor(db).tick(1)[1]['active'], 2)
        journal.observe(self.p, self.a, {'message': {'messageId':'late'}})
        with watch.state(self.p) as db, patch.object(incremental,'reconcile',wraps=incremental.reconcile) as calls:
            self.assertEqual(self.monitor(db).tick(2)[1]['active'], 1)
            self.assertEqual(calls.call_count, 1)
            self.assertNotIn(b'unrelated', calls.call_args.args[0][0])

    def test_merge_on_shared_reply(self):
        other = journal.begin(self.p,'scope','second',operation_id='op2')
        with watch.state(self.p) as db:
            m = self.monitor(db)
            for i, attempt in enumerate((self.a, other)):
                journal.observe(self.p, attempt, {'message': {'messageId':'common'}})
                m.tick(i)
            self.assertEqual(db.execute('SELECT count(*) FROM cases').fetchone()[0], 1)
            with sqlite3.connect(self.p) as s:
                rows = [r for r, in s.execute('SELECT data FROM a2a_events ORDER BY seq')]
            expected = incremental.reconcile([('\n'.join(rows)+'\n').encode()], require_operations=True)
            self.assertEqual(m.report['issues'],expected['issues'])
