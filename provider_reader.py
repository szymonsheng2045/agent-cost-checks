"""Optional destination-owned read-only provider clients. No credentials go to A2A cloud."""
import http.client
import json
import re
from contextlib import closing
from urllib.parse import quote

from reconcile import require, unique
from remote_receipts import MAX_BODY, token_from_file
from provider_evidence import stripe, resend
from business_outcomes import file_outcome, stripe_outcome, resend_outcome, waffo_outcome, outcome


def read_json(host, path, token_file, connection=http.client.HTTPSConnection):
    require(host in ('api.stripe.com', 'api.resend.com'), 'unsupported provider host')
    try:
        with closing(connection(host, timeout=5)) as client:
            client.request('GET', path, headers={'Authorization': 'Bearer '+token_from_file(token_file),
                                                 'Accept': 'application/json', 'Cache-Control': 'no-store'})
            reply = client.getresponse()
            require(reply.status == 200 and reply.headers.get_content_type() == 'application/json',
                    'provider unavailable')
            raw = reply.read(MAX_BODY+1)
    except (OSError, http.client.HTTPException):
        raise ValueError('provider unavailable') from None
    require(len(raw) <= MAX_BODY, 'provider response exceeds limit')
    data = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(data, dict), 'invalid provider response')
    return data


def stripe_status(ref, operation, expected, token_file):
    artifact = expected.get('id')
    require(isinstance(artifact, str) and re.fullmatch(r'pi_[A-Za-z0-9_]+', artifact),
            'exact payment intent ID required')
    response = read_json('api.stripe.com', '/v1/payment_intents/'+quote(artifact,safe=''), token_file)
    return stripe(ref,operation,expected,response)


def resend_status(ref, operation, expected, token_file):
    artifact = expected.get('id')
    require(isinstance(artifact, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', artifact),
            'exact email ID required')
    response = read_json('api.resend.com', '/emails/'+quote(artifact,safe=''), token_file)
    return resend(ref,operation,expected,response)


def make_resolver(*, file_root=None, stripe_token=None, resend_token=None, waffo_reader=None):
    """Run destination-owned read-only checks at request time, with no credentials in bindings."""
    def resolve(ref, operation, kind, expected):
        if kind=='file' and file_root is not None:
            return file_outcome(ref,operation,expected,file_root)
        if kind=='waffo' and waffo_reader is not None:
            return waffo_outcome(ref,operation,expected,waffo_reader(expected['id']))
        if kind=='resend' and resend_token is not None:
            artifact=expected.get('id')
            require(isinstance(artifact,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',artifact),'email ID required')
            return resend_outcome(ref,operation,expected,read_json('api.resend.com','/emails/'+artifact,resend_token))
        if kind=='stripe' and stripe_token is not None:
            artifact=expected.get('id')
            require(isinstance(artifact,str) and re.fullmatch(r'pi_[A-Za-z0-9_]+',artifact),'payment intent ID required')
            intent=read_json('api.stripe.com','/v1/payment_intents/'+artifact,stripe_token)
            charge=None
            charge_id=intent.get('latest_charge')
            if intent.get('status')=='succeeded' and isinstance(charge_id,str) and re.fullmatch(r'ch_[A-Za-z0-9_]+',charge_id):
                charge=read_json('api.stripe.com','/v1/charges/'+charge_id,stripe_token)
            return stripe_outcome(ref,operation,expected,intent,charge)
        return outcome(ref,operation,'unavailable')
    return resolve
