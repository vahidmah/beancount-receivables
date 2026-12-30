"""Suggest links and splits for an importer's new entries, and apply them.

The importer passes the ledger as it is plus the entries it is about to add.
New entries are handled oldest first, and what is still open is updated after
each one, so a purchase and its refund in the same batch find each other and
two credits never settle the same part.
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
class _SuggestionForEntry:
    """What every suggestion has: the entry it was made for.

    `index` is the entry's position in the `new` list given to
    `suggest_links`. `entry` is that transaction as `suggest_links` saw it,
    which `apply_suggestions` checks against the entry at `index`. It is
    keyword-only and left out of `repr`.
    """

    index: int
    entry: Transaction = field(kw_only=True, repr=False)


@dataclass(frozen=True)
class NewReceivable(_SuggestionForEntry):
    """Give the purchase at `index` a link; split it into `parts` if any."""

    link: str
    parts: tuple[tuple[str, Decimal], ...]


@dataclass(frozen=True)
class Settlement(_SuggestionForEntry):
    """The credit at `index` settles these links."""

    allocations: tuple[Allocation, ...]


@dataclass(frozen=True)
class Review(_SuggestionForEntry):
    """A person decides about the entry at `index`.

    Either it is a credit that could settle any of `options`, or `options` is
    empty because a receivable amount isn't booked yet and nothing can be
    suggested.
    """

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
    return NewReceivable(index, link, parts, entry=tx)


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
        return Settlement(index, match.unique, entry=tx)
    if match.options:
        return Review(index, match.options, entry=tx)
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

    The open parts start as those of every linked entry in `existing`,
    whatever its date: there is no cutoff. Each new transaction then gets at
    most one suggestion, from the first of these that fits:

    - Has links: none. Its receivable postings update the open parts.
    - Has a receivable posting without a booked amount: `Review` with no
      options, since nothing can be matched yet.
    - Only debits to `account`: `NewReceivable` with a link from `new_link`.
      With one receivable posting and no `expect-from`, its parts follow the
      payee's split from `learn_splits` (the payee, else the narration, as in
      `analyze_receivables`). They are empty when there is no split, or the
      payee is its only payer.
    - Only credits to `account`, in one currency: `match_credit` over the
      payer's open parts. The only combination of a finished search gives a
      `Settlement`, and its parts are no longer open. Any other combinations
      found give a `Review` listing them. No combination gives nothing, and
      the plugin then reports the credit as unlinked.
    - Anything else (debits and credits, or credits in several currencies):
      none.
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
            suggestions.append(Review(index, (), entry=tx))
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

    - `NewReceivable` adds its link. When it has parts, they replace the
      receivable posting, one posting per part, each with `expect-from`
      unless its payer is the payee.
    - `Settlement` adds its links. When there are several, they replace the
      receivable postings, one per link, each with `receivable` metadata
      naming it.
    - `Review` flags the entry `!`. When it has options, they are listed in
      `receivable-candidates` metadata, such as `"a | b+c"`: links of one
      option joined by `+`, options by ` | `.

    `new` must be the list `suggest_links` was given, in the same order and
    unchanged, because suggestions refer to entries by position. A copy is
    fine: entries are compared by value. Suggestions may be dropped, but a
    `Settlement` may name a link from a `NewReceivable` in the same batch:
    keep both or drop both.

    Raises ValueError if the entry at a suggestion's `index` isn't equal to
    its `entry`: the list was reordered, filtered or edited since
    `suggest_links`, or is a different list. A second suggestion for the same
    entry raises it too, since the first one changed the entry. `new` itself
    is never changed.
    """
    result = list(new)
    for suggestion in suggestions:
        in_range = 0 <= suggestion.index < len(result)
        if not in_range or result[suggestion.index] != suggestion.entry:
            raise ValueError(
                f"suggestion {suggestion} was made for a different entry"
                f" than the one at index {suggestion.index}"
            )
        applied = _apply_one(suggestion.entry, suggestion, account)
        # The entry at this index equals a Transaction, so the element type
        # admits one.
        result[suggestion.index] = cast(EntryT, applied)
    return result
