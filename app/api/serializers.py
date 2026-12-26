from decimal import Decimal

from rest_framework import serializers

from app.services.fees import METHODS


class AmountSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))


class SplitSerializer(serializers.Serializer):
    recipient_id = serializers.RegexField(r'^[A-Za-z0-9_-]+\Z', max_length=100)
    role = serializers.CharField(max_length=50)
    percent = serializers.IntegerField(min_value=1, max_value=100)


class PaymentInputSerializer(AmountSerializer):
    currency = serializers.ChoiceField(choices=['BRL'])
    payment_method = serializers.ChoiceField(choices=METHODS)
    installments = serializers.IntegerField(min_value=1, default=1)
    splits = SplitSerializer(many=True)

    def validate(self, data):
        splits = data['splits']

        if not (1 <= len(splits) <= 5):
            raise serializers.ValidationError({'splits': 'Must have between 1 and 5 recipients.'})

        total_percent = sum(s['percent'] for s in splits)
        if total_percent != 100:
            raise serializers.ValidationError({'splits': f'Percent must sum to 100, got {total_percent}.'})

        if len({s['recipient_id'] for s in splits}) != len(splits):
            raise serializers.ValidationError({'splits': 'Each recipient can appear only once.'})

        return data


class IdempotencyKeySerializer(serializers.Serializer):
    idempotency_key = serializers.CharField(max_length=255)
