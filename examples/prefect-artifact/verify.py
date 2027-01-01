"""Reproduce a completed Prefect export whose actual file changes after completion."""
import hashlib
import http.client
import socket
import json
import os
import ssl
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from pathlib import Path
from wsgiref.simple_server import make_server, WSGIRequestHandler

from prefect import flow, task, __version__

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import journal
import watch
from receipt_endpoint import init_storage, remember, register_check, application
from provider_reader import make_resolver
from remote_receipts import RemoteSource, wire_receipt


@task(persist_result=False)
def export_csv(path):
    content=b'order,total\n1,19\n'
    Path(path).write_bytes(content)
    return dict(id='artifact-1',path=Path(path).name,size=len(content),
                sha256=hashlib.sha256(content).hexdigest())


@flow(persist_result=False)
def export_flow(path):
    return export_csv(path)


class QuietHandler(WSGIRequestHandler):
    def log_message(self,*args):
        pass


def main():
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);sender=root/'sender.sqlite';peer=root/'receiver.sqlite'
        artifact=root/'export.csv';token=root/'token'
        token.write_text('fixture-reader-token');token.chmod(0o600)
        ref=journal.begin(sender,'local-fixture','dispatch-1',operation_id='export-1',hold_retries=True)
        state=export_flow(str(artifact),return_state=True)
        assert state.is_completed()
        expected=state.result()
        assert isinstance(expected,dict)
        gateway={'task':{'id':'completed-export','status':{'state':'COMPLETED'}}}
        # Durable app receipt and exact artifact mapping. In a real gateway, save with app state.
        with sqlite3.connect(peer) as db:
            init_storage(db)
            remember(db,wire_receipt(ref,'export-1',gateway))
            register_check(db,ref,'export-1','file',expected)
        original=artifact.read_bytes()
        assert len(original)==expected['size']
        config=root/'openssl.cnf'
        config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost\n')
        cert,key=root/'cert.pem',root/'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-config',str(config),
                        '-keyout',str(key),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        clock=int(time.time())
        verify=make_resolver(file_root=root)
        def resolver(*args):
            return dict(verify(*args),observedAt=clock)
        app=application(peer,['local-fixture'],'fixture-reader-token',resolver)
        with make_server('127.0.0.1',0,app,handler_class=QuietHandler) as server:
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key)
            server.socket=ctx.wrap_socket(server.socket,server_side=True)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            source=RemoteSource(f'https://localhost:{server.server_port}/receipts',token,
                                ssl.create_default_context(cafile=str(cert)))
            events=[]
            try:
                with watch.state(sender) as db:
                    monitor=watch.Monitor(sender,db,grace=0,business=True,receipt_source=source,output=events.append)
                    valid=monitor.tick(clock)[1]
                    # The completed Prefect state does not change when a file is replaced.
                    artifact.write_bytes(b'x'*len(original))
                    clock+=30
                    corrupt=monitor.tick(clock)[1]
                    artifact.unlink()
                    clock+=30
                    missing=monitor.tick(clock)[1]
                    artifact.write_bytes(original)
                    clock+=30
                    restored=monitor.tick(clock)[1]
                assert state.is_completed()
                assert valid['business']['confirmed']==1 and valid['recovered']==1
                assert corrupt['business']['failed']==1
                assert missing['business']['unconfirmed']==1
                assert restored['active']==0 and restored['business']['confirmed']==1
                assert [e['reason'] for e in events if e['change']=='open']==['business_failed','business_unconfirmed']
                print(json.dumps(dict(prefect=__version__,prefect_state='COMPLETED',flow_runs=1,
                    business_checks=[valid['business'],corrupt['business'],missing['business'],restored['business']],
                    retry_authorized=False)))
            finally:
                server.shutdown()


def run_isolated():
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
        sock.close()
        env=dict(os.environ,PREFECT_HOME=tmp,PREFECT_SERVER_ANALYTICS_ENABLED='false',
                 PREFECT_CLIENT_METRICS_ENABLED='false',PREFECT_API_URL=f'http://127.0.0.1:{port}/api',
                 NO_PROXY='127.0.0.1,localhost')
        logfile=Path(tmp)/'server.log'
        with logfile.open('wb') as log:
            server=subprocess.Popen([sys.executable,'-m','prefect','server','start','--host','127.0.0.1',
                                     '--port',str(port)],env=env,stdout=log,stderr=subprocess.STDOUT)
            try:
                deadline=time.monotonic()+90
                while time.monotonic()<deadline:
                    if server.poll() is not None:
                        raise RuntimeError('Local Prefect server stopped')
                    try:
                        client=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
                        try:
                            client.request('GET','/api/health')
                            if client.getresponse().status==200:
                                break
                        finally:
                            client.close()
                    except OSError:
                        pass
                    time.sleep(.5)
                else:
                    raise RuntimeError('Local Prefect server did not become healthy')
                subprocess.run([sys.executable,__file__],env=env,check=True,timeout=90)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__=='__main__':
    configured=os.environ.get('PREFECT_API_URL')
    if configured:
        parsed=urlsplit(configured)
        if (parsed.scheme!='http' or parsed.hostname!='127.0.0.1' or not parsed.port or
                parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path!='/api'):
            raise ValueError('Use an isolated loopback Prefect server for this fixture')
        main()
    else:
        run_isolated()
