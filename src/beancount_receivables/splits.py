"""Learn how payers share a payee's receivables, and apply that to new amounts."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from beancount.core.data import Transaction

from beancount_receivables.core import (
    DEFAULT_ACCOUNT,
    _posting_link,
    _receivable_postings,
    _tx_payer,
    payer_key,
)

_CASH_ROOTS = ("Assets:", "Liabilities:")


@dataclass(frozen=True)
class Share:
    """One payer's fraction of an item; a split's fractions sum to 1."""

    payer: str
    fraction: Decimal


@dataclass
class _History:
    payee: str = ""
    opened: date = date.max
    owed: Decimal = Decimal(0)
    paid_by: dict[str, Decimal] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)
    received: Decimal = Decimal(0)
    written_off: bool = False


def _is_payment(tx: Transaction, account: str) -> bool:
    return all(
        p.account.startswith(_CASH_ROOTS) for p in tx.postings if p.account != account
    )


def _histories(
    entries: Iterable[object], account: str
) -> dict[tuple[str, str], _History]:
    items: dict[tuple[str, str], _History] = defaultdict(_History)
    for tx, posting, amount, currency in _receivable_postings(entries, account):
        link = _posting_link(tx, posting)
        if link is None:
            continue
        item = items[(link, currency)]
        if amount > 0:
            item.owed += amount
            if tx.date < item.opened:
                item.opened, item.payee = tx.date, _tx_payer(tx)
            continue
        item.received -= amount
        if not _is_payment(tx, account):
            item.written_off = True
            continue
        key = payer_key(_tx_payer(tx))
        item.names.setdefault(key, _tx_payer(tx))
        item.paid_by[key] = item.paid_by.get(key, Decimal(0)) - amount
    return items


def learn_splits(
    entries: Iterable[object], account: str = DEFAULT_ACCOUNT
) -> dict[str, tuple[Share, ...]]:
    """Map each payee, by `payer_key`, to how its last fully paid item was shared.

    Items are grouped as in `analyze_receivables`, by link and currency.
    Postings whose link can't be found are ignored. Every entry passed counts,
    whatever its date: there is no cutoff.

    An item's payee is that of its first debit (the payee, else the narration,
    as in `analyze_receivables`), and a credit's payer is its payee in the
    same way. An item is fully paid when its credits equal its debits and
    every credit is a payment: each of the credit's other postings is to an
    `Assets:` or `Liabilities:` account. An item with any other credit, such
    as a write-off to an expense, is skipped. The last item is the one with
    the latest first debit, then the greatest link. Each payer's share is
    what it paid over what was owed, in the order of each payer's first
    credit. Payees without a fully paid item are absent.
    """
    latest: dict[str, tuple[date, str, _History]] = {}
    for (link, _), item in _histories(entries, account).items():
        fully_paid = item.owed > 0 and item.received == item.owed
        if not fully_paid or item.written_off:
            continue
        key = payer_key(item.payee)
        if key not in latest or (item.opened, link) > latest[key][:2]:
            latest[key] = (item.opened, link, item)
    return {
        key: tuple(
            Share(item.names[payer], paid / item.owed)
            for payer, paid in item.paid_by.items()
        )
        for key, (_, _, item) in latest.items()
    }


def apply_split(amount: Decimal, shares: Sequence[Share]) -> list[tuple[str, Decimal]]:
    """Divide `amount` by `shares`, rounded to its own precision.

    The last share takes the rounding remainder, so the parts sum to `amount`.
    Raises ValueError when there are no shares or the amount isn't finite.
    """
    if not shares:
        raise ValueError("apply_split needs at least one share")
    exponent = amount.as_tuple().exponent
    if not isinstance(exponent, int):
        raise ValueError(f"apply_split needs a finite amount, got {amount}")
    unit = Decimal(1).scaleb(exponent)
    parts = [
        (share.payer, (amount * share.fraction).quantize(unit, ROUND_HALF_EVEN))
        for share in shares[:-1]
    ]
    parts.append((shares[-1].payer, amount - sum((v for _, v in parts), Decimal(0))))
    return parts
