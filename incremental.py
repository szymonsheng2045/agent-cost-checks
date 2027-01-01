"""Exact affected-component reconciliation over an append-only sender journal."""
import hashlib
import tempfile
from array import array
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from reconcile import LIMIT, records, reconcile, require


def init(db):
    db.executescript("""
      CREATE TABLE IF NOT EXISTS progress(last INTEGER,operations INTEGER);
      CREATE TABLE IF NOT EXISTS relation(seq INTEGER, edge BLOB, PRIMARY KEY(seq,edge)) WITHOUT ROWID;
      CREATE INDEX IF NOT EXISTS related ON relation(edge,seq);
      CREATE TABLE IF NOT EXISTS cases(root INTEGER PRIMARY KEY, attempts INTEGER, issues TEXT);
      CREATE INDEX IF NOT EXISTS dirt ON cases(root) WHERE issues!='[]';
    """)


def edges(data):
    # Reuse canonical decoding for aliases, reply/task distinctions and scope isolation.
    require(b'\n' not in data and b'\r' not in data, 'one event per row')
    _, (kind, (scope, msg), attempt, (_, task, reply), _, _, op, effect, declared) = next(records([data]))
    links = [hashlib.sha256(json.dumps([scope,k,v]).encode()).digest()
             for k,v in enumerate((msg,task,reply,op,effect)) if v]
    return links, declared


def group(db, start):
    pending, found, seen = [start], set(), set()
    while pending:
        seq = pending.pop()
        if seq in found:
            continue
        found.add(seq)
        require(len(found) <= 50000, 'oversize group')
        for edge, in db.execute('SELECT edge FROM relation WHERE seq=?', (seq,)):
            if edge in seen:
                continue
            seen.add(edge)
            for neighbor, in db.execute('SELECT seq FROM relation WHERE edge=?', (edge,)):
                if neighbor not in found:
                    pending.append(neighbor)
                    require(len(pending) <= 250000, 'oversize graph')
    return sorted(found)


def scan(db, path, cached=None):
    # Caller owns the write transaction. Check the historical prefix even on valid appends.
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as source, tempfile.TemporaryFile() as snap:
        source.execute('BEGIN')
        head = source.execute('SELECT max(seq) FROM a2a_events').fetchone()[0]
        require(head and head > 0, 'empty journal')
        stat = Path(path).stat()
        version = (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size, head)
        wal = Path(str(path)+'-wal')
        if wal.exists():
            version += (wal.stat().st_mtime_ns, wal.stat().st_size)
        if cached and cached[0] == version:
            return cached
        last, operations = db.execute('SELECT * FROM progress').fetchone() or (0,0)
        checkpoint = db.execute('SELECT size,prefix FROM checkpoint').fetchone()
        require(head >= last and (not last or checkpoint), 'truncated journal')
        old_size = checkpoint[0] if checkpoint else 0
        sha = hashlib.sha256()
        size, enable, n = 0, operations, 0
        offsets = array('Q',[0])
        for n, (seq, raw) in enumerate(source.execute('SELECT seq,data FROM a2a_events ORDER BY seq'),1):
            require(seq == n and isinstance(raw,str), 'invalid sequence')
            data = raw.encode()
            sha.update(data+b'\n')
            size += len(data)+1
            if checkpoint and size>=old_size:
                require(size==old_size and sha.hexdigest()==checkpoint[1] and (not last or seq==last),
                        'history changed')
                checkpoint = None
            offsets.append(snap.tell())
            snap.write(data+b'\n')
        require(not checkpoint and n==head,'truncated journal')
        source.rollback()
        for seq in range(last+1,head+1):
            snap.seek(offsets[seq])
            keys, declared = edges(snap.readline()[:-1])
            enable = enable or declared
            db.executemany('INSERT INTO relation VALUES (?,?)', ((seq,k) for k in keys))
        todo = set(range((0 if enable!=operations else last)+1,head+1))
        while todo:
            indexes = group(db,todo.pop())
            todo.difference_update(indexes)
            buf = bytearray()
            for seq in indexes:
                snap.seek(offsets[seq])
                buf.extend(snap.readline())
                require(len(buf)<=LIMIT,'oversize group')
            report = reconcile([bytes(buf)],require_operations=bool(enable))
            for issue in report['issues']:
                issue['lines'] = ['1:'+str(indexes[int(loc.split(':')[1])-1]) for loc in issue['lines']]
            db.executemany('DELETE FROM cases WHERE root=?', ((i,) for i in indexes if i<=last))
            db.execute('INSERT INTO cases VALUES(?,?,?)',
                       (indexes[0],report['attempts'],json.dumps(report['issues'])))
        db.execute('DELETE FROM progress')
        db.execute('INSERT INTO progress VALUES(?,?)',(head,int(enable)))
        db.execute('DELETE FROM checkpoint')
        db.execute('INSERT INTO checkpoint VALUES(?,?)',(size,sha.hexdigest()))
        attempts = db.execute('SELECT sum(attempts) FROM cases').fetchone()[0]
        issues = [i for row, in db.execute("SELECT issues FROM cases WHERE issues!='[]' ORDER BY root")
                  for i in json.loads(row)]
        return version, dict(attempts=attempts, issues=issues)

