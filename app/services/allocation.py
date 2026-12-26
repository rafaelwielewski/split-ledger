from collections.abc import Sequence
from decimal import Decimal

CENT = Decimal('0.01')


def allocate(total: Decimal, weights: Sequence[Decimal | int]) -> list[Decimal]:
    """Split `total` in proportion to `weights` so that the parts add up to exactly `total`.

    Largest remainder method on integer cents: everyone gets the floor of their part, and the cents left over
    go to whoever lost the biggest fraction. Ties go to whoever comes first, so the result is deterministic.
    When `total <= sum(weights)`, no part is ever larger than its own weight. Refunds rely on that.
    """
    cents = int(total * 100)
    units = [int(Decimal(weight) * 100) for weight in weights]
    whole = sum(units)

    parts, remainders = zip(*(divmod(cents * unit, whole) for unit in units), strict=True)
    by_remainder = sorted(range(len(units)), key=lambda i: remainders[i], reverse=True)
    extra = set(by_remainder[: cents - sum(parts)])
    return [(part + (i in extra)) * CENT for i, part in enumerate(parts)]
