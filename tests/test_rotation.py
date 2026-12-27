from __future__ import annotations

from collections import Counter
from itertools import product
from math import gcd

import pytest

from whatif.domain import Group
from whatif.experiment.rotation import RotationPlan, weighted_cycle

A, B, C = Group
EQUAL = {A: 1, B: 1, C: 1}


@pytest.mark.parametrize("per_day", [1, 2, 4])
def test_equal_weights_give_a_strict_abc_order(per_day: int) -> None:
    plan = RotationPlan.build((A, B, C), EQUAL, per_day)
    assert [plan.group_at(i) for i in range(30)] == [A, B, C] * 10


def test_three_a_day_shifts_daily_instead_of_locking_a_to_the_first_slot() -> None:
    plan = RotationPlan.build((A, B, C), EQUAL, 3)
    days = [[plan.group_at(day * 3 + slot) for slot in range(3)] for day in range(3)]
    assert days == [[A, B, C], [B, C, A], [C, A, B]]


def test_two_a_day_balances_in_21_days() -> None:
    assert RotationPlan.build((A, B, C), EQUAL, 2).balance_days == 21


def test_weighted_cycle_spreads_the_heavier_group() -> None:
    assert weighted_cycle((A, B, C), {A: 2, B: 1, C: 1}) == (A, B, C, A)
    assert weighted_cycle((A, B, C), {A: 50, B: 25, C: 25}) == (A, B, C, A)


ALLOWED = [
    weights
    for weights in product(range(1, 7), repeat=3)
    if min(weights) / sum(weights) >= 0.2 and (sum(weights) // gcd(*weights)) % 7
]


@pytest.mark.parametrize("per_day", [1, 2, 3, 4])
@pytest.mark.parametrize("weights", ALLOWED)
def test_every_allowed_schedule_is_exactly_fair(per_day: int, weights: tuple[int, int, int]) -> None:
    """Each (daily slot, weekday) cell holds the groups in exactly their weighted proportions."""
    plan = RotationPlan.build((A, B, C), dict(zip(Group, weights, strict=True)), per_day)
    exposure = plan.exposure(plan.balance_days)
    for slot, weekday in product(range(per_day), range(7)):
        counts = [exposure[group, slot, weekday] for group in Group]
        scale = sum(counts) / sum(weights)
        assert counts == [w * scale for w in weights]


def test_why_multiples_of_seven_are_rejected() -> None:
    plan = RotationPlan.build((A, B, C), {A: 3, B: 2, C: 2}, 2)
    mondays: Counter[Group] = Counter()
    for (group, _slot, weekday), n in plan.exposure(7 * 20).items():
        if weekday == 0:
            mondays[group] += n
    assert len({mondays[g] for g in Group}) > 1 and min(mondays[g] for g in Group) == 0
