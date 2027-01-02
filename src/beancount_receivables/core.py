"""Track money owed back to you through a receivables account.

Each receivable is identified by a transaction link: the purchase that debits
the account and every refund, payout or write-off that credits it share the
same link. A link whose postings sum to more than zero is an open item.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum
from typing import NamedTuple

from beancount.core.amount import Amount
from beancount.core.data import Posting, Transaction

DEFAULT_ACCOUNT = "Assets:AccountsReceivable"
DEFAULT_GRACE_DAYS = 30
EXPECT_BY_KEY = "expect-by"
EXPECT_FROM_KEY = "expect-from"
POSTING_LINK_KEY = "receivable"

_CONFIG_KEYS = frozenset({"cutoff", "days", "account"})


@dataclass(frozen=True)
class ReceivablesConfig:
    cutoff: date
    grace_days: int = DEFAULT_GRACE_DAYS
    account: str = DEFAULT_ACCOUNT


class IssueKind(Enum):
    UNLINKED = "unlinked"
    AMBIGUOUS_LINK = "ambiguous-link"
    OVERDUE = "overdue"
    OVERPAID = "overpaid"
    INVALID_METADATA = "invalid-metadata"
    LEGACY_LINK_REUSED = "legacy-link-reused"


@dataclass(frozen=True)
class ReceivableIssue:
    kind: IssueKind
    message: str
    entry: Transaction


def payer_key(name: str) -> str:
    """Normalized name for comparing payers and payees."""
    return name.strip().casefold()


def same_payer(a: str, b: str) -> bool:
    """Payer names match ignoring case and surrounding whitespace."""
    return payer_key(a) == payer_key(b)


@dataclass(frozen=True)
class Part:
    """One debit posting of an item, owed by one payer.

    `received` is how much of `expected` has come back so far.
    """

    payer: str
    opened: date
    expected: Decimal
    received: Decimal

    @property
    def outstanding(self) -> Decimal:
        return self.expected - self.received


@dataclass(frozen=True)
class OpenItem:
    """One open item. `tags` are those of all its debits, sorted."""

    link: str
    currency: str
    parts: tuple[Part, ...]
    tags: tuple[str, ...]
    opened: date
    expected_by: date

    @property
    def owed(self) -> Decimal:
        return sum((part.expected for part in self.parts), Decimal(0))

    @property
    def received(self) -> Decimal:
        return sum((part.received for part in self.parts), Decimal(0))

    @property
    def outstanding(self) -> Decimal:
        return self.owed - self.received

    @property
    def payer(self) -> str:
        """Payers that still owe something, in the order their parts appear."""
        names: list[str] = []
        for part in self.parts:
            if part.outstanding > 0 and not any(
                same_payer(part.payer, name) for name in names
            ):
                names.append(part.payer)
        return ", ".join(names)

    def is_overdue(self, today: date) -> bool:
        return today > self.expected_by


def _by_currency(pairs: Iterable[tuple[str, Decimal]]) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for currency, amount in pairs:
        totals[currency] += amount
    return dict(sorted(totals.items()))


@dataclass(frozen=True)
class ReceivablesReport:
    """What `analyze_receivables` found on `as_of`.

    `open_items` are sorted by opening date, then link.
    """

    as_of: date
    open_items: tuple[OpenItem, ...]
    issues: tuple[ReceivableIssue, ...]
    balance: Mapping[str, Decimal]
    """Receivables account balance per currency, legacy entries included."""

    def tracked_outstanding(self) -> dict[str, Decimal]:
        return _by_currency(
            (item.currency, item.outstanding) for item in self.open_items
        )

    def untracked_balance(self) -> dict[str, Decimal]:
        """Balance not explained by open items: legacy or unlinked postings."""
        tracked = self.tracked_outstanding()
        return _by_currency(
            [*self.balance.items(), *((c, -a) for c, a in tracked.items())]
        )


def parse_config(config_str: str | None) -> ReceivablesConfig:
    """Parse `{'cutoff': 'YYYY-MM-DD', 'days': N, 'account': 'Assets:...'}`.

    `days` and `account` are optional. Raises ValueError for anything else, so
    a typo in the ledger fails loudly instead of silently tracking nothing.
    """
    if not config_str:
        raise ValueError(
            "receivables config is required, e.g. "
            "\"{'cutoff': '2026-10-01', 'days': 30}\""
        )
    malformed = (
        "receivables config must look like {'cutoff': 'YYYY-MM-DD', 'days': 30}, "
        f"not {config_str}"
    )
    try:
        raw = ast.literal_eval(config_str)
    except (ValueError, SyntaxError, TypeError) as exc:
        raise ValueError(malformed) from exc
    if not isinstance(raw, dict):
        raise ValueError(malformed)
    unknown = set(raw) - _CONFIG_KEYS
    if unknown:
        raise ValueError(
            f"unknown receivables config keys: {sorted(unknown, key=repr)}"
        )
    if "cutoff" not in raw:
        raise ValueError("receivables config needs a 'cutoff' date")
    try:
        cutoff = date.fromisoformat(str(raw["cutoff"]))
    except ValueError as exc:
        raise ValueError(f"invalid receivables cutoff: {raw['cutoff']!r}") from exc
    days = raw.get("days", DEFAULT_GRACE_DAYS)
    if not isinstance(days, int) or isinstance(days, bool) or days < 0:
        raise ValueError(f"receivables 'days' must be a non-negative int: {days!r}")
    account = raw.get("account", DEFAULT_ACCOUNT)
    if not isinstance(account, str) or ":" not in account:
        raise ValueError(f"receivables 'account' must be an account name: {account!r}")
    return ReceivablesConfig(cutoff=cutoff, grace_days=days, account=account)


class _Debit(NamedTuple):
    payer: str
    opened: date
    amount: Decimal


class _Credit(NamedTuple):
    payer: str
    amount: Decimal


@dataclass
class _Group:
    debits: list[Transaction] = field(default_factory=list)
    entries: list[Transaction] = field(default_factory=list)
    debit_parts: list[_Debit] = field(default_factory=list)
    credits: list[_Credit] = field(default_factory=list)
    owed: Decimal = Decimal(0)
    received: Decimal = Decimal(0)

    def add(self, tx: Transaction, posting: Posting, amount: Decimal) -> None:
        if (
            not self.entries or self.entries[-1] is not tx
        ):  # its last transaction isn't this one, append this one.
            self.entries.append(tx)
        if amount > 0:
            self.owed += amount
            self.debit_parts.append(
                _Debit(_posting_payer(tx, posting), tx.date, amount)
            )
            if not self.debits or self.debits[-1] is not tx:
                self.debits.append(tx)
        else:
            self.received -= amount
            self.credits.append(_Credit(_tx_payer(tx), -amount))


def _tx_payer(tx: Transaction) -> str:
    return tx.payee or tx.narration or ""


def _posting_payer(tx: Transaction, posting: Posting) -> str:
    for meta in (posting.meta, tx.meta):
        value = (meta or {}).get(EXPECT_FROM_KEY)
        if isinstance(value, str) and value.strip():
            return value
    return _tx_payer(tx)


def _allocate(debits: Sequence[_Debit], credits: Iterable[_Credit]) -> list[Decimal]:
    """Spread credits over parts: the credit's own payer first, then entry order.

    The caller guarantees credits never exceed debits, so nothing is left over.
    """
    received = [Decimal(0)] * len(debits)
    for credit in credits:
        remaining = credit.amount
        own = [i for i, d in enumerate(debits) if same_payer(d.payer, credit.payer)]
        others = [i for i in range(len(debits)) if i not in own]
        for i in own + others:  # Same parts as debits, but in a different order
            take = min(remaining, debits[i].amount - received[i])
            received[i] += take
            remaining -= take
    return received


def _strip_caret(link: str) -> str:
    return link[1:] if link.startswith("^") else link


def _posting_link(tx: Transaction, posting: Posting) -> str | None:
    """Return the link a receivable posting belongs to, or None if unknown.

    An explicit posting `receivable:` wins, so one payout can settle several
    items; otherwise the transaction's only link is used.
    """
    explicit = (posting.meta or {}).get(POSTING_LINK_KEY)
    if isinstance(explicit, str):
        link = _strip_caret(explicit)
        return link if link in tx.links else None
    if len(tx.links) == 1:
        return next(iter(tx.links))
    return None


class _ReceivablePosting(NamedTuple):
    tx: Transaction
    posting: Posting
    amount: Decimal
    currency: str


def _booked_units(posting: Posting) -> tuple[Decimal, str] | None:
    """Return the posting's number and currency, or None if it isn't booked yet.

    Booking fills in elided amounts, so a loaded ledger always has both. Entries
    straight from an importer may not: a hand-built posting can have no units,
    and a parsed one holds Beancount's MISSING sentinel instead of a value.
    """
    units = posting.units
    if (
        isinstance(units, Amount)
        and isinstance(units.number, Decimal)
        and isinstance(units.currency, str)
    ):
        return units.number, units.currency
    return None


def _receivable_postings(
    entries: Iterable[object], account: str
) -> Iterable[_ReceivablePosting]:
    for entry in entries:
        if not isinstance(entry, Transaction):
            continue
        for posting in entry.postings:
            booked = _booked_units(posting)
            if posting.account == account and booked is not None:
                yield _ReceivablePosting(entry, posting, *booked)


def _unattributed_issue(tx: Transaction, account: str) -> ReceivableIssue:
    if not tx.links:
        return ReceivableIssue(
            IssueKind.UNLINKED,
            f"{account} posting has no link: add a ^link shared with its refund",
            tx,
        )
    return ReceivableIssue(
        IssueKind.AMBIGUOUS_LINK,
        f"{account} posting cannot be tied to one link: set posting "
        f"metadata '{POSTING_LINK_KEY}' to one of {sorted(tx.links)}",
        tx,
    )


def _first_meta(txs: Sequence[Transaction], key: str) -> object | None:
    return next((tx.meta[key] for tx in txs if tx.meta and key in tx.meta), None)


def _build_item(
    link: str, currency: str, group: _Group, config: ReceivablesConfig
) -> tuple[OpenItem, list[ReceivableIssue]]:
    opened = min(tx.date for tx in group.debits)
    expected_by = opened + timedelta(days=config.grace_days)
    issues: list[ReceivableIssue] = []
    expect_by = _first_meta(group.debits, EXPECT_BY_KEY)
    if isinstance(expect_by, date):
        expected_by = expect_by
    elif expect_by is not None:
        issues.append(
            ReceivableIssue(
                IssueKind.INVALID_METADATA,
                f"'{EXPECT_BY_KEY}' must be a date (YYYY-MM-DD, unquoted), "
                f"got {expect_by!r}",
                group.debits[0],
            )
        )
    # how much each part has been paid, in the same positions as debits
    received = _allocate(group.debit_parts, group.credits)
    item = OpenItem(
        link=link,
        currency=currency,
        parts=tuple(
            Part(d.payer, d.opened, d.amount, got)
            for d, got in zip(group.debit_parts, received, strict=True)
        ),
        tags=tuple(sorted(set().union(*(tx.tags for tx in group.debits)))),
        opened=opened,
        expected_by=expected_by,
    )
    return item, issues


def _settle_groups(
    groups: Mapping[tuple[str, str], _Group], config: ReceivablesConfig, today: date
) -> tuple[list[OpenItem], list[ReceivableIssue]]:
    open_items: list[OpenItem] = []
    issues: list[ReceivableIssue] = []
    for (link, currency), group in groups.items():
        balance = group.owed - group.received
        if balance == 0:
            continue
        # Credits exceed the debits. More came back than was owed  OR
        # Credits with no debit at all. A refund for a purchase that isn't in the group
        if not group.debits or balance < 0:
            issues.append(
                ReceivableIssue(
                    IssueKind.OVERPAID,
                    f"^{link} received {-balance} {currency} more than was "
                    "owed: link the original purchase or fix the amount",
                    group.entries[-1],
                )
            )
            continue
        item, item_issues = _build_item(link, currency, group, config)
        issues.extend(item_issues)
        open_items.append(item)
        if item.is_overdue(today):
            issues.append(
                ReceivableIssue(
                    IssueKind.OVERDUE,
                    f"^{link}: {item.outstanding} {currency} from "
                    f"{item.payer} was expected by {item.expected_by}",
                    group.debits[0],
                )
            )
    open_items.sort(key=lambda item: (item.opened, item.link))
    return open_items, issues


def analyze_receivables(
    entries: Iterable[object], config: ReceivablesConfig, today: date
) -> ReceivablesReport:
    """Find open, overdue and badly linked receivables.

    Only postings to `config.account` with a booked amount count. Each one
    adds to its currency's `balance`. Non-transaction entries are ignored, so
    a whole ledger can be passed in. Entries are taken in the order given:
    pass them in date order, as a loaded ledger is.

    - Legacy: postings before `config.cutoff` and links first used before it
      raise no issues. A new debit on such a link is `LEGACY_LINK_REUSED`;
      a credit on one is ignored.
    - Link: a posting's `receivable` metadata names its link, which must be
      one of the transaction's links. Without it, the transaction's only
      link is used. No link is `UNLINKED`; anything else is
      `AMBIGUOUS_LINK`. Each transaction gets at most one of these issues.
    - Item: the postings of one link and currency. An item that sums to zero
      is closed and not reported. One that sums below zero, or has no debit,
      is `OVERPAID`. Any other is an open item.
    - Due date: the first `expect-by` on the item's debit transactions, else
      its first debit's date plus `config.grace_days`. An `expect-by` that
      isn't a date is `INVALID_METADATA`, and the grace period applies. An
      item is `OVERDUE` once `today` is past its due date.
    - Parts: each debit posting is a part, owed by the posting's
      `expect-from`, else the transaction's, else the payee, else the
      narration. A credit goes first to the parts whose payer is the credit's
      payee, else its narration (compared with `same_payer`), then to the
      other parts in entry order.
    """
    legacy_links: set[str] = set()
    groups: dict[tuple[str, str], _Group] = defaultdict(_Group)
    issues: list[ReceivableIssue] = []
    flagged: set[int] = set()
    balance: list[tuple[str, Decimal]] = []

    for tx, posting, amount, currency in _receivable_postings(entries, config.account):
        balance.append((currency, amount))
        if tx.date < config.cutoff:
            legacy_links.update(tx.links)
            continue
        # which receivable is this posting for?
        link = _posting_link(tx, posting)
        if link is None:  # report unlinked / ambiguous
            if id(tx) not in flagged:
                flagged.add(id(tx))
                issues.append(_unattributed_issue(tx, config.account))
            continue
        if link not in legacy_links:
            groups[(link, currency)].add(tx, posting, amount)
        elif amount > 0:  # a new purchase reuses an old link
            issues.append(
                ReceivableIssue(
                    IssueKind.LEGACY_LINK_REUSED,
                    f"^{link} was first used before {config.cutoff}, so this "
                    "new receivable would not be tracked: give it a new link",
                    tx,
                )
            )

    open_items, settle_issues = _settle_groups(groups, config, today)
    return ReceivablesReport(
        as_of=today,
        open_items=tuple(open_items),
        issues=tuple(issues + settle_issues),
        balance=_by_currency(balance),
    )
