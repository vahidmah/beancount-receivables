"""Match a credit (refund, payout) to the open parts it most likely settles.

A credit matches a combination of open parts from its payer whose outstanding
amounts add up to it exactly. Parts with equal amounts are interchangeable, so
combinations are counted over amounts, and the oldest parts of each amount
are used. Only a combination that is the single possibility should be applied.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from beancount_receivables.core import same_payer

DEFAULT_OPTION_LIMIT = 5
DEFAULT_MAX_STEPS = 100_000


@dataclass(frozen=True)
class OpenPart:
    link: str
    payer: str
    opened: date
    currency: str
    outstanding: Decimal


@dataclass(frozen=True, order=True)
class Allocation:
    link: str
    amount: Decimal


@dataclass(frozen=True)
class CreditMatch:
    options: tuple[tuple[Allocation, ...], ...]
    exhaustive: bool
    """False when the search stopped early, at the option limit or step budget."""

    @property
    def unique(self) -> tuple[Allocation, ...] | None:
        """The only possible combination, or None when it isn't certain."""
        if self.exhaustive and len(self.options) == 1:
            return self.options[0]
        return None


def _allocations(chosen: Iterable[OpenPart]) -> tuple[Allocation, ...]:
    per_link: dict[str, Decimal] = defaultdict(Decimal)
    for part in chosen:
        per_link[part.link] += part.outstanding
    return tuple(sorted(Allocation(link, amount) for link, amount in per_link.items()))


class _Search:
    def __init__(
        self, groups: dict[Decimal, list[OpenPart]], limit: int, max_steps: int
    ):
        self.amounts = sorted(groups, reverse=True)
        self.groups = groups
        self.limit = limit
        self.steps_left = max_steps
        self.stopped = False
        self.options: list[tuple[Allocation, ...]] = []
        totals = [a * len(groups[a]) for a in self.amounts]
        self.rest = [sum(totals[i:], Decimal(0)) for i in range(len(totals) + 1)]

    def run(self, i: int, remaining: Decimal, counts: list[int]) -> None:
        if self.stopped:
            return
        if self.steps_left == 0 or len(self.options) == self.limit:
            self.stopped = True
            return
        self.steps_left -= 1
        if remaining == 0:
            chosen = (
                part
                for amount, n in zip(self.amounts, counts, strict=False)
                for part in self.groups[amount][:n]
            )
            self.options.append(_allocations(chosen))
            return
        if i == len(self.amounts) or remaining > self.rest[i]:
            return
        amount = self.amounts[i]
        most = min(len(self.groups[amount]), int(remaining // amount))
        for n in range(most, -1, -1):
            self.run(i + 1, remaining - n * amount, [*counts, n])


def match_credit(
    parts: Iterable[OpenPart],
    payer: str,
    amount: Decimal,
    currency: str,
    on: date,
    *,
    limit: int = DEFAULT_OPTION_LIMIT,
    max_steps: int = DEFAULT_MAX_STEPS,
) -> CreditMatch:
    """List the combinations of `payer`'s open parts that add up to `amount`.

    Only parts in `currency`, opened on or before `on`, with something still
    outstanding are considered. At most `limit` options are returned (it must
    be at least 2, or a second option could never show that the first isn't
    unique). The search gives up after `max_steps`, and is then not exhaustive.
    """
    if limit < 2:
        raise ValueError(f"match_credit limit must be at least 2, got {limit}")
    groups: dict[Decimal, list[OpenPart]] = defaultdict(list)
    for part in parts:
        if (
            part.outstanding > 0
            and part.currency == currency
            and part.opened <= on
            and same_payer(part.payer, payer)
        ):
            groups[part.outstanding].append(part)
    for group in groups.values():
        group.sort(key=lambda part: (part.opened, part.link))
    search = _Search(dict(groups), limit, max_steps)
    search.run(0, amount, [])
    return CreditMatch(tuple(search.options), exhaustive=not search.stopped)
