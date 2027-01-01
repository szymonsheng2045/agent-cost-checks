"""Exact downstream result evidence, separate from the gateway's A2A receipt."""
import hashlib
import os
import re
import stat
import time
from pathlib import Path

from reconcile import identifier, require
from recovery import binding
from remote_receipts import lookup_key
from provider_evidence import amount

STATES = {'confirmed', 'pending', 'unknown', 'failed', 'reversed', 'unavailable'}


def outcome(ref, operation, status, effect=None, observed_at=None):
    binding(ref)
    require(identifier(operation) and status in STATES, 'invalid business outcome')
    require((identifier(effect) if status in ('confirmed', 'reversed') else effect is None),
            'business effect required only for verified execution or reversal')
    at = int(time.time()) if observed_at is None else observed_at
    require(type(at) is int and 0 <= at < 2**53, 'invalid observation time')
    return dict(key=lookup_key(ref, operation), scope=ref['scope'], messageId=ref['messageId'],
                attemptId=ref['attemptId'], operationId=operation, status=status,
                effectId=effect, observedAt=at)


def validate(row, ref, operation):
    require(isinstance(row, dict) and set(row) ==
            {'key', 'scope', 'messageId', 'attemptId', 'operationId', 'status', 'effectId', 'observedAt'},
            'invalid business response')
    clean = outcome(ref, operation, row['status'], row['effectId'], row['observedAt'])
    require(row == clean and row['observedAt'] <= int(time.time())+300, 'business binding or clock mismatch')
    return clean


def waffo_outcome(ref, operation, expected, payment):
    """Read the exact payment object in the verified merchant environment."""
    result = 'unknown'
    effect = None
    if isinstance(expected, dict) and isinstance(payment, dict):
        snap = payment.get('snapshotAmountDetails')
        fields = ('id', 'orderId', 'orderMerchantExternalId')
        period = expected.get('periodNumber')
        total = amount(expected.get('total'))
        if (isinstance(snap, dict) and all(identifier(expected.get(k)) and payment.get(k)==expected[k] for k in fields)
                and 'periodNumber' in expected and 'periodNumber' in payment
                and (period is None and payment['periodNumber'] is None or
                     type(period) is int and period >= 1 and type(payment['periodNumber']) is int and payment['periodNumber']==period) and identifier(expected.get('currency'))
                and expected['currency']==snap.get('currency') and total is not None
                and total==amount(snap.get('total'))):
            status = payment.get('status')
            refund = payment.get('refundStatus')
            if status=='succeeded' and refund=='none':
                result, effect = 'confirmed', 'waffo:'+expected['id']
            elif status=='succeeded' and refund=='refunded':
                # Only an explicit refund status on the exact charge is accepted.
                result, effect = 'reversed', 'waffo:'+expected['id']
            elif status in ('failed', 'canceled') and refund=='none':
                result = 'failed'
            elif (status=='pending' and refund=='none') or (status=='succeeded' and refund=='pending'):
                result = 'pending'
    return outcome(ref, operation, result, effect)


def stripe_outcome(ref, operation, expected, intent, charge=None):
    """Confirm captured funds and inspect the exact latest charge's refund state."""
    result, effect = 'unknown', None
    if isinstance(expected, dict) and isinstance(intent, dict):
        received = expected.get('amount_received')
        same = (identifier(expected.get('id')) and intent.get('id')==expected['id'] and
                type(expected.get('livemode')) is bool and intent.get('livemode') is expected['livemode'] and
                identifier(expected.get('currency')) and intent.get('currency')==expected['currency'] and
                type(received) is int and received > 0)
        if same:
            status = intent.get('status')
            if status=='canceled':
                result='failed'
            elif status in ('processing','requires_action','requires_capture','requires_payment_method','requires_confirmation'):
                result='pending'
            elif status=='succeeded' and isinstance(charge,dict):
                artifact = intent.get('latest_charge')
                refunded = charge.get('amount_refunded')
                if (identifier(artifact) and charge.get('id')==artifact and charge.get('payment_intent')==expected['id'] and
                        charge.get('livemode') is expected['livemode'] and charge.get('currency')==expected['currency'] and
                        type(intent.get('amount_received')) is int and intent['amount_received']==received and
                        charge.get('paid') is True and charge.get('captured') is True and
                        charge.get('status')=='succeeded' and type(charge.get('amount_captured')) is int and
                        charge['amount_captured']==received and type(refunded) is int and 0<=refunded<=received and
                        type(charge.get('refunded')) is bool and charge['refunded']==(refunded==received)):
                    result = 'reversed' if refunded else 'confirmed'
                    effect = 'stripe:'+artifact
    return outcome(ref,operation,result,effect)


def resend_outcome(ref, operation, expected, email):
    result, effect = 'unknown', None
    if isinstance(expected,dict) and isinstance(email,dict) and identifier(expected.get('id')) and email.get('id')==expected['id']:
        status=email.get('last_event')
        if status=='delivered':
            result,effect='confirmed','resend:'+expected['id']
        elif status in ('sent','queued','scheduled','delivery_delayed'):
            result='pending'
        elif status in ('bounced','failed','canceled'):
            result='failed'
    return outcome(ref,operation,result,effect)


def file_outcome(ref, operation, expected, root, max_bytes=64*1024*1024):
    """Verify a trusted application's saved artifact binding against the actual file bytes."""
    rel=expected.get('path')
    size=expected.get('size')
    digest=expected.get('sha256')
    artifact=expected.get('id')
    if not (isinstance(rel,str) and identifier(artifact) and type(size) is int and 0<=size<=max_bytes
            and isinstance(digest,str) and re.fullmatch(r'[a-f0-9]{64}',digest)):
        return outcome(ref,operation,'unknown')
    parts=Path(rel).parts
    if not parts or Path(rel).is_absolute() or any(p in ('..','.') for p in parts):
        return outcome(ref,operation,'unknown')
    fd=None
    try:
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        for part in parts[:-1]:
            nxt=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd)
            fd=nxt
        with os.fdopen(os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd),'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                return outcome(ref,operation,'failed')
            h=hashlib.sha256()
            length=0
            for chunk in iter(lambda:stream.read(65536),b''):
                length+=len(chunk)
                if length>max_bytes:
                    return outcome(ref,operation,'failed')
                h.update(chunk)
            final=os.fstat(stream.fileno())
            if (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)!=(final.st_dev,final.st_ino,final.st_size,final.st_mtime_ns):
                return outcome(ref,operation,'unavailable')
            if length!=size or h.hexdigest()!=digest:
                return outcome(ref,operation,'failed')
            return outcome(ref,operation,'confirmed','file:'+artifact)
    except FileNotFoundError:
        return outcome(ref,operation,'unknown')
    except OSError:
        return outcome(ref,operation,'unavailable')
    finally:
        if fd is not None:
            os.close(fd)
