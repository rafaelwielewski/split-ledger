import tomllib
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import cache

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from app.services.allocation import CENT

METHODS = ('pix', 'card')


@dataclass(frozen=True)
class Fee:
    rate: Decimal
    extra_per_installment: Decimal
    max_installments: int

    def rate_for(self, installments: int) -> Decimal:
        return self.rate + self.extra_per_installment * (installments - 1)


@cache
def load_fees() -> dict[str, Fee]:
    try:
        raw = tomllib.loads(settings.FEES_FILE.read_text())
        fees = {
            method: Fee(
                rate=Decimal(raw[method]['rate']),
                extra_per_installment=Decimal(raw[method]['extra_per_installment']),
                max_installments=raw[method]['max_installments'],
            )
            for method in METHODS
        }
        for method, fee in fees.items():
            _validate(method, fee)
    except (OSError, KeyError, TypeError, ValueError, InvalidOperation) as error:
        raise ImproperlyConfigured(f'Invalid fees file {settings.FEES_FILE.name}: {error!r}') from error
    return fees


def _validate(method: str, fee: Fee) -> None:
    if type(fee.max_installments) is not int or fee.max_installments < 1:
        raise ValueError(f'{method}: max_installments must be a whole number from 1')
    for value in (fee.rate, fee.extra_per_installment):
        if not value.is_finite() or value < 0 or value != round(value, 4):
            raise ValueError(f'{method}: rates must be positive with up to 4 decimal places')
    if fee.rate_for(fee.max_installments) >= 1:
        raise ValueError(f'{method}: the fee would take the whole payment')


def fee_amount(gross: Decimal, rate: Decimal) -> Decimal:
    return (gross * rate).quantize(CENT, rounding=ROUND_HALF_UP)
