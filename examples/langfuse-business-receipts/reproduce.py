"""Langfuse observation status vs independent receiver evidence (local only)."""
import hashlib
import json
import sqlite3
import ssl
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from a2a_crucible import journal, watch
from a2a_crucible.business_outcomes import outcome
from a2a_crucible.provider_reader import make_resolver
from a2a_crucible.receipt_endpoint import application, init_storage, remember, remember_outcome, register_check
from a2a_crucible.remote_receipts import RemoteSource, wire_receipt
from a2a_crucible.retry_decisions import request_binding, read_handoff


class Quiet(WSGIRequestHandler):
    def log_message(self, *_):
        pass


def run():
    exporter = InMemorySpanExporter()
    # The actual Langfuse SDK emits spans to an in-memory exporter. The
    # deliberately unused HTTP endpoint is loopback; no cloud credentials.
    client = Langfuse(public_key='pk-lf-synthetic', secret_key='sk-lf-synthetic',
                      base_url='http://127.0.0.1:1', span_exporter=exporter,
                      tracer_provider=TracerProvider(), flush_at=1,
                      flush_interval=.1, timeout=1)
    try:
        with tempfile.TemporaryDirectory(prefix='a2a-lf-') as folder:
            root = Path(folder)
            sender, receiver = root/'sender.sqlite', root/'receiver.sqlite'
            artifact = root/'export.csv'
            content = b'id,total\n1,7\n'
            token = root/'reader.token'
            token.write_text('local-fixture-reader')
            token.chmod(0o600)
            with sqlite3.connect(receiver) as db:
                init_storage(db)
                db.execute('CREATE TABLE reservations(id INTEGER PRIMARY KEY, amount INTEGER)')
            # Record the physical attempt BEFORE the tool writes.
            send_ref = journal.begin(sender, 'synthetic', 'reservation-attempt',
                                     operation_id='reservation-7',
                                     retry_binding=request_binding('local-reservations', b'{"amount":7}', 'reservation-7'))
            try:
                with client.start_as_current_observation(name='reserve', as_type='tool',
                          metadata={'operation': 'reservation-7', 'attempt': send_ref['attemptId']}) as obs:
                    with sqlite3.connect(receiver) as db:
                        effect = db.execute('INSERT INTO reservations(amount) VALUES(7)').lastrowid
                        event = {'task': {'id': 'reservation-task', 'status': {'state': 'COMPLETED'}}}
                        remember(db, wire_receipt(send_ref, 'reservation-7', event))
                        remember_outcome(db, outcome(send_ref, 'reservation-7', 'confirmed', 'reservation-'+str(effect)))
                    # The tool's caller never receives the committed result.
                    raise TimeoutError('Synthetic acknowledgement loss after commit')
            except TimeoutError:
                pass
            file_ref = journal.begin(sender, 'synthetic', 'export-attempt',
                                     operation_id='export-7',
                                     retry_binding=request_binding('local-export', content, 'export-7'))
            event = {'task': {'id': 'export-task', 'status': {'state': 'COMPLETED'}}}
            with client.start_as_current_observation(name='write-export', as_type='tool',
                      metadata={'operation': 'export-7', 'attempt': file_ref['attemptId']}) as obs:
                artifact.write_bytes(content)
                with sqlite3.connect(receiver) as db:
                    remember(db, wire_receipt(file_ref, 'export-7', event))
                    register_check(db, file_ref, 'export-7', 'file',
                                     dict(id='export-file',path=artifact.name,size=len(content),
                                          sha256=hashlib.sha256(content).hexdigest()))
                journal.observe(sender,file_ref,event)
                obs.update(output='Synthetic CSV written')
            client.flush()
            trace = {s.name: {'status':s.status.status_code.name,
                              'level':s.attributes.get('langfuse.observation.level','DEFAULT'),
                              'type':s.attributes.get('langfuse.observation.type')}
                     for s in exporter.get_finished_spans()}
            assert len(trace)==2 and trace['reserve']['status']=='ERROR'
            assert trace['write-export']['status']!='ERROR'
            conf=root/'openssl.cnf'
            conf.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost\nbasicConstraints=critical,CA:TRUE\n')
            cert,key=root/'cert.pem',root/'cert.key'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                            '-config',str(conf),'-keyout',str(key),'-out',str(cert)],
                           check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            with make_server('127.0.0.1',0,application(receiver,['synthetic'],'local-fixture-reader',
                             make_resolver(file_root=root)),handler_class=Quiet) as server:
                tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                tls.load_cert_chain(cert,key)
                server.socket=tls.wrap_socket(server.socket,server_side=True)
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                source=RemoteSource('https://localhost:'+str(server.server_port)+'/receipts',
                                    token,ssl.create_default_context(cafile=str(cert)))
                try:
                    with watch.state(sender) as db:
                        watcher=watch.Monitor(sender,db,grace=0,business=True,receipt_source=source,output=lambda _:None)
                        first=watcher.tick(int(time.time()))[1]
                        first_report=read_handoff(sender)
                        assert first['business']['confirmed']==2 and first['recovered']==1
                        assert first_report['decision_counts']['suppress']==2
                        time.sleep(1.1)
                        # Same length, different bytes after the successful observation.
                        artifact.write_bytes(content.replace(b'7',b'8'))
                        second=watcher.tick(int(time.time()))[1]
                        second_report=read_handoff(sender)
                        assert second['business']['failed']==1 and second_report['decision_counts']['hold']==1
                        assert trace['write-export']['status']!='ERROR'
                        time.sleep(1.1)
                        artifact.write_bytes(content)
                        third=watcher.tick(int(time.time()))[1]
                        assert third['business']['confirmed']==2 and third['active']==0
                    with sqlite3.connect(receiver) as db:
                        count=db.execute('SELECT count(*) FROM reservations').fetchone()[0]
                    assert count==1
                finally:
                    server.shutdown()
                    thread.join()
            result={'langfuse_sdk':'5.4.0','span_exporter':'actual SDK / in-memory exporter',
                    'observations':trace,'real_local_reservations':count,
                    'ack_lost_but_committed':{'recovered_receipts':first['recovered'],'confirmed_business_results':first['business']['confirmed'],'retry_review':first['retry_decisions']},
                    'successful_span_but_corrupt_artifact':{'business_failed':second['business']['failed'],'retry_review':second['retry_decisions']},
                    'restored_artifact':{'confirmed':third['business']['confirmed'],'active_incidents':third['active']},'automatic_retry':False}
            print(json.dumps(result,indent=2))
    finally:
        client.shutdown()


if __name__=='__main__':
    run()
