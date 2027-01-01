"""Reproduce queue disappearance versus a committed file with no execution receipt."""
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from wsgiref.simple_server import make_server, WSGIRequestHandler

import redis
import rq
from rq import Queue
from rq.job import Job
from rq.registry import (StartedJobRegistry, FinishedJobRegistry, FailedJobRegistry, DeferredJobRegistry, ScheduledJobRegistry, CanceledJobRegistry)

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))  # examples/rq-worker-outcome inside the repository
import journal
import watch
from receipt_endpoint import init_storage, register_check
from provider_reader import make_resolver
from receipt_endpoint import application
from remote_receipts import RemoteSource


class Quiet(WSGIRequestHandler):
    def log_message(self,*args):
        pass


def main():
    executable = shutil.which('redis-server')
    if not executable:
        raise SystemExit('Install redis-server before running this example.')
    original=b'id,total\n1,42\n'
    with tempfile.TemporaryDirectory(prefix='rq-proof-',dir='/tmp') as folder:
        path=Path(folder)
        address=path/'redis.sock'
        service=subprocess.Popen([executable,'--port','0','--unixsocket',str(address),'--unixsocketperm','700',
                                  '--save','','--appendonly','no','--dir',folder],
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            client=redis.Redis(unix_socket_path=str(address))
            for _ in range(100):
                try:
                    if client.ping():break
                except redis.RedisError:time.sleep(.05)
            else:raise RuntimeError('Private Redis failed to start')
            queue=Queue('a',connection=client)
            other=Queue('b',connection=client)
            sender,peer=path/'sender.sqlite',path/'peer.sqlite'
            def enqueue(operation, crash):
                ref=journal.begin(sender,'private-rq-fixture',operation,operation_id=operation)
                target=path/(ref['attemptId']+'.csv')
                job=queue.enqueue('jobs.export_csv',str(target),crash,job_id=ref['attemptId'],result_ttl=600,job_timeout=30)
                with sqlite3.connect(peer) as db:
                    init_storage(db)
                    register_check(db,ref,operation,'file',dict(id='export-'+ref['attemptId'],
                        path=target.name,size=len(original),sha256=hashlib.sha256(original).hexdigest()))
                return ref,target,job
            def worker(kill=False):
                code=('import redis; from rq import Worker; from jobs import DieAfterDequeue; '
                      'from sys import argv; C=redis.Redis(unix_socket_path=argv[1]); '
                      + ('DieAfterDequeue' if kill else 'Worker')+
                      "(['a','b'], connection=C).work(burst=True,logging_level='ERROR')")
                p=subprocess.Popen([sys.executable,'-c',code,str(address)],cwd=ROOT,
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
                try:return p.wait(timeout=45)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid,signal.SIGKILL);p.wait();raise
            ref1,first,job1=enqueue('before-horse',False)
            assert worker(True)==-signal.SIGKILL
            status1=Job.fetch(job1.id,connection=client).get_status().value
            sets=[]
            for q in (queue,other):
                sets.extend([q.get_job_ids(),q.intermediate_queue.get_job_ids()])
                for registry in (StartedJobRegistry,FinishedJobRegistry,FailedJobRegistry,
                                 DeferredJobRegistry,ScheduledJobRegistry,CanceledJobRegistry):
                    sets.append(registry(q.name,connection=client).get_job_ids(cleanup=False))
            present=any(job1.id in ids for ids in sets)
            assert status1=='queued' and not present and not first.exists(),(status1,present)
            ref2,second,job2=enqueue('after-effect',True)
            worker()
            status2=Job.fetch(job2.id,connection=client).get_status().value
            assert status2=='failed' and second.read_bytes()==original,status2
            conf=path/'openssl.cnf';conf.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost\nbasicConstraints=critical,CA:TRUE\n')
            cert=path/'cert';key=path/'key'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-config',str(conf),
                            '-keyout',str(key),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            app=application(peer,['private-rq-fixture'],'fixture-token',make_resolver(file_root=path))
            with make_server('127.0.0.1',0,app,handler_class=Quiet) as server:
                ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key)
                server.socket=ctx.wrap_socket(server.socket,server_side=True)
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                try:
                    token=path/'reader.token';token.write_text('fixture-token');token.chmod(0o600)
                    source=RemoteSource(f'https://localhost:{server.server_port}/receipts',token,
                                        ssl.create_default_context(cafile=str(cert)))
                    events=[]
                    with watch.state(sender) as db:
                        monitor=watch.Monitor(sender,db,grace=0,business=True,receipt_source=source,output=events.append)
                        summary=monitor.tick(int(time.time()))[1]
                    assert summary['business']['confirmed']==1 and summary['business']['unconfirmed']==1,summary
                    held=0
                    for operation in ('before-horse','after-effect'):
                        try:journal.begin(sender,'private-rq-fixture',operation+'-retry',operation_id=operation,hold_retries=True)
                        except journal.RetryHeld:held+=1
                    assert held==2 and not first.exists() and len(list(path.glob('*.csv')))==1
                    print(json.dumps(dict(rq=rq.__version__,redis=client.info('server')['redis_version'],
                        before_workhorse=dict(rq_status=status1,present_in_queue_or_registries=present,artifact_exists=first.exists()),
                        after_commit=dict(rq_status=status2,artifact_exists=second.exists()),
                        independent_business=summary['business'],alerts={e['reason']:e['count'] for e in events if e['change']=='open'},
                        held_retries=held,physical_artifacts=len(list(path.glob('*.csv'))),external_requests=0),indent=2))
                finally:server.shutdown()
        finally:
            service.terminate()
            try:service.wait(5)
            except subprocess.TimeoutExpired:service.kill();service.wait()


if __name__=='__main__':
    main()
