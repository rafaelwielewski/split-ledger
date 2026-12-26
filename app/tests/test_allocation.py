import random
from decimal import Decimal

from app.services.allocation import allocate


def test_leftover_cent_goes_to_the_biggest_lost_fraction():
    # Given 100.01, whose exact parts are 33.0033, 33.0033 and 34.0034
    # When it is split
    parts = allocate(Decimal('100.01'), [33, 33, 34])
    # Then the leftover cent goes to the third
    assert parts == [Decimal('33.00'), Decimal('33.00'), Decimal('34.01')]


def test_ties_go_to_whoever_comes_first():
    assert allocate(Decimal('0.01'), [50, 50]) == [Decimal('0.01'), Decimal('0.00')]


def test_parts_always_add_up_and_never_exceed_their_weight():
    # Given thousands of random totals and weights (fixed seed)
    rng = random.Random(7)
    for _ in range(5_000):
        weights = [Decimal(rng.randint(0, 10_000)) / 100 for _ in range(rng.randint(1, 6))]
        weights[0] += Decimal('0.01')
        total = Decimal(rng.randint(1, int(sum(weights) * 100))) / 100
        # When split
        parts = allocate(total, weights)
        # Then no cent is lost or created, and nobody gives more than they have
        assert sum(parts) == total
        assert all(0 <= part <= weight for part, weight in zip(parts, weights, strict=True))
