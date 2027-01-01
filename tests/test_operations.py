import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journal
from reconcile import reconcile

S = dict(kind="send", scope="tenant", messageId="m1", attemptId="a", operationId="privateA")
B = dict(S, messageId="m2", attemptId="b")
R = dict(kind="receipt", scope="tenant", messageId="m1", attemptId="a",
         taskId="t1", state="COMPLETED", effectId="private1")
T = dict(R, messageId="m2", attemptId="b", taskId="t2", effectId="private2")


def run(*rows):
    return reconcile([json.dumps(r).encode() for r in rows])


class Operations(unittest.TestCase):
    def test_late_recovery(self):
        self.assertEqual(run(S, B, T)["unresolved"], 1)
        report = run(T, T, S, B, R)
        self.assertEqual(report["matched"], 2)
        self.assertEqual(report["operations"]["requests"], 1)
        self.assertEqual(report["operations"]["with_multiple_effects"], 1)
        self.assertEqual(report["issues"], [
            dict(reason=r, lines=["1:1", "5:1"])
            for r in ["operation_multiple_results", "operation_multiple_effects"]])
        self.assertNotIn("private", json.dumps(report))
        self.assertFalse(report["retry_authorized"])

    def test_shared_result_is_not_an_extra_posting(self):
        same = dict(T, taskId="t1", effectId="private1")
        self.assertEqual(run(S, B, R, same, same)["result"], "ok")
        changed = run(S, B, R, dict(same, effectId="different"))
        self.assertEqual(changed["issues"][0]["reason"], "operation_multiple_effects")
        self.assertEqual(run(S, R, B, dict(T, effectId="private1"))["operations"]["with_multiple_effects"], 0)

    def test_scopes_and_independent_intents(self):
        self.assertEqual(run(S, R, dict(S, scope="other"), dict(R, scope="other"))["result"], "ok")
        self.assertEqual(run(S, R, dict(B, operationId="other"), T)["result"], "ok")
        shared = run(S, R, dict(B, operationId="other"), dict(T, effectId="private1"))
        self.assertEqual(shared["issues"][0]["reason"], "effect_reused")

    def test_conflicts_and_missing_links(self):
        self.assertEqual(run(S, dict(R, operationId="other"))["issues"][0]["reason"], "operation_conflict")
        self.assertEqual(run(S, R, dict(B, operationId=""), T)["issues"][0]["reason"], "missing_operation")
        self.assertEqual(run(S, R, dict(T, attemptId=""))["operations"]["with_multiple_effects"], 0)
        self.assertEqual(run(S, R, T)["operations"]["with_multiple_effects"], 0)
        for row in [dict(S, operationId=42), dict(S, operation_id="x"), dict(S, effectId="x"),
                    dict(R, effectId=" bad"), dict(S, operationId=" ")]:
            with self.assertRaises(ValueError):
                run(row)

    def test_legacy_and_strict(self):
        legacy = dict(S)
        del legacy["operationId"]
        reply = dict(R)
        del reply["effectId"]
        self.assertNotIn("operations", run(legacy, reply))
        cli = subprocess.run([sys.executable, str(ROOT/"check.py"), "reconcile", "--require-operations", "-"],
                             input=json.dumps(legacy)+"\n"+json.dumps(reply), text=True, capture_output=True)
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(json.loads(cli.stdout)["operations"]["unmapped_sends"], 1)

    def test_aliases_and_events(self):
        r = run(dict(kind="send", scope="s", message_id="w", operation_id="o", attempt_id="a"),
                dict(kind="receipt", scope="s", message_id="w", effect_id="e", attempt_id="a",
                     event={"message": {"messageId": "r"}}))
        self.assertEqual(r["operations"]["with_effect_ids"], 1)

    def test_journal_round_trip(self):
        async def dispatch():
            return {"task": {"id": "t", "status": {"state": "COMPLETED"}}}
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/"ledger.db"
            with self.assertRaises(ValueError):
                asyncio.run(journal.send(path, "s", "w", dispatch, operation_id=""))
            self.assertFalse(path.exists())
            asyncio.run(journal.send(path, "s", "w1", dispatch, operation_id="job"))
            ref = journal.begin(path, "s", "w2", operation_id="job")
            journal.observe(path, ref, {"message": {"messageId": "r"}}, effect_id="posted")
            result = reconcile([journal.export(path)])
            self.assertEqual(result["operations"]["with_multiple_results"], 1)
            self.assertEqual(result["operations"]["with_effect_ids"], 1)
