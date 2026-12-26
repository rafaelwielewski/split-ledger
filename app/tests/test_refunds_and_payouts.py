import uuid
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from app.models import LedgerEntry, OutboxEvent, Payment, Share
from app.services import ledger

pytestmark = pytest.mark.django_db


def one(recipient_id):
    return [{'recipient_id': recipient_id, 'role': 'seller', 'percent': 100}]


def test_partial_refund_takes_a_proportional_part_from_everyone(api):
    payment_id = api.sell('100.00').json()['payment_id']  # fee 3.20, bakery 77.44, courier 19.36
    body = api.refund(payment_id, '50.00').json()
    assert body['fee_returned'] == '1.60'
    assert [part['amount'] for part in body['taken_from']] == ['38.72', '9.68']
    assert body['payment_status'] == 'partially_refunded'


@pytest.mark.parametrize('step', ['0.01', '0.07', '3.33'])
def test_refunding_bit_by_bit_ends_at_exactly_zero(api, step):
    # Given a sale whose cents do not divide evenly
    thirds = [{'recipient_id': f'r{i}', 'role': 'seller', 'percent': p} for i, p in enumerate([33, 33, 34])]
    payment_id = api.sell('10.01' if step != '0.01' else '0.37', splits=thirds).json()['payment_id']
    left = Payment.objects.get().gross_amount
    # When it is refunded in small steps
    while left:
        amount = min(left, Decimal(step))
        assert api.refund(payment_id, str(amount)).status_code == 201
        left -= amount
    # Then nobody keeps or owes a cent, the platform included
    assert api.get(f'payments/{payment_id}').json()['status'] == 'refunded'
    assert [api.balance(f'r{i}') for i in range(3)] == ['0.00'] * 3
    fees = LedgerEntry.objects.filter(account=ledger.PLATFORM_FEES)
    assert sum(entry.amount for entry in fees) == 0
    assert api.refund(payment_id, '0.01').status_code == 422


def test_refund_after_payout_becomes_debt_that_later_sales_repay(api):
    # Given a bakery that already withdrew everything
    payment_id = api.sell('100.00', splits=one('bakery')).json()['payment_id']
    assert api.pay_out('bakery', '96.80').status_code == 201
    # When the customer gets half back
    assert api.refund(payment_id, '50.00').status_code == 201
    # Then the bakery owes its part and cannot withdraw
    body = api.get('recipients/bakery/balance').json()
    assert (body['balance'], body['available'], body['debt']) == ('-48.40', '0.00', '48.40')
    assert api.pay_out('bakery', '0.01').status_code == 422
    # And the next sale repays it first
    api.sell('100.00', splits=one('bakery'))
    assert api.balance('bakery') == '48.40'


def test_payout_above_balance_is_refused(api):
    api.sell('100.00', splits=one('bakery'))
    assert api.pay_out('bakery', '96.81').status_code == 422
    assert api.balance('bakery') == '96.80'


def test_same_key_and_amount_on_another_payment_conflicts(api):
    # A silent replay here would leave the second customer without the refund
    first, second = (api.sell().json()['payment_id'] for _ in range(2))
    assert api.refund(first, '10.00', key='k').status_code == 201
    assert api.refund(second, '10.00', key='k').status_code == 409


def test_every_operation_emits_one_event(api):
    payment_id = api.sell().json()['payment_id']
    api.refund(payment_id, '10.00')
    api.pay_out('bakery', '10.00')
    types = OutboxEvent.objects.order_by('created_at').values_list('type', flat=True)
    assert list(types) == ['payment_captured', 'payment_refunded', 'recipient_paid_out']


@pytest.mark.parametrize(
    ('model', 'change'),
    [
        (Payment, {'refunded_amount': 101}),
        (Payment, {'refunded_fee_amount': 4}),
        (Share, {'refunded_amount': 78}),
        (Share, {'recipient_id': 'courier'}),
    ],
)
def test_database_refuses_impossible_refunds_and_repeated_recipients(api, model, change):
    api.sell('100.00')
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.update(**change)


def test_payment_and_shares_are_read_together(api, django_assert_num_queries):
    payment_id = api.sell().json()['payment_id']
    with django_assert_num_queries(1):
        api.get(f'payments/{payment_id}')


def test_malformed_id_is_a_json_404(api):
    response = api.get('payments/abc')
    assert (response.status_code, response.json()) == (404, {'detail': 'Not found.'})


def test_unknown_ids_are_not_found(api):
    missing = uuid.uuid4()
    assert api.get(f'payments/{missing}').status_code == 404
    assert api.refund(missing, '1.00').status_code == 404
    assert api.get('recipients/ghost/balance').status_code == 404
    assert api.pay_out('ghost', '1.00').status_code == 404
