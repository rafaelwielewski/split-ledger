"""Real threads and real commits on PostgreSQL. Each test fails if the matching lock is removed."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from django.db import connection, transaction
from django.db.models import Sum

from app.models import LedgerEntry
from app.services.payouts import pay_out

pytestmark = pytest.mark.django_db(transaction=True)

THREADS = 12
SELLER = [{'recipient_id': 'bakery', 'role': 'seller', 'percent': 100}]


def assert_ledger_balances():
    unbalanced = LedgerEntry.objects.values('operation_id').annotate(total=Sum('amount')).exclude(total=0)
    assert not unbalanced.exists()


def test_simultaneous_refunds_never_exceed_the_sale(api, at_once):
    # Given a 100.00 sale
    payment_id = api.sell('100.00').json()['payment_id']
    # When 12 refunds of 30.00 arrive together
    statuses = at_once(lambda _: api.refund(payment_id, '30.00').status_code, THREADS)
    # Then only 3 fit
    assert Counter(statuses) == {201: 3, 422: 9}
    assert api.get(f'payments/{payment_id}').json()['refunded_amount'] == '90.00'
    assert_ledger_balances()


def test_simultaneous_payouts_never_exceed_the_balance(api, at_once):
    api.sell('100.00', splits=SELLER)  # 96.80 after the fee
    statuses = at_once(lambda _: api.pay_out('bakery', '40.00').status_code, THREADS)
    assert Counter(statuses) == {201: 2, 422: 10}
    assert api.balance('bakery') == '16.80'
    assert_ledger_balances()


def test_a_sale_does_not_wait_for_a_payout_in_progress(api):
    api.sell(splits=SELLER)
    with ThreadPoolExecutor(1) as pool, transaction.atomic():
        pay_out('bakery', Decimal('10.00'))  # not committed yet
        sale = pool.submit(in_own_connection, lambda: api.sell(splits=SELLER).status_code)
        assert sale.result(timeout=5) == 201


def in_own_connection(call):
    try:
        return call()
    finally:
        connection.close()
