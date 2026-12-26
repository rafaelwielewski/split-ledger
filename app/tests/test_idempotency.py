from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection
from rest_framework.test import APIClient

from app.models import IdempotencyRecord, LedgerEntry, OutboxEvent, Payment, Recipient
from app.services.fees import load_fees

PAYMENTS_URL = '/api/v1/payments'


def sell(api_client, payload, key):
    return api_client.post(PAYMENTS_URL, payload, format='json', headers={'Idempotency-Key': key})


@pytest.mark.django_db
def test_repeated_request_replays_the_original_response(api_client, card_payload):
    first = sell(api_client, card_payload, 'sale-1')
    second = sell(api_client, card_payload, 'sale-1')
    assert second.json() == first.json()
    assert (second.status_code, second.headers['Idempotent-Replayed']) == (201, 'true')
    assert 'Idempotent-Replayed' not in first.headers
    assert Payment.objects.count() == 1


@pytest.mark.django_db
def test_same_key_for_something_else_conflicts(api_client, card_payload):
    sell(api_client, card_payload, 'k')
    assert sell(api_client, {**card_payload, 'amount': '1.00'}, 'k').status_code == 409
    assert Payment.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize('key', ['', ' ', 'x' * 256])
def test_missing_or_invalid_key_is_refused(api_client, card_payload, key):
    assert sell(api_client, card_payload, key).status_code == 400


@pytest.fixture
def card_limit(tmp_path, settings):
    original = settings.FEES_FILE.read_text()

    def change(installments):
        settings.FEES_FILE = tmp_path / 'fees.toml'
        settings.FEES_FILE.write_text(original.replace('= 12', f'= {installments}'))
        load_fees.cache_clear()

    yield change
    load_fees.cache_clear()


@pytest.mark.django_db
def test_refused_request_does_not_burn_the_key(api_client, card_payload, card_limit):
    # Given a 3x sale refused because the limit is 2
    card_limit(2)
    assert sell(api_client, card_payload, 'retry').status_code == 422
    # When the limit allows it, then the same key works
    card_limit(3)
    assert sell(api_client, card_payload, 'retry').status_code == 201


@pytest.mark.django_db
def test_retry_replays_even_if_the_installment_limit_dropped(api_client, card_payload, card_limit):
    # Given a 3x sale whose response the client never got
    sold = sell(api_client, card_payload, 'lost').json()
    # When the limit drops before the client tries again
    card_limit(2)
    # Then the client still learns that the sale happened
    assert sell(api_client, card_payload, 'lost').json() == sold


@pytest.mark.django_db
def test_failure_halfway_leaves_nothing_behind(api_client, card_payload, monkeypatch):
    def explode(**kwargs):
        raise RuntimeError('crash')

    monkeypatch.setattr(OutboxEvent.objects, 'create', explode)
    with pytest.raises(RuntimeError):
        sell(api_client, card_payload, 'crash')
    for model in (Payment, Recipient, LedgerEntry, IdempotencyRecord):
        assert model.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_double_click_charges_once(api_client, card_payload):
    def click(_):
        try:
            return sell(api_client, card_payload, 'double-click')
        finally:
            connection.close()

    # When the same request arrives 12 times together
    with ThreadPoolExecutor(12) as pool:
        responses = list(pool.map(click, range(12)))
    # Then there is one sale, and everyone gets the same answer
    assert {response.status_code for response in responses} == {201}
    assert len({response.json()['payment_id'] for response in responses}) == 1
    assert Payment.objects.count() == 1


@pytest.mark.parametrize(
    'body',
    ['{', '[]', '[' * 1_500 + ']' * 1_500, '{"currency": "\\ud800"}', '{"installments": 1e999}'],
)
def test_hostile_json_is_a_client_error(body):
    response = APIClient().post('/api/v1/checkout/quote', body, content_type='application/json')
    assert response.status_code == 400
