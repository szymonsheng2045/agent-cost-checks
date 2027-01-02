"""Optional local recorder. One send() call must mean one physical attempt."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from contextlib import closing
from uuid import uuid4

from reconcile import identifier, normalize, LIMIT, require


def append(path, row):
    normalize(row, 'journal')
    path = Path(path)
    fd = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute('PRAGMA synchronous=FULL')
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS a2a_events(seq INTEGER PRIMARY KEY, data TEXT NOT NULL)')
            db.execute('INSERT INTO a2a_events(data) VALUES (?)', (json.dumps(row, ensure_ascii=False),))


class RetryHeld(ValueError):
    """An operation already has a recorded attempt. Inspect the original result."""

def begin(path, scope, message_id, *, operation_id=None, hold_retries=None, retry_binding=None):
    """Commit first. A write failure stops the caller before dispatch."""
    attempt = dict(scope=scope, messageId=message_id, attemptId=uuid4().hex)
    row = dict(attempt, kind='send')
    if operation_id is not None:
        require(identifier(operation_id), 'invalid operation ID')
        row['operationId'] = operation_id
    if retry_binding is not None:
        from retry_decisions import validate_binding
        require(identifier(operation_id),'stable operation required for retry binding')
        row['retryBinding'] = validate_binding(retry_binding)
    if hold_retries is None:
        hold_retries = retry_binding is not None
    if not hold_retries:
        append(path, row)
        return attempt
    require(identifier(operation_id), 'stable operation required before dispatch')
    normalize(row, 'guarded send')
    path = Path(path)
    fd = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS a2a_events(seq INTEGER PRIMARY KEY, data TEXT NOT NULL)')
        prior = db.execute("""SELECT 1 FROM a2a_events
             WHERE json_extract(data,'$.kind')='send'
             AND json_extract(data,'$.scope')=?
             AND (coalesce(json_extract(data,'$.operationId'),json_extract(data,'$.operation_id'))=?
                  OR coalesce(json_extract(data,'$.messageId'),json_extract(data,'$.message_id'))=?)
             LIMIT 1""", (scope, operation_id, message_id)).fetchone()
        if prior:
            raise RetryHeld('Operation already has a recorded attempt. Hold dispatch and check the destination.')
        db.execute('INSERT INTO a2a_events(data) VALUES (?)',(json.dumps(row,ensure_ascii=False),))
        db.commit()
    return attempt


def observe(path, attempt, event, *, effect_id=None):
    """Project one A2A envelope to identifiers and state only."""
    _, (scope, msg), aid, (_, task, reply), state, context, *_ = normalize(
        dict(attempt, kind='receipt', event=event), 'receipt')
    require(identifier(aid), 'missing attemptId')
    row = dict(kind='receipt', scope=scope, messageId=msg, attemptId=aid)
    if effect_id is not None:
        require(identifier(effect_id), 'invalid effect ID')
        row['effectId'] = effect_id
    if reply:
        row.update(replyId=reply)
    else:
        row.update(taskId=task, state=state, contextId=context)
    append(path, row)


async def send(path, scope, message_id, dispatch, *, operation_id=None, hold_retries=None, pass_attempt=False, retry_binding=None):
    """Optional guard; pass_attempt=True supplies the exact reference to the async callback."""
    attempt = begin(path, scope, message_id, operation_id=operation_id, hold_retries=hold_retries, retry_binding=retry_binding)
    result = await (dispatch(dict(attempt)) if pass_attempt else dispatch())
    try:
        if isinstance(result, dict):
            event = result
        else:
            from google.protobuf.json_format import MessageToDict
            name = result.DESCRIPTOR.name
            event = MessageToDict(result)
            if name in ('Task', 'Message'):
                event = {name.lower(): event}
        observe(path, attempt, event)
    except Exception:
        # A post-send telemetry failure must not turn a successful send into a retry.
        print('Receipt not recorded. Hold retries and inspect the destination.', file=sys.stderr)
    return result


def export(path, *, scope=None):
    """Read one consistent snapshot. Refuse truncation and nonexistent databases."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        buf = bytearray()
        sql = 'SELECT data FROM a2a_events'
        if scope is not None:
            require(identifier(scope), 'invalid scope')
            sql += " WHERE json_extract(data, '$.scope')=?"
        rows = db.execute(sql + ' ORDER BY seq', () if scope is None else (scope,))
        for n, (line,) in enumerate(rows, 1):
            require(n <= 50000, 'row limit')
            data = (line + '\n').encode()
            require(len(buf) + len(data) <= LIMIT, 'byte limit')
            buf.extend(data)
        require(buf, 'no attempts')
        return bytes(buf)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 journal.py /path/to/ledger.sqlite")
    try:
        sys.stdout.buffer.write(export(sys.argv[1]))
    except (OSError, sqlite3.Error, ValueError, TypeError):
        print("Cannot export complete journal. Check path and size limits.", file=sys.stderr)
        sys.exit(2)
