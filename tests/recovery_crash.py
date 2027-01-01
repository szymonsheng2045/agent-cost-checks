"""Kill a real disposable receiver process at transaction boundaries."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import journal
import watch
from recovery import execute_once,init_receiver


def receiver(peer,ref,when):
    with sqlite3.connect(peer) as db:
        def apply(tx):
            tx.execute("INSERT INTO ledger VALUES('entry')")
            if when=='before_commit':
                os._exit(44)
            return {'task':{'id':'task','status':{'state':'COMPLETED'}}},'entry'
        result=execute_once(db,ref,'business',{'amount':1},apply)
    if when=='after_commit':
        os._exit(43)
    assert result.reused


def run():
    for when in ['before_commit','after_commit']:
        with tempfile.TemporaryDirectory() as folder:
            sender,peer=Path(folder)/'sender.sqlite',Path(folder)/'receiver.sqlite'
            with sqlite3.connect(peer) as db:
                db.execute('CREATE TABLE ledger(id TEXT PRIMARY KEY)')
                init_receiver(db)
            ref=journal.begin(sender,'fixture','first',operation_id='business')
            events=[]
            with watch.state(sender) as db:
                watch.Monitor(sender,db,grace=0,output=events.append,receipts_db=peer).tick(0)
            def invoke(ref,stage):
                return subprocess.run([sys.executable,'-B',__file__,'peer',str(peer),
                                       json.dumps(ref),stage],timeout=10)
            assert invoke(ref,when).returncode==(44 if when=='before_commit' else 43)
            with sqlite3.connect(peer) as db:
                rows=db.execute('SELECT count(*) FROM ledger').fetchone()[0]
                stored=db.execute('SELECT count(*) FROM a2a_receipts_v1').fetchone()[0]
            assert rows==stored==(when=='after_commit')
            with watch.state(sender) as db:
                monitor=watch.Monitor(sender,db,grace=0,output=events.append,receipts_db=peer)
                _,summary=monitor.tick(30)
                if when=='before_commit':
                    assert summary['active']==1 and summary['recovered']==0
                    try:
                        journal.begin(sender,'fixture','retry',operation_id='business',hold_retries=True)
                        raise AssertionError('unknown attempt must be held')
                    except journal.RetryHeld:
                        pass
                else:
                    assert summary['active']==0 and summary['recovered']==1
                    ref2=journal.begin(sender,'fixture','retry',operation_id='business')
                    assert invoke(ref2,'replay').returncode==0
                    assert monitor.tick(60)[1]['recovered']==1
                    assert monitor.tick(90)[1]['recovered']==0
            with sqlite3.connect(peer) as db:
                assert db.execute('SELECT count(*) FROM ledger').fetchone()[0]==rows
            assert [e['change'] for e in events]==(['open'] if when=='before_commit' else ['open','cleared'])
            print(json.dumps(dict(exit=when,business_rows=rows,exact_binding=stored,final_open=summary['active'],
                                  events=[e['change'] for e in events])))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('enable assertions')
    if sys.argv[1:2]==['peer']:
        receiver(Path(sys.argv[2]),json.loads(sys.argv[3]),sys.argv[4])
    else:
        run()
