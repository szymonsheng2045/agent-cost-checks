"""Local, evidence-bound retry recommendations. This module never dispatches."""
import hashlib
import json
import os
import re
import time
from pathlib import Path
from uuid import uuid4

from reconcile import identifier, normalize, require, unique
from remote_receipts import lookup_key
from recovery import binding

DIGEST = re.compile(r'[0-9a-f]{64}')
PROOFS = {'closed_no_effect', 'same_key_dedupe', 'hold'}
MAX_AGE = 300

BUSINESS_REASONS={'business_unconfirmed','business_failed','business_reversed','business_unavailable',
                  'operation_multiple_effects','effect_reused','operation_multiple_results','operation_conflict'}

def owner_for_reason(reason):
    return 'business' if reason in BUSINESS_REASONS else 'operator'



def request_binding(destination, payload, idempotency_key):
    """Hash the actual stable destination identity, wire payload bytes and key."""
    require(identifier(destination) and identifier(idempotency_key) and isinstance(payload, bytes),
            'use an exact destination, payload bytes and stable idempotency key')
    return dict(destinationSha256=hashlib.sha256(destination.encode()).hexdigest(),
                payloadSha256=hashlib.sha256(payload).hexdigest(),
                idempotencyKeySha256=hashlib.sha256(idempotency_key.encode()).hexdigest())


def validate_binding(value):
    require(isinstance(value, dict) and set(value) ==
            {'destinationSha256', 'payloadSha256', 'idempotencyKeySha256'} and
            all(isinstance(v, str) and DIGEST.fullmatch(v) for v in value.values()),
            'invalid retry request binding')
    return dict(value)


def claim(ref, operation, request, status, evidence_id, observed_at, valid_until):
    """Construct a receiver-owned assertion; called only by an authoritative adapter."""
    binding(ref)
    require(identifier(operation) and status in PROOFS and identifier(evidence_id),
            'invalid retry evidence')
    require(type(observed_at) is int and type(valid_until) is int and
            0 <= observed_at <= valid_until < 2**53, 'invalid retry evidence clock')
    return dict(key=lookup_key(ref, operation), scope=ref['scope'], messageId=ref['messageId'],
                attemptId=ref['attemptId'], operationId=operation,
                request=validate_binding(request), status=status, evidenceId=evidence_id,
                observedAt=observed_at, validUntil=valid_until)


def validate_claim(row, ref, operation):
    require(isinstance(row, dict) and set(row) ==
            {'key','scope','messageId','attemptId','operationId','request','status',
             'evidenceId','observedAt','validUntil'}, 'invalid retry response')
    expected=claim(ref,operation,row['request'],row['status'],row['evidenceId'],
                   row['observedAt'],row['validUntil'])
    require(row==expected and row['observedAt']<=int(time.time())+300, 'retry evidence binding or clock mismatch')
    return expected


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS retry_bindings(
        k TEXT PRIMARY KEY, binding TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS retry_evidence(
        k TEXT PRIMARY KEY, evidence TEXT NOT NULL, observed INTEGER NOT NULL,
        conflict INTEGER NOT NULL DEFAULT 0)""")


def record_binding(db, key, value):
    if value is not None:
        raw=json.dumps(validate_binding(value),sort_keys=True,separators=(',',':'))
        db.execute('INSERT OR IGNORE INTO retry_bindings VALUES(?,?)',(key,raw))
        old=db.execute('SELECT binding FROM retry_bindings WHERE k=?',(key,)).fetchone()
        require(old and old[0]==raw,'conflicting sender retry binding')


def ingest(db, checked, records):
    """Absence in a complete fresh response invalidates a previous claim."""
    by_key={r['key']:r for r in (records or [])}
    for key in checked:
        value=by_key.get(key)
        prior=db.execute('SELECT evidence,observed,conflict FROM retry_evidence WHERE k=?',(key,)).fetchone()
        if value is None:
            # Preserve the high-water mark so an older response cannot revive a claim.
            if prior:
                db.execute('UPDATE retry_evidence SET conflict=1 WHERE k=?',(key,))
            continue
        raw=json.dumps(value,sort_keys=True,separators=(',',':'))
        stamp=value['observedAt']
        if prior and (stamp<prior[1] or stamp==prior[1] and (raw!=prior[0] or prior[2])):
            db.execute('UPDATE retry_evidence SET conflict=1 WHERE k=?',(key,))
            continue
        db.execute("""INSERT INTO retry_evidence VALUES(?,?,?,0)
          ON CONFLICT(k) DO UPDATE SET evidence=excluded.evidence, observed=excluded.observed, conflict=0""",
                   (key,raw,stamp))


def assess(attempts, known_effects, now, trustworthy=True):
    """One recommendation for a stable scope/operation; all physical attempts must be covered."""
    values=[a.get('request') for a in attempts]
    same=bool(values) and all(x is not None and x==values[0] for x in values)
    def result(decision,reason,until=None):
        return dict(decision=decision,reason=reason,valid_until=until,retry_authorized=False)
    if not trustworthy:
        return result('hold','source_unavailable')
    if not same:
        return result('hold','request_binding_missing_or_mismatch')
    if known_effects>1:
        return result('hold','multiple_effects')
    if any(a['current']=='confirmed' for a in attempts):
        return result('suppress','confirmed_effect')
    if known_effects:
        return result('hold','historical_effect')
    if any(a['current']=='unavailable' for a in attempts):
        return result('hold','source_unavailable')
    records=[]
    for attempt in attempts:
        proof=attempt.get('proof')
        if not proof or proof['request']!=attempt['request'] or proof['status']=='hold':
            return result('hold','no_authoritative_retry_proof')
        if not (0<=now-proof['observedAt']<=MAX_AGE and now<proof['validUntil']):
            return result('hold','expired_or_stale_proof')
        records.append(proof)
    if not records:
        return result('hold','no_authoritative_retry_proof')
    expiry=min(min(p['validUntil'],p['observedAt']+MAX_AGE) for p in records)
    if expiry<=now:
        return result('hold','expired_or_stale_proof')
    if all(p['status']=='closed_no_effect' for p in records):
        return result('candidate','original_attempts_closed',expiry)
    return result('candidate','same_key_deduplication',expiry)


def decisions(db, journal, tracker, now, trustworthy):
    """Return private operation evidence and a conservative recommendation."""
    from contextlib import closing
    import sqlite3
    groups={}
    with closing(sqlite3.connect(Path(journal).resolve().as_uri()+'?mode=ro',uri=True)) as source:
        source.execute('BEGIN')
        current_end=source.execute('SELECT coalesce(max(seq),0) FROM a2a_events').fetchone()[0]
        indexed=db.execute('SELECT last FROM business_progress').fetchone()
        trustworthy=bool(trustworthy and indexed and indexed[0]==current_end)
        sends=dict(source.execute("SELECT seq,data FROM a2a_events WHERE json_extract(data,'$.kind')='send'"))
        for row in db.execute("""SELECT a.k,a.seq,a.group_id,a.local_proof,a.status,a.observed,
                                 a.unavailable,a.problem,b.binding,r.evidence,r.conflict
                                 FROM business_attempts a
                                 LEFT JOIN retry_bindings b ON b.k=a.k
                                 LEFT JOIN retry_evidence r ON r.k=a.k ORDER BY a.seq"""):
            key,seq,group,local,status,observed,unavailable,problem,request,proof,conflict=row
            raw=sends.get(seq)
            require(raw is not None,'sender journal changed')
            norm=normalize(json.loads(raw,object_pairs_hook=unique),'sender retry')
            _,(scope,msg),attempt,_,_,_,operation,*_=norm
            effective=tracker.effective((seq,group,local,status,observed,unavailable,problem),now,tracker.max_age)
            entry=dict(scope=scope,message_id=msg,attempt_id=attempt,operation_id=operation or None,
                       journal_row=seq,current=effective,last_observed_at=observed if observed>=0 else None,
                       request=json.loads(request) if request else None,
                       proof=json.loads(proof) if proof and not conflict else None)
            groups.setdefault(group or 'missing:'+str(seq),[]).append(entry)
    effects=dict(db.execute("""SELECT a.group_id,count(DISTINCT e.effect)
              FROM business_attempts a JOIN business_effects e ON e.k=a.k
              WHERE a.group_id!='' GROUP BY a.group_id"""))
    result=[]
    for group,attempts in groups.items():
        verdict=assess(attempts,effects.get(group,0),now,trustworthy)
        if group.startswith('missing:'):
            verdict=dict(decision='hold',reason='missing_operation',valid_until=None,retry_authorized=False)
        result.append(dict(scope=attempts[0]['scope'],operation_id=attempts[0]['operation_id'],
                           attempts=attempts,known_effects=effects.get(group,0),**verdict))
    return result


def write_handoff(journal, now, lang, assessments, active, trustworthy, generation):
    """Atomically replace a private local report; cloud receives none of its identifiers."""
    path=Path(str(journal)+'.handoff.json')
    if path.exists() or path.is_symlink():
        # Only replace this product's own private sidecar, never a user-selected arbitrary file.
        import stat
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as stream:
            info=os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_mode & 0o077==0 and
                    re.match(rb'^\{\s*"schema"\s*:\s*"a2a-handoff-v1"\s*,',stream.read(256)),
                    'private A2A handoff file required')
    counts={k:sum(x['decision']==k for x in assessments) for k in ('hold','suppress','candidate')}
    data=dict(schema='a2a-handoff-v1',generated_at=now,language=lang,
              source_available=bool(trustworthy),retry_authorized=False,decision_counts=counts,generation=generation,
              active_incidents=active,operations=assessments)
    raw=json.dumps(data,ensure_ascii=True,separators=(',',':')).encode('utf8')
    require(len(raw)<=64*1024*1024,'handoff exceeds limit')
    temporary=path.with_name(path.name+'.'+uuid4().hex)
    try:
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:
        temporary.unlink(missing_ok=True)
    return counts,path


def read_handoff(journal, now=None):
    path=Path(str(journal)+'.handoff.json')
    import stat
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as stream:
        info=os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_mode & 0o077==0,'private handoff file required')
        raw=stream.read(64*1024*1024+1)
    require(len(raw)<=64*1024*1024,'handoff exceeds limit')
    report=json.loads(raw,object_pairs_hook=unique)
    instant=int(time.time()) if now is None else now
    require(isinstance(report,dict) and report.get('schema')=='a2a-handoff-v1' and
            report.get('retry_authorized') is False and type(report.get('generated_at')) is int and
            isinstance(report.get('operations'),list) and isinstance(report.get('active_incidents'),list),
            'invalid handoff')
    require(all(isinstance(op,dict) and op.get('retry_authorized') is False and
                op.get('decision') in ('hold','suppress','candidate') and
                (op['decision']!='candidate' or type(op.get('valid_until')) is int)
                for op in report['operations']),'invalid handoff decision')
    fresh=True
    import sqlite3
    from contextlib import closing
    try:
        with closing(sqlite3.connect(Path(str(journal)+'.watch.db').resolve().as_uri()+'?mode=ro',uri=True)) as db:
            current=db.execute('SELECT value FROM handoff_generation WHERE id=1').fetchone()
            indexed=db.execute('SELECT last FROM business_progress').fetchone()
        with closing(sqlite3.connect(Path(journal).resolve().as_uri()+'?mode=ro',uri=True)) as source:
            end=source.execute('SELECT coalesce(max(seq),0) FROM a2a_events').fetchone()
        fresh=bool(current and current[0]==report.get('generation') and indexed==end)
    except (OSError,sqlite3.Error):
        fresh=False
    for op in report['operations']:
        if op['decision']=='candidate' and (not fresh or not 0<=instant-report['generated_at']<=MAX_AGE or instant>=op['valid_until']):
            op.update(decision='hold',reason='expired_or_stale_proof',valid_until=None)
    if not fresh: report['source_available']=False
    report['decision_counts']={k:sum(x['decision']==k for x in report['operations']) for k in ('hold','suppress','candidate')}
    return report


def main(argv):
    import argparse
    from receipt_text import labels
    p=argparse.ArgumentParser(description='Read the local business handoff without dispatching a retry')
    p.add_argument('--journal',required=True)
    p.add_argument('--lang',choices=('en','zh-CN','es','pt-BR'),default='en')
    p.add_argument('--json',action='store_true')
    args=p.parse_args(argv)
    text=json.loads(Path(__file__).with_name('retry_labels.json').read_text(encoding='utf8'))[args.lang]
    try:
        data=read_handoff(args.journal)
    except (OSError,ValueError,TypeError,KeyError):
        print(text['unavailable'])
        return 2
    if args.json:
        print(json.dumps(data,ensure_ascii=False))
        return 0
    print(text['notice'])
    print(' | '.join(f"{text[key]}: {count}" for key,count in data['decision_counts'].items()))
    names=labels(args.lang)
    for incident in data['active_incidents']:
        print(f"{text[incident['owner']]} · {names.get(incident['reason'],incident['reason'])} · #{incident['journal_row'] or '?'}")
    for op in data['operations']:
        print(f"{text['operation']} {op['scope']} / {op['operation_id'] or '?'} · {text[op['decision']]} · {text[op['reason']]}")
    return 0
