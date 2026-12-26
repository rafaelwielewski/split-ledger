from decimal import Decimal

import pytest
from django.apps import apps
from django.core.exceptions import ImproperlyConfigured

from app.models import Payment
from app.services.fees import load_fees

VALID = """
[pix]
rate = "0"
extra_per_installment = "0"
max_installments = 1
[card]
rate = "{rate}"
extra_per_installment = "0.01"
max_installments = 12
"""


@pytest.fixture
def fees_file(tmp_path, settings):
    settings.FEES_FILE = tmp_path / 'fees.toml'
    load_fees.cache_clear()
    yield settings.FEES_FILE
    load_fees.cache_clear()


def test_rate_grows_with_installments(fees_file):
    fees_file.write_text(VALID.format(rate='0.03'))
    assert load_fees()['card'].rate_for(1) == Decimal('0.03')
    assert load_fees()['card'].rate_for(12) == Decimal('0.14')


@pytest.mark.parametrize('rate', ['-0.01', '0.95', 'NaN', 'abc', '0.00001'])
def test_invalid_rate_is_refused(fees_file, rate):
    fees_file.write_text(VALID.format(rate=rate))
    with pytest.raises(ImproperlyConfigured):
        load_fees()


@pytest.mark.parametrize(
    'content',
    [
        '',
        'not toml',
        VALID.format(rate='0.03').replace('= 12', '= 0'),
        VALID.format(rate='0.03').replace('= 12', '= 2.9'),
    ],
)
def test_broken_file_is_refused(fees_file, content):
    fees_file.write_text(content)
    with pytest.raises(ImproperlyConfigured):
        load_fees()


def test_broken_file_stops_the_application_from_starting(fees_file):
    fees_file.write_text('')
    with pytest.raises(ImproperlyConfigured):
        apps.get_app_config('app').ready()


@pytest.mark.django_db
def test_changing_fees_does_not_change_past_sales(api_client, card_payload, fees_file):
    # Given a sale charged at 3% plus two extra installments
    fees_file.write_text(VALID.format(rate='0.03'))
    sale = api_client.post('/api/v1/payments', card_payload, format='json').json()
    # When the base fee goes up to 10%
    fees_file.write_text(VALID.format(rate='0.10'))
    load_fees.cache_clear()
    # Then only new sales pay it
    assert api_client.post('/api/v1/payments', card_payload, format='json').json()['platform_fee_amount'] == '35.64'
    assert str(Payment.objects.get(id=sale['payment_id'].removeprefix('pmt_')).platform_fee_amount) == '14.85'
