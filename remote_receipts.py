"""Authenticated HTTPS read-only receipt source. No business action is performed."""
import hashlib
import http.client
import json
import os
import re
import ssl
import stat
from contextlib import closing
from urllib.parse import urlsplit

from reconcile import identifier, require, unique
from recovery import binding, evidence_row

MAX_KEYS = 24
MAX_BODY = 512 * 1024
KEY = re.compile(r'[0-9a-f]{64}')


def lookup_key(ref, operation):
    return hashlib.sha256(json.dumps([*binding(ref), operation], ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def token_from_file(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as file:
        info = os.fstat(file.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_mode & 0o077 == 0,
                'receipt token must be a private regular file')
        raw = file.read(2049).rstrip(b'\r\n')
    require(0 < len(raw) <= 2048 and re.fullmatch(rb'[A-Za-z0-9._~+/=-]+', raw),
            'invalid receipt token')
    return raw.decode('ascii')


class RemoteSource:
    def __init__(self, endpoint, token_file, context=None):
        require(isinstance(endpoint, str) and endpoint.isascii() and
                not any(ord(c) <= 32 or ord(c) == 127 for c in endpoint) and
                '\\' not in endpoint and '#' not in endpoint and '?' not in endpoint,
                'invalid receipt endpoint')
        self.url = urlsplit(endpoint)
        require(self.url.scheme == 'https' and self.url.hostname and
                '@' not in self.url.netloc and self.url.port != 0, 'HTTPS endpoint required')
        self.token_file = token_file
        token_from_file(token_file)
        self.context = context or ssl.create_default_context()
        require(self.context.check_hostname and self.context.verify_mode == ssl.CERT_REQUIRED,
                'receipt TLS verification required')

    def lookup(self, refs):
        rows, _ = self._lookup(refs, False)
        return rows

    def lookup_business(self, refs):
        """Opt into the v2 outcome extension. Older read endpoints still work."""
        return self._lookup(refs, True)

    def lookup_decisions(self, refs):
        return self._lookup(refs, True, retry=True)

    def _lookup(self, refs, business, retry=False):
        require(len(refs) <= MAX_KEYS, 'receipt query too large')
        expected = {lookup_key(ref, operation): (ref, operation) for ref, operation in refs}
        require(len(expected) == len(refs), 'duplicate receipt key')
        target = (self.url.path or '/') + '?keys=' + ','.join(expected)
        headers = {'Authorization': 'Bearer ' + token_from_file(self.token_file),
                   'Accept': 'application/json', 'Cache-Control': 'no-store',
                   'User-Agent': 'A2A-Crucible-Receipt/1'}
        if business:
            headers['X-A2A-Business-Evidence'] = '1'
        if retry:
            headers['X-A2A-Retry-Evidence'] = '1'
        try:
            with closing(http.client.HTTPSConnection(self.url.hostname, self.url.port,
                                                     timeout=25 if business else 5, context=self.context)) as client:
                client.request('GET', target, headers=headers)
                response = client.getresponse()
                require(response.status == 200, 'receipt endpoint unavailable')
                require(response.headers.get_content_type() == 'application/json',
                        'invalid receipt content type')
                raw = response.read(MAX_BODY + 1)
        except (http.client.HTTPException, OSError):
            raise ValueError('receipt endpoint unavailable') from None
        require(len(raw) <= MAX_BODY, 'receipt response exceeds limit')
        data = json.loads(raw, object_pairs_hook=unique)
        allowed = ({'complete','receipts'}, {'complete','receipts','business'}) if business else ({'complete','receipts'},)
        if retry:
            allowed=allowed+({'complete','receipts','business','retry'},)
        require(isinstance(data, dict) and set(data) in allowed and
                data['complete'] is True and isinstance(data['receipts'], list) and
                len(data['receipts']) <= len(expected), 'incomplete receipt lookup')
        results = []
        seen = set()
        for receipt in data['receipts']:
            require(isinstance(receipt, dict) and set(receipt) ==
                    {'key', 'scope', 'messageId', 'attemptId', 'operationId', 'event', 'effectId'},
                    'invalid remote receipt')
            key = receipt['key']
            require(isinstance(key, str) and key in expected and key not in seen,
                    'unknown or repeated receipt key')
            seen.add(key)
            ref, operation = expected[key]
            require(binding(receipt) == binding(ref) and receipt['operationId'] == operation,
                    'remote binding mismatch')
            effect = receipt['effectId']
            require(effect is None or identifier(effect), 'invalid effect')
            results.append(evidence_row(ref, operation, receipt['event'], effect))
        outcomes = None
        if 'business' in data:
            outcomes = []
            from business_outcomes import validate
            require(isinstance(data['business'], list) and len(data['business']) <= len(expected),
                    'invalid business response')
            seen = set()
            for record in data['business']:
                require(isinstance(record, dict), 'invalid business record')
                key = record.get('key')
                require(isinstance(key,str) and key in expected and key not in seen,
                        'unknown or repeated business key')
                seen.add(key)
                ref, operation = expected[key]
                outcomes.append(validate(record, ref, operation))
        if retry:
            claims = None
            if 'retry' in data:
                from retry_decisions import validate_claim
                claims=[]
                require(isinstance(data['retry'],list) and len(data['retry'])<=len(expected),'invalid retry response')
                seen=set()
                for item in data['retry']:
                    require(isinstance(item,dict),'invalid retry claim')
                    key=item.get('key')
                    require(isinstance(key,str) and key in expected and key not in seen,'unknown or repeated retry key')
                    seen.add(key)
                    ref,operation=expected[key]
                    claims.append(validate_claim(item,ref,operation))
            return results,outcomes,claims
        return results, outcomes


def wire_receipt(ref, operation, event, effect=None):
    """Build a minimal response only after verifying a durable exact binding."""
    require(effect is None or identifier(effect), 'invalid durable effect ID')
    row = evidence_row(ref, operation, event, effect)
    if 'replyId' in row:
        event = {'message': {'messageId': row['replyId']}}
    else:
        task = {'id': row['taskId'], 'status': {'state': row['state']}}
        if row.get('contextId'):
            task['contextId'] = row['contextId']
        event = {'task': task}
    return dict(key=lookup_key(ref, operation), scope=ref['scope'],
                messageId=ref['messageId'], attemptId=ref['attemptId'],
                operationId=operation, event=event, effectId=effect)
