"""Two offline checks for JSON Lines. Python 3.9+, no third-party packages."""
import argparse
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext
import json
from pathlib import Path
import re
import sys

TERMINAL = {"COMPLETED", "FAILED", "CANCELED", "REJECTED"}
OTHER = {"SUBMITTED", "WORKING", "INPUT_REQUIRED", "AUTH_REQUIRED"}


class Invalid(ValueError):
    pass


def require(ok, why):
    if not ok:
        raise Invalid(why)


def obj(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs), "duplicate JSON key")
    return d


def identifier(v):
    return isinstance(v, str) and 0 < len(v) <= 512 and v.strip() == v


def lines(stream):
    for n, raw in enumerate(stream, 1):
        require(n <= 100000, "split the file into smaller batches")
        require(len(raw) <= 4000000, f"line {n}: export metadata only")
        try:
            row = json.loads(raw.decode("utf-8-sig"), parse_float=Decimal,
                             parse_constant=lambda _: require(False, "non-finite number"),
                             object_pairs_hook=obj)
            require(type(row) is dict, "object required")
        except (ValueError, InvalidOperation, RecursionError):
            raise Invalid(f"line {n}: invalid JSON object or duplicate key") from None
        yield n, row


def a2a(rows):
    # The caller supplies the original outbound message ID, never a response ID.
    tasks, routes, endings = {}, defaultdict(dict), defaultdict(dict)
    notices = completed_events = repeated = changes = 0
    for n, row in rows:
        scope, message, event = (row.get(k) for k in ("scope", "messageId", "event"))
        require(identifier(scope) and identifier(message) and isinstance(event, dict),
                f"line {n}: expected scope, original messageId and event")
        require(len(event) == 1 and next(iter(event)) in ("task", "statusUpdate"),
                f"line {n}: use a task or statusUpdate envelope")
        key, value = next(iter(event.items()))
        require(isinstance(value, dict) and isinstance(value.get("status"), dict),
                f"line {n}: event needs status")
        task = value.get("id" if key == "task" else "taskId")
        context = value.get("contextId")
        state = value["status"].get("state")
        require(identifier(task) and identifier(context) and isinstance(state, str),
                f"line {n}: missing task, context or state")
        state = state.removeprefix("TASK_STATE_")
        require(state in TERMINAL | OTHER, f"line {n}: unknown state")
        tid = scope, task
        require(tasks.setdefault(tid, context) == context,
                f"line {n}: same scoped task has inconsistent contexts")
        routes[scope, message].setdefault(task, n)
        if state in TERMINAL:
            notices += 1
            completed_events += state == "COMPLETED"
            repeated += state in endings[tid]
            endings[tid].setdefault(state, n)
        elif tid in endings:
            changes += 1
    require(tasks, "empty file")
    splits = [list(v.values()) for v in routes.values() if len(v) > 1]
    conflicts = [list(v.values()) for v in endings.values() if len(v) > 1]
    review = bool(splits or conflicts or changes or len(tasks) != len(endings))
    return dict(result="review" if review else "ok", coverage="events_only",
                attempts_reconciled=False, retry_authorized=False,
                notice="No send ledger checked. Use reconcile to find missing attempts.", tasks=len(tasks),
                terminal_observations=notices, completion_observations=completed_events,
                distinct_completed_tasks=sum(set(v) == {"COMPLETED"} for v in endings.values()),
                repeated_terminal_observations=repeated,
                no_terminal_observed=len(tasks)-len(endings),
                nonterminal_after_terminal=changes,
                messages_with_multiple_tasks=len(splits), task_first_lines=splits[:20],
                conflicting_terminals=len(conflicts), conflict_lines=conflicts[:20])


def field(row, *keys):
    present = [row[k] for k in keys if k in row]
    require(len(present) <= 1, "ambiguous columns; select one name per field")
    return present[0] if present else None


def amount(v, n):
    if v is None or v == "":
        return None
    require(type(v) in (str, int, Decimal), f"line {n}: invalid cost")
    if type(v) is str:
        require(re.fullmatch(r"[0-9]{1,16}(?:[.][0-9]{1,18})?", v),
                f"line {n}: expected unsigned decimal cents")
    x = Decimal(v)
    require(x.is_finite() and 0 <= x < 10**16 and x.as_tuple().exponent >= -18,
            f"line {n}: cost outside supported range")
    return x


def portkey(rows):
    seen, traces = {}, defaultdict(int)
    copies, missing, unlinked = [], [], []
    with localcontext() as ctx:
        ctx.prec = 48
        cents = Decimal(0)
        for n, row in rows:
            uid = field(row, "id", "ID", "log_id")
            trace = field(row, "trace_id", "Trace ID")
            currency = field(row, "cost_currency", "Cost Currency")
            require(identifier(uid), f"line {n}: need a log ID")
            require(trace in (None, "") or identifier(trace), f"line {n}: invalid trace")
            require(currency == "USD", f"line {n}: select Cost Currency, USD only")
            cost = amount(field(row, "cost", "Cost"), n)
            marker = (trace, cost, field(row, "ai_model", "AI Model"),
                      field(row, "created_at", "Created At"))
            if uid in seen:
                prev, first = seen[uid]
                require(prev == marker, f"lines {first},{n}: one log ID has conflicting data")
                copies.append(n)
                continue
            seen[uid] = marker, n
            if not trace:
                unlinked.append(n)
            else:
                traces[trace] += 1
            if cost is None:
                missing.append(n)
            else:
                cents += cost
        require(seen, "empty file")
        require(len(missing) < len(seen), "no priced rows; include Cost in cents")
        return dict(result="review" if copies or missing or unlinked else "ok",
                    unique_log_ids=len(seen), duplicate_rows=len(copies),
                    duplicate_lines=copies[:20], traces=len(traces),
                    traces_with_multiple_logs=sum(v > 1 for v in traces.values()),
                    missing_trace=len(unlinked), missing_cost=len(missing),
                    missing_cost_lines=missing[:20], known_subtotal_usd=format(cents / 100, "f"))


def check_receipts(args):
    import sqlite3
    from reconcile import LIMIT, reconcile
    p = argparse.ArgumentParser(description="Match A2A sends and receipts locally")
    p.add_argument("files", nargs="*")
    p.add_argument("--demo", action="store_true")
    p.add_argument("--require-operations", action="store_true", help="Review sends missing operationId")
    p.add_argument("--journal", metavar="DB", help="Read an existing sender journal directly")
    p.add_argument("--lang", choices=("en", "zh-CN", "es", "pt-BR"),
                   help="Write localized UTF-8 text instead of the default JSON")
    spec = p.parse_args(args)
    if sum([spec.demo, spec.journal is not None, bool(spec.files)]) > 1:
        p.error("Choose files, --journal or --demo")
    if spec.lang:
        from receipt_text import labels, render
    files = [Path(__file__).parent / "a2a/attempts.jsonl"] if spec.demo else spec.files
    try:
        require(spec.journal is not None or (1 <= len(files) <= 8 and files.count("-") <= 1), "use 1 to 8 files, stdin once")
        remaining, data = LIMIT, []
        if spec.journal is not None:
            import journal
            data.append(journal.export(spec.journal))
        for name in files:
            if name == "-":
                buf = sys.stdin.buffer.read(remaining + 1)
            else:
                with open(name, "rb") as f:
                    buf = f.read(remaining + 1)
            remaining -= len(buf)
            require(remaining >= 0, "8 MiB combined limit")
            data.append(buf)
        report = reconcile(data, require_operations=spec.require_operations)
    except (OSError, ValueError, RecursionError, Invalid, sqlite3.Error) as exc:
        reason = str(exc) if type(exc) in (ValueError, Invalid) else "cannot read file as UTF-8"
        if spec.journal is not None:
            reason = "Cannot audit complete journal. Check path, database, size and recorded fields."
        if spec.lang:
            sys.stderr.buffer.write((labels(spec.lang)["invalid"] + "\n").encode("utf8"))
        else:
            print(json.dumps(dict(result="invalid", retry_authorized=False, reason=reason)), file=sys.stderr)
        return 2
    if spec.lang:
        sys.stdout.buffer.write(render(report, spec.lang, spec.demo).encode("utf8"))
    else:
        print(json.dumps(report))
    return int(report["result"] == "review")


def main():
    if sys.argv[1:2] == ["handoff"]:
        from retry_decisions import main as handoff_main
        return handoff_main(sys.argv[2:])
    if sys.argv[1:2] == ["watch"]:
        from watch import main as watch_main
        return watch_main(sys.argv[2:])
    if sys.argv[1:2] == ["reconcile"]:
        return check_receipts(sys.argv[2:])
    p = argparse.ArgumentParser(description=__doc__, epilog="For attempt coverage: check.py reconcile --demo or check.py reconcile FILE [FILE ...]")
    p.add_argument("tool", choices=("portkey", "a2a"))
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true")
    group.add_argument("file", nargs="?", help="JSONL file, or - for stdin")
    args = p.parse_args()
    check = portkey if args.tool == "portkey" else a2a
    try:
        if args.file == "-":
            report = check(lines(sys.stdin.buffer))
        else:
            path = Path(__file__).parent / args.tool / "demo.jsonl" if args.demo else Path(args.file)
            with path.open("rb") as f:
                report = check(lines(f))
    except (Invalid, OSError) as e:
        print(json.dumps({"result": "invalid", "reason": str(e) if isinstance(e, Invalid)
                          else "cannot open input"}), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return int(report["result"] == "review")


if __name__ == "__main__":
    sys.exit(main())
