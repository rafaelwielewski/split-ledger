from collections.abc import Callable

from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from app.api.serializers import IdempotencyKeySerializer, PaymentInputSerializer
from app.models import Recipient
from app.services import ledger
from app.services.idempotency import run_once
from app.services.payments import capture_payment
from app.services.split_calculator import calculate_payment


def idempotent(request, data: dict, action: Callable[[], dict]) -> Response:
    serializer = IdempotencyKeySerializer(data={'idempotency_key': request.headers.get('Idempotency-Key', '')})
    serializer.is_valid(raise_exception=True)

    key = serializer.validated_data['idempotency_key']
    body, replayed = run_once(key, {'path': request.path, 'data': data}, action)
    return Response(body, status=201, headers={'Idempotent-Replayed': 'true'} if replayed else None)


class PaymentView(APIView):
    def post(self, request):
        serializer = PaymentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        return idempotent(request, data, lambda: capture_payment(data))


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
