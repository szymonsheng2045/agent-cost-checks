"""A sequential, isolated ADK example. No side effects or real refunds."""
import asyncio
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from lost_reply import exercise

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import journal
from reconcile import reconcile


class Recorder:
    def __init__(self, path):
        self.path = path
        self.attempts = []

    def before(self, operation, wire_id):
        # A production caller needs the send reference per invocation, never a global last ID.
        ref = journal.begin(self.path, "demo", wire_id, operation_id=operation)
        self.attempts.append(ref)

    def returned(self, task):
        journal.observe(self.path, self.attempts[-1], {"task": task})


def main():
    if not __debug__:
        raise SystemExit("Run without -O so the checks execute.")
    with TemporaryDirectory() as tmp:
        sink = Recorder(Path(tmp) / "sends.sqlite")
        _, tasks = asyncio.run(exercise(sink))
        first = reconcile([journal.export(sink.path)], require_operations=True)
        assert first['operations']['requests'] == 2
        assert first['unresolved'] == 1 and first['matched'] == 2
        assert [f['reason'] for f in first['issues']] == ['missing_receipt']
        # Only the mock has a verified link to the withheld task. Never guess by order in live data.
        journal.observe(sink.path, sink.attempts[0], {"task": tasks[0]})
        final = journal.export(sink.path)
        after = reconcile([final], require_operations=True)
        assert after['operations']['with_multiple_results'] == 1
        assert after['operations']['with_effect_ids'] == 0
        assert after['matched'] == 3 and not after['retry_authorized']
        assert [f['reason'] for f in after['issues']] == ['operation_multiple_results']
        sys.stdout.buffer.write(final)


if __name__ == "__main__":
    main()
