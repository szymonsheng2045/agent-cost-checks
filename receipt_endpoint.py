"""Small read-side endpoint for an application that owns verified attempt evidence."""
import hmac
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs

from reconcile import require, unique
from remote_receipts import KEY, MAX_BODY, MAX_KEYS, wire_receipt


def init_storage(db):
    db.execute("""CREATE TABLE IF NOT EXISTS a2a_remote_receipts_v1(
        key TEXT PRIMARY KEY, scope TEXT NOT NULL, receipt TEXT NOT NULL)""")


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


def response(db_path, scopes, keys):
    require(len(keys) <= MAX_KEYS and len(set(keys)) == len(keys) and
            all(KEY.fullmatch(key) for key in keys), 'invalid receipt keys')
    with closing(sqlite3.connect(Path(db_path).resolve().as_uri()+'?mode=ro',
                                 uri=True, timeout=3)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        db.execute('SELECT key FROM a2a_remote_receipts_v1 LIMIT 0')
        rows = []
        for key in keys:
            row = db.execute('SELECT scope,receipt FROM a2a_remote_receipts_v1 WHERE key=?',
                             (key,)).fetchone()
            if row and row[0] in scopes:
                rows.append(json.loads(row[1], object_pairs_hook=unique))
    raw = json.dumps(dict(complete=True, receipts=rows), ensure_ascii=False).encode()
    require(len(raw) <= MAX_BODY, 'receipt body exceeds limit')
    return raw


def application(db_path, scopes, token):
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
                body = response(db_path, scopes, query['keys'][0].split(',') if query['keys'][0] else [])
            except (TypeError, ValueError, OSError, sqlite3.Error):
                status = '503 Service Unavailable'
        start(status, [('Content-Type', 'application/json'), ('Cache-Control', 'no-store'),
                       ('Content-Length', str(len(body)))])
        return [body]
    return app
