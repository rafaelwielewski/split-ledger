import uuid
from collections.abc import Mapping
from decimal import Decimal

from django.db.models import Sum

from app.models import LedgerEntry

CASH = 'cash'
PLATFORM_FEES = 'platform_fees'


def recipient_account(recipient_id: str) -> str:
    return f'recipient:{recipient_id}'


def post(operation_id: uuid.UUID, kind: str, movements: Mapping[str, Decimal]) -> None:
    """Record one operation. Cash counts positive; what we owe to someone counts negative, so it sums to zero."""
    LedgerEntry.objects.bulk_create(
        LedgerEntry(operation_id=operation_id, kind=kind, account=account, amount=amount)
        for account, amount in movements.items()
        if amount
    )


def recipient_balance(recipient_id: str) -> Decimal:
    """What the platform owes the recipient. Negative means the recipient owes the platform."""
    total = LedgerEntry.objects.filter(account=recipient_account(recipient_id)).aggregate(total=Sum('amount'))['total']
    return -(total or Decimal('0.00'))
