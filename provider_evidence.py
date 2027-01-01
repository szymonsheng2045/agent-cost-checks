"""Conservative projections of authenticated provider reads with durable attempt bindings."""
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json

from reconcile import identifier, require
from remote_receipts import wire_receipt
from recovery import binding


def operation_key(scope, operation):
    """Stable provider idempotency key. Persist and compare the payload fingerprint separately."""
    require(identifier(scope) and identifier(operation), 'operation binding required')
    canonical = json.dumps([scope, operation], ensure_ascii=False, separators=(',', ':'))
    return 'a2a-' + sha256(canonical.encode()).hexdigest()


def amount(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() and result >= 0 else None
    except (InvalidOperation, ValueError):
        return None


def completed(ref, operation, provider, artifact):
    require(identifier(artifact) and identifier(provider + ':' + artifact), 'invalid artifact')
    effect = provider + ':' + artifact
    return wire_receipt(ref, operation, {'task': {'id': effect, 'status': {'state': 'COMPLETED'}}}, effect)


def waffo(ref, operation, expected, payment):
    """Expected values come from an authenticated, saved mapping to this physical attempt.

    A subscription's external order reference alone is never an exact payment binding.
    """
    if not isinstance(expected, dict) or not isinstance(payment, dict):
        return None
    snapshot = payment.get('snapshotAmountDetails')
    if not isinstance(snapshot, dict):
        return None
    total = amount(expected.get('total'))
    period = expected.get('periodNumber')
    if (not identifier(expected.get('id')) or not identifier(expected.get('orderId')) or
            not identifier(expected.get('orderMerchantExternalId')) or
            not identifier(expected.get('currency')) or type(period) is not int or period < 0 or
            total is None or payment.get('id') != expected['id'] or
            payment.get('orderId') != expected['orderId'] or
            payment.get('orderMerchantExternalId') != expected['orderMerchantExternalId'] or
            type(payment.get('periodNumber')) is not int or payment['periodNumber'] != period or
            snapshot.get('currency') != expected['currency'] or amount(snapshot.get('total')) != total or
            payment.get('status') != 'succeeded' or payment.get('refundStatus') != 'none'):
        return None
    return completed(ref, operation, 'waffo', expected['id'])


def stripe(ref, operation, expected, intent):
    """PaymentIntent status, amount and the specific successful charge. Refunds are separate."""
    if not isinstance(expected, dict) or not isinstance(intent, dict):
        return None
    received = expected.get('amount_received')
    if (not identifier(expected.get('id')) or not identifier(expected.get('currency')) or
            type(expected.get('livemode')) is not bool or type(received) is not int or received < 0 or
            intent.get('id') != expected['id'] or intent.get('livemode') is not expected['livemode'] or
            intent.get('currency') != expected['currency'] or type(intent.get('amount_received')) is not int or
            intent['amount_received'] != received or intent.get('status') != 'succeeded' or
            not identifier(intent.get('latest_charge'))):
        return None
    return completed(ref, operation, 'stripe', intent['latest_charge'])


def resend(ref, operation, expected, email):
    """Only delivered status is confirmed mail-server delivery for this saved email ID."""
    if not isinstance(expected, dict) or not isinstance(email, dict):
        return None
    if (not identifier(expected.get('id')) or email.get('id') != expected['id'] or
            email.get('last_event') != 'delivered'):
        return None
    return completed(ref, operation, 'resend', expected['id'])


def attach_effect(app_receipt, provider_receipt):
    """Attach verified effect identity while preserving the app's original A2A result."""
    require(app_receipt['key'] == provider_receipt['key'] and
            binding(app_receipt) == binding(provider_receipt) and
            app_receipt['operationId'] == provider_receipt['operationId'] and
            identifier(provider_receipt['effectId']) and
            app_receipt['effectId'] in (None, provider_receipt['effectId']),
            'provider and app evidence must bind the same attempt')
    return wire_receipt(app_receipt, app_receipt['operationId'], app_receipt['event'],
                        provider_receipt['effectId'])
