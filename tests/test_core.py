from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

import pytest
from beancount import loader
from beancount.core.data import Directive
from beancount.parser import parser

from beancount_receivables import (
    IssueKind,
    OpenItem,
    ReceivablesConfig,
    analyze_receivables,
)
from beancount_receivables.core import parse_config

CONFIG = ReceivablesConfig(cutoff=date(2026, 1, 1), grace_days=30)
TODAY = date(2026, 3, 1)

HEADER = """
2020-01-01 open Assets:AccountsReceivable
2020-01-01 open Liabilities:Card
2020-01-01 open Assets:Bank
2020-01-01 open Expenses:Shopping
2020-01-01 open Expenses:Health
2020-01-01 open Assets:Owed
"""


def _load(body: str) -> list[Directive]:
    entries, errors, _ = loader.load_string(HEADER + body)
    assert not errors, errors
    return list(entries)


def _kinds(body: str, today: date = TODAY) -> list[IssueKind]:
    report = analyze_receivables(_load(body), CONFIG, today)
    return [issue.kind for issue in report.issues]


def test_fully_refunded_item_is_closed() -> None:
    report = analyze_receivables(
        _load("""
2026-02-01 * "Shop" "purchase" ^r1 #alice
  Liabilities:Card          -50.00 CAD
  Assets:AccountsReceivable  50.00 CAD

2026-02-10 * "Shop" "refund" ^r1
  Liabilities:Card           50.00 CAD
  Assets:AccountsReceivable -50.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert report.open_items == ()
    assert report.issues == ()
    assert report.balance == {"CAD": Decimal("0.00")}


def test_open_item_within_grace_period_is_reported_without_issue() -> None:
    report = analyze_receivables(
        _load("""
2026-02-15 * "Shop" "purchase" ^r1 #alice
  Liabilities:Card          -80.46 CAD
  Assets:AccountsReceivable  80.46 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert report.issues == ()
    (item,) = report.open_items
    assert item.link == "r1"
    assert item.payer == "Shop"
    assert item.tags == ("alice",)
    assert item.opened == date(2026, 2, 15)
    assert item.expected_by == date(2026, 3, 17)
    assert item.owed == Decimal("80.46")
    assert item.received == Decimal("0")
    assert item.outstanding == Decimal("80.46")
    assert item.currency == "CAD"
    assert not item.is_overdue(TODAY)
    assert report.tracked_outstanding() == {"CAD": Decimal("80.46")}


def test_partial_refund_leaves_remainder_open() -> None:
    report = analyze_receivables(
        _load("""
2026-02-15 * "Clinic" "visit" ^r1
  Liabilities:Card          -198.00 CAD
  Assets:AccountsReceivable  152.00 CAD
  Expenses:Health             46.00 CAD

2026-02-20 * "Insurer" "claim" ^r1
  Assets:Bank                100.00 CAD
  Assets:AccountsReceivable -100.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    (item,) = report.open_items
    assert item.received == Decimal("100.00")
    assert item.outstanding == Decimal("52.00")


def test_write_off_with_same_link_closes_item() -> None:
    report = analyze_receivables(
        _load("""
2026-01-05 * "Clinic" "visit" ^r1
  Liabilities:Card          -387.70 CAD
  Assets:AccountsReceivable  387.70 CAD

2026-01-20 * "Insurer" "claim" ^r1
  Assets:Bank                370.80 CAD
  Assets:AccountsReceivable -370.80 CAD

2026-01-21 * "Insurer" "not covered" ^r1
  Expenses:Health             16.90 CAD
  Assets:AccountsReceivable  -16.90 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert report.open_items == ()
    assert report.issues == ()


def test_overdue_item_raises_issue_after_grace_days() -> None:
    body = """
2026-01-10 * "Shop" "purchase" ^r1
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
"""
    assert _kinds(body, today=date(2026, 2, 9)) == []
    assert _kinds(body, today=date(2026, 2, 10)) == [IssueKind.OVERDUE]


def test_expect_by_metadata_overrides_grace_days() -> None:
    report = analyze_receivables(
        _load("""
2026-01-10 * "Shop" "purchase" ^r1
  expect-by: 2026-06-30
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert report.issues == ()
    assert report.open_items[0].expected_by == date(2026, 6, 30)


def test_first_expect_by_among_the_debits_sets_the_due_date() -> None:
    report = analyze_receivables(
        _load("""
2026-01-10 * "Shop" "purchase" ^r1
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD

2026-01-20 * "Shop" "purchase" ^r1
  expect-by: 2026-06-30
  Liabilities:Card          -10.00 CAD
  Assets:AccountsReceivable  10.00 CAD

2026-01-30 * "Shop" "purchase" ^r1
  expect-by: 2026-07-31
  Liabilities:Card          -10.00 CAD
  Assets:AccountsReceivable  10.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert report.open_items[0].expected_by == date(2026, 6, 30)


def test_invalid_expect_by_is_an_issue_and_falls_back_to_grace_days() -> None:
    report = analyze_receivables(
        _load("""
2026-02-20 * "Shop" "purchase" ^r1
  expect-by: "soon"
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert [i.kind for i in report.issues] == [IssueKind.INVALID_METADATA]
    assert report.open_items[0].expected_by == date(2026, 3, 22)


def test_expect_from_metadata_overrides_payee() -> None:
    report = analyze_receivables(
        _load("""
2026-02-20 * "Clinic" "visit" ^r1
  expect-from: "Insurer"
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert report.open_items[0].payer == "Insurer"


def test_payer_falls_back_to_narration_without_payee() -> None:
    report = analyze_receivables(
        _load("""
2026-02-20 * "lent to friend" ^r1
  Assets:Bank               -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert report.open_items[0].payer == "lent to friend"


@pytest.mark.parametrize("sign", ["", "-"], ids=["debit", "credit"])
def test_unlinked_posting_after_cutoff_is_an_issue(sign: str) -> None:
    flip = "-" if sign == "" else ""
    assert _kinds(f"""
2026-02-01 * "Shop" "purchase"
  Liabilities:Card          {flip}20.00 CAD
  Assets:AccountsReceivable {sign}20.00 CAD
""") == [IssueKind.UNLINKED]


def test_unbooked_postings_are_ignored() -> None:
    # Straight from the parser, as an importer's entries can be: not booked.
    entries, errors, _ = parser.parse_string("""
2026-02-20 * "Insurer" "claim"
  Assets:Bank                10.00 CAD
  Assets:AccountsReceivable
""")
    assert not errors, errors

    report = analyze_receivables(entries, CONFIG, TODAY)

    assert report.issues == ()
    assert report.balance == {}


def test_entries_before_cutoff_are_ignored() -> None:
    report = analyze_receivables(
        _load("""
2025-12-31 * "Shop" "purchase"
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD

2025-12-31 * "Shop" "purchase" ^old
  Liabilities:Card          -30.00 CAD
  Assets:AccountsReceivable  30.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert report.issues == ()
    assert report.open_items == ()
    assert report.balance == {"CAD": Decimal("50.00")}
    assert report.tracked_outstanding() == {}
    assert report.untracked_balance() == {"CAD": Decimal("50.00")}


def test_credit_on_a_legacy_link_is_ignored() -> None:
    assert (
        _kinds("""
2025-12-01 * "Shop" "purchase" ^old
  Liabilities:Card          -30.00 CAD
  Assets:AccountsReceivable  30.00 CAD

2026-01-15 * "Shop" "refund" ^old
  Liabilities:Card           20.00 CAD
  Assets:AccountsReceivable -20.00 CAD
""")
        == []
    )


def test_credit_without_a_debit_is_overpaid() -> None:
    assert _kinds("""
2026-02-15 * "Insurer" "claim" ^r1
  Assets:Bank                70.00 CAD
  Assets:AccountsReceivable -70.00 CAD
""") == [IssueKind.OVERPAID]


def test_credits_above_the_debits_are_overpaid() -> None:
    report = analyze_receivables(
        _load("""
2026-02-10 * "Shop" "return" ^r1
  Liabilities:Card          -100.00 CAD
  Assets:AccountsReceivable  100.00 CAD

2026-02-20 * "Shop" "refund" ^r1
  Assets:Bank                120.00 CAD
  Assets:AccountsReceivable -120.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    (issue,) = report.issues
    assert issue.kind == IssueKind.OVERPAID
    assert "20.00 CAD more" in issue.message
    assert report.open_items == ()


def test_extra_links_without_posting_link_are_ambiguous() -> None:
    assert _kinds("""
2026-02-15 * "Hotel" "deposit" ^r1 ^trip
  Liabilities:Card          -70.00 CAD
  Assets:AccountsReceivable  70.00 CAD
""") == [IssueKind.AMBIGUOUS_LINK]


def test_posting_receivable_metadata_splits_one_payout_across_items() -> None:
    report = analyze_receivables(
        _load("""
2026-02-10 * "Clinic" "visit 1" ^r1
  Liabilities:Card          -152.00 CAD
  Assets:AccountsReceivable  152.00 CAD

2026-02-11 * "Clinic" "visit 2" ^r2
  Liabilities:Card          -152.00 CAD
  Assets:AccountsReceivable  152.00 CAD

2026-02-20 * "Insurer" "claim" ^r1 ^r2
  Assets:Bank                250.00 CAD
  Assets:AccountsReceivable -152.00 CAD
    receivable: "r1"
  Assets:AccountsReceivable  -98.00 CAD
    receivable: "^r2"
"""),
        CONFIG,
        TODAY,
    )

    assert report.issues == ()
    (item,) = report.open_items
    assert item.link == "r2"
    assert item.outstanding == Decimal("54.00")


def test_posting_receivable_metadata_must_name_a_transaction_link() -> None:
    assert _kinds("""
2026-02-20 * "Shop" "purchase" ^r1
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
    receivable: "typo"
""") == [IssueKind.AMBIGUOUS_LINK]


def test_open_items_are_sorted_oldest_first() -> None:
    report = analyze_receivables(
        _load("""
2026-02-20 * "B" "later" ^r2
  Liabilities:Card          -10.00 CAD
  Assets:AccountsReceivable  10.00 CAD

2026-02-10 * "A" "earlier" ^r1
  Liabilities:Card          -10.00 CAD
  Assets:AccountsReceivable  10.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert [item.link for item in report.open_items] == ["r1", "r2"]


@pytest.mark.parametrize(
    ("config_str", "expected"),
    [
        (
            "{'cutoff': '2026-11-01', 'days': 30}",
            ReceivablesConfig(date(2026, 11, 1), 30),
        ),
        (
            "{'cutoff': '2026-11-01', 'account': 'Assets:Owed'}",
            ReceivablesConfig(date(2026, 11, 1), 30, "Assets:Owed"),
        ),
        ("{'cutoff': '2026-11-01'}", ReceivablesConfig(date(2026, 11, 1), 30)),
    ],
)
def test_parse_config(config_str: str, expected: ReceivablesConfig) -> None:
    assert parse_config(config_str) == expected


@pytest.mark.parametrize(
    ("config_str", "message"),
    [
        (None, "config is required"),
        ("", "config is required"),
        ("cutoff 2026-11-01", "must look like {'cutoff': "),
        (
            "{{'cutoff': '2026-11-01'}}",
            "must look like {'cutoff': 'YYYY-MM-DD', 'days': 30}, "
            "not {{'cutoff': '2026-11-01'}}",
        ),
        ("['cutoff']", "'days': 30}, not ['cutoff']"),
        ("{'days': 30}", "needs a 'cutoff' date"),
        ("{'cutoff': 'yesterday'}", "invalid receivables cutoff"),
        ("{'cutoff': '2026-11-01', 'days': -1}", "'days' must be"),
        ("{'cutoff': '2026-11-01', 'days': 'thirty'}", "'days' must be"),
        ("{'cutoff': '2026-11-01', 'days': True}", "'days' must be"),
        ("{'cutoff': '2026-11-01', 'typo': 1}", "unknown receivables config keys"),
        (
            "{'cutoff': '2026-11-01', 'typo': 1, 2: 3}",
            "unknown receivables config keys: ['typo', 2]",
        ),
        ("{'cutoff': '2026-11-01', 'account': 'NoColon'}", "'account' must be"),
        ("{'cutoff': '2026-11-01', 'account': 3}", "'account' must be"),
    ],
)
def test_parse_config_rejects_invalid_input(
    config_str: str | None, message: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(message)):
        parse_config(config_str)


def test_new_debit_reusing_pre_cutoff_link_is_an_issue() -> None:
    assert _kinds("""
2025-07-01 * "Clinic" "old visit" ^old
  Liabilities:Card          -30.00 CAD
  Assets:AccountsReceivable  30.00 CAD

2026-01-15 * "Clinic" "new visit" ^old
  Liabilities:Card          -40.00 CAD
  Assets:AccountsReceivable  40.00 CAD
""") == [IssueKind.LEGACY_LINK_REUSED]


def test_tags_are_collected_from_every_debit() -> None:
    report = analyze_receivables(
        _load("""
2026-02-10 * "Hotel" "deposit" ^r1 #trip
  Liabilities:Card          -10.00 CAD
  Assets:AccountsReceivable  10.00 CAD

2026-02-11 * "Hotel" "second deposit" ^r1 #work
  Liabilities:Card          -10.00 CAD
  Assets:AccountsReceivable  10.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    assert report.open_items[0].tags == ("trip", "work")


def test_balances_are_kept_per_currency() -> None:
    report = analyze_receivables(
        _load("""
2026-02-10 * "Hotel" "deposit" ^r1
  Liabilities:Card          -200.00 EUR
  Assets:AccountsReceivable  200.00 EUR

2026-02-11 * "Store" "laptop" ^r2
  Liabilities:Card         -1400.00 USD
  Assets:AccountsReceivable 1400.00 USD

2025-12-01 * "Friend" "legacy loan"
  Liabilities:Card           -80.00 USD
  Assets:AccountsReceivable   80.00 USD
"""),
        CONFIG,
        TODAY,
    )

    assert report.balance == {"EUR": Decimal("200.00"), "USD": Decimal("1480.00")}
    assert report.tracked_outstanding() == {
        "EUR": Decimal("200.00"),
        "USD": Decimal("1400.00"),
    }
    assert report.untracked_balance() == {
        "EUR": Decimal("0.00"),
        "USD": Decimal("80.00"),
    }


def test_custom_account_is_tracked_and_default_ignored() -> None:
    config = ReceivablesConfig(cutoff=date(2026, 1, 1), account="Assets:Owed")
    report = analyze_receivables(
        _load("""
2026-02-10 * "Friend" "lent" ^r1
  Liabilities:Card  -25.00 CAD
  Assets:Owed        25.00 CAD

2026-02-11 * "Shop" "unlinked, but not the tracked account"
  Liabilities:Card          -5.00 CAD
  Assets:AccountsReceivable  5.00 CAD
"""),
        config,
        TODAY,
    )

    assert report.issues == ()
    assert [item.link for item in report.open_items] == ["r1"]
    assert report.balance == {"CAD": Decimal("25.00")}


def test_split_debit_in_one_transaction_is_one_item() -> None:
    report = analyze_receivables(
        _load("""
2026-02-10 * "Clinic" "visit" ^r1
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  140.00 CAD
  Assets:AccountsReceivable   35.00 CAD

2026-02-20 * "Insurer" "claim" ^r1
  Assets:Bank                140.00 CAD
  Assets:AccountsReceivable -140.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    (item,) = report.open_items
    assert item.owed == Decimal("175.00")
    assert item.outstanding == Decimal("35.00")


def test_several_unlinked_postings_in_one_transaction_raise_one_issue() -> None:
    assert _kinds("""
2026-02-10 * "Clinic" "visit"
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  140.00 CAD
  Assets:AccountsReceivable   35.00 CAD
""") == [IssueKind.UNLINKED]


SPLIT_VISIT = """
2026-02-10 * "Clinic" "visit" ^r1
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  140.00 CAD
    expect-from: "Insurer"
  Assets:AccountsReceivable   35.00 CAD
    expect-from: "Employer plan"
"""


def _parts(item: OpenItem) -> list[tuple[str, Decimal, Decimal]]:
    return [(p.payer, p.expected, p.outstanding) for p in item.parts]


def test_posting_expect_from_gives_each_part_its_payer() -> None:
    report = analyze_receivables(_load(SPLIT_VISIT), CONFIG, TODAY)

    (item,) = report.open_items
    assert _parts(item) == [
        ("Insurer", Decimal("140.00"), Decimal("140.00")),
        ("Employer plan", Decimal("35.00"), Decimal("35.00")),
    ]
    assert item.payer == "Insurer, Employer plan"


def test_each_debit_posting_is_its_own_part_even_for_one_payer() -> None:
    report = analyze_receivables(
        _load("""
2026-02-01 * "Clinic" "visit" ^r1
  Liabilities:Card          -150.00 CAD
  Assets:AccountsReceivable  100.00 CAD
  Assets:AccountsReceivable   50.00 CAD

2026-02-10 * "Clinic" "follow-up" ^r1
  Liabilities:Card           -20.00 CAD
  Assets:AccountsReceivable   20.00 CAD
"""),
        CONFIG,
        TODAY,
    )

    (item,) = report.open_items
    assert [(p.payer, p.opened, p.expected) for p in item.parts] == [
        ("Clinic", date(2026, 2, 1), Decimal("100.00")),
        ("Clinic", date(2026, 2, 1), Decimal("50.00")),
        ("Clinic", date(2026, 2, 10), Decimal("20.00")),
    ]


def test_credit_settles_the_part_of_its_payer() -> None:
    report = analyze_receivables(
        _load(
            SPLIT_VISIT
            + """
2026-02-20 * "Employer plan" "claim" ^r1
  Assets:Bank                35.00 CAD
  Assets:AccountsReceivable -35.00 CAD
"""
        ),
        CONFIG,
        TODAY,
    )

    (item,) = report.open_items
    assert item.outstanding == Decimal("140.00")
    assert _parts(item) == [
        ("Insurer", Decimal("140.00"), Decimal("140.00")),
        ("Employer plan", Decimal("35.00"), Decimal("0.00")),
    ]
    assert item.payer == "Insurer"


def test_credit_without_payee_is_matched_by_its_narration() -> None:
    report = analyze_receivables(
        _load(
            SPLIT_VISIT
            + """
2026-02-20 * "Employer plan" ^r1
  Assets:Bank                35.00 CAD
  Assets:AccountsReceivable -35.00 CAD
"""
        ),
        CONFIG,
        TODAY,
    )

    assert _parts(report.open_items[0]) == [
        ("Insurer", Decimal("140.00"), Decimal("140.00")),
        ("Employer plan", Decimal("35.00"), Decimal("0.00")),
    ]


def test_payer_match_ignores_case_and_surrounding_space() -> None:
    report = analyze_receivables(
        _load(
            SPLIT_VISIT
            + """
2026-02-20 * " INSURER " "claim" ^r1
  Assets:Bank                140.00 CAD
  Assets:AccountsReceivable -140.00 CAD
"""
        ),
        CONFIG,
        TODAY,
    )

    assert report.open_items[0].payer == "Employer plan"


def test_credit_from_someone_else_settles_oldest_parts_first() -> None:
    report = analyze_receivables(
        _load(
            SPLIT_VISIT
            + """
2026-02-20 * "Clinic" "not covered" ^r1
  Expenses:Health            150.00 CAD
  Assets:AccountsReceivable -150.00 CAD
"""
        ),
        CONFIG,
        TODAY,
    )

    (item,) = report.open_items
    assert _parts(item) == [
        ("Insurer", Decimal("140.00"), Decimal("0.00")),
        ("Employer plan", Decimal("35.00"), Decimal("25.00")),
    ]


def test_payer_overpaying_its_part_spills_into_other_parts() -> None:
    report = analyze_receivables(
        _load(
            SPLIT_VISIT
            + """
2026-02-20 * "Insurer" "claim" ^r1
  Assets:Bank                150.00 CAD
  Assets:AccountsReceivable -150.00 CAD
"""
        ),
        CONFIG,
        TODAY,
    )

    assert _parts(report.open_items[0]) == [
        ("Insurer", Decimal("140.00"), Decimal("0.00")),
        ("Employer plan", Decimal("35.00"), Decimal("25.00")),
    ]


def test_posting_expect_from_wins_over_transaction_expect_from() -> None:
    report = analyze_receivables(
        _load("""
2026-02-10 * "Clinic" "visit" ^r1
  expect-from: "Insurer"
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  140.00 CAD
  Assets:AccountsReceivable   35.00 CAD
    expect-from: "Employer plan"
"""),
        CONFIG,
        TODAY,
    )

    assert [p.payer for p in report.open_items[0].parts] == [
        "Insurer",
        "Employer plan",
    ]


def test_overdue_message_names_only_payers_still_owing() -> None:
    report = analyze_receivables(
        _load(
            SPLIT_VISIT
            + """
2026-02-20 * "Insurer" "claim" ^r1
  Assets:Bank                140.00 CAD
  Assets:AccountsReceivable -140.00 CAD
"""
        ),
        CONFIG,
        date(2026, 6, 1),
    )

    (issue,) = report.issues
    assert issue.message == (
        "^r1: 35.00 CAD from Employer plan was expected by 2026-03-12"
    )
