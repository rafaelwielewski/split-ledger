import uuid

from django.db import models


class Recipient(models.Model):
    """Who can receive money. The balance lives in the ledger."""

    id = models.CharField(primary_key=True, max_length=100)

    class Meta:
        db_table = 'recipients'


class Payment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    status = models.CharField(max_length=20, default='captured')
    gross_amount = models.DecimalField(max_digits=12, decimal_places=2)
    platform_fee_amount = models.DecimalField(max_digits=12, decimal_places=2)
    net_amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(max_length=20)
    installments = models.PositiveSmallIntegerField(default=1)
    currency = models.CharField(max_length=3, default='BRL')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'payments'


class Share(models.Model):
    """What one recipient got from one payment."""

    # The unique constraint below already indexes `payment`, and nothing looks shares up by recipient.
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name='shares', db_index=False)
    recipient = models.ForeignKey(Recipient, on_delete=models.PROTECT, related_name='+', db_index=False)
    position = models.PositiveSmallIntegerField()
    role = models.CharField(max_length=50)
    percent = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        db_table = 'shares'
        ordering = ['position']
        constraints = [models.UniqueConstraint(name='share_once_per_recipient', fields=['payment', 'recipient'])]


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
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name='outbox_events')
    type = models.CharField(max_length=50)
    payload = models.JSONField()
    status = models.CharField(max_length=20, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'outbox_events'
