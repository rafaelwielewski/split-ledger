import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection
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


SPLITS = [
    {'recipient_id': 'bakery', 'role': 'seller', 'percent': 80},
    {'recipient_id': 'courier', 'role': 'delivery', 'percent': 20},
]


class Api:
    """Shortcuts for the stories that mix sales, refunds and payouts."""

    def post(self, path, data, key=None):
        headers = {'Idempotency-Key': key} if key else None
        return Client().post(f'/api/v1/{path}', data, format='json', headers=headers)

    def get(self, path):
        return APIClient().get(f'/api/v1/{path}')

    def sell(self, amount='100.00', splits=SPLITS, method='card', installments=1, key=None):
        data = {
            'amount': amount,
            'currency': 'BRL',
            'payment_method': method,
            'installments': installments,
            'splits': splits,
        }
        return self.post('payments', data, key)

    def refund(self, payment_id, amount, key=None):
        return self.post(f'payments/{payment_id}/refunds', {'amount': amount}, key)

    def pay_out(self, recipient_id, amount, key=None):
        return self.post(f'recipients/{recipient_id}/payouts', {'amount': amount}, key)

    def balance(self, recipient_id):
        return self.get(f'recipients/{recipient_id}/balance').json()['balance']


@pytest.fixture
def api():
    return Api()


@pytest.fixture
def at_once():
    """Run the same call from many threads, each with its own database connection."""

    def run(call, times):
        def isolated(index):
            try:
                return call(index)
            finally:
                connection.close()

        with ThreadPoolExecutor(times) as pool:
            return list(pool.map(isolated, range(times)))

    return run
