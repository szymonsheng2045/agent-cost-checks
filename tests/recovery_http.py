"""Real loopback HTTP integration. No paid models or external dispatch."""
import asyncio
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
from threading import Thread

import httpx
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import journal
from recovery import decode_reference, execute_once, HEADER, init_receiver
from reconcile import reconcile
from sender_audit import SenderAudit
import watch


async def experiment(hold):
    with tempfile.TemporaryDirectory() as folder:
        peer, path = Path(folder)/'receiver.sqlite', Path(folder)/'sender.sqlite'
        with sqlite3.connect(peer) as db:
            db.execute('CREATE TABLE business(id TEXT PRIMARY KEY)')
            init_receiver(db)
        received = []

        class Server(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                msg = body['params']['message']['messageId']
                ref, operation = decode_reference(self.headers[HEADER],scope='authorized-sender',message_id=msg)

                def effect(tx):
                    tx.execute("INSERT INTO business VALUES ('one-reservation')")
                    return {'task':{'id':'app-task','status':{'state':'COMPLETED'}}},'record-id'

                with sqlite3.connect(peer,timeout=5) as db:
                    result = execute_once(db,ref,operation,{'amount':1},effect)
                received.append(result.reused)
                if len(received)==1:
                    self.close_connection=True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                payload=json.dumps({'jsonrpc':'2.0','id':body['id'],'result':result.event}).encode()
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        server=ThreadingHTTPServer(('127.0.0.1',0),Server)
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        url='http://127.0.0.1:'+str(server.server_port)+'/rpc'
        audit=SenderAudit(path,scope='authorized-sender',endpoint=url,hold_retries=hold,bind_attempt=True)

        async def send(message,client):
            with audit.operation('stable-operation'):
                return await client.post(url,json={'jsonrpc':'2.0','id':message,'method':'SendMessage',
                                                  'params':{'message':{'messageId':message}}})

        try:
            async with httpx.AsyncClient(event_hooks=audit.hooks,trust_env=False,timeout=5) as client:
                try:
                    await send('first',client)
                    raise AssertionError('connection should be lost')
                except httpx.TransportError:
                    pass
                events=[]
                with watch.state(path) as db:
                    watch.Monitor(path,db,grace=0,output=events.append).tick(0)
                if hold:
                    try:
                        await send('retry',client)
                        raise AssertionError('guard should hold dispatch')
                    except journal.RetryHeld:
                        pass
                else:
                    response=await send('retry',client)
                    assert response.status_code==200
                with watch.state(path) as db:
                    monitor=watch.Monitor(path,db,grace=0,output=events.append,receipts_db=peer)
                    code,summary=monitor.tick(30)
                    assert code==0,summary
                    assert summary['recovered']==(1 if hold else 2)
                    assert monitor.tick(60)[1]['recovered']==0
                assert [e['change'] for e in events]==['open','cleared'],events
                report=reconcile([journal.export(path)],require_operations=True)
                assert report['unresolved']==0 and report['operations']['with_multiple_effects']==0
                with sqlite3.connect(peer) as db:
                    writes=db.execute('SELECT count(*) FROM business').fetchone()[0]
                assert writes==1
                assert received==([False] if hold else [False,True]),received
                print(json.dumps(dict(hold=hold,wire_attempts=len(received),writes=writes,
                                      recovered=summary['recovered'],events=['open','cleared'])))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)


if __name__=='__main__':
    asyncio.run(experiment(True))
    asyncio.run(experiment(False))
