"""Local read-only recovery of exact attempt receipts and an optional SQLite receiver guard."""
import base64
import hashlib
import re
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from dataclasses import dataclass

from reconcile import LIMIT, TERMINAL, identifier, normalize, require, unique


def binding(attempt):
    values = tuple(attempt.get(key) for key in ('scope', 'messageId', 'attemptId'))
    require(all(identifier(v) for v in values), 'invalid attempt reference')
    return values


HEADER = 'X-A2A-Crucible-Receipt'


def encode_reference(ref, operation):
    scope, message, attempt = binding(ref)
    require(identifier(operation), 'stable operation required')
    header = base64.urlsafe_b64encode(json.dumps(dict(scope=scope,messageId=message,attemptId=attempt,
                                                     operationId=operation),ensure_ascii=False).encode()).decode()
    require(len(header)<=8192,'receipt binding exceeds limit')
    return header


def decode_reference(header, *, scope, message_id):
    """Use only inside the application after authenticating the caller and scope."""
    require(isinstance(header,str) and len(header)<=8192 and
            re.fullmatch(r'[A-Za-z0-9_=-]+',header), 'invalid receipt binding')
    raw = base64.b64decode(header, altchars=b'-_', validate=True)
    ref = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(ref,dict) and set(ref)=={'scope','messageId','attemptId','operationId'},
            'invalid receipt binding')
    binding(ref)
    require(ref['scope']==scope and ref['messageId']==message_id and identifier(ref['operationId']),
            'receipt binding mismatch')
    return dict(scope=scope,messageId=message_id,attemptId=ref['attemptId']),ref['operationId']


def fingerprint(payload):
    """Hash the intended business parameters, excluding transport retry identifiers."""
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode()
    require(len(data) <= LIMIT, 'business payload exceeds limit')
    return hashlib.sha256(data).hexdigest()


def evidence_row(ref, operation, event, effect=None):
    scope, message, attempt = binding(ref)
    require(operation == '' or identifier(operation), 'invalid operation')
    row = dict(kind='receipt', scope=scope, messageId=message, attemptId=attempt)
    decoded = normalize(dict(row, event=event), 'destination receipt')
    _, _, _, (_, task, reply), state, context, *_ = decoded
    require(state in TERMINAL, 'only a terminal receipt can be recovered')
    if reply:
        row.update(replyId=reply)
    else:
        row.update(taskId=task, state=state, contextId=context)
    if operation:
        row['operationId'] = operation
    if effect:
        require(identifier(effect), 'invalid destination ID')
        row['effectId'] = effect
    normalize(row, 'destination receipt')
    return row


@dataclass(frozen=True)
class Execution:
    event: dict
    effect_id: str
    reused: bool


def init_receiver(db):
    """Own schema in the same SQLite database as the protected business tables."""
    db.execute("""CREATE TABLE IF NOT EXISTS a2a_effects_v1(
        scope TEXT NOT NULL, operation_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
        event TEXT NOT NULL, effect_id TEXT NOT NULL, PRIMARY KEY(scope,operation_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS a2a_receipts_v1(
        scope TEXT NOT NULL, message_id TEXT NOT NULL, attempt_id TEXT NOT NULL,
        operation_id TEXT NOT NULL, event TEXT NOT NULL, effect_id TEXT,
        PRIMARY KEY(scope,message_id,attempt_id), UNIQUE(scope,attempt_id))""")


class BusinessTransaction:
    """Narrow handle for callback statements. Transaction boundaries belong to the guard."""
    def __init__(self, db):
        self._db = db

    def execute(self, sql, parameters=()):
        require(isinstance(sql,str) and sql.strip() and sql.lstrip().split(None,1)[0].upper() in
                ('SELECT','INSERT','UPDATE','DELETE','REPLACE','WITH'),
                'use one business DML or SELECT statement')
        return self._db.execute(sql,parameters)

    def executemany(self, sql, parameters):
        require(isinstance(sql,str) and sql.strip() and sql.lstrip().split(None,1)[0].upper() in
                ('INSERT','UPDATE','DELETE','REPLACE','WITH'),
                'use one business DML statement')
        return self._db.executemany(sql,parameters)


def execute_once(db, ref, operation_id, payload, apply):
    """Commit one local SQLite business transaction, result and exact attempt binding.

    apply(db) returns (one successful A2A envelope, durable destination ID).
    It must perform all writes using this transaction, with no external side effects
    or transaction boundaries. The caller authenticates scope and provides the
    stable business operation and all material request parameters.
    """
    scope, message, attempt = binding(ref)
    require(identifier(operation_id), 'stable operation required')
    digest = fingerprint(payload)
    require(not db.in_transaction, 'receiver requires its own transaction')
    db.execute('PRAGMA synchronous=FULL')
    db.execute('BEGIN IMMEDIATE')
    try:
        init_receiver(db)
        prior_ref = db.execute(
            'SELECT message_id,operation_id,event,effect_id FROM a2a_receipts_v1 WHERE scope=? AND attempt_id=?',
            (scope, attempt)).fetchone()
        require(prior_ref is None or tuple(prior_ref[:2]) == (message, operation_id),
                'physical attempt already bound')
        other = db.execute('SELECT 1 FROM a2a_receipts_v1 WHERE scope=? AND message_id=? AND operation_id<>? LIMIT 1',
                           (scope,message,operation_id)).fetchone()
        require(other is None,'message already bound to another operation')
        old = db.execute(
            'SELECT fingerprint,event,effect_id FROM a2a_effects_v1 WHERE scope=? AND operation_id=?',
            (scope, operation_id)).fetchone()
        require(prior_ref is None or old is not None, 'destination binding without business record')
        if old:
            require(old[0] == digest, 'operation already used with different parameters')
            event, effect = json.loads(old[1], object_pairs_hook=unique), old[2]
            if prior_ref:
                require(json.loads(prior_ref[2], object_pairs_hook=unique) == event and
                        prior_ref[3] == effect, 'destination binding conflicts with saved business record')
        else:
            event, effect = apply(BusinessTransaction(db))
            require(db.in_transaction, 'business callback must keep the transaction open')
            require(identifier(effect), 'persisted destination ID required')
            row = evidence_row(ref, operation_id, event, effect)
            require('replyId' in row or row.get('state') == 'COMPLETED',
                    'successful terminal result required')
            raw = json.dumps(event, ensure_ascii=False, allow_nan=False)
            require(len(raw.encode()) <= LIMIT, 'result exceeds local limit')
            db.execute('INSERT INTO a2a_effects_v1 VALUES (?,?,?,?,?)',
                       (scope, operation_id, digest, raw, effect))
        evidence_row(ref, operation_id, event, effect)
        # Keep the committed original result and binding on every repeat attempt.
        raw = json.dumps(event, ensure_ascii=False, allow_nan=False)
        db.execute('INSERT OR IGNORE INTO a2a_receipts_v1 VALUES (?,?,?,?,?,?)',
                   (scope, message, attempt, operation_id, raw, effect))
        db.execute('COMMIT')
        return Execution(event, effect, old is not None)
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


def exact_receipts(source, refs):
    """Read-only adapter contract. One receipt per exact tuple is required."""
    with closing(sqlite3.connect(Path(source).resolve().as_uri()+'?mode=ro',
                                 uri=True, timeout=3)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        # Validate the adapter even when there are zero missing attempts.
        db.execute('SELECT scope,message_id,attempt_id,operation_id,event,effect_id '
                   'FROM a2a_receipts_v1 LIMIT 0')
        result = []
        for ref, operation in refs:
            key = binding(ref)
            values = db.execute(
                'SELECT operation_id,event,effect_id FROM a2a_receipts_v1 '
                'WHERE scope=? AND message_id=? AND attempt_id=? LIMIT 2', key).fetchall()
            if not values:
                continue
            require(len(values) == 1 and values[0][0] == operation,
                    'ambiguous or mismatched destination binding')
            _, raw, effect = values[0]
            require(isinstance(raw, str) and len(raw.encode()) <= LIMIT,
                    'invalid destination event')
            require(effect is None or effect == '' or identifier(effect),
                    'invalid destination effect')
            row = evidence_row(ref, operation, json.loads(raw, object_pairs_hook=unique), effect)
            result.append(row)
        return result


class Recovery:
    """Bounded discovery across unresolved cases, preserving source rows and idempotency."""
    def __init__(self, journal_path, source=None, remote=None):
        self.journal = Path(journal_path).resolve()
        require((source is None) != (remote is None), 'choose one recovery source')
        self.remote = remote
        self.source = Path(source).resolve() if source is not None else None
        if self.source is not None:
            require(self.source != self.journal and
                    self.source not in [Path(str(self.journal)+suffix)
                                        for suffix in ('.watch.db', '.watch.lock', '.watch.key')],
                    'use a separate destination receipt database')
            if self.source.exists() and self.journal.exists():
                require(not os.path.samefile(self.source,self.journal),'separate receipt database required')
        self.cursor = 0
        self.enrichment_cursor = 0

    def recover(self, report, business=False, business_candidates=()):
        self.business_results = None
        self.business_checked = []
        self.retry_results=None
        candidates = sorted({int(i['lines'][0].split(':')[1]) for i in report['issues']
                             if i['reason'] in ('missing_receipt','pending')} | set(business_candidates))
        ordered = [n for n in candidates if n > self.cursor] + [n for n in candidates if n <= self.cursor]
        selected = ordered[:(4 if business else 16) if self.remote is not None else 64]
        if selected:
            self.cursor = selected[-1]
        refs = []
        if self.source is not None and self.source.exists() and self.journal.exists():
            require(not os.path.samefile(self.source,self.journal),'separate receipt database required')
        with closing(sqlite3.connect(self.journal.as_uri()+'?mode=ro', uri=True)) as db:
            # Also sample completed sends. Destination effect IDs often arrive
            # outside the normal transport receipt. Without this pass a retry
            # producing two writes could look like a single logical task.
            query = """SELECT seq FROM a2a_events WHERE seq>?
                       AND json_extract(data,'$.kind')='send' ORDER BY seq LIMIT ?"""
            limit = (4 if business else 8) if self.remote is not None else 32
            next_sends = [n for n, in db.execute(query,(self.enrichment_cursor,limit))]
            if not next_sends and self.enrichment_cursor:
                next_sends = [n for n, in db.execute(query,(0,limit))]
            if next_sends:
                self.enrichment_cursor = next_sends[-1]
            selected = sorted(set(selected+next_sends))
            if selected:
                sql = 'SELECT seq,data FROM a2a_events WHERE seq IN ('+','.join('?' for _ in selected)+')'
                seen = set()
                for _, raw in db.execute(sql, selected):
                    norm = normalize(json.loads(raw, object_pairs_hook=unique), 'sender attempt')
                    if norm[0] != 'send':
                        continue
                    _, (scope, msg), attempt, _, _, _, operation, *_ = norm
                    key = (scope,msg,attempt)
                    if key not in seen:
                        refs.append((dict(scope=scope, messageId=msg, attemptId=attempt), operation))
                        seen.add(key)
        if self.remote is not None:
            if business and hasattr(self.remote,'lookup_business'):
                from remote_receipts import lookup_key
                if hasattr(self.remote,'lookup_decisions'):
                    rows,self.business_results,self.retry_results=self.remote.lookup_decisions(refs)
                else:
                    rows,self.business_results=self.remote.lookup_business(refs)
                self.business_checked=[lookup_key(ref,op) for ref,op in refs]
            else:
                rows=self.remote.lookup(refs)
        else:
            rows=exact_receipts(self.source,refs)
        if not rows:
            return 0
        # A late normal receipt may arrive while the source is being queried.
        # Recheck all selected bindings in one sender transaction before appending.
        keys = [binding(row) for row in rows]
        previous = {key: [] for key in keys}
        with closing(sqlite3.connect(self.journal.as_uri()+'?mode=rw', uri=True,
                                     timeout=3)) as db:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            placeholders = ','.join('(?,?,?)' for _ in keys)
            sql = """SELECT data FROM a2a_events WHERE
                (json_extract(data,'$.scope'),
                 coalesce(json_extract(data,'$.messageId'),json_extract(data,'$.message_id')),
                 coalesce(json_extract(data,'$.attemptId'),json_extract(data,'$.attempt_id')))
                IN (VALUES """+placeholders+')'
            for raw, in db.execute(sql, [v for key in keys for v in key]):
                norm = normalize(json.loads(raw, object_pairs_hook=unique), 'sender row')
                _, (scope, msg), attempt, *_ = norm
                previous[(scope,msg,attempt)].append(norm)
            count = 0
            for row in rows:
                old = previous[binding(row)]
                sends = [n for n in old if n[0] == 'send']
                norm = normalize(row, 'recovered row')
                require(len(sends) == 1 and sends[0][6] == norm[6],
                        'sender binding changed or is ambiguous')
                # Preserve contradictory evidence. Skip an equivalent observation,
                # including a concurrent normal receipt for the same result/effect.
                if any(n[0] == 'receipt' and n[3:6] == norm[3:6] and
                       (n[6] in ('',norm[6])) and n[7] == norm[7] for n in old):
                    continue
                db.execute('INSERT INTO a2a_events(data) VALUES (?)',
                           (json.dumps(row, ensure_ascii=False),))
                count += 1
            db.commit()
        return count
