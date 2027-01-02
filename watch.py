"""Continuous, local A2A receipt checks. HTTPS only with --cloud, --webhook or --test-webhook."""
import argparse
import hashlib
import http.client
import json
import os
import sqlite3
import ssl
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import journal
from receipt_text import labels
from reconcile import require
from incremental import init, scan
from recovery import Recovery, execute_once
from remote_receipts import RemoteSource
from business_tracker import BusinessTracker, init as init_business
from retry_decisions import decisions, ingest as ingest_retry, write_handoff, owner_for_reason


def emit(event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


def target(url):
    require(url and url.isascii() and not any(ord(c) <= 32 or ord(c) == 127 for c in url)
            and '\\' not in url and '#' not in url, 'invalid URL')
    u = urlsplit(url)
    require(u.scheme == 'https' and u.hostname and not u.username and '@' not in u.netloc
            and u.port != 0, 'use HTTPS')
    return u


def deliver(url, event):
    u = target(url)
    with closing(http.client.HTTPSConnection(u.hostname, u.port, timeout=6)) as client:
        path = (u.path or '/') + ('?' + u.query if u.query else '')
        client.request('POST', path, json.dumps(event).encode(),
                       {'Content-Type': 'application/json', 'Idempotency-Key': event['event_id']})
        return 200 <= client.getresponse().status < 300


def digest(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def state(path):
    # Single writer for the full process lifetime, including network I/O.
    import fcntl
    with os.fdopen(os.open(str(path)+'.watch.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), 'r+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        name = str(path)+'.watch.db'
        os.close(os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600))
        with closing(sqlite3.connect(name)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS revision(value TEXT);
                CREATE TABLE IF NOT EXISTS role_revision(role TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS handoff_generation(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS recovery_position(id INTEGER PRIMARY KEY CHECK(id=1), pending INTEGER NOT NULL, enrichment INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS activity(day INTEGER PRIMARY KEY, latest INTEGER);
                CREATE TABLE IF NOT EXISTS checkpoint(size INTEGER, prefix TEXT);
                CREATE TABLE IF NOT EXISTS active(k TEXT PRIMARY KEY, reason TEXT, since INTEGER, notified INTEGER);
                CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, body TEXT, dest TEXT,
                                                  due INTEGER DEFAULT 0, failures INTEGER DEFAULT 0);
            """)
            init(db)
            yield db


def texts(lang):
    t = labels(lang)
    t.update(json.loads(Path(__file__).with_name('watch_labels.json').read_text(encoding='utf8'))[lang])
    return t


class Monitor:
    def __init__(self, path, db, lang='en', grace=300, url='', post=deliver, output=emit, demo=False, receipts_db=None, receipt_source=None, business=False, business_grace=None, business_max_age=3600):
        self.path, self.db, self.t = path, db, texts(lang)
        self.lang=lang
        self.url, self.post, self.output = url, post, output
        self.grace, self.demo = grace, demo
        self.dest = digest(url.encode()) if url else ''
        self.cached = self.report = None
        self.recovery = (Recovery(path, receipts_db, receipt_source)
                         if receipts_db is not None or receipt_source is not None else None)
        self.recovered = 0
        self.recovery_failed = False
        if self.recovery is not None:
            cursor = db.execute('SELECT pending,enrichment FROM recovery_position WHERE id=1').fetchone()
            if cursor:
                self.recovery.cursor,self.recovery.enrichment_cursor=cursor
        self.business = BusinessTracker(db,path,business_max_age) if business else None
        self.business_grace = grace if business_grace is None else business_grace
        self.business_summary = None
        self.business_failed = False
        if self.business:
            init_business(db)

    def read(self):
        self.db.execute('SAVEPOINT monitor_read')
        try:
            version, report = scan(self.db,self.path,self.cached)
            self.db.execute('RELEASE monitor_read')
        except Exception:
            self.db.execute('ROLLBACK TO monitor_read')
            self.db.execute('RELEASE monitor_read')
            self.cached = None
            raise
        self.cached, self.report = (version,report),report
        return report

    def enqueue(self, now, change, reason, rows):
        text = f"A2A · {self.t[change]} · {self.t[reason]} × {len(rows)}"
        if self.demo:
            text = self.t['example'] + ' · ' + text
        event = dict(schema='a2a-watch-v1', event_id=uuid4().hex, observed_at=now,
                     change=change, reason=reason, owner=owner_for_reason(reason), count=len(rows), sample_rows=rows[:5],
                     demo=self.demo, retry_authorized=False, text=text)
        self.db.execute('INSERT INTO outbox(body,dest) VALUES (?,?)', (json.dumps(event), self.dest))

    def inspect(self, now):
        db = self.db
        old = {k: (reason, since, sent) for k, reason, since, sent in db.execute('SELECT * FROM active')}
        current, changes = {}, {}
        try:
            report = self.read()
        except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
            # Never close an incident on an incomplete scan.
            report = None
            current['health'] = 'unavailable'
        self.recovered = 0
        self.recovery_failed = False
        self.business_failed = False
        business_candidates=[]
        if report and self.business:
            db.execute('SAVEPOINT business_index')
            try:
                self.business.sync()
                business_candidates=self.business.candidates(now)
                db.execute('RELEASE business_index')
            except (OSError,sqlite3.Error,ValueError,TypeError,RecursionError):
                db.execute('ROLLBACK TO business_index')
                db.execute('RELEASE business_index')
                self.business_failed=True
        if report and self.recovery is not None:
            try:
                self.recovered = self.recovery.recover(report,bool(self.business),business_candidates)
                if self.recovered:
                    report = self.read()
            except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
                self.recovery_failed = True
                current['recovery-health'] = 'unavailable'
                self.cached = None
                # If the journal was changed, only close incidents on a new verified scan.
                try:
                    report = self.read()
                except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
                    report = None
                    current['health'] = 'unavailable'
            finally:
                db.execute('INSERT OR REPLACE INTO recovery_position VALUES(1,?,?)',
                           (self.recovery.cursor,self.recovery.enrichment_cursor))
        if report and self.business and not self.business_failed:
            db.execute('SAVEPOINT business_scan')
            try:
                if self.recovered:
                    self.business.sync()
                if self.recovery and not self.recovery_failed:
                    self.business.ingest(self.recovery.business_checked,self.recovery.business_results)
                    ingest_retry(db,self.recovery.business_checked,self.recovery.retry_results)

                findings,self.business_summary=self.business.inspect(now)
                current.update(findings)
                db.execute('RELEASE business_scan')
            except (OSError,sqlite3.Error,ValueError,TypeError,RecursionError):
                db.execute('ROLLBACK TO business_scan')
                db.execute('RELEASE business_scan')
                self.business_failed=True
        if self.business and (self.business_failed or not report):
            current.update({key:r[0] for key,r in old.items() if key.startswith(('business','operation_multiple_effects:','effect_reused:','missing_operation:'))})
            current['business-health:0']='business_unavailable'
        if report:
            previous = db.execute('SELECT max(latest) FROM activity').fetchone()[0]
            # Baseline can contain historical sends. Only later increases count.
            if previous is None:
                db.execute('INSERT INTO activity VALUES (-1,?)', (report['attempts'],))
            elif report['attempts'] > previous:
                db.execute('INSERT OR REPLACE INTO activity VALUES (?,?)', (now // 86400, report['attempts']))
            for issue in report['issues']:
                reason = issue['reason']
                if self.business and not self.business_failed and reason in ('operation_multiple_effects','effect_reused','missing_operation'):
                    continue
                row = issue['lines'][0].split(':')[1]
                # A WORKING update must not reset the missing-receipt clock.
                group = 'waiting' if reason in ('missing_receipt', 'pending') else reason
                current[group + ':' + row] = reason
        for key, reason in current.items():
            before, since, sent = old.get(key, (reason, now, 0))
            delay = self.business_grace if key.startswith('business-wait:') else self.grace if key.startswith('waiting:') else 0
            fire = not sent and now - since >= delay
            if fire:
                changes.setdefault(('open', reason), []).append(int(key.split(':')[-1]) if ':' in key else 0)
            if key not in old or fire or reason != before:
                db.execute('INSERT OR REPLACE INTO active VALUES (?,?,?,?)',
                           (key, reason if not sent else before, since, int(sent or fire)))
        if report:
            for key in old.keys() - current.keys():
                reason, _, sent = old[key]
                db.execute('DELETE FROM active WHERE k=?', (key,))
                if sent and not (not self.business and key.startswith(('business-wait:','business_','business-health:'))):
                    change = 'cleared' if not current else 'changed'
                    changes.setdefault((change, reason), []).append(int(key.split(':')[-1]) if ':' in key else 0)
        if changes:
            db.execute('DELETE FROM revision')
            db.execute('INSERT INTO revision VALUES(?)', (uuid4().hex,))
            for role in {owner_for_reason(reason) for _,reason in changes}:
                db.execute('INSERT OR REPLACE INTO role_revision VALUES(?,?)',(role,uuid4().hex))
        for (change, reason), rows in changes.items():
            self.enqueue(now, change, reason, sorted(rows))
        return report

    def flush(self, now):
        for _ in range(32):
            job = self.db.execute('SELECT * FROM outbox ORDER BY id LIMIT 1').fetchone()
            if not job:
                return
            seq, body, dest, due, tries = job
            if now < due or (dest and self.dest != dest):
                return
            event = json.loads(body)
            if dest:
                try:
                    ok = self.post(self.url, event)
                except (OSError, ValueError, http.client.HTTPException):
                    ok = False
                if not ok:
                    if not tries:
                        self.output(dict(event, delivery='queued'))
                    with self.db:
                        self.db.execute('UPDATE outbox SET failures=failures+1,due=? WHERE id=?',
                                        (now + min(900, 15 * 2**min(tries, 6)), seq))
                    return
            self.output(event)
            with self.db:
                self.db.execute('DELETE FROM outbox WHERE id=?', (seq,))

    def tick(self, now):
        generation=uuid4().hex
        if self.business:
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO handoff_generation VALUES(1,?)',(generation,))
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            report = self.inspect(now)
        self.flush(now)
        queued = self.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        active, alerted = self.db.execute('SELECT count(*),coalesce(sum(notified),0) FROM active').fetchone()
        status = 'delivery' if queued else 'unavailable' if not report or self.recovery_failed or self.business_failed else 'review' if active else 'ok'
        days = self.db.execute('SELECT count(*) FROM activity WHERE day>=0').fetchone()[0]
        summary = dict(days_with_new_sends=days, status=status, text=self.t[status], active=active, alerted=alerted, queued=queued,
                       attempts=report['attempts'] if report else None, observed_at=now,
                       retry_authorized=False, demo=self.demo)
        if self.recovery is not None:
            summary.update(recovered=self.recovered,recovery_available=not self.recovery_failed,
                           recovery_text=self.t['recovered'].format(count=self.recovered)
                           if not self.recovery_failed else self.t['recovery_error'])
        if self.business:
            summary.update(business=self.business_summary,business_available=not self.business_failed and bool(report),
                           last_downstream_confirmed_at=self.business.last_positive())
            try:
                uncertain={'operation_conflict','conflicting_receipts','conflicting_states',
                           'duplicate_send_id','effect_reused','operation_multiple_effects',
                           'operation_multiple_results','multiple_results','context_conflict',
                           'terminal_conflict','missing_send','missing_attempt_id'}
                trustworthy=bool(report and not self.business_failed and not self.recovery_failed and
                                  not any(i['reason'] in uncertain for i in report['issues']))
                verdicts=decisions(self.db,self.path,self.business,now,trustworthy)
                incidents=[dict(reason=reason,owner=owner_for_reason(reason),
                                journal_row=int(key.split(':')[-1]) if key.split(':')[-1].isdigit() else None,
                                since=since,alerted=bool(notified))
                           for key,reason,since,notified in self.db.execute('SELECT k,reason,since,notified FROM active ORDER BY k')]
                retry_counts,handoff=write_handoff(self.path,now,self.lang,verdicts,incidents,trustworthy,generation)
                summary.update(retry_decisions=retry_counts,handoff_path=str(handoff))
            except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):
                summary['handoff_error']=True

        return (2 if queued or not report or self.recovery_failed or self.business_failed or summary.get('handoff_error') else int(bool(active))), summary


def example(lang):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/'sender.sqlite'
        attempt = journal.begin(path, 'test', 'first')
        with state(path) as db:
            monitor = Monitor(path, db, lang, grace=60, demo=True)
            for now in (0, 60, 90):
                emit(monitor.tick(now)[1])
            journal.observe(path, attempt, {'message': {'messageId': 'reply'}})
            emit(monitor.tick(120)[1])
    return 0


def recovery_example(lang):
    with tempfile.TemporaryDirectory() as folder:
        path, source = Path(folder)/'sender.sqlite', Path(folder)/'receiver.sqlite'
        first = journal.begin(path,'demo','first',operation_id='business')
        journal.begin(path,'demo','before-dispatch',operation_id='other')
        with state(path) as db, closing(sqlite3.connect(source)) as peer:
            peer.execute('CREATE TABLE ledger(id TEXT PRIMARY KEY)')
            from recovery import init_receiver
            init_receiver(peer)
            peer.commit()
            monitor = Monitor(path,db,lang,grace=0,demo=True,receipts_db=source)
            emit(monitor.tick(0)[1])

            def apply(tx):
                tx.execute("INSERT INTO ledger VALUES('entry')")
                return {'task':{'id':'result','status':{'state':'COMPLETED'}}},'entry'
            execute_once(peer,first,'business',{'amount':1},apply)
            retry = journal.begin(path,'demo','retry',operation_id='business')
            assert execute_once(peer,retry,'business',{'amount':1},apply).reused
            emit(monitor.tick(30)[1])
            emit(monitor.tick(60)[1])
            emit(dict(example=True,writes=peer.execute('SELECT count(*) FROM ledger').fetchone()[0],
                      retry_authorized=False))
    return 0


def business_example(lang):
    from business_outcomes import file_outcome
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        path=root/'sender.sqlite'
        first=journal.begin(path,'demo','export',operation_id='export-1')
        result={'task':{'id':'gateway-task','status':{'state':'COMPLETED'}}}
        journal.observe(path,first,result)
        with state(path) as db:
            monitor=Monitor(path,db,lang,grace=0,demo=True,business=True)
            emit(monitor.tick(0)[1])
            for n in (1,2):
                ref=first if n==1 else journal.begin(path,'demo','retry',operation_id='export-1')
                output=('export-'+str(n)).encode()
                file=root/('artifact-'+str(n)+'.txt')
                file.write_bytes(output)
                proof=file_outcome(ref,'export-1',dict(id='artifact-'+str(n),path=file.name,
                                  size=len(output),sha256=hashlib.sha256(output).hexdigest()),root)
                require(proof['status']=='confirmed','example artifact verification failed')
                journal.observe(path,ref,result,effect_id=proof['effectId'])
                emit(monitor.tick(30*n)[1])
        emit(dict(example=True,writes=2,retry_authorized=False))
    return 0


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--journal', type=Path)
    source.add_argument('--demo', action='store_true')
    source.add_argument('--recovery-demo', action='store_true')
    source.add_argument('--business-demo', action='store_true')
    evidence = p.add_mutually_exclusive_group()
    evidence.add_argument('--receipts-db', type=Path, help='Read exact terminal receipts from a local SQLite database or view')
    evidence.add_argument('--receipt-url', help='Read exact terminal receipts from an authorized HTTPS endpoint')
    p.add_argument('--receipt-token-file', type=Path, help='Private mode-0600 bearer token file for --receipt-url')
    p.add_argument('--receipt-ca-file', type=Path, help='Optional trusted private CA for --receipt-url')
    source.add_argument('--test-webhook', action='store_true', help='send a single synthetic test to A2A_ALERT_URL')
    p.add_argument('--cloud',action='store_true',help='Send incident counts and heartbeats to A2A Crucible')
    p.add_argument('--pair',action='store_true',help='Replace the local cloud pairing after verification')
    p.add_argument('--once', action='store_true')
    p.add_argument('--interval', type=int, default=30, help='poll every 5–3600 seconds')
    p.add_argument('--grace', type=int, default=300, help='seconds since first observation, 0–604800')
    p.add_argument('--business', action='store_true', help='Track exact downstream effects for every journal send')
    p.add_argument('--business-grace', type=int, help='Separate wait before unconfirmed business alerts (default --grace)')
    p.add_argument('--business-max-age', type=int, default=3600, help='Maximum age of explicit remote business observations in seconds')
    p.add_argument('--lang', choices=('en', 'zh-CN', 'es', 'pt-BR'), default='en')
    p.add_argument('--webhook', action='store_true', help='use A2A_ALERT_URL for HTTPS JSON delivery')
    args = p.parse_args(argv)
    t = texts(args.lang)
    if (args.pair and not args.cloud) or (args.cloud and (not args.journal or args.interval>120 or args.once)):
        print(t['setup'], file=sys.stderr)
        return 2
    if ((args.receipts_db is not None or args.receipt_url is not None) and not args.journal or
            bool(args.receipt_url) != bool(args.receipt_token_file) or
            args.receipt_ca_file is not None and not args.receipt_url):
        print(t['setup'], file=sys.stderr)
        return 2
    if ((args.business or args.business_grace is not None) and not args.journal or
            args.business_grace is not None and (not args.business or not 0<=args.business_grace<=604800) or
            not 60<=args.business_max_age<=604800):
        print(t['setup'],file=sys.stderr)
        return 2
    if args.business_demo and not(args.webhook or args.cloud):
        return business_example(args.lang)
    if args.recovery_demo and not(args.webhook or args.cloud):
        return recovery_example(args.lang)
    if args.demo and not args.webhook:
        return example(args.lang)
    try:
        require(not args.demo and not args.recovery_demo and not args.business_demo and 5 <= args.interval <= 3600 and 0 <= args.grace <= 604800, 'options')
        url = os.getenv('A2A_ALERT_URL', '') if args.webhook or args.test_webhook else ''
        if args.webhook or args.test_webhook:
            target(url)
        if args.test_webhook:
            event = dict(schema='a2a-watch-v1', event_id=uuid4().hex, observed_at=int(time.time()),
                         change='test', reason='test', count=0, sample_rows=[], demo=True,
                         retry_authorized=False, text='A2A · ' + t['test'])
            require(deliver(url, event), 'rejected')
            emit(event)
            return 0
        path = args.journal.resolve()
        with state(path) as db:
            context = ssl.create_default_context(cafile=str(args.receipt_ca_file)) if args.receipt_ca_file else None
            receipt_source = RemoteSource(args.receipt_url, args.receipt_token_file, context) if args.receipt_url else None
            monitor = Monitor(path, db, args.lang, args.grace, url, receipts_db=args.receipts_db,
                              receipt_source=receipt_source,business=args.business,
                              business_grace=args.business_grace,business_max_age=args.business_max_age)
            if args.cloud:
                from heartbeat import Heartbeat
                beat = Heartbeat(path,db,t,args.pair)
            while True:
                code, summary = monitor.tick(int(time.time()))
                if args.cloud:
                    error = beat.tick(int(time.time()),summary)
                    summary['cloud'] = t['cloud_error'] if error else t['cloud_ok']
                    summary['cloud_status'] = error or 204
                    if error in (401,403,404) and beat.pending:
                        emit(summary)
                        return 2
                emit(summary)
                if args.once:
                    return code
                time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    except (OSError, sqlite3.Error, ValueError, ImportError, http.client.HTTPException):
        print(t['setup'], file=sys.stderr)
        return 2
