"""MIT. Recover first observation only from an exact, saved application receipt."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import journal
import watch
from reconcile import reconcile


def child(root, mode):
    path = root / 'sender.sqlite'
    attempt = journal.begin(path, 'fixture/sender-A', 'message-1', operation_id='business-1')
    with sqlite3.connect(root / 'app.sqlite') as db:
        db.execute('CREATE TABLE received(scope,message,attempt,task,effect, UNIQUE(scope,message,attempt))')
        db.execute('CREATE TABLE legacy(scope,message,task)')
        if mode != 'before_dispatch':
            # Save the attempt binding and actual destination effect in the same
            # app transaction. A legacy mapping lacks physical-attempt identity.
            if mode == 'legacy':
                db.execute('INSERT INTO legacy VALUES(?,?,?)',
                           (attempt['scope'], attempt['messageId'], 'task-1'))
            else:
                db.execute('INSERT INTO received VALUES(?,?,?,?,?)',
                           (attempt['scope'], attempt['messageId'], attempt['attemptId'],
                            'task-1', 'effect-1'))
    os._exit(43)


def load_attempt(path):
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True) as db:
        rows = db.execute('SELECT data FROM a2a_events ORDER BY seq').fetchall()
    sends = [r for (raw,) in rows if (r := json.loads(raw))['kind']=='send']
    assert len(sends)==1
    return {k:sends[0][k] for k in ('scope','messageId','attemptId')}


def restore(path, app, attempt):
    with sqlite3.connect(app.resolve().as_uri()+'?mode=ro', uri=True) as db:
        matches = db.execute(
            'SELECT task,effect FROM received WHERE scope=? AND message=? AND attempt=?',
            tuple(attempt[k] for k in ('scope','messageId','attemptId'))).fetchall()
    if len(matches)!=1:
        return False
    task,effect=matches[0]
    journal.observe(path,attempt,{'task':{'id':task,'status':{'state':'COMPLETED'}}},effect_id=effect)
    return True


def run(mode):
    with tempfile.TemporaryDirectory(prefix='a2a-receipt-') as name:
        root=Path(name)
        result=subprocess.run([sys.executable,'-B',__file__,'child',name,mode],timeout=10)
        assert result.returncode==43
        path,app=root/'sender.sqlite',root/'app.sqlite'
        attempt=load_attempt(path)
        initial=reconcile([journal.export(path)],require_operations=True)
        assert initial['unresolved']==1
        notes=[]
        now=int(time.time())
        with watch.state(path) as db:
            monitor=watch.Monitor(path,db,grace=0,output=notes.append)
            monitor.tick(now)
        # A later process opens the watcher state and reads back from the app.
        wrong=dict(attempt,scope='fixture/sender-B')
        assert not restore(path,app,wrong)
        recovered=restore(path,app,attempt)
        assert recovered==(mode=='exact')
        if recovered:
            assert restore(path,app,attempt)
        final=reconcile([journal.export(path)],require_operations=True)
        with watch.state(path) as db:
            monitor=watch.Monitor(path,db,grace=0,output=notes.append)
            monitor.tick(now+30)
        missing_events=[n['change'] for n in notes if n['reason']=='missing_receipt']
        assert missing_events==(['open','cleared'] if recovered else ['open']),notes
        assert final['unresolved']==(0 if recovered else 1)
        assert final['repeated_observations']==(1 if recovered else 0)
        assert final['retry_authorized'] is False
        print(json.dumps(dict(mode=mode,initial_missing=initial['unresolved'],recovered=recovered,
                              final_missing=final['unresolved'],repeated=final['repeated_observations'],
                              missing_events=missing_events,wrong_scope_rejected=True)))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    if sys.argv[1:2]==['child']:
        child(Path(sys.argv[2]),sys.argv[3])
    else:
        for case in ['before_dispatch','legacy','exact']:
            run(case)
