import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def pk(uid="1", cents="0.123456", trace="t", currency="USD"):
    return dict(id=uid, cost=cents, trace_id=trace, cost_currency=currency)


def event(task="t", msg="m", state="COMPLETED", scope="a", context="c"):
    return dict(scope=scope, messageId=msg, event=dict(
        task=dict(id=task, contextId=context, status=dict(state="TASK_STATE_" + state))))


class Checks(unittest.TestCase):
    def run_check(self, tool, rows, code):
        raw = rows if isinstance(rows, bytes) else b"".join(
            json.dumps(r).encode() + b"\n" for r in rows)
        p = subprocess.run([sys.executable, str(ROOT/"check.py"), tool, "-"],
                           input=raw, capture_output=True)
        self.assertNotIn(b"PRIVATE", p.stdout + p.stderr)
        self.assertEqual(p.returncode, code, p.stderr)
        return json.loads(p.stderr if code == 2 else p.stdout)

    def test_cents(self):
        self.assertEqual(self.run_check("portkey", [pk()], 0)["known_subtotal_usd"], "0.00123456")

    def test_distinct_ids(self):
        report = self.run_check("portkey", [pk(), pk("2")], 0)
        self.assertEqual(report["traces_with_multiple_logs"], 1)
        self.assertEqual(report["known_subtotal_usd"], "0.00246912")

    def test_dup(self):
        report = self.run_check("portkey", [pk(), pk()], 1)
        self.assertEqual(report["duplicate_lines"], [2])
        self.assertEqual(report["known_subtotal_usd"], "0.00123456")

    def test_conflict(self):
        for bad in [pk(cents=0), pk(trace="z"), pk(currency="EUR"), pk(cents=None)]:
            self.run_check("portkey", [pk(), bad], 2)

    def test_missing_zero(self):
        report = self.run_check("portkey", [pk(cents=0), pk("2", None)], 1)
        self.assertEqual(report["missing_cost_lines"], [2])
        self.assertEqual(report["known_subtotal_usd"], "0")
        self.run_check("portkey", [pk(cents=None)], 2)

    def test_missing_trace(self):
        self.assertEqual(self.run_check("portkey", [pk(trace=None)], 1)["traces"], 0)

    def test_bad_numbers(self):
        for x in [True, -1, "1e23", "NaN", "0,2", float("inf")]:
            self.run_check("portkey", [pk(cents=x)], 2)

    def test_fields(self):
        self.run_check("portkey", [{"ID":"p", "Trace ID":"t", "Cost":1, "Cost Currency":"USD"}], 0)
        self.run_check("portkey", [{**pk(), "Cost":"2"}], 2)
        self.run_check("portkey", [pk(uid="")], 2)

    def test_private(self):
        self.run_check("portkey", [{**pk("PRIVATE"), "request": "PRIVATE"}], 0)
        self.run_check("portkey", [pk(currency="PRIVATE")], 2)

    def test_input(self):
        for raw in [b"", b'{"id":"PRIVATE","id":"1"}', b"PRIVATE", b"[]", b"\xff"]:
            self.run_check("portkey", raw, 2)

    def test_replay(self):
        rep = self.run_check("a2a", [event(), event()], 0)
        self.assertEqual(rep["distinct_completed_tasks"], 1)
        self.assertEqual(rep["repeated_terminal_observations"], 1)

    def test_split(self):
        rep = self.run_check("a2a", [event(), event(), event("b")], 1)
        self.assertEqual(rep["task_first_lines"], [[1, 3]])

    def test_no_merge_across_scope(self):
        rep = self.run_check("a2a", [event(), event(scope="other")], 0)
        self.assertEqual(rep["tasks"], 2)

    def test_follow_up(self):
        rep = self.run_check("a2a", [event(state="INPUT_REQUIRED"), event(msg="new")], 0)
        self.assertEqual(rep["tasks"], 1)

    def test_conflicting_states(self):
        rep = self.run_check("a2a", [event(), event(state="FAILED")], 1)
        self.assertEqual(rep["distinct_completed_tasks"], 0)

    def test_incomplete(self):
        self.run_check("a2a", [event(state="WORKING")], 1)
        self.run_check("a2a", [event(), event(state="WORKING")], 1)

    def test_conflicting_context(self):
        self.run_check("a2a", [event(), event(context="other")], 2)

    def test_invalid_state(self):
        self.run_check("a2a", [event(state="PRIVATE")], 2)
        self.run_check("a2a", [event(scope="")], 2)
        self.run_check("a2a", [dict(scope="a", messageId="x", event={"message": {}})], 2)
