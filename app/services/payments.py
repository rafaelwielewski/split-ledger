import uuid

from django.db import transaction

from app.models import OutboxEvent, Payment, Recipient, Share
from app.services import ledger
from app.services.errors import NotFound
from app.services.split_calculator import calculate_payment


@transaction.atomic
def capture_payment(data: dict) -> dict:
    calc = calculate_payment(data['amount'], data['payment_method'], data['installments'], data['splits'])
    payment = Payment.objects.create(
        gross_amount=calc.gross_amount,
        platform_fee_amount=calc.fee_amount,
        net_amount=calc.net_amount,
        payment_method=data['payment_method'],
        installments=data['installments'],
        currency=data['currency'],
    )

    # Sorted so that two sales creating the same recipients cannot deadlock.
    recipient_ids = sorted(r.recipient_id for r in calc.receivables)
    Recipient.objects.bulk_create([Recipient(id=id_) for id_ in recipient_ids], ignore_conflicts=True)
    shares = Share.objects.bulk_create(
        Share(
            payment=payment,
            recipient_id=r.recipient_id,
            position=position,
            role=r.role,
            percent=split['percent'],
            amount=r.amount,
        )
        for position, (r, split) in enumerate(zip(calc.receivables, data['splits'], strict=True))
    )

    ledger.post(
        payment.id,
        'payment',
        {
            ledger.CASH: calc.gross_amount,
            ledger.PLATFORM_FEES: -calc.fee_amount,
            **{ledger.recipient_account(r.recipient_id): -r.amount for r in calc.receivables},
        },
    )

    receivables = [{'recipient_id': r.recipient_id, 'role': r.role, 'amount': str(r.amount)} for r in calc.receivables]
    event = OutboxEvent.objects.create(
        type='payment_captured',
        payload={
            'payment_id': str(payment.id),
            'gross_amount': str(calc.gross_amount),
            'net_amount': str(calc.net_amount),
            'payment_method': data['payment_method'],
            'installments': data['installments'],
            'receivables': receivables,
        },
    )
    return describe(payment, shares) | {'outbox_event': {'type': event.type, 'status': event.status}}


def get_payment(payment_id: uuid.UUID) -> dict:
    # One query, so a refund committed in between cannot show a new share next to an old total.
    shares = list(Share.objects.filter(payment_id=payment_id).select_related('payment'))
    if not shares:
        raise NotFound('Payment not found.')
    return describe(shares[0].payment, shares)


def describe(payment: Payment, shares: list[Share]) -> dict:
    return {
        'payment_id': str(payment.id),
        'status': payment.status,
        'gross_amount': str(payment.gross_amount),
        'platform_fee_amount': str(payment.platform_fee_amount),
        'net_amount': str(payment.net_amount),
        'refunded_amount': f'{payment.refunded_amount:.2f}',
        'receivables': [
            {
                'recipient_id': share.recipient_id,
                'role': share.role,
                'amount': str(share.amount),
                'refunded_amount': f'{share.refunded_amount:.2f}',
            }
            for share in shares
        ],
    }
