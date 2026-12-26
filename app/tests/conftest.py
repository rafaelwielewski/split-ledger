import uuid

import pytest
from rest_framework.test import APIClient


class Client(APIClient):
    """Sends a fresh Idempotency-Key unless the test sets one."""

    def post(self, path, data, headers=None, **kwargs):
        headers = {'Idempotency-Key': str(uuid.uuid4()), **(headers or {})}
        return super().post(path, data, headers=headers, **kwargs)


@pytest.fixture
def api_client():
    return Client()


@pytest.fixture
def pix_payload():
    return {
        'amount': '100.00',
        'currency': 'BRL',
        'payment_method': 'pix',
        'splits': [
            {'recipient_id': 'producer_1', 'role': 'producer', 'percent': 100},
        ],
    }


@pytest.fixture
def card_payload():
    return {
        'amount': '297.00',
        'currency': 'BRL',
        'payment_method': 'card',
        'installments': 3,
        'splits': [
            {'recipient_id': 'producer_1', 'role': 'producer', 'percent': 70},
            {'recipient_id': 'affiliate_9', 'role': 'affiliate', 'percent': 30},
        ],
    }
