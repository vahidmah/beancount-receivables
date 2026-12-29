from __future__ import annotations

from decimal import Decimal

import pytest
from beancount import loader
from beancount.core.data import Directive

from beancount_receivables.splits import Share, apply_split, learn_splits

HEADER = """
2020-01-01 open Assets:AccountsReceivable
2020-01-01 open Assets:Owed
2020-01-01 open Liabilities:Card
2020-01-01 open Assets:Bank
2020-01-01 open Expenses:Health
"""


def _load(body: str) -> list[Directive]:
    entries, errors, _ = loader.load_string(HEADER + body)
    assert not errors, errors
    return list(entries)


def _visit(day: str, link: str, *payouts: tuple[str, str]) -> str:
    text = f"""
2026-{day} * "Clinic" "visit" ^{link}
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  175.00 CAD
"""
    for payer, amount in payouts:
        text += f"""
2026-{day} * "{payer}" "claim" ^{link}
  Assets:Bank                {amount} CAD
  Assets:AccountsReceivable -{amount} CAD
"""
    return text


def test_learns_each_payers_share_of_a_fully_paid_item() -> None:
    splits = learn_splits(
        _load(_visit("03-04", "v1", ("Insurer", "140.00"), ("Employer plan", "35.00")))
    )

    assert splits["clinic"] == (
        Share("Insurer", Decimal("0.8")),
        Share("Employer plan", Decimal("0.2")),
    )


def test_most_recent_fully_paid_item_wins() -> None:
    splits = learn_splits(
        _load(
            _visit("03-04", "v1", ("Insurer", "140.00"), ("Employer plan", "35.00"))
            + _visit("04-04", "v2", ("Insurer", "122.50"), ("Employer plan", "52.50"))
        )
    )

    assert splits["clinic"] == (
        Share("Insurer", Decimal("0.7")),
        Share("Employer plan", Decimal("0.3")),
    )


def test_item_closed_by_a_write_off_is_skipped() -> None:
    writeoff = """
2026-04-05 * "Clinic" "not covered" ^v2
  Expenses:Health            35.00 CAD
  Assets:AccountsReceivable -35.00 CAD
"""
    splits = learn_splits(
        _load(
            _visit("03-04", "v1", ("Insurer", "175.00"))
            + _visit("04-04", "v2", ("Insurer", "140.00"))
            + writeoff
        )
    )

    assert splits["clinic"] == (Share("Insurer", Decimal("1")),)


def test_refund_to_a_card_counts_as_a_payment() -> None:
    body = """
2026-03-04 * "Shop" "return" ^r1
  Liabilities:Card          -60.00 CAD
  Assets:AccountsReceivable  60.00 CAD

2026-03-10 * "Shop" "refund" ^r1
  Liabilities:Card           60.00 CAD
  Assets:AccountsReceivable -60.00 CAD
"""
    assert learn_splits(_load(body)) == {"shop": (Share("Shop", Decimal("1")),)}


def test_overpaid_item_is_not_learned_from() -> None:
    splits = learn_splits(
        _load(_visit("03-04", "v1", ("Insurer", "175.00"), ("Employer plan", "35.00")))
    )

    assert "clinic" not in splits


def test_payee_without_a_fully_paid_item_has_no_split() -> None:
    splits = learn_splits(
        _load(
            _visit("03-04", "v1", ("Insurer", "140.00"))  # still owes 35.00
            + """
2026-03-05 * "Clinic" "not covered" ^v1
  Expenses:Health            35.00 CAD
  Assets:AccountsReceivable -35.00 CAD
"""
        )
    )

    assert "clinic" not in splits


def test_open_items_are_not_learned_from() -> None:
    assert learn_splits(_load(_visit("03-04", "v1", ("Insurer", "140.00")))) == {}


def test_same_payer_in_several_credits_is_combined() -> None:
    splits = learn_splits(
        _load(_visit("03-04", "v1", ("insurer", "100.00"), ("Insurer ", "75.00")))
    )

    assert splits["clinic"] == (Share("insurer", Decimal("1")),)


def test_payee_lookup_ignores_case_and_spaces() -> None:
    body = _visit("03-04", "v1", ("Insurer", "175.00")).replace(
        '"Clinic"', '" CLINIC "'
    )

    assert "clinic" in learn_splits(_load(body))


def test_other_accounts_are_ignored_unless_configured() -> None:
    body = """
2026-03-04 * "Friend" "lent" ^l1
  Liabilities:Card  -50.00 CAD
  Assets:Owed        50.00 CAD

2026-03-10 * "Friend" "paid back" ^l1
  Assets:Bank        50.00 CAD
  Assets:Owed       -50.00 CAD
"""
    assert learn_splits(_load(body)) == {}
    assert learn_splits(_load(body), account="Assets:Owed") == {
        "friend": (Share("Friend", Decimal("1")),)
    }


def test_each_currency_of_a_link_is_its_own_item() -> None:
    body = (
        _visit("03-04", "v1", ("Insurer", "175.00"))
        + """
2026-03-05 * "Clinic" "visit, billed in USD" ^v1
  Liabilities:Card          -50.00 USD
  Assets:AccountsReceivable  50.00 USD
"""
    )

    assert learn_splits(_load(body)) == {"clinic": (Share("Insurer", Decimal("1")),)}


def test_payee_and_payer_fall_back_to_the_narration() -> None:
    body = """
2026-03-04 * "Clinic" ^v1
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  175.00 CAD

2026-03-20 * "Insurer" ^v1
  Assets:Bank                175.00 CAD
  Assets:AccountsReceivable -175.00 CAD
"""

    assert learn_splits(_load(body)) == {"clinic": (Share("Insurer", Decimal("1")),)}


def test_unlinked_entries_are_ignored() -> None:
    body = _visit("03-04", "v1", ("Insurer", "175.00")).replace(" ^v1", "")

    assert learn_splits(_load(body)) == {}


@pytest.mark.parametrize(
    ("amount", "shares", "expected"),
    [
        (
            Decimal("200.00"),
            (Share("Insurer", Decimal("0.8")), Share("Plan", Decimal("0.2"))),
            [("Insurer", Decimal("160.00")), ("Plan", Decimal("40.00"))],
        ),
        (
            Decimal("100.01"),
            (Share("A", Decimal(1) / 3), Share("B", Decimal(2) / 3)),
            [("A", Decimal("33.34")), ("B", Decimal("66.67"))],
        ),
        (
            Decimal("152.00"),
            (Share("Insurer", Decimal("1")),),
            [("Insurer", Decimal("152.00"))],
        ),
    ],
)
def test_apply_split_rounds_and_gives_remainder_to_last_part(
    amount: Decimal, shares: tuple[Share, ...], expected: list[tuple[str, Decimal]]
) -> None:
    parts = apply_split(amount, shares)

    assert parts == expected
    assert sum(value for _, value in parts) == amount


def test_apply_split_rejects_no_shares() -> None:
    with pytest.raises(ValueError, match="at least one share"):
        apply_split(Decimal("10.00"), ())


def test_item_with_two_purchases_is_learned_from_its_whole_amount() -> None:
    body = """
2026-03-04 * "Clinic" "visit" ^v1
  Liabilities:Card          -100.00 CAD
  Assets:AccountsReceivable  100.00 CAD

2026-03-06 * "Clinic lab" "follow-up test" ^v1
  Liabilities:Card          -100.00 CAD
  Assets:AccountsReceivable  100.00 CAD

2026-03-20 * "Insurer" "claim" ^v1
  Assets:Bank                150.00 CAD
  Assets:AccountsReceivable -150.00 CAD

2026-03-21 * "Employer plan" "claim" ^v1
  Assets:Bank                 50.00 CAD
  Assets:AccountsReceivable  -50.00 CAD
"""
    splits = learn_splits(_load(body))

    assert list(splits) == ["clinic"]
    assert splits["clinic"] == (
        Share("Insurer", Decimal("0.75")),
        Share("Employer plan", Decimal("0.25")),
    )


def test_same_day_items_are_ordered_by_link() -> None:
    splits = learn_splits(
        _load(
            _visit("03-04", "v2", ("Insurer", "175.00"))
            + _visit("03-04", "v1", ("Insurer", "140.00"), ("Employer plan", "35.00"))
        )
    )

    assert splits["clinic"] == (Share("Insurer", Decimal("1")),)


def test_apply_split_rejects_non_finite_amounts() -> None:
    with pytest.raises(ValueError, match="finite"):
        apply_split(Decimal("NaN"), (Share("Insurer", Decimal("1")),))
