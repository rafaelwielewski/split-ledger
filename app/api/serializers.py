from decimal import Decimal

from rest_framework import serializers

from app.services.fees import METHODS, load_fees


class SplitSerializer(serializers.Serializer):
    recipient_id = serializers.RegexField(r'^[A-Za-z0-9_-]+\Z', max_length=100)
    role = serializers.CharField(max_length=50)
    percent = serializers.IntegerField(min_value=1, max_value=100)


class PaymentInputSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))
    currency = serializers.ChoiceField(choices=['BRL'])
    payment_method = serializers.ChoiceField(choices=METHODS)
    installments = serializers.IntegerField(min_value=1, default=1)
    splits = SplitSerializer(many=True)

    def validate(self, data):
        method = data['payment_method']
        installments = data.get('installments', 1)
        splits = data['splits']

        limit = load_fees()[method].max_installments
        if installments > limit:
            raise serializers.ValidationError({'installments': f'{method} allows up to {limit}.'})

        if not (1 <= len(splits) <= 5):
            raise serializers.ValidationError({'splits': 'Must have between 1 and 5 recipients.'})

        total_percent = sum(s['percent'] for s in splits)
        if total_percent != 100:
            raise serializers.ValidationError({'splits': f'Percent must sum to 100, got {total_percent}.'})

        if len({s['recipient_id'] for s in splits}) != len(splits):
            raise serializers.ValidationError({'splits': 'Each recipient can appear only once.'})

        return data
