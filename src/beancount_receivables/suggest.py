"""Suggest links and splits for an importer's new entries, and apply them.

The importer passes the ledger as it is plus the entries it is about to add.
New entries are handled oldest first, and what is still open is updated after
each one, so a purchase and its refund in the same batch find each other and
two deposits never settle the same part. Only entries without any link get
suggestions; linked ones just update what is open.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import NamedTuple, cast

from beancount.core.amount import Amount
from beancount.core.data import Posting, Transaction

from beancount_receivables.core import (
    DEFAULT_ACCOUNT,
    EXPECT_FROM_KEY,
    POSTING_LINK_KEY,
    _allocate,
    _booked_units,
    _Credit,
    _Debit,
    _posting_link,
    _posting_payer,
    _receivable_postings,
    _tx_payer,
    payer_key,
    same_payer,
)
from beancount_receivables.matching import Allocation, OpenPart, match_credit
from beancount_receivables.splits import Share, apply_split, learn_splits

CANDIDATES_KEY = "receivable-candidates"
REVIEW_FLAG = "!"


@dataclass(frozen=True)
class NewReceivable:
    """Give the purchase at `index` a link; split it into `parts` if any."""

    index: int
    link: str
    parts: tuple[tuple[str, Decimal], ...]


@dataclass(frozen=True)
class Settlement:
    """The credit at `index` settles these links."""

    index: int
    allocations: tuple[Allocation, ...]


@dataclass(frozen=True)
class Review:
    """A person decides about the entry at `index`.

    Either it is a credit that could settle any of `options`, or `options` is
    empty because a receivable amount isn't booked yet and nothing can be
    suggested.
    """

    index: int
    options: tuple[tuple[Allocation, ...], ...]


Suggestion = NewReceivable | Settlement | Review


class _ArPosting(NamedTuple):
    posting: Posting
    amount: Decimal
    currency: str


def _ar_postings(tx: Transaction, account: str) -> list[_ArPosting]:
    return [
        _ArPosting(r.posting, r.amount, r.currency)
        for r in _receivable_postings([tx], account)
    ]


@dataclass
class _Ledger:
    """What is still open, kept up to date while the batch is processed."""

    debits: defaultdict[tuple[str, str], list[_Debit]] = field(
        default_factory=lambda: defaultdict(list)
    )
    credits: defaultdict[tuple[str, str], list[_Credit]] = field(
        default_factory=lambda: defaultdict(list)
    )

    def open_parts(self) -> list[OpenPart]:
        parts: list[OpenPart] = []
        for (link, currency), debits in self.debits.items():
            received = _allocate(debits, self.credits[(link, currency)])
            parts.extend(
                OpenPart(link, d.payer, d.opened, currency, d.amount - got)
                for d, got in zip(debits, received, strict=True)
            )
        return parts

    def record_linked(self, tx: Transaction, account: str) -> None:
        for _, posting, amount, currency in _receivable_postings([tx], account):
            link = _posting_link(tx, posting)
            if link is None:
                continue
            if amount > 0:
                self.debits[(link, currency)].append(
                    _Debit(_posting_payer(tx, posting), tx.date, amount)
                )
            else:
                self.credits[(link, currency)].append(_Credit(_tx_payer(tx), -amount))


def _has_unbooked_amount(tx: Transaction, account: str) -> bool:
    return any(p.account == account and _booked_units(p) is None for p in tx.postings)


def _names_its_payer(tx: Transaction, postings: Sequence[_ArPosting]) -> bool:
    metas = (tx.meta, *(p.posting.meta for p in postings))
    return any(EXPECT_FROM_KEY in (meta or {}) for meta in metas)


def _purchase_parts(
    tx: Transaction, amount: Decimal, splits: Mapping[str, tuple[Share, ...]]
) -> tuple[tuple[str, Decimal], ...]:
    shares = splits.get(payer_key(_tx_payer(tx)), ())
    if not shares or (len(shares) == 1 and same_payer(shares[0].payer, _tx_payer(tx))):
        return ()
    return tuple(apply_split(amount, shares))


def _suggest_purchase(
    ledger: _Ledger,
    index: int,
    tx: Transaction,
    postings: Sequence[_ArPosting],
    splits: Mapping[str, tuple[Share, ...]],
    new_link: Callable[[Transaction], str],
) -> NewReceivable:
    link = new_link(tx)
    parts: tuple[tuple[str, Decimal], ...] = ()
    if len(postings) == 1 and not _names_its_payer(tx, postings):
        parts = _purchase_parts(tx, postings[0].amount, splits)
    debits = ledger.debits[(link, postings[0].currency)]
    if parts:
        debits.extend(_Debit(payer, tx.date, amount) for payer, amount in parts)
    else:
        debits.extend(
            _Debit(_posting_payer(tx, p.posting), tx.date, p.amount) for p in postings
        )
    return NewReceivable(index, link, parts)


def _suggest_credit(
    ledger: _Ledger, index: int, tx: Transaction, postings: Sequence[_ArPosting]
) -> Settlement | Review | None:
    currencies = {p.currency for p in postings}
    if len(currencies) != 1:
        return None
    (currency,) = currencies
    amount = -sum((p.amount for p in postings), Decimal(0))
    payer = _tx_payer(tx)
    match = match_credit(ledger.open_parts(), payer, amount, currency, tx.date)
    if match.unique is not None:
        for allocation in match.unique:
            ledger.credits[(allocation.link, currency)].append(
                _Credit(payer, allocation.amount)
            )
        return Settlement(index, match.unique)
    if match.options:
        return Review(index, match.options)
    return None


def suggest_links(
    existing: Iterable[object],
    new: Sequence[object],
    new_link: Callable[[Transaction], str],
    account: str = DEFAULT_ACCOUNT,
) -> list[Suggestion]:
    """Suggest links for `new` entries, given the `existing` ledger.

    `new_link` must return a link not used anywhere in the ledger or batch.
    Suggestions refer to positions in `new` and come in the order the entries
    were considered: by date, then by position.
    """
    existing = list(existing)
    ledger = _Ledger()
    for entry in existing:
        if isinstance(entry, Transaction):
            ledger.record_linked(entry, account)
    splits = learn_splits(existing, account)

    transactions = [(i, e) for i, e in enumerate(new) if isinstance(e, Transaction)]
    transactions.sort(key=lambda pair: (pair[1].date, pair[0]))
    suggestions: list[Suggestion] = []
    for index, tx in transactions:
        if not tx.links and _has_unbooked_amount(tx, account):
            suggestions.append(Review(index, ()))
            continue
        postings = _ar_postings(tx, account)
        if not postings:
            continue
        if tx.links:
            ledger.record_linked(tx, account)
            continue
        signs = {p.amount > 0 for p in postings}
        suggestion: Suggestion | None = None
        if signs == {True}:
            suggestion = _suggest_purchase(
                ledger, index, tx, postings, splits, new_link
            )
        elif signs == {False}:
            suggestion = _suggest_credit(ledger, index, tx, postings)
        if suggestion is not None:
            suggestions.append(suggestion)
    return suggestions


def _replace_ar_postings(
    tx: Transaction, account: str, replacements: Sequence[Posting]
) -> list[Posting]:
    first = next(i for i, p in enumerate(tx.postings) if p.account == account)
    kept = [p for p in tx.postings if p.account != account]
    return [*kept[:first], *replacements, *kept[first:]]


def _ar_posting(
    account: str, amount: Decimal, currency: str, meta: dict[str, str] | None
) -> Posting:
    return Posting(account, Amount(amount, currency), None, None, None, meta)


def _apply_one(tx: Transaction, suggestion: Suggestion, account: str) -> Transaction:
    if isinstance(suggestion, Review):
        flagged = tx._replace(flag=REVIEW_FLAG)
        if not suggestion.options:
            return flagged
        candidates = " | ".join(
            "+".join(a.link for a in option) for option in suggestion.options
        )
        return flagged._replace(meta={**tx.meta, CANDIDATES_KEY: candidates})
    currency = _ar_postings(tx, account)[0].currency
    if isinstance(suggestion, NewReceivable):
        tx = tx._replace(links=tx.links | {suggestion.link})
        if not suggestion.parts:
            return tx
        payee = _tx_payer(tx)
        parts = [
            _ar_posting(
                account,
                amount,
                currency,
                None if same_payer(payer, payee) else {EXPECT_FROM_KEY: payer},
            )
            for payer, amount in suggestion.parts
        ]
        return tx._replace(postings=_replace_ar_postings(tx, account, parts))
    tx = tx._replace(links=tx.links | {a.link for a in suggestion.allocations})
    if len(suggestion.allocations) == 1:
        return tx
    split = [
        _ar_posting(account, -a.amount, currency, {POSTING_LINK_KEY: a.link})
        for a in suggestion.allocations
    ]
    return tx._replace(postings=_replace_ar_postings(tx, account, split))


def apply_suggestions[EntryT](
    new: Sequence[EntryT],
    suggestions: Iterable[Suggestion],
    account: str = DEFAULT_ACCOUNT,
) -> list[EntryT]:
    """Return `new` with each suggestion applied; other entries are unchanged.

    Raises ValueError if a suggestion doesn't point at a transaction in `new`,
    which means it was made for a different list of entries.
    """
    result = list(new)
    for suggestion in suggestions:
        in_range = 0 <= suggestion.index < len(result)
        tx = result[suggestion.index] if in_range else None
        if not isinstance(tx, Transaction):
            raise ValueError(f"suggestion {suggestion} does not point at a transaction")
        # The entry at this index is a Transaction, so the element type admits one.
        result[suggestion.index] = cast(EntryT, _apply_one(tx, suggestion, account))
    return result
