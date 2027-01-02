"""Explicit opt-in. One write-only credential per private journal, never passed in argv."""
import getpass
import http.client
import json
import os
import re
import sys
import time
from contextlib import closing
from pathlib import Path

HOST = 'crucible-watch.szymonsheng2045.workers.dev'


def send(token, body):
    with closing(http.client.HTTPSConnection(HOST, timeout=7)) as conn:
        conn.request('POST', '/v1/pulse', json.dumps(body).encode(), {
            'Authorization': 'Bearer '+token, 'Content-Type': 'application/json',
            'User-Agent': 'A2A-Crucible/0.8 (+https://a2a-crucible.xyz)', 'DNT': '1'})
        return conn.getresponse().status


class Heartbeat:
    def __init__(self, path, db, texts, pair=False):
        self.db, self.t = db, texts
        self.path = Path(str(path)+'.watch.key')
        self.pending = pair or not self.path.exists()
        if self.pending:
            if not sys.stdin.isatty():
                raise ValueError('pair from an interactive terminal')
            self.token = getpass.getpass(texts['pair']+' ').strip()
        else:
            if self.path.is_symlink() or self.path.stat().st_mode & 0o077:
                raise ValueError('private file required')
            self.token = self.path.read_text().strip()
        if not re.fullmatch('cw_[a-f0-9]{64}',self.token):
            raise ValueError('invalid key')
        self.prev, self.next = None, 0
        self.seq = 0
        self.error = 0

    def tick(self, now, summary):
        counts = dict(self.db.execute('SELECT reason,count(*) FROM active WHERE notified=1 GROUP BY reason'))
        health = 'unavailable' if summary['attempts'] is None or summary.get('recovery_available') is False or summary.get('business_available') is False or summary.get('handoff_error') else 'ok'
        if summary['queued']:
            counts['delivery'] = 1
        revision = self.db.execute('SELECT value FROM revision').fetchone()
        roles=dict(self.db.execute('SELECT role,value FROM role_revision'))
        retry=summary.get('retry_decisions')
        value = (health, counts, summary['active']-summary['alerted'], revision[0] if revision else '', roles, retry)
        if now < self.next and (self.error or value == self.prev):
            return self.error
        self.seq = max(self.seq+1, time.time_ns()//1000000)
        try:
            payload = dict(seq=self.seq, at=now, health=health, counts=counts, waiting=value[2], revision=value[3])
            payload.update(operatorRevision=roles.get('operator',''),businessRevision=roles.get('business',''))
            if retry is not None:
                payload['retrySummary']=retry
            # Do not change the ordinary heartbeat cadence for a newer positive observation.
            positive = summary.get('last_downstream_confirmed_at')
            if type(positive) is int and 0 < positive <= now+300:
                payload['lastVerifiedAt'] = positive
            code = send(self.token, payload)
        except (OSError, http.client.HTTPException):
            code = 503
        if code != 204:
            self.error = code
            self.next = now + (30 if code>=500 or code==429 else 300)
            return code
        if self.pending:
            tmp = self.path.with_name(self.path.name+'.'+os.urandom(6).hex())
            fd=os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            try:
                with os.fdopen(fd,'w') as file:
                    file.write(self.token)
                    file.flush()
                    os.fsync(file.fileno())
                tmp.replace(self.path)
            finally:
                tmp.unlink(missing_ok=True)
            self.pending = False
        self.prev, self.next, self.error = value, now+300, 0
        return 0
