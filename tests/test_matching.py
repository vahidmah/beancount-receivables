from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from beancount_receivables import Allocation
from beancount_receivables.matching import OpenPart, match_credit

D = Decimal


def _part(
    link: str, payer: str, amount: str, day: int = 1, currency: str = "CAD"
) -> OpenPart:
    return OpenPart(link, payer, date(2026, 3, day), currency, D(amount))


def _match(
    parts: list[OpenPart], payer: str, amount: str, day: int = 28
) -> list[tuple[Allocation, ...]]:
    result = match_credit(parts, payer, D(amount), "CAD", date(2026, 3, day))
    assert result.exhaustive
    return list(result.options)


def test_single_part_with_the_same_amount_matches() -> None:
    parts = [_part("v1", "Insurer", "35.00"), _part("v2", "Insurer", "140.00")]

    assert _match(parts, "Insurer", "35.00") == [(Allocation("v1", D("35.00")),)]


def test_no_part_with_that_amount_gives_no_option() -> None:
    assert _match([_part("v1", "Insurer", "35.00")], "Insurer", "36.00") == []


def test_parts_of_other_payers_currencies_or_later_dates_are_ignored() -> None:
    parts = [
        _part("other-payer", "Employer plan", "35.00"),
        _part("other-currency", "Insurer", "35.00", currency="USD"),
        _part("later", "Insurer", "35.00", day=29),
    ]

    assert _match(parts, "Insurer", "35.00", day=28) == []


def test_part_opened_on_the_credits_date_matches() -> None:
    parts = [_part("same-day", "Insurer", "35.00", day=28)]

    assert _match(parts, "Insurer", "35.00", day=28) == [
        (Allocation("same-day", D("35.00")),)
    ]


def test_payer_name_ignores_case() -> None:
    assert _match([_part("v1", "Insurer", "35.00")], " INSURER ", "35.00") != []


def test_one_credit_can_pay_several_items() -> None:
    parts = [
        _part("claim-a", "Insurer", "152.00", day=2),
        _part("claim-b", "Insurer", "140.00", day=3),
        _part("old", "Insurer", "500.00", day=1),
    ]

    assert _match(parts, "Insurer", "292.00") == [
        (Allocation("claim-a", D("152.00")), Allocation("claim-b", D("140.00"))),
    ]


def test_identical_parts_are_interchangeable_and_oldest_are_taken() -> None:
    parts = [_part(f"v{day}", "Insurer", "152.00", day=day) for day in (9, 3, 5, 7, 1)]

    assert _match(parts, "Insurer", "608.00") == [
        tuple(Allocation(f"v{day}", D("152.00")) for day in (1, 3, 5, 7)),
    ]
    assert _match(parts, "Insurer", "304.00") == [
        (Allocation("v1", D("152.00")), Allocation("v3", D("152.00"))),
    ]


def test_combinations_that_settle_different_items_are_all_returned() -> None:
    parts = [
        _part("a", "Insurer", "152.00", day=1),
        _part("b", "Insurer", "152.00", day=2),
        _part("c", "Insurer", "164.00", day=3),
        _part("d", "Insurer", "140.00", day=4),
    ]

    options = _match(parts, "Insurer", "304.00")

    assert sorted(options) == sorted(
        [
            (Allocation("a", D("152.00")), Allocation("b", D("152.00"))),
            (Allocation("c", D("164.00")), Allocation("d", D("140.00"))),
        ]
    )


def test_two_parts_of_one_link_become_one_allocation() -> None:
    parts = [_part("v1", "Insurer", "100.00"), _part("v1", "Insurer", "50.00", day=2)]

    assert _match(parts, "Insurer", "150.00") == [(Allocation("v1", D("150.00")),)]


def test_unique_is_the_only_option_of_a_finished_search() -> None:
    parts = [_part("v1", "Insurer", "35.00"), _part("v2", "Insurer", "140.00")]

    result = match_credit(parts, "Insurer", D("35.00"), "CAD", date(2026, 3, 28))

    assert result.unique == (Allocation("v1", D("35.00")),)


def test_several_options_are_not_unique() -> None:
    parts = [
        _part("a", "Insurer", "10"),
        _part("b", "Insurer", "4"),
        _part("c", "Insurer", "6"),
    ]

    result = match_credit(parts, "Insurer", D("10"), "CAD", date(2026, 3, 28))

    assert len(result.options) == 2
    assert result.unique is None


def test_search_stops_at_the_option_limit() -> None:
    parts = [_part(f"v{i}", "Insurer", str(i)) for i in range(1, 9)]

    result = match_credit(parts, "Insurer", D("10"), "CAD", date(2026, 3, 28), limit=3)

    assert len(result.options) == 3
    assert result.unique is None


def test_search_that_runs_out_of_steps_is_never_unique() -> None:
    # 300.00 is found at once, but the small parts (780.39 in total) could
    # still add up to 300.00 another way: the search must not call it unique.
    parts = [_part("exact", "Insurer", "300.00")]
    parts += [_part(f"v{i}", "Insurer", f"{i}.01") for i in range(1, 40)]

    result = match_credit(
        parts, "Insurer", D("300.00"), "CAD", date(2026, 3, 28), max_steps=50
    )

    assert result.options == ((Allocation("exact", D("300.00")),),)
    assert not result.exhaustive
    assert result.unique is None


def test_limit_below_two_is_rejected() -> None:
    with pytest.raises(ValueError, match="limit"):
        match_credit([], "Insurer", D("1"), "CAD", date(2026, 3, 28), limit=1)
