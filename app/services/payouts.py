import uuid
from decimal import Decimal

from django.db import transaction

from app.models import OutboxEvent, Recipient
from app.services import ledger
from app.services.errors import BusinessError, NotFound


@transaction.atomic
def pay_out(recipient_id: str, amount: Decimal) -> dict:
    # Payouts of one recipient run one at a time. `no_key` still lets sales reference the recipient meanwhile.
    if not Recipient.objects.select_for_update(no_key=True).filter(id=recipient_id).exists():
        raise NotFound('Recipient not found.')

    balance = ledger.recipient_balance(recipient_id)
    if amount > balance:
        raise BusinessError(f'Available balance is {balance}.')

    payout_id = uuid.uuid4()
    ledger.post(payout_id, 'payout', {ledger.recipient_account(recipient_id): amount, ledger.CASH: -amount})
    body = {
        'payout_id': str(payout_id),
        'recipient_id': recipient_id,
        'amount': str(amount),
        'balance_after': str(balance - amount),
    }
    OutboxEvent.objects.create(type='recipient_paid_out', payload=body)
    return body


def get_balance(recipient_id: str) -> dict:
    if not Recipient.objects.filter(id=recipient_id).exists():
        raise NotFound('Recipient not found.')
    balance = ledger.recipient_balance(recipient_id)
    zero = Decimal('0.00')
    return {
        'recipient_id': recipient_id,
        'balance': str(balance),
        'available': str(max(balance, zero)),
        'debt': str(max(-balance, zero)),
    }
