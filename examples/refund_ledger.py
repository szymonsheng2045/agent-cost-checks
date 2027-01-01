"""Local control experiment. SQLite rows only. No money or network."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import journal
from reconcile import reconcile


def exercise(folder, deduplicate):
    sends = folder / "sends.sqlite"
    ledger = folder / "destination.sqlite"
    with closing(sqlite3.connect(ledger)) as peer:
        peer.execute("CREATE TABLE postings (id INTEGER PRIMARY KEY, op TEXT, units INTEGER)")
        peer.execute("CREATE TABLE links (wire TEXT PRIMARY KEY, posting INTEGER)")
        attempts = []
        for n, op in enumerate(["refund-A", "refund-A", "refund-B"], 1):
            wire = f"wire-{n}"
            attempt = journal.begin(sends, "shop/sender", wire, operation_id=op)
            attempts.append(attempt)
            # Sequential fixture only. This SELECT is not a concurrency guard.
            with peer:
                row = peer.execute("SELECT id FROM postings WHERE op=?", (op,)).fetchone()
                if deduplicate and row:
                    posting = row[0]
                else:
                    posting = peer.execute("INSERT INTO postings(op,units) VALUES (?,1)", (op,)).lastrowid
                peer.execute("INSERT INTO links VALUES (?,?)", (wire, posting))
            if n == 1:
                continue  # first response lost after commit
            journal.observe(sends, attempt, {"task": {"id": "task-"+wire, "status": {"state": "COMPLETED"}}},
                            effect_id=str(posting))
    before = reconcile([journal.export(sends)], require_operations=True)
    assert before["unresolved"] == 1 and before["operations"]["with_multiple_effects"] == 0
    with closing(sqlite3.connect(ledger)) as peer:
        original = attempts[0]
        wire = original["messageId"]
        posting = peer.execute("SELECT posting FROM links WHERE wire=?", (wire,)).fetchone()[0]
        count = peer.execute("SELECT COUNT(*) FROM postings").fetchone()[0]
    journal.observe(sends, original, {"task": {"id": "task-"+wire, "status": {"state": "COMPLETED"}}},
                    effect_id=str(posting))
    data = journal.export(sends)
    report = reconcile([data], require_operations=True)
    assert count == (2 if deduplicate else 3)
    assert report["matched"] == 3 and not report["retry_authorized"]
    assert report["operations"]["requests"] == 2
    assert report["operations"]["with_multiple_results"] == 1
    assert report["operations"]["with_multiple_effects"] == int(not deduplicate)
    print(f"reuse posting = {deduplicate}, ledger rows = {count}, "
          f"requests with multiple postings = {report['operations']['with_multiple_effects']}",
          file=sys.stderr)
    return data


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so the checks execute.")
    for reuse in (True, False):
        with TemporaryDirectory() as tmp:
            export = exercise(Path(tmp), reuse)
    sys.stdout.buffer.write(export)
