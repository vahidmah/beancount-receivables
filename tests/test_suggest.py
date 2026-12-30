from __future__ import annotations

import copy
from decimal import Decimal

import pytest
from beancount import loader
from beancount.core.data import Transaction
from beancount.parser import parser

from beancount_receivables import (
    Allocation,
    NewReceivable,
    Review,
    Settlement,
    Suggestion,
    apply_suggestions,
    suggest_links,
)

D = Decimal
HEADER = """
2020-01-01 open Assets:AccountsReceivable
2020-01-01 open Liabilities:Card
2020-01-01 open Assets:Bank
2020-01-01 open Expenses:Health
2020-01-01 open Expenses:Shopping
"""

PAID_VISIT = """
2026-01-05 * "Clinic" "visit" ^old
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  175.00 CAD

2026-01-20 * "Insurer" "claim" ^old
  Assets:Bank                140.00 CAD
  Assets:AccountsReceivable -140.00 CAD

2026-01-25 * "Employer plan" "claim" ^old
  Assets:Bank                 35.00 CAD
  Assets:AccountsReceivable  -35.00 CAD
"""


def _txs(body: str) -> list[Transaction]:
    entries, errors, _ = loader.load_string(HEADER + body)
    assert not errors, errors
    return [e for e in entries if isinstance(e, Transaction)]


class _Links:
    def __init__(self) -> None:
        self.count = 0

    def __call__(self, tx: Transaction) -> str:
        self.count += 1
        return f"new{self.count}"


def _suggest(existing: str, new: str) -> tuple[list[Transaction], list[Suggestion]]:
    new_txs = _txs(new)
    return new_txs, list(suggest_links(_txs(existing), new_txs, _Links()))


def _ar_postings(tx: Transaction) -> list[tuple[Decimal, dict[str, object]]]:
    return [
        (
            p.units.number,
            {
                k: v
                for k, v in (p.meta or {}).items()
                if k not in ("filename", "lineno")
            },
        )
        for p in tx.postings
        if p.account == "Assets:AccountsReceivable"
        and p.units is not None
        and p.units.number is not None
    ]


def test_new_debit_gets_a_link_and_the_learned_split() -> None:
    new, suggestions = _suggest(
        PAID_VISIT,
        """
2026-03-01 * "Clinic" "visit"
  Liabilities:Card          -200.00 CAD
  Assets:AccountsReceivable  200.00 CAD
""",
    )

    assert suggestions == [
        NewReceivable(
            0,
            "new1",
            (("Insurer", D("160.00")), ("Employer plan", D("40.00"))),
            entry=new[0],
        )
    ]
    (tx,) = apply_suggestions(new, suggestions)
    assert tx.links == frozenset({"new1"})
    assert _ar_postings(tx) == [
        (D("160.00"), {"expect-from": "Insurer"}),
        (D("40.00"), {"expect-from": "Employer plan"}),
    ]


def test_new_debit_without_history_only_gets_a_link() -> None:
    new, suggestions = _suggest(
        "",
        """
2026-03-01 * "Store" "return pending"
  Liabilities:Card          -50.00 CAD
  Assets:AccountsReceivable  50.00 CAD
""",
    )

    assert suggestions == [NewReceivable(0, "new1", (), entry=new[0])]
    (tx,) = apply_suggestions(new, suggestions)
    assert tx.links == frozenset({"new1"})
    assert _ar_postings(tx) == [(D("50.00"), {})]


def test_payee_that_refunds_itself_needs_no_expect_from() -> None:
    history = """
2026-01-05 * "Store" "purchase" ^s1
  Liabilities:Card          -30.00 CAD
  Assets:AccountsReceivable  30.00 CAD

2026-01-09 * "Store" "refund" ^s1
  Liabilities:Card           30.00 CAD
  Assets:AccountsReceivable -30.00 CAD
"""
    new, suggestions = _suggest(
        history,
        """
2026-03-01 * "Store" "purchase"
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
""",
    )

    assert suggestions == [NewReceivable(0, "new1", (), entry=new[0])]


def test_payee_paid_back_by_one_other_payer_gets_expect_from() -> None:
    history = """
2026-01-05 * "Therapist" "visit" ^t1
  Liabilities:Card          -152.00 CAD
  Assets:AccountsReceivable  152.00 CAD

2026-01-20 * "Insurer" "claim" ^t1
  Assets:Bank                152.00 CAD
  Assets:AccountsReceivable -152.00 CAD
"""
    new, suggestions = _suggest(
        history,
        """
2026-03-01 * "Therapist" "visit"
  Liabilities:Card          -198.00 CAD
  Assets:AccountsReceivable  152.00 CAD
  Expenses:Health             46.00 CAD
""",
    )

    (tx,) = apply_suggestions(new, suggestions)
    assert _ar_postings(tx) == [(D("152.00"), {"expect-from": "Insurer"})]
    assert tx.postings[-1].account == "Expenses:Health"


def test_debit_that_already_names_its_payer_is_not_split() -> None:
    new, suggestions = _suggest(
        PAID_VISIT,
        """
2026-03-01 * "Clinic" "visit"
  expect-from: "Insurer"
  Liabilities:Card          -200.00 CAD
  Assets:AccountsReceivable  200.00 CAD
""",
    )

    assert suggestions == [NewReceivable(0, "new1", (), entry=new[0])]


def test_debit_already_split_into_parts_keeps_its_parts() -> None:
    new, suggestions = _suggest(
        PAID_VISIT,
        """
2026-03-01 * "Clinic" "visit"
  Liabilities:Card          -200.00 CAD
  Assets:AccountsReceivable  100.00 CAD
  Assets:AccountsReceivable  100.00 CAD
""",
    )

    assert suggestions == [NewReceivable(0, "new1", (), entry=new[0])]
    (tx,) = apply_suggestions(new, suggestions)
    assert _ar_postings(tx) == [(D("100.00"), {}), (D("100.00"), {})]


def test_credit_matching_one_open_part_gets_its_link() -> None:
    existing = """
2026-02-01 * "Clinic" "visit" ^v1
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  140.00 CAD
    expect-from: "Insurer"
  Assets:AccountsReceivable   35.00 CAD
    expect-from: "Employer plan"
"""
    new, suggestions = _suggest(
        existing,
        """
2026-02-20 * "Employer plan" "claim"
  Assets:Bank                35.00 CAD
  Assets:AccountsReceivable -35.00 CAD
""",
    )

    assert suggestions == [Settlement(0, (Allocation("v1", D("35.00")),), entry=new[0])]
    (tx,) = apply_suggestions(new, suggestions)
    assert tx.links == frozenset({"v1"})
    assert _ar_postings(tx) == [(D("-35.00"), {})]


def test_credit_paying_several_items_is_split_per_link() -> None:
    existing = """
2026-02-01 * "Therapist" "visit" ^t1
  Liabilities:Card          -152.00 CAD
  Assets:AccountsReceivable  152.00 CAD
    expect-from: "Insurer"

2026-02-03 * "Clinic" "visit" ^v1
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  140.00 CAD
    expect-from: "Insurer"
  Assets:AccountsReceivable   35.00 CAD
    expect-from: "Employer plan"
"""
    new, suggestions = _suggest(
        existing,
        """
2026-02-20 * "Insurer" "claims"
  Assets:Bank                292.00 CAD
  Assets:AccountsReceivable -292.00 CAD
""",
    )

    (tx,) = apply_suggestions(new, suggestions)
    assert tx.links == frozenset({"t1", "v1"})
    assert _ar_postings(tx) == [
        (D("-152.00"), {"receivable": "t1"}),
        (D("-140.00"), {"receivable": "v1"}),
    ]
    assert tx.postings[0].account == "Assets:Bank"


def test_purchase_and_refund_in_the_same_batch_find_each_other() -> None:
    # Importers may hand entries over in any order: refund first here.
    refund, purchase = reversed(
        _txs("""
2026-03-01 * "Store" "purchase"
  Liabilities:Card         -230.00 CAD
  Assets:AccountsReceivable  80.00 CAD
  Expenses:Shopping         150.00 CAD

2026-03-09 * "Store" "refund"
  Liabilities:Card           80.00 CAD
  Assets:AccountsReceivable -80.00 CAD
""")
    )

    suggestions = list(suggest_links([], [refund, purchase], _Links()))

    assert suggestions == [
        NewReceivable(1, "new1", (), entry=purchase),
        Settlement(0, (Allocation("new1", D("80.00")),), entry=refund),
    ]


def test_two_credits_never_settle_the_same_part() -> None:
    existing = """
2026-02-01 * "Therapist" "visit" ^t1
  Liabilities:Card          -152.00 CAD
  Assets:AccountsReceivable  152.00 CAD
    expect-from: "Insurer"

2026-02-02 * "Therapist" "visit" ^t2
  Liabilities:Card          -152.00 CAD
  Assets:AccountsReceivable  152.00 CAD
    expect-from: "Insurer"
"""
    credit = """
2026-02-{day} * "Insurer" "claim"
  Assets:Bank                152.00 CAD
  Assets:AccountsReceivable -152.00 CAD
"""
    new, suggestions = _suggest(
        existing,
        credit.format(day="20") + credit.format(day="21") + credit.format(day="22"),
    )

    assert suggestions == [
        Settlement(0, (Allocation("t1", D("152.00")),), entry=new[0]),
        Settlement(1, (Allocation("t2", D("152.00")),), entry=new[1]),
    ]


def test_ambiguous_credit_is_flagged_with_its_candidates() -> None:
    existing = """
2026-02-01 * "Clinic" "a" ^a
  Liabilities:Card          -10.00 CAD
  Assets:AccountsReceivable  10.00 CAD
    expect-from: "Insurer"

2026-02-02 * "Clinic" "b" ^b
  Liabilities:Card           -4.00 CAD
  Assets:AccountsReceivable   4.00 CAD
    expect-from: "Insurer"

2026-02-03 * "Clinic" "c" ^c
  Liabilities:Card           -6.00 CAD
  Assets:AccountsReceivable   6.00 CAD
    expect-from: "Insurer"
"""
    new, suggestions = _suggest(
        existing,
        """
2026-02-20 * "Insurer" "claim"
  Assets:Bank                10.00 CAD
  Assets:AccountsReceivable -10.00 CAD
""",
    )

    assert suggestions == [
        Review(
            0,
            (
                (Allocation("a", D("10.00")),),
                (Allocation("b", D("4.00")), Allocation("c", D("6.00"))),
            ),
            entry=new[0],
        )
    ]
    (tx,) = apply_suggestions(new, suggestions)
    assert tx.flag == "!"
    assert tx.links == frozenset()
    assert tx.meta["receivable-candidates"] == "a | b+c"


def test_linked_entries_in_the_batch_update_what_is_open() -> None:
    existing = """
2026-02-01 * "Therapist" "visit" ^t1
  Liabilities:Card          -152.00 CAD
  Assets:AccountsReceivable  152.00 CAD
    expect-from: "Insurer"
"""
    new, suggestions = _suggest(
        existing,
        """
2026-02-20 * "Insurer" "claim, already linked" ^t1
  Assets:Bank                152.00 CAD
  Assets:AccountsReceivable -152.00 CAD

2026-02-21 * "Insurer" "claim"
  Assets:Bank                152.00 CAD
  Assets:AccountsReceivable -152.00 CAD

2026-02-22 * "Therapist" "visit, already linked" ^t9
  Liabilities:Card          -152.00 CAD
  Assets:AccountsReceivable  152.00 CAD
    expect-from: "Insurer"

2026-02-23 * "Insurer" "claim"
  Assets:Bank                152.00 CAD
  Assets:AccountsReceivable -152.00 CAD
""",
    )

    assert suggestions == [
        Settlement(3, (Allocation("t9", D("152.00")),), entry=new[3])
    ]


def test_entries_without_a_clear_role_are_left_alone() -> None:
    _, suggestions = _suggest(
        "",
        """
2026-03-01 * "Store" "exchange: refund and new purchase in one"
  Assets:AccountsReceivable  30.00 CAD
  Assets:AccountsReceivable -30.00 CAD

2026-03-02 * "Store" "not a receivable"
  Liabilities:Card          -20.00 CAD
  Expenses:Shopping          20.00 CAD

2026-03-03 * "Hotel" "deposit on a trip" ^trip
  Liabilities:Card          -70.00 CAD
  Assets:AccountsReceivable  70.00 CAD
""",
    )

    assert suggestions == []


def test_apply_without_suggestions_returns_the_entries_unchanged() -> None:
    new = _txs("""
2026-03-02 * "Store" "not a receivable"
  Liabilities:Card          -20.00 CAD
  Expenses:Shopping          20.00 CAD
""")

    assert apply_suggestions(new, []) == new


def test_existing_ledger_may_contain_any_directive() -> None:
    entries, errors, _ = loader.load_string(HEADER + PAID_VISIT)
    assert not errors
    new = _txs("""
2026-03-01 * "Clinic" "visit"
  Liabilities:Card          -200.00 CAD
  Assets:AccountsReceivable  200.00 CAD
""")

    (suggestion,) = suggest_links(entries, new, _Links())

    assert isinstance(suggestion, NewReceivable)
    assert len(suggestion.parts) == 2


def test_linked_entry_whose_posting_has_no_single_link_changes_nothing() -> None:
    existing = """
2026-02-01 * "Therapist" "visit" ^t1
  Liabilities:Card          -152.00 CAD
  Assets:AccountsReceivable  152.00 CAD
    expect-from: "Insurer"
"""
    new, suggestions = _suggest(
        existing,
        """
2026-02-20 * "Insurer" "claim with two links, no receivable metadata" ^t1 ^other
  Assets:Bank                152.00 CAD
  Assets:AccountsReceivable -152.00 CAD

2026-02-21 * "Insurer" "claim"
  Assets:Bank                152.00 CAD
  Assets:AccountsReceivable -152.00 CAD
""",
    )

    assert suggestions == [
        Settlement(1, (Allocation("t1", D("152.00")),), entry=new[1])
    ]


def test_credit_in_two_currencies_is_left_alone() -> None:
    _, suggestions = _suggest(
        "",
        """
2026-02-20 * "Insurer" "mixed"
  Assets:Bank                 20.00 CAD
  Assets:Bank                 10.00 USD
  Assets:AccountsReceivable  -20.00 CAD
  Assets:AccountsReceivable  -10.00 USD
""",
    )

    assert suggestions == []


def test_apply_rejects_a_suggestion_for_another_entry_list() -> None:
    (purchase,) = _txs("""
2026-02-20 * "Shop" "purchase"
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
""")
    entries, _, _ = loader.load_string(HEADER)

    with pytest.raises(ValueError, match="made for a different entry"):
        apply_suggestions(entries, [NewReceivable(0, "x", (), entry=purchase)])


@pytest.mark.parametrize("index", [1, -1], ids=["past-the-end", "negative"])
def test_apply_rejects_a_suggestion_outside_the_entry_list(index: int) -> None:
    new = _txs("""
2026-02-20 * "Shop" "purchase"
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
""")

    with pytest.raises(ValueError, match="made for a different entry"):
        apply_suggestions(new, [NewReceivable(index, "x", (), entry=new[0])])


TWO_PURCHASES = """
2026-02-20 * "Shop" "first"
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD

2026-02-21 * "Store" "second"
  Liabilities:Card          -30.00 CAD
  Assets:AccountsReceivable  30.00 CAD
"""


def test_apply_rejects_entries_reordered_since_suggesting() -> None:
    new, suggestions = _suggest("", TWO_PURCHASES)

    with pytest.raises(ValueError, match="made for a different entry"):
        apply_suggestions(new[::-1], suggestions)


def test_apply_rejects_an_entry_edited_since_suggesting() -> None:
    new, suggestions = _suggest("", TWO_PURCHASES)
    edited = [new[0]._replace(narration="edited"), new[1]]

    with pytest.raises(ValueError, match="made for a different entry"):
        apply_suggestions(edited, suggestions)


def test_apply_rejects_a_second_suggestion_for_the_same_entry() -> None:
    new, suggestions = _suggest("", TWO_PURCHASES)

    with pytest.raises(ValueError, match="made for a different entry"):
        apply_suggestions(new, [suggestions[0], suggestions[0]])


def test_apply_accepts_an_unchanged_copy_of_the_entries() -> None:
    new, suggestions = _suggest("", TWO_PURCHASES)

    first, second = apply_suggestions(copy.deepcopy(new), suggestions)

    assert (first.links, second.links) == (frozenset({"new1"}), frozenset({"new2"}))


def test_suggestions_count_positions_among_all_new_entries() -> None:
    new, errors, _ = parser.parse_string("""
2026-03-01 balance Assets:Bank  0.00 CAD

2026-03-01 * "Store" "return pending"
  Liabilities:Card          -50.00 CAD
  Assets:AccountsReceivable  50.00 CAD
""")
    assert not errors, errors
    _, pending = new
    assert isinstance(pending, Transaction)

    suggestions = suggest_links([], new, _Links())

    assert suggestions == [NewReceivable(1, "new1", (), entry=pending)]
    _, purchase = apply_suggestions(new, suggestions)
    assert isinstance(purchase, Transaction)
    assert purchase.links == frozenset({"new1"})


def _unbooked(body: str) -> Transaction:
    entries, errors, _ = parser.parse_string(body)
    assert not errors, errors
    (tx,) = entries
    assert isinstance(tx, Transaction)
    return tx


ELIDED_CREDIT = """
2026-02-20 * "Insurer" "claim"
  Assets:Bank                10.00 CAD
  Assets:AccountsReceivable
"""


def _units_none(tx: Transaction) -> Transaction:
    return tx._replace(
        postings=[
            p._replace(units=None) if p.account == "Assets:AccountsReceivable" else p
            for p in tx.postings
        ]
    )


@pytest.mark.parametrize(
    "unbooked",
    [
        pytest.param(_unbooked(ELIDED_CREDIT), id="parsed-missing-amount"),
        pytest.param(
            _unbooked(ELIDED_CREDIT.replace("Receivable\n", "Receivable CAD\n")),
            id="parsed-missing-number",
        ),
        pytest.param(_units_none(_unbooked(ELIDED_CREDIT)), id="units-none"),
    ],
)
def test_entry_with_an_unbooked_receivable_amount_is_flagged(
    unbooked: Transaction,
) -> None:
    suggestions = suggest_links([], [unbooked], _Links())

    assert suggestions == [Review(0, (), entry=unbooked)]
    (tx,) = apply_suggestions([unbooked], suggestions)
    assert tx.flag == "!"
    assert "receivable-candidates" not in tx.meta


def test_linked_entry_with_an_unbooked_amount_gets_no_suggestion() -> None:
    linked = _unbooked(ELIDED_CREDIT.replace('"claim"\n', '"claim" ^v1\n'))
    assert linked.links == frozenset({"v1"})

    assert suggest_links([], [linked], _Links()) == []
