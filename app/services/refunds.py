import uuid
from decimal import Decimal

from django.db import transaction

from app.models import OutboxEvent, Payment
from app.services import ledger
from app.services.allocation import allocate
from app.services.errors import BusinessError, NotFound


@transaction.atomic
def refund_payment(payment_id: uuid.UUID, amount: Decimal) -> dict:
    # The lock makes refunds of the same payment run one at a time.
    payment = Payment.objects.select_for_update().filter(id=payment_id).first()
    if payment is None:
        raise NotFound('Payment not found.')

    refundable = payment.gross_amount - payment.refunded_amount
    if amount > refundable:
        raise BusinessError(f'Only {refundable} can still be refunded.')

    # Weighing by what is left, not by the original percent, is what makes the cents close: nobody returns more
    # than they still hold, and refunding the rest takes everyone to exactly zero.
    shares = list(payment.shares.all())
    fee_left = payment.platform_fee_amount - payment.refunded_fee_amount
    fee_part, *share_parts = allocate(amount, [fee_left, *(share.amount - share.refunded_amount for share in shares)])

    payment.refunded_amount += amount
    payment.refunded_fee_amount += fee_part
    payment.save(update_fields=['refunded_amount', 'refunded_fee_amount'])
    for share, part in zip(shares, share_parts, strict=True):
        share.refunded_amount += part
        share.save(update_fields=['refunded_amount'])

    refund_id = uuid.uuid4()
    ledger.post(
        refund_id,
        'refund',
        {
            ledger.CASH: -amount,
            ledger.PLATFORM_FEES: fee_part,
            **{
                ledger.recipient_account(share.recipient_id): part
                for share, part in zip(shares, share_parts, strict=True)
            },
        },
    )
    body = {
        'refund_id': str(refund_id),
        'payment_id': str(payment.id),
        'payment_status': payment.status,
        'amount': str(amount),
        'fee_returned': str(fee_part),
        'taken_from': [
            {'recipient_id': share.recipient_id, 'amount': str(part)}
            for share, part in zip(shares, share_parts, strict=True)
        ],
    }
    OutboxEvent.objects.create(type='payment_refunded', payload=body)
    return body
