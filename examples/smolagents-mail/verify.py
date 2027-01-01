"""Real smolagents tool calls and loopback SMTP: lost ACK vs durable mailbox writes."""
import hashlib
import json
import smtplib
import socketserver
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from email.message import EmailMessage
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, make_server

from smolagents import ToolCallingAgent, Model, Tool, ChatMessage, __version__
from smolagents.models import ChatMessageToolCall, ChatMessageToolCallFunction, MessageRole

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import journal
import watch
from receipt_endpoint import application, init_storage, register_check
from provider_reader import make_resolver
from remote_receipts import RemoteSource


class FixedModel(Model):
    """Deterministic tool-call sequences. No language model inference or network service."""
    def __init__(self, guard):
        super().__init__(model_id='local-scripted-fixture')
        self.guard,self.calls=guard,0

    def generate(self,messages,**kwargs):
        self.calls+=1
        if self.calls==1:
            name,args='send_notice',{'guard':self.guard}
        else:
            name,args='final_answer',{'answer':'Inspect the downstream mailbox evidence.'}
        return ChatMessage(role=MessageRole.ASSISTANT,content=None,tool_calls=[
            ChatMessageToolCall(ChatMessageToolCallFunction(args,name),'call-'+str(self.calls),'function')])


class MailHandler(socketserver.StreamRequestHandler):
    def reply(self,text):
        self.wfile.write((text+'\r\n').encode())

    def handle(self):
        self.reply('220 fixture.local ESMTP')
        while True:
            raw=self.rfile.readline()
            if not raw:return
            cmd=raw.decode('ascii','replace').strip().upper()
            if cmd.startswith(('EHLO','HELO','MAIL FROM','RCPT TO')):
                self.reply('250 OK')
            elif cmd=='QUIT':
                self.reply('221 bye');return
            elif cmd=='DATA':
                self.reply('354 end with dot')
                parts=[]
                while True:
                    line=self.rfile.readline()
                    if not line:return
                    if line==b'.\r\n':break
                    parts.append(line[1:] if line.startswith(b'..') else line)
                content=b''.join(parts)
                msg=BytesParser(policy=policy.default).parsebytes(content)
                attempt=msg['X-Fixture-Attempt']
                msgid=msg['Message-ID']
                artifact='spool-'+uuid4().hex
                file=self.server.root/(artifact+'.eml')
                with file.open('xb') as f:
                    f.write(content);f.flush()
                    import os
                    os.fsync(f.fileno())
                with sqlite3.connect(self.server.ledger) as db:
                    db.execute('INSERT INTO writes VALUES(?,?,?,?,?,?)',
                               (str(attempt),artifact,file.name,len(content),hashlib.sha256(content).hexdigest(),str(msgid)))
                # First write is committed, but the server deliberately drops its acknowledgment.
                if self.server.drop_next:
                    self.server.drop_next=False
                    return
                self.reply('250 Stored locally')
            else:
                self.reply('500 fixture does not implement command')


def main():
    with tempfile.TemporaryDirectory(prefix='smolagents-mail-') as d:
        root=Path(d);spool=root/'spool';spool.mkdir()
        sender,receiver,ledger=root/'sender.sqlite',root/'receiver.sqlite',root/'mailbox.sqlite'
        with sqlite3.connect(ledger) as db:
            db.execute('CREATE TABLE writes(attempt TEXT PRIMARY KEY,artifact TEXT,path TEXT,size INTEGER,sha TEXT,message_id TEXT)')
        with sqlite3.connect(receiver) as db:init_storage(db)
        refs=[]
        observations=[]
        with socketserver.TCPServer(('127.0.0.1',0),MailHandler) as smtp:
            smtp.root=spool;smtp.ledger=ledger;smtp.drop_next=True
            threading.Thread(target=smtp.serve_forever,daemon=True).start()
            try:
                class SendNotice(Tool):
                    name='send_notice'
                    description='Deliver a synthetic notice only to the isolated local mailbox.'
                    inputs={'guard':{'type':'boolean','description':'Whether to refuse another dispatch for this same logical notice.'}}
                    output_type='string'

                    def forward(self,guard:bool)->str:
                        try:
                            ref=journal.begin(sender,'fixture',uuid4().hex,
                                              operation_id='notice-1',hold_retries=guard)
                        except journal.RetryHeld:
                            observations.append('held');return 'Dispatch held; inspect exact destination evidence.'
                        refs.append(ref)
                        message=EmailMessage()
                        message['From']='sender@example.invalid';message['To']='receiver@example.invalid'
                        message['Subject']='Synthetic local fixture'
                        message['Message-ID']='<same-notice@example.invalid>'
                        message['X-Fixture-Attempt']=ref['attemptId']
                        message.set_content('A synthetic notice. No customer data.')
                        try:
                            with smtplib.SMTP('127.0.0.1',smtp.server_address[1],timeout=5) as client:
                                client.send_message(message)
                            state='COMPLETED';observations.append('accepted')
                            answer='SMTP acknowledged the local spool write.'
                        except (smtplib.SMTPServerDisconnected,TimeoutError,OSError):
                            state='FAILED';observations.append('acknowledgment-lost')
                            answer='SMTP acknowledgment unavailable; destination may already have stored it.'
                        journal.observe(sender,ref,{'task':{'id':'gateway-'+ref['attemptId'],'status':{'state':state}}})
                        return answer

                def run(guard=False):
                    agent=ToolCallingAgent(tools=[SendNotice()],model=FixedModel(guard),
                                           max_steps=3,verbosity_level=0)
                    return agent.run('Run the synthetic notice fixture; never send external mail.')

                def publish_exact_binding(ref):
                    with sqlite3.connect(ledger) as db:
                        item=db.execute('SELECT artifact,path,size,sha FROM writes WHERE attempt=?',(ref['attemptId'],)).fetchone()
                    assert item is not None
                    artifact,name,size,sha=item
                    with sqlite3.connect(receiver) as peer:
                        register_check(peer,ref,'notice-1','file',dict(id=artifact,path=name,size=size,sha256=sha))

                token=root/'reader.token';token.write_text('fixture-only-token');token.chmod(0o600)
                cert=root/'cert.pem';key=root/'key.pem';cfg=root/'openssl.cnf'
                cfg.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost\nbasicConstraints=critical,CA:TRUE\n')
                subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-config',str(cfg),
                                '-keyout',str(key),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                clock=int(time.time())
                resolver=make_resolver(file_root=spool)
                def resolve(*args):
                    return dict(resolver(*args),observedAt=clock)
                app=application(receiver,['fixture'],'fixture-only-token',resolve)
                class Quiet(WSGIRequestHandler):
                    def log_message(self,*args):pass
                with make_server('127.0.0.1',0,app,handler_class=Quiet) as read_server:
                    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
                    read_server.socket=tls.wrap_socket(read_server.socket,server_side=True)
                    threading.Thread(target=read_server.serve_forever,daemon=True).start()
                    try:
                        source=RemoteSource(f'https://localhost:{read_server.server_port}/receipts',token,
                                            ssl.create_default_context(cafile=str(cert)))
                        run()
                        assert observations==['acknowledgment-lost']
                        with watch.state(sender) as db:
                            monitor=watch.Monitor(sender,db,grace=0,business=True,receipt_source=source,output=lambda _:None)
                            before=monitor.tick(clock)[1]
                            assert before['business']['unconfirmed']==1
                            publish_exact_binding(refs[0])
                            clock+=30
                            after=monitor.tick(clock)[1]
                            assert after['business']['confirmed']==1
                            # Deliberately demonstrate an unsafe retry with the same stable operation.
                            run()
                            assert observations==['acknowledgment-lost','accepted']
                            publish_exact_binding(refs[1]);clock+=30
                            duplicate=monitor.tick(clock)[1]
                            assert duplicate['business']['confirmed']==2 and duplicate['business']['duplicate_operations']==1
                            run(guard=True)
                            assert observations==['acknowledgment-lost','accepted','held']
                            clock+=30
                            held=monitor.tick(clock)[1]
                            assert held['business']['duplicate_operations']==1
                        with sqlite3.connect(ledger) as db:
                            n,msgids=db.execute('SELECT count(*),count(DISTINCT message_id) FROM writes').fetchone()
                        assert (n,msgids)==(2,1)
                        print(json.dumps(dict(smolagents=__version__,model='scripted',real_agent_runs=3,
                                  tool_outcomes=observations,actual_local_smtp_writes=n,distinct_message_ids=msgids,
                                  before_proof=before['business'],after_proof=after['business'],
                                  after_retry=duplicate['business'],after_guard=held['business'],
                                  paid_calls=0,external_mail=0,retry_authorized=False)))
                    finally:
                        read_server.shutdown()
            finally:
                smtp.shutdown()


if __name__=='__main__':
    main()
