"""Small read-side endpoint for an application that owns verified attempt evidence."""
import hmac
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs

from reconcile import require, unique
from remote_receipts import KEY, MAX_BODY, MAX_KEYS, lookup_key, wire_receipt
from business_outcomes import outcome, validate
from recovery import binding
from reconcile import identifier
from retry_decisions import validate_claim


def init_storage(db):
    db.execute("""CREATE TABLE IF NOT EXISTS a2a_remote_receipts_v1(
        key TEXT PRIMARY KEY, scope TEXT NOT NULL, receipt TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS a2a_business_outcomes_v1(
        key TEXT PRIMARY KEY, scope TEXT NOT NULL, evidence TEXT NOT NULL, observed_at INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS a2a_business_checks_v1(
        key TEXT PRIMARY KEY, scope TEXT NOT NULL, definition TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS a2a_retry_evidence_v1(
        key TEXT PRIMARY KEY, scope TEXT NOT NULL, evidence TEXT NOT NULL, observed_at INTEGER NOT NULL)""")


def remember(db, receipt):
    """Persist only a verified exact provider/receiver result, inside caller's transaction."""
    clean = wire_receipt(receipt, receipt['operationId'], receipt['event'], receipt['effectId'])
    require(receipt == clean, 'invalid wire receipt')
    raw = json.dumps(clean, sort_keys=True, ensure_ascii=False)
    init_storage(db)
    db.execute('INSERT OR IGNORE INTO a2a_remote_receipts_v1 VALUES(?,?,?)',
               (clean['key'], clean['scope'], raw))
    old, = db.execute('SELECT receipt FROM a2a_remote_receipts_v1 WHERE key=?',
                      (clean['key'],)).fetchone()
    if old == raw:
        return
    previous = json.loads(old, object_pairs_hook=unique)
    # A gateway may know the exact original task before it can prove
    # the associated business effect. Accept only monotonic enrichment.
    require(previous['effectId'] is None and clean['effectId'] is not None and
            dict(previous, effectId=clean['effectId']) == clean,
            'conflicting provider evidence')
    db.execute('UPDATE a2a_remote_receipts_v1 SET receipt=? WHERE key=? AND receipt=?',
               (raw, clean['key'], old))


def remember_outcome(db, evidence):
    """Persist an authenticated provider observation. Newer status may reverse a prior result."""
    clean=validate(evidence,evidence,evidence['operationId'])
    init_storage(db)
    raw=json.dumps(clean,sort_keys=True,ensure_ascii=False)
    prior=db.execute('SELECT evidence,observed_at FROM a2a_business_outcomes_v1 WHERE key=?',(clean['key'],)).fetchone()
    if prior:
        require(clean['observedAt']>=prior[1], 'out-of-order business observation')
        if clean['observedAt']==prior[1]:
            require(prior[0]==raw,'conflicting observation at same time')
            return
    db.execute("""INSERT INTO a2a_business_outcomes_v1 VALUES(?,?,?,?)
                ON CONFLICT(key) DO UPDATE SET evidence=excluded.evidence,observed_at=excluded.observed_at""",
               (clean['key'],clean['scope'],raw,clean['observedAt']))



def remember_retry(db, evidence):
    """Store a receiver-authoritative assertion in the same durable transaction.
    Caller must actually close the original operation or enforce exact deduplication.
    A missing result, cancellation request or snapshot alone is insufficient.
    """
    clean=validate_claim(evidence,evidence,evidence['operationId'])
    init_storage(db)
    raw=json.dumps(clean,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    old=db.execute('SELECT evidence,observed_at FROM a2a_retry_evidence_v1 WHERE key=?',(clean['key'],)).fetchone()
    if old:
        require(clean['observedAt']>=old[1],'out-of-order retry evidence')
        if clean['observedAt']==old[1]:
            require(raw==old[0],'conflicting retry evidence')
            return
    db.execute("""INSERT INTO a2a_retry_evidence_v1 VALUES(?,?,?,?)
        ON CONFLICT(key) DO UPDATE SET evidence=excluded.evidence,observed_at=excluded.observed_at""",
        (clean['key'],clean['scope'],raw,clean['observedAt']))

def register_check(db, ref, operation, kind, expected):
    """Save an exact authorized attempt-to-artifact mapping. The GET endpoint cannot modify it."""
    binding(ref)
    require(identifier(operation) and kind in ('file','waffo','stripe','resend') and
            isinstance(expected,dict),'invalid business check')
    key=lookup_key(ref,operation)
    raw=json.dumps(dict(ref={k:ref[k] for k in ('scope','messageId','attemptId')},
                        operation=operation,kind=kind,expected=expected),
                   sort_keys=True,ensure_ascii=False,allow_nan=False)
    require(len(raw.encode())<=8192,'business binding exceeds limit')
    init_storage(db)
    db.execute('INSERT OR IGNORE INTO a2a_business_checks_v1 VALUES(?,?,?)',(key,ref['scope'],raw))
    old,=db.execute('SELECT definition FROM a2a_business_checks_v1 WHERE key=?',(key,)).fetchone()
    require(old==raw,'conflicting business binding')


def checked(resolver, item):
    ref,op=item['ref'],item['operation']
    try:
        return validate(resolver(ref,op,item['kind'],item['expected']),ref,op)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return outcome(ref,op,'unavailable')


def response(db_path, scopes, keys, business=False, resolver=None, retry=False):
    require(len(keys) <= MAX_KEYS and len(set(keys)) == len(keys) and
            all(KEY.fullmatch(key) for key in keys), 'invalid receipt keys')
    with closing(sqlite3.connect(Path(db_path).resolve().as_uri()+'?mode=ro',
                                 uri=True, timeout=3)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        db.execute('SELECT key FROM a2a_remote_receipts_v1 LIMIT 0')
        rows = []
        outcomes = []
        claims = []
        live = []
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for key in keys:
            row = db.execute('SELECT scope,receipt FROM a2a_remote_receipts_v1 WHERE key=?',
                             (key,)).fetchone()
            if row and row[0] in scopes:
                rows.append(json.loads(row[1], object_pairs_hook=unique))
            if retry and 'a2a_retry_evidence_v1' in tables:
                proof=db.execute('SELECT scope,evidence FROM a2a_retry_evidence_v1 WHERE key=?',(key,)).fetchone()
                if proof and proof[0] in scopes:
                    claims.append(json.loads(proof[1],object_pairs_hook=unique))
            if not business:
                continue
            check=(db.execute('SELECT scope,definition FROM a2a_business_checks_v1 WHERE key=?',(key,)).fetchone()
                   if resolver and 'a2a_business_checks_v1' in tables else None)
            if check and check[0] in scopes:
                item=json.loads(check[1],object_pairs_hook=unique)
                require(item['ref']['scope']==check[0] and lookup_key(item['ref'],item['operation'])==key,
                        'stored business binding mismatch')
                live.append(item)
                continue
            saved=(db.execute('SELECT scope,evidence FROM a2a_business_outcomes_v1 WHERE key=?',(key,)).fetchone()
                   if 'a2a_business_outcomes_v1' in tables else None)
            if saved and saved[0] in scopes:
                outcomes.append(json.loads(saved[1],object_pairs_hook=unique))
    if live:
        require(len(live)<=8,'live business batch exceeds limit')
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes.extend(pool.map(lambda item:checked(resolver,item),live))
    body=dict(complete=True,receipts=rows)
    if business:
        body['business']=outcomes
    if retry:
        body['retry']=claims
    raw = json.dumps(body, ensure_ascii=False).encode()
    require(len(raw) <= MAX_BODY, 'receipt body exceeds limit')
    return raw


def application(db_path, scopes, token, resolver=None):
    """WSGI example. Deploy behind trusted HTTPS and scope each credential to its tenant."""
    require(isinstance(token, str) and token.isascii() and bool(token), 'reader token required')
    scopes = frozenset(scopes)

    def app(env, start):
        status, body = '200 OK', b''
        if env.get('REQUEST_METHOD') != 'GET':
            status = '405 Method Not Allowed'
        elif not hmac.compare_digest(env.get('HTTP_AUTHORIZATION', '').encode('utf8'),
                                     ('Bearer '+token).encode('ascii')):
            status = '401 Unauthorized'
        elif env.get('PATH_INFO') != '/receipts':
            status = '404 Not Found'
        else:
            try:
                query = parse_qs(env.get('QUERY_STRING', ''), keep_blank_values=True,
                                 strict_parsing=True, max_num_fields=1)
                require(set(query) == {'keys'} and len(query['keys']) == 1, 'invalid query')
                extension=env.get('HTTP_X_A2A_BUSINESS_EVIDENCE')=='1'
                retry=extension and env.get('HTTP_X_A2A_RETRY_EVIDENCE')=='1'
                body = response(db_path, scopes, query['keys'][0].split(',') if query['keys'][0] else [],extension,resolver,retry)
            except (TypeError, ValueError, OSError, sqlite3.Error):
                status = '503 Service Unavailable'
        start(status, [('Content-Type', 'application/json'), ('Cache-Control', 'no-store'),
                       ('Content-Length', str(len(body)))])
        return [body]
    return app
