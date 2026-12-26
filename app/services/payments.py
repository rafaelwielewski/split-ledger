from django.db import transaction

from app.models import OutboxEvent, Payment, Recipient, Share
from app.services import ledger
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
    Share.objects.bulk_create(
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
        payment=payment,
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
    return {
        'payment_id': f'pmt_{payment.id}',
        'status': payment.status,
        'gross_amount': str(calc.gross_amount),
        'platform_fee_amount': str(calc.fee_amount),
        'net_amount': str(calc.net_amount),
        'receivables': receivables,
        'outbox_event': {'type': event.type, 'status': event.status},
    }
