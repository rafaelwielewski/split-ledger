import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import Sum
from rest_framework.test import APIClient

from app.models import LedgerEntry, Payment, Recipient, Share
from app.services import ledger

PAYMENTS_URL = '/api/v1/payments'


def balance(api_client, recipient_id):
    return api_client.get(f'/api/v1/recipients/{recipient_id}/balance').json()['balance']


@pytest.mark.django_db
def test_sale_moves_money_that_sums_to_zero(api_client, card_payload):
    # Given a 297.00 sale with a 16.04 fee, split 70/30
    api_client.post(PAYMENTS_URL, card_payload, format='json')
    # Then everything that came in has a destination
    entries = dict(LedgerEntry.objects.values_list('account', 'amount'))
    assert entries == {
        'cash': Decimal('297.00'),
        'platform_fees': Decimal('-16.04'),
        'recipient:producer_1': Decimal('-196.67'),
        'recipient:affiliate_9': Decimal('-84.29'),
    }
    assert sum(entries.values()) == 0


@pytest.mark.django_db
def test_balance_adds_up_across_sales(api_client, card_payload):
    for _ in range(2):
        api_client.post(PAYMENTS_URL, card_payload, format='json')
    assert balance(api_client, 'producer_1') == '393.34'
    assert api_client.get('/api/v1/recipients/ghost/balance').status_code == 404


@pytest.mark.django_db
def test_database_refuses_an_operation_that_does_not_sum_to_zero():
    with pytest.raises(IntegrityError, match='does not sum to zero'), transaction.atomic():
        ledger.post(uuid.uuid4(), 'payment', {ledger.CASH: Decimal('1.00')})
        connection.cursor().execute('SET CONSTRAINTS ALL IMMEDIATE')


@pytest.mark.django_db
@pytest.mark.parametrize('statement', ['UPDATE ledger_entries SET amount = 0', 'DELETE FROM ledger_entries'])
def test_database_refuses_to_rewrite_history(api_client, card_payload, statement):
    api_client.post(PAYMENTS_URL, card_payload, format='json')
    with pytest.raises(IntegrityError, match='append-only'), transaction.atomic():
        connection.cursor().execute(statement)


@pytest.mark.django_db
def test_database_refuses_the_same_recipient_twice(api_client, card_payload):
    api_client.post(PAYMENTS_URL, card_payload, format='json')
    with pytest.raises(IntegrityError), transaction.atomic():
        Share.objects.update(recipient_id='producer_1')


@pytest.mark.django_db
@pytest.mark.parametrize(
    'splits',
    [
        [{'recipient_id': 'a', 'role': 'producer', 'percent': 50}] * 2,
        [{'recipient_id': 'a b', 'role': 'producer', 'percent': 100}],
    ],
)
def test_repeated_or_malformed_recipient_is_refused(api_client, card_payload, splits):
    response = api_client.post(PAYMENTS_URL, {**card_payload, 'splits': splits}, format='json')
    assert response.status_code == 400
    assert Payment.objects.count() == 0


@pytest.mark.django_db
def test_too_long_idempotency_key_is_refused(api_client, card_payload):
    response = api_client.post(PAYMENTS_URL, card_payload, format='json', headers={'Idempotency-Key': 'x' * 256})
    assert response.status_code == 400


@pytest.mark.django_db
def test_unknown_host_is_refused(api_client):
    assert api_client.get('/api/v1/recipients/a/balance', headers={'Host': 'evil.example'}).status_code == 400


@pytest.mark.django_db(transaction=True)
def test_sales_creating_the_same_recipients_do_not_deadlock(card_payload):
    payload = {
        **card_payload,
        'splits': [{'recipient_id': name, 'role': 'producer', 'percent': 50} for name in ('b', 'a')],
    }
    with ThreadPoolExecutor(1) as pool:
        with transaction.atomic():
            # Given a transaction that has already created `a`
            Recipient.objects.create(id='a')
            # When a sale listing `b` before `a` gets stuck behind it
            sale = pool.submit(sell_in_own_connection, payload)
            wait_until_someone_is_blocked()
            # Then the sale holds nothing this transaction still needs
            Recipient.objects.create(id='b')
        assert sale.result(timeout=10) == 201

    totals = LedgerEntry.objects.values('operation_id').annotate(total=Sum('amount'))
    assert [row['total'] for row in totals] == [0]


def sell_in_own_connection(payload):
    try:
        return APIClient().post(PAYMENTS_URL, payload, format='json').status_code
    finally:
        connection.close()


def wait_until_someone_is_blocked():
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute('SELECT count(*) FROM pg_locks WHERE NOT granted')
            if cursor.fetchone()[0]:
                return
        time.sleep(0.01)
    raise AssertionError('Nobody got blocked.')
