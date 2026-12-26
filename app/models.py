import uuid

from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Recipient(models.Model):
    """Exists so that payouts of one recipient have a row to lock. The balance lives in the ledger."""

    id = models.CharField(primary_key=True, max_length=100)

    class Meta:
        db_table = 'recipients'


class Payment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    gross_amount = models.DecimalField(max_digits=12, decimal_places=2)
    platform_fee_amount = models.DecimalField(max_digits=12, decimal_places=2)
    net_amount = models.DecimalField(max_digits=12, decimal_places=2)
    refunded_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    refunded_fee_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment_method = models.CharField(max_length=20)
    installments = models.PositiveSmallIntegerField(default=1)
    currency = models.CharField(max_length=3, default='BRL')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'payments'
        constraints = [
            models.CheckConstraint(
                name='payment_refund_within_gross',
                condition=Q(refunded_amount__gte=0, refunded_amount__lte=F('gross_amount')),
            ),
            models.CheckConstraint(
                name='payment_refund_within_fee',
                condition=Q(refunded_fee_amount__gte=0, refunded_fee_amount__lte=F('platform_fee_amount')),
            ),
        ]

    @property
    def status(self) -> str:
        if self.refunded_amount == 0:
            return 'captured'
        return 'refunded' if self.refunded_amount == self.gross_amount else 'partially_refunded'


class Share(models.Model):
    """What one recipient got from one payment, and how much of it was already given back."""

    # The unique constraint below already indexes `payment`, and nothing looks shares up by recipient.
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name='shares', db_index=False)
    recipient = models.ForeignKey(Recipient, on_delete=models.PROTECT, related_name='+', db_index=False)
    position = models.PositiveSmallIntegerField()
    role = models.CharField(max_length=50)
    percent = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    refunded_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        db_table = 'shares'
        ordering = ['position']
        constraints = [
            models.UniqueConstraint(name='share_once_per_recipient', fields=['payment', 'recipient']),
            models.CheckConstraint(
                name='share_refund_within_amount',
                condition=Q(refunded_amount__gte=0, refunded_amount__lte=F('amount')),
            ),
        ]


class LedgerEntry(models.Model):
    """Append-only double entry. Migration 0002 makes PostgreSQL enforce both properties."""

    operation_id = models.UUIDField(db_index=True)
    kind = models.CharField(max_length=20)
    account = models.CharField(max_length=120)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ledger_entries'
        indexes = [models.Index(name='ledger_account', fields=['account'])]


class IdempotencyRecord(models.Model):
    key = models.CharField(primary_key=True, max_length=255)
    request_hash = models.CharField(max_length=64)
    response_body = models.JSONField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'idempotency_records'


class OutboxEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    type = models.CharField(max_length=50)
    payload = models.JSONField()
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    published_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'outbox_events'
        indexes = [
            models.Index(name='outbox_pending', fields=['next_attempt_at'], condition=Q(published_at__isnull=True))
        ]
