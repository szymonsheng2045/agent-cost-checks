import json
import os
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import heartbeat
import journal
import provider_evidence as provider
import receipt_endpoint
import remote_receipts as remote
import watch
from reconcile import reconcile


def terminal(ref, operation, artifact):
    return remote.wire_receipt(ref, operation, {'task': {'id': 'task', 'status': {'state': 'COMPLETED'}}}, artifact)


class HTTPSFixtureBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.cert, cls.key = cls.root/'cert.pem', cls.root/'key.pem'
        config = cls.root/'openssl.cnf'
        config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost\nbasicConstraints=critical,CA:TRUE\n')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-config',str(config),'-keyout',str(cls.key),'-out',str(cls.cert)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.client_context = ssl.create_default_context(cafile=str(cls.cert))

    def setUp(self):
        root = self.root/uuid4().hex
        root.mkdir()
        self.db, self.sender, self.token = root/'peer.sqlite',root/'sender.sqlite',root/'token'
        self.token.write_text('reader-token')
        self.token.chmod(0o600)
        self.requests = []
        self.override = None
        self.api = receipt_endpoint.application(self.db, ['tenant'], 'reader-token')
        self.count = 0
        with sqlite3.connect(self.db) as db:
            db.execute('CREATE TABLE business(id TEXT PRIMARY KEY)')
            receipt_endpoint.init_storage(db)
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_POST(self):
                # A separate real API writes a business row. The receipt monitor must never call this.
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                ref, op = payload['ref'], payload['operation']
                with sqlite3.connect(fixture.db) as db:
                    effect = 'effect-'+str(fixture.count)
                    fixture.count += 1
                    db.execute('INSERT INTO business VALUES(?)',(effect,))
                    receipt_endpoint.remember(db, terminal(ref, op, effect))
                self.send_response(202)
                self.end_headers()

            def do_GET(self):
                fixture.requests.append((self.path,self.command))
                if fixture.override:
                    status, body = fixture.override
                else:
                    parts = urlsplit(self.path)
                    result = []
                    def start(status, headers):
                        result.append(int(status[:3]))
                    body = fixture.api(dict(PATH_INFO=parts.path, QUERY_STRING=parts.query,
                                            REQUEST_METHOD='GET', HTTP_AUTHORIZATION=self.headers.get('Authorization',''),
                                            HTTP_X_A2A_BUSINESS_EVIDENCE=self.headers.get('X-A2A-Business-Evidence',''),
                                            HTTP_X_A2A_RETRY_EVIDENCE=self.headers.get('X-A2A-Retry-Evidence','')),
                                       start)[0]
                    status = result[0]
                self.send_response(status)
                self.send_header('Content-Type','application/json')
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.cert,self.key)
        self.server.socket = ctx.wrap_socket(self.server.socket,server_side=True)
        thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f'https://localhost:{self.server.server_port}/receipts'
        self.source = remote.RemoteSource(self.url,self.token,self.client_context)

    def send(self, message, operation='op', scope='tenant', **kwargs):
        return journal.begin(self.sender,scope,message,operation_id=operation,**kwargs)

    def write_api(self, ref, operation='op'):
        import http.client
        with __import__('contextlib').closing(http.client.HTTPSConnection(
                'localhost',self.server.server_port,context=self.client_context,timeout=5)) as client:
            client.request('POST','/business',json.dumps(dict(ref=ref,operation=operation)))
            self.assertEqual(client.getresponse().status,202)

    def report(self):
        return reconcile([journal.export(self.sender)],require_operations=True)


class HTTPSFixture(HTTPSFixtureBase):
    def test_real_tls_watcher_recovery_and_duplicate_write(self):
        first = self.send('first')
        missing = self.send('missing','unseen')
        self.write_api(first)
        with watch.state(self.sender) as db:
            monitor = watch.Monitor(self.sender,db,grace=0,receipt_source=self.source,output=lambda event:None)
            _, summary = monitor.tick(1)
            self.assertEqual((summary['recovered'],summary['active']),(1,1))
            self.assertEqual(self.count,1)
            self.assertEqual(self.report()['unresolved'],1)
            self.assertNotIn(missing['attemptId'],str(self.requests))
            self.assertNotIn('tenant',str(self.requests))
            self.assertEqual(monitor.tick(31)[1]['recovered'],0)
            retry = self.send('retry')
            self.write_api(retry)
            self.assertEqual(monitor.tick(61)[1]['recovered'],1)
            self.assertEqual(self.report()['operations']['with_multiple_effects'],1)
            self.override = (429,b'')
            self.assertFalse(monitor.tick(91)[1]['recovery_available'])
            self.override = None
            self.assertTrue(monitor.tick(121)[1]['recovery_available'])
            self.assertEqual(self.count,2)
        self.assertTrue(all(method=='GET' for _,method in self.requests))

    def test_late_business_evidence_enriches_app_receipt(self):
        ref=self.send('gateway')
        app=remote.wire_receipt(ref,'op',{'task':{'id':'gateway-task','status':{'state':'COMPLETED'}}})
        with sqlite3.connect(self.db) as db:
            receipt_endpoint.remember(db,app)
        with watch.state(self.sender) as db:
            monitor=watch.Monitor(self.sender,db,grace=0,receipt_source=self.source,output=lambda _:None)
            self.assertEqual(monitor.tick(1)[1]['recovered'],1)
            self.assertEqual(self.report()['operations']['with_effect_ids'],0)
            proof=provider.completed(ref,'op','resend','email_1')
            enriched=provider.attach_effect(app,proof)
            with sqlite3.connect(self.db) as peer:
                receipt_endpoint.remember(peer,enriched)
                with self.assertRaises(ValueError):
                    receipt_endpoint.remember(peer,dict(enriched,effectId='conflict'))
            self.assertEqual(monitor.tick(31)[1]['recovered'],1)
            self.assertEqual(self.report()['operations']['with_effect_ids'],1)
            self.assertEqual(self.report()['operations']['with_multiple_results'],0)
            self.assertEqual(monitor.tick(61)[1]['recovered'],0)
        with self.assertRaises(ValueError):
            provider.attach_effect(app,provider.completed(dict(ref,attemptId='other'),'op','resend','email_2'))

    def test_cli_recovery_with_trusted_certificate(self):
        ref=self.send('cli')
        self.write_api(ref)
        bundle=os.getenv('A2A_QA_BUNDLE')
        runner=[sys.executable,'-m','a2a_crucible'] if bundle else [sys.executable,str(Path(__file__).resolve().parents[1]/'check.py')]
        result=subprocess.run(runner+['watch','--journal',str(self.sender),'--once',
                                     '--receipt-url',self.url,'--receipt-token-file',str(self.token),
                                     '--receipt-ca-file',str(self.cert)],
                              cwd=bundle,
                              capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        summary=json.loads(result.stdout.splitlines()[-1])
        self.assertEqual(summary['recovered'],1)
        self.assertEqual(self.report()['unresolved'],0)
        self.assertEqual(self.count,1)

    def test_scope_auth_redirect_and_malformed_bindings(self):
        ref = self.send('wire')
        foreign = self.send('foreign','op','other')
        with sqlite3.connect(self.db) as db:
            receipt_endpoint.remember(db,terminal(ref,'op','one'))
            receipt_endpoint.remember(db,terminal(foreign,'op','two'))
        self.assertEqual(len(self.source.lookup([(ref,'op'),(foreign,'op')])),1)
        self.token.write_text('wrong')
        with self.assertRaises(ValueError):
            self.source.lookup([(ref,'op')])
        self.token.write_text('reader-token')
        self.token.chmod(0o644)
        with self.assertRaises(ValueError):
            self.source.lookup([(ref,'op')])
        self.token.chmod(0o600)
        good = terminal(ref,'op','one')
        for status, body in [(302,b''),(500,b''),(200,b'{"complete":false,"receipts":[]}'),
                             (200,json.dumps(dict(complete=True,receipts=[dict(good,attemptId='wrong')])).encode()),
                             (200,json.dumps(dict(complete=True,receipts=[good,good])).encode()),
                             (200,json.dumps(dict(complete=True,receipts=[dict(good,effectId=123)])).encode()),
                             (200,b'x'*(remote.MAX_BODY+1))]:
            self.override=(status,body)
            with self.assertRaises(ValueError):
                self.source.lookup([(ref,'op')])
        self.override=None
        with self.assertRaises(ValueError):
            remote.RemoteSource('http://localhost/receipts',self.token)
        with self.assertRaises(ValueError):
            remote.RemoteSource(self.url+'?key=secret',self.token)
        with self.assertRaises(ValueError):
            remote.RemoteSource(self.url,self.token,ssl._create_unverified_context())
        with self.assertRaises(ValueError):
            remote.RemoteSource(self.url,self.token).lookup([(ref,'op')])

    def test_local_smtp_delivery_after_lost_ack_and_duplicate(self):
        import email
        from email import policy
        import smtplib
        import socketserver
        from email.message import EmailMessage
        import recovery
        fixture = self

        class MailReceiver(socketserver.StreamRequestHandler):
            def reply(self, message):
                self.wfile.write(message+b'\r\n')
            def handle(self):
                self.reply(b'220 localhost')
                while True:
                    line=self.rfile.readline()
                    if not line:
                        return
                    command=line.split(b' ',1)[0].strip().upper()
                    if command==b'DATA':
                        self.reply(b'354 End with dot')
                        rows=[]
                        while True:
                            row=self.rfile.readline()
                            if row==b'.\r\n':
                                break
                            if not row:
                                return
                            rows.append(row)
                        message=email.message_from_bytes(b''.join(rows),policy=policy.default)
                        ref,operation=recovery.decode_reference(
                            ''.join(str(message[recovery.HEADER]).split()),scope='tenant',message_id=str(message['X-Wire-ID']))
                        with sqlite3.connect(fixture.db) as db:
                            effect='mail-'+uuid4().hex
                            db.execute('INSERT INTO business VALUES(?)',(effect,))
                            receipt_endpoint.remember(db,terminal(ref,operation,effect))
                        # The message is committed to a real local mailbox simulation,
                        # then the server closes before its SMTP 250 acknowledgement.
                        return
                    elif command in (b'EHLO',b'HELO',b'MAIL',b'RCPT'):
                        self.reply(b'250 OK')
                    else:
                        self.reply(b'500 unexpected')

        server=socketserver.TCPServer(('127.0.0.1',0),MailReceiver)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for i in range(2):
            ref=self.send('wire-'+str(i),'email')
            mail=EmailMessage()
            mail['From']='sender@example.invalid'
            mail['To']='receiver@example.invalid'
            mail['Message-ID']='<same-message@example.invalid>'
            mail['X-Wire-ID']=ref['messageId']
            mail[recovery.HEADER]=recovery.encode_reference(ref,'email')
            mail.set_content('Synthetic QA message')
            client=smtplib.SMTP('127.0.0.1',server.server_address[1],timeout=3)
            with self.assertRaises(smtplib.SMTPServerDisconnected):
                client.send_message(mail)
            client.close()
        with watch.state(self.sender) as db:
            monitor=watch.Monitor(self.sender,db,grace=0,receipt_source=self.source,output=lambda _:None)
            self.assertEqual(monitor.tick(1)[1]['recovered'],2)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM business').fetchone()[0],2)
        self.assertEqual(self.report()['operations']['with_multiple_effects'],1)

    def test_cloud_heartbeat_counts_with_real_lookup(self):
        ref = self.send('first')
        key = Path(str(self.sender)+'.watch.key')
        key.write_text('cw_'+'0'*64)
        key.chmod(0o600)
        from unittest.mock import patch
        payloads=[]
        now=int(time.time())
        with watch.state(self.sender) as db, patch.object(heartbeat,'send',side_effect=lambda _,b:payloads.append(b) or 204):
            monitor=watch.Monitor(self.sender,db,grace=0,receipt_source=self.source,output=lambda _:None)
            beat=heartbeat.Heartbeat(self.sender,db,monitor.t)
            beat.tick(now,monitor.tick(now)[1])
            self.write_api(ref)
            beat.tick(now+30,monitor.tick(now+30)[1])
            beat.tick(now+60,monitor.tick(now+60)[1])
            self.override=(503,b'')
            beat.tick(now+90,monitor.tick(now+90)[1])
            self.override=None
            beat.tick(now+120,monitor.tick(now+120)[1])
        self.assertEqual([b['counts'] for b in payloads],[{'missing_receipt':1},{},{'unavailable':1},{}])
        self.assertNotIn('tenant',json.dumps(payloads))
        self.assertEqual(self.count,1)
        if os.getenv('A2A_QA_PAYLOADS'):
            Path(os.environ['A2A_QA_PAYLOADS']).write_text(json.dumps(payloads))


class ProjectionTests(unittest.TestCase):
    def test_fixed_provider_reader_contract(self):
        import provider_reader
        from unittest.mock import patch
        with patch.object(provider_reader,'read_json',return_value=dict(id='email_1',last_event='delivered')) as get:
            result=provider_reader.resend_status(self.ref,'mail',dict(id='email_1'),'private-token')
            self.assertEqual(result['effectId'],'resend:email_1')
            get.assert_called_once_with('api.resend.com','/emails/email_1','private-token')
        with patch.object(provider_reader,'read_json',return_value=dict(id='pi_1',livemode=False,
                          amount_received=1500,currency='usd',status='succeeded',latest_charge='ch_1')) as get:
            result=provider_reader.stripe_status(self.ref,'payment',dict(id='pi_1',amount_received=1500,
                                      currency='usd',livemode=False),'private-token')
            self.assertEqual(result['effectId'],'stripe:ch_1')
            get.assert_called_once_with('api.stripe.com','/v1/payment_intents/pi_1','private-token')
        with self.assertRaises(ValueError):
            provider_reader.resend_status(self.ref,'mail',dict(id='../elsewhere'),'private-token')

    ref = dict(scope='tenant',messageId='wire',attemptId='attempt')

    def test_waffo_payment_matches_exact_saved_id_and_period(self):
        expected=dict(id='PAY_test',orderId='ORD_test',orderMerchantExternalId='order-test',
                      currency='USD',total='9.00',periodNumber=1)
        payment=dict(id='PAY_test',orderId='ORD_test',orderMerchantExternalId='order-test',
                     snapshotAmountDetails=dict(total='9',currency='USD'),periodNumber=1,
                     status='succeeded',refundStatus='none')
        self.assertEqual(provider.waffo(self.ref,'period-1',expected,payment)['effectId'],'waffo:PAY_test')
        for override in [dict(id='PAY_other'),dict(periodNumber=2),dict(status='failed'),
                         dict(refundStatus='refunded'),dict(snapshotAmountDetails=dict(total='9',currency='EUR'))]:
            self.assertIsNone(provider.waffo(self.ref,'period-1',expected,dict(payment,**override)))
        self.assertIsNone(provider.waffo(self.ref,'period-1',dict(expected,id=None),payment))
        second=dict(expected,id='PAY_renewal',periodNumber=2,total='15')
        renewal=dict(payment,id='PAY_renewal',periodNumber=2,snapshotAmountDetails=dict(total='15',currency='USD'))
        self.assertEqual(provider.waffo(self.ref,'period-2',second,renewal)['effectId'],'waffo:PAY_renewal')

    def test_stripe_and_email(self):
        expected=dict(id='pi_test',amount_received=1500,currency='usd',livemode=False)
        response=dict(expected,status='succeeded',latest_charge='ch_test')
        self.assertEqual(provider.stripe(self.ref,'purchase',expected,response)['effectId'],'stripe:ch_test')
        for override in [dict(status='processing'),dict(amount_received=1499),dict(livemode=True),dict(latest_charge=None)]:
            self.assertIsNone(provider.stripe(self.ref,'purchase',expected,dict(response,**override)))
        for state in ['sent','delivery_delayed','bounced','failed','opened']:
            self.assertIsNone(provider.resend(self.ref,'mail',dict(id='email1'),dict(id='email1',last_event=state)))
        receipt=provider.resend(self.ref,'mail',dict(id='email1'),dict(id='email1',last_event='delivered'))
        self.assertEqual(receipt['effectId'],'resend:email1')
        self.assertIsNone(provider.resend(self.ref,'mail',dict(id='email1'),dict(id='email2',last_event='delivered')))
        self.assertEqual(provider.operation_key('tenant','mail'),provider.operation_key('tenant','mail'))
        self.assertNotEqual(provider.operation_key('tenant','mail'),provider.operation_key('other','mail'))


if __name__ == '__main__':
    unittest.main()
