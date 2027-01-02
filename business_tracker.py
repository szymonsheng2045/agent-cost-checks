"""Local business-effect tracking; identifiers and provider payloads never enter cloud counts."""
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from reconcile import normalize, unique
from remote_receipts import lookup_key
from retry_decisions import init as init_retry, record_binding


def digest(*items):
    return hashlib.sha256(json.dumps(items,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS business_progress(last INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS business_attempts(
        k TEXT PRIMARY KEY, binding_hash TEXT NOT NULL, seq INTEGER NOT NULL,
        group_id TEXT NOT NULL, scope_hash TEXT NOT NULL,
        local_proof INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT '',
        observed INTEGER NOT NULL DEFAULT -1, evidence_hash TEXT NOT NULL DEFAULT '', problem TEXT NOT NULL DEFAULT '',
        unavailable INTEGER NOT NULL DEFAULT 0)""")
    db.execute('CREATE INDEX IF NOT EXISTS business_bindings ON business_attempts(binding_hash)')
    db.execute("""CREATE TABLE IF NOT EXISTS business_effects(
        k TEXT NOT NULL, effect TEXT NOT NULL, PRIMARY KEY(k,effect))""")
    db.execute("CREATE TABLE IF NOT EXISTS business_last_positive(id INTEGER PRIMARY KEY CHECK(id=1), observed INTEGER NOT NULL)")
    init_retry(db)



class BusinessTracker:
    def __init__(self, db, journal, max_age=3600):
        self.db,self.journal,self.max_age=db,Path(journal).resolve(),max_age

    def sync(self):
        """Index append-only journal rows after the usual journal integrity check."""
        db=self.db
        # Backfill only persisted, positive remote evidence, within the scan transaction.
        db.execute("""INSERT OR IGNORE INTO business_last_positive
            SELECT 1,max(observed) FROM business_attempts
            WHERE status='confirmed' AND observed>=0 HAVING count(*)>0""")
        old=db.execute('SELECT last FROM business_progress').fetchone()
        last=old[0] if old else 0
        with closing(sqlite3.connect(self.journal.as_uri()+'?mode=ro',uri=True)) as source:
            source.execute('BEGIN')
            for seq, raw in source.execute('SELECT seq,data FROM a2a_events WHERE seq>? ORDER BY seq',(last,)):
                last=seq
                data=json.loads(raw,object_pairs_hook=unique)
                kind,(scope,msg),attempt,_,_,_,operation,effect,*_=normalize(data,'business journal')
                if not attempt:
                    continue
                exact=digest(scope,msg,attempt)
                if kind=='send':
                    ref=dict(scope=scope,messageId=msg,attemptId=attempt)
                    key=lookup_key(ref,operation)
                    db.execute("""INSERT OR IGNORE INTO business_attempts(k,binding_hash,seq,group_id,scope_hash)
                                  VALUES(?,?,?,?,?)""",
                               (key,exact,seq,digest(scope,operation) if operation else '',digest(scope)))
                    record_binding(db,key,data.get('retryBinding'))
                elif kind=='receipt' and effect:
                    rows=db.execute('SELECT k,group_id,scope_hash FROM business_attempts WHERE binding_hash=?',(exact,)).fetchall()
                    if len(rows)!=1 or not rows[0][1]:
                        continue
                    key,group,scope_hash=rows[0]
                    if operation and group!=digest(scope,operation):
                        continue
                    db.execute('UPDATE business_attempts SET local_proof=1 WHERE k=?',(key,))
                    db.execute('INSERT OR IGNORE INTO business_effects VALUES(?,?)',(key,digest(scope_hash,effect)))
            source.rollback()
        db.execute('DELETE FROM business_progress')
        db.execute('INSERT INTO business_progress VALUES(?)',(last,))

    def ingest(self, checked, outcomes):
        """Persist current source observations separately from irreversible historical effect evidence."""
        if outcomes is None:  # legacy endpoint did not negotiate the business extension
            return
        db=self.db
        records={row['key']:row for row in outcomes}
        for key in checked:
            prior=db.execute('SELECT scope_hash,group_id,observed,evidence_hash,status,problem,binding_hash FROM business_attempts WHERE k=?',(key,)).fetchone()
            if not prior or not prior[1]:
                continue
            scope_hash,_,observed,old_hash,old_status,problem,binding_hash=prior
            if db.execute('SELECT count(*) FROM business_attempts WHERE binding_hash=?',(binding_hash,)).fetchone()[0]!=1:
                db.execute('UPDATE business_attempts SET unavailable=1 WHERE k=?',(key,))
                continue
            row=records.get(key)
            if row is None:
                if old_status:
                    db.execute('UPDATE business_attempts SET unavailable=1 WHERE k=?',(key,))
                continue
            # Use the receiver's observation time; an older or conflicting read is not a recovery.
            proof=digest(row['status'],row['effectId'])
            when=row['observedAt']
            if when<observed or (when==observed and proof!=old_hash):
                db.execute('UPDATE business_attempts SET unavailable=1 WHERE k=?',(key,))
                continue
            new_status=row['status']
            if new_status in ('failed','reversed'):
                problem=new_status
            elif new_status=='confirmed':
                problem=''
                db.execute("""INSERT INTO business_last_positive VALUES(1,?)
                    ON CONFLICT(id) DO UPDATE SET observed=max(observed,excluded.observed)""",(when,))

            db.execute('UPDATE business_attempts SET status=?,observed=?,evidence_hash=?,problem=?,unavailable=0 WHERE k=?',
                       (new_status,when,proof,problem,key))
            if row['effectId']:
                db.execute('INSERT OR IGNORE INTO business_effects VALUES(?,?)',(key,digest(scope_hash,row['effectId'])))

    def last_positive(self):
        row=self.db.execute('SELECT observed FROM business_last_positive WHERE id=1').fetchone()
        return row[0] if row else None

    @staticmethod
    def effective(row, now, max_age):
        _,group,local,status,observed,unavailable,*_=row
        if not group:
            return 'missing_operation'
        if unavailable or status and now-observed>max_age:
            # Preserve known reversals/failures in the history; latest read is unavailable.
            return 'unavailable'
        if status:
            return status
        return 'confirmed' if local else 'unknown'

    def candidates(self, now):
        rows=self.db.execute('SELECT seq,group_id,local_proof,status,observed,unavailable FROM business_attempts ORDER BY seq')
        return [row[0] for row in rows if row[1] and self.effective(row,now,self.max_age) in ('unknown','pending','unavailable')]

    def inspect(self, now):
        reasons={'unknown':'business_unconfirmed','pending':'business_unconfirmed','failed':'business_failed',
                 'reversed':'business_reversed','unavailable':'business_unavailable','missing_operation':'missing_operation'}
        counts=dict(attempts=0,confirmed=0,unconfirmed=0,failed=0,reversed=0,unavailable=0,missing_operation=0,
                    duplicate_operations=0,reused_effects=0)
        issues={}
        for row in self.db.execute('SELECT seq,group_id,local_proof,status,observed,unavailable,problem FROM business_attempts ORDER BY seq'):
            seq=row[0]
            status=self.effective(row,now,self.max_age)
            counts['attempts']+=1
            category='unconfirmed' if status in ('unknown','pending') else status
            counts[category]+=1
            if status in reasons:
                reason=reasons[status]
                group='business-wait' if reason=='business_unconfirmed' else reason
                issues[group+':'+str(seq)]=reason
            # A lost source or ambiguous later check must not clear a previously verified failure.
            problem=row[-1]
            if problem and problem!=status:
                reason=reasons[problem]
                issues[reason+':'+str(seq)]=reason
        duplicates=self.db.execute("""SELECT min(a.seq) FROM business_attempts a JOIN business_effects e ON e.k=a.k
                                  WHERE a.group_id!='' GROUP BY a.group_id HAVING count(DISTINCT e.effect)>1""")
        for seq, in duplicates:
            counts['duplicate_operations']+=1
            issues['operation_multiple_effects:'+str(seq)]='operation_multiple_effects'
        reused=self.db.execute("""SELECT e.effect,min(a.seq) FROM business_attempts a JOIN business_effects e ON e.k=a.k
                             WHERE a.group_id!='' GROUP BY e.effect HAVING count(DISTINCT a.group_id)>1""")
        for effect,seq in reused:
            counts['reused_effects']+=1
            issues['effect_reused:'+effect+':'+str(seq)]='effect_reused'
        return issues, counts
