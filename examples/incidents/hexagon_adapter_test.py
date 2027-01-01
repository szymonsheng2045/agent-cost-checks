"""Local compatibility check for the public gateway fixture's receipt table shape."""
import json
import sqlite3
from pathlib import Path
import tempfile
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import journal
import watch
from reconcile import reconcile

with tempfile.TemporaryDirectory() as folder:
    root=Path(folder)
    sender=root/'journal.sqlite'
    receiver=root/'application-copy.sqlite'
    exact=journal.begin(sender,'agent/tenant/alice','original')
    legacy=journal.begin(sender,'agent/tenant/bob','original')
    wrong=journal.begin(sender,'agent/tenant/carol','original')
    with sqlite3.connect(receiver) as db:
        db.execute('CREATE TABLE receipts(scope TEXT,msg TEXT,data TEXT,PRIMARY KEY(scope,msg))')
        for ref,mode in [(exact,'exact'),(legacy,'legacy'),(wrong,'wrong-scope')]:
            receipt={'outcome':'applied','receipt_id':'app-receipt',
                     'reply':{'task':{'id':'result','status':{'state':'TASK_STATE_COMPLETED'}}}}
            if mode!='legacy':
                receipt['attempt']=dict(ref,scope='different') if mode=='wrong-scope' else ref
            db.execute('INSERT INTO receipts VALUES (?,?,?)',(ref['scope'],ref['messageId'],json.dumps(receipt)))
        db.executescript(Path(__file__).with_name('hexagon_view.sql').read_text())
    events=[]
    with watch.state(sender) as db:
        monitor=watch.Monitor(sender,db,grace=0,output=events.append,receipts_db=receiver)
        _,summary=monitor.tick(0)
        assert summary['recovered']==1 and summary['active']==2
        assert monitor.tick(30)[1]['recovered']==0
    report=reconcile([journal.export(sender)])
    assert report['matched']==1 and report['unresolved']==2
    assert b'effectId' not in journal.export(sender)
    print(json.dumps(dict(exact_recovered=1,legacy_unresolved=1,wrong_scope_unresolved=1,
                          no_effect_inferred=True,repeated_append=0)))
