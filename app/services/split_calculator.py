from dataclasses import dataclass
from decimal import Decimal

from app.services.allocation import allocate
from app.services.errors import BusinessError
from app.services.fees import fee_amount, load_fees


@dataclass
class Receivable:
    recipient_id: str
    role: str
    amount: Decimal


@dataclass
class PaymentCalculation:
    gross_amount: Decimal
    fee_amount: Decimal
    net_amount: Decimal
    receivables: list[Receivable]


def calculate_payment(
    amount: Decimal,
    payment_method: str,
    installments: int,
    splits: list[dict],
) -> PaymentCalculation:
    method = load_fees()[payment_method]
    # Checked here and not with the input: if the limit drops, a retry must still replay the sale it made.
    if installments > method.max_installments:
        raise BusinessError(f'{payment_method} allows up to {method.max_installments} installments.')

    fee = fee_amount(amount, method.rate_for(installments))
    net_amount = amount - fee
    parts = allocate(net_amount, [split['percent'] for split in splits])

    return PaymentCalculation(
        gross_amount=amount,
        fee_amount=fee,
        net_amount=net_amount,
        receivables=[
            Receivable(recipient_id=split['recipient_id'], role=split['role'], amount=part)
            for split, part in zip(splits, parts, strict=True)
        ],
    )
