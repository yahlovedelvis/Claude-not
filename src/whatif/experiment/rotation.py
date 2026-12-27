"""Deterministic A/B/C order that keeps every group equally exposed to every daily slot.

Repeating a fixed cycle is only fair when its length shares no factor with the number of daily
slots. A -> B -> C at 3 posts a day would give A the first slot forever. When a factor is shared,
the cycle shifts by one each time the pattern would otherwise start repeating.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import reduce
from math import gcd, lcm

from whatif.domain import Group


def weighted_cycle(order: Sequence[Group], weights: Mapping[Group, int]) -> tuple[Group, ...]:
    """One cycle with each group spread as evenly as its weight allows (smooth weighted round-robin)."""
    divisor = reduce(gcd, weights.values())
    shares = {group: weights[group] // divisor for group in order}
    total = sum(shares.values())
    credit = dict.fromkeys(order, 0)
    cycle = []
    for _ in range(total):
        for group in order:
            credit[group] += shares[group]
        chosen = max(order, key=lambda g: credit[g])  # ties go to the earlier group in `order`
        credit[chosen] -= total
        cycle.append(chosen)
    return tuple(cycle)


@dataclass(frozen=True)
class RotationPlan:
    cycle: tuple[Group, ...]
    slots_per_day: int

    @classmethod
    def build(cls, order: Sequence[Group], weights: Mapping[Group, int], slots_per_day: int) -> RotationPlan:
        return cls(weighted_cycle(order, weights), slots_per_day)

    @property
    def shifts(self) -> bool:
        return gcd(len(self.cycle), self.slots_per_day) > 1

    def group_at(self, position: int) -> Group:
        size = len(self.cycle)
        shift = position // lcm(size, self.slots_per_day) if self.shifts else 0
        return self.cycle[(position + shift) % size]

    @property
    def balance_days(self) -> int:
        """Days until every (group, daily slot, weekday) combination has had its exact share.

        Holds because the config rejects cycles whose length is a multiple of 7.
        """
        size = len(self.cycle)
        positions = lcm(size, self.slots_per_day) * (size if self.shifts else 1)
        return positions // self.slots_per_day * 7

    def exposure(self, days: int) -> Counter[tuple[Group, int, int]]:
        """Posts per (group, daily slot, day of week) if nothing is missed."""
        return Counter(
            (self.group_at(day * self.slots_per_day + slot), slot, day % 7)
            for day in range(days)
            for slot in range(self.slots_per_day)
        )
