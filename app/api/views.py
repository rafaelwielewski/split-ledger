import hashlib
import json
from decimal import Decimal

from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from app.api.serializers import PaymentInputSerializer
from app.models import OutboxEvent, Payment, Recipient, Share
from app.services import ledger
from app.services.split_calculator import calculate_payment


class PaymentView(APIView):
    def post(self, request):
        serializer = PaymentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        idempotency_key = request.headers.get('Idempotency-Key')
        if idempotency_key and len(idempotency_key) > 255:
            raise ValidationError({'detail': 'Idempotency-Key allows up to 255 characters.'})
        payload_hash = _hash_payload(data)

        if idempotency_key:
            existing = Payment.objects.filter(idempotency_key=idempotency_key).first()
            if existing:
                if existing.payload_hash == payload_hash:
                    return Response(_build_response(existing), status=status.HTTP_200_OK)
                return Response(
                    {'detail': 'Idempotency key already used with a different payload.'},
                    status=status.HTTP_409_CONFLICT,
                )

        calc = calculate_payment(
            amount=data['amount'],
            payment_method=data['payment_method'],
            installments=data['installments'],
            splits=data['splits'],
        )

        try:
            with transaction.atomic():
                payment = Payment.objects.create(
                    idempotency_key=idempotency_key,
                    payload_hash=payload_hash,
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
                OutboxEvent.objects.create(
                    payment=payment,
                    type='payment_captured',
                    payload={
                        'payment_id': str(payment.id),
                        'gross_amount': str(calc.gross_amount),
                        'net_amount': str(calc.net_amount),
                        'payment_method': data['payment_method'],
                        'installments': data['installments'],
                        'receivables': [
                            {'recipient_id': r.recipient_id, 'role': r.role, 'amount': str(r.amount)}
                            for r in calc.receivables
                        ],
                    },
                    status='pending',
                )
        except IntegrityError:
            # concurrent request with same key hit the unique constraint
            if not idempotency_key:
                raise

            payment = Payment.objects.get(idempotency_key=idempotency_key)
            if payment.payload_hash != payload_hash:
                return Response(
                    {'detail': 'Idempotency key already used with a different payload.'},
                    status=status.HTTP_409_CONFLICT,
                )

            return Response(_build_response(payment), status=status.HTTP_200_OK)

        return Response(_build_response(payment), status=status.HTTP_201_CREATED)


class QuoteView(APIView):
    def post(self, request):
        serializer = PaymentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        calc = calculate_payment(
            amount=data['amount'],
            payment_method=data['payment_method'],
            installments=data['installments'],
            splits=data['splits'],
        )

        return Response(
            {
                'gross_amount': str(calc.gross_amount),
                'platform_fee_amount': str(calc.fee_amount),
                'net_amount': str(calc.net_amount),
                'receivables': [
                    {'recipient_id': r.recipient_id, 'role': r.role, 'amount': str(r.amount)} for r in calc.receivables
                ],
            }
        )


class BalanceView(APIView):
    def get(self, request, recipient_id):
        if not Recipient.objects.filter(id=recipient_id).exists():
            raise NotFound('Recipient not found.')
        return Response({'recipient_id': recipient_id, 'balance': str(ledger.recipient_balance(recipient_id))})


def _hash_payload(validated_data: dict) -> str:
    def serialize(obj):
        if isinstance(obj, Decimal):
            return str(obj.quantize(Decimal('0.01')))
        return str(obj)

    canonical = json.dumps(validated_data, sort_keys=True, ensure_ascii=False, default=serialize)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _build_response(payment: Payment) -> dict:
    outbox = payment.outbox_events.order_by('created_at').first()
    return {
        'payment_id': f'pmt_{payment.id}',
        'status': payment.status,
        'gross_amount': str(payment.gross_amount),
        'platform_fee_amount': str(payment.platform_fee_amount),
        'net_amount': str(payment.net_amount),
        'receivables': [
            {'recipient_id': s.recipient_id, 'role': s.role, 'amount': str(s.amount)} for s in payment.shares.all()
        ],
        'outbox_event': {'type': outbox.type, 'status': outbox.status} if outbox else None,
    }
