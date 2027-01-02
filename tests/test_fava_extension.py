from __future__ import annotations

import html
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fava.application import create_app
from fava.core import FavaLedger

from beancount_receivables.fava_extension import OpenReceivablesReport

PLUGIN = (
    "plugin \"beancount_receivables.plugin\" \"{'cutoff': '2026-01-01', 'days': 30}\"\n"
)
EXTENSION = (
    '2020-01-01 custom "fava-extension" "beancount_receivables.fava_extension"\n'
)
MISSING_PLUGIN = (
    "the ledger has no beancount_receivables.plugin line. Add one, for example: "
    "plugin \"beancount_receivables.plugin\" \"{'cutoff': 'YYYY-MM-DD', 'days': 30}\""
)
BODY = """
2020-01-01 open Assets:AccountsReceivable
2020-01-01 open Liabilities:Card

2025-06-01 * "Old shop" "legacy purchase"
  Liabilities:Card          -10.00 CAD
  Assets:AccountsReceivable  10.00 CAD

2026-01-10 * "Shop" "purchase" ^r1 #alice
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD

2026-01-12 * "Store" "return"
  Liabilities:Card           5.00 CAD
  Assets:AccountsReceivable -5.00 CAD
"""


def _ledger(tmp_path: Path, header: str) -> Path:
    path = tmp_path / "ledger.beancount"
    path.write_text(header + BODY, encoding="utf-8")
    return path


def test_report_uses_plugin_config(tmp_path: Path) -> None:
    ledger = FavaLedger(str(_ledger(tmp_path, PLUGIN)))

    report = OpenReceivablesReport(ledger).receivables(date(2026, 1, 20))

    (item,) = report.open_items
    assert item.link == "r1"
    assert not item.is_overdue(report.as_of)
    assert item.tags == ("alice",)
    assert report.balance == {"CAD": Decimal("25.00")}
    assert report.untracked_balance() == {"CAD": Decimal("5.00")}


def test_report_finds_its_plugin_among_others(tmp_path: Path) -> None:
    other = 'plugin "beancount.plugins.auto_accounts"\n'
    ledger = FavaLedger(str(_ledger(tmp_path, other + PLUGIN)))

    report = OpenReceivablesReport(ledger).receivables(date(2026, 1, 20))

    assert [item.link for item in report.open_items] == ["r1"]


def test_report_without_plugin_explains_how_to_enable(tmp_path: Path) -> None:
    ledger = FavaLedger(str(_ledger(tmp_path, "")))

    with pytest.raises(ValueError, match=re.escape(MISSING_PLUGIN)):
        OpenReceivablesReport(ledger).receivables(date(2026, 1, 20))


def test_report_with_invalid_plugin_config_names_the_bad_value(tmp_path: Path) -> None:
    bad = PLUGIN.replace("'days': 30", "'days': -1")
    assert bad != PLUGIN
    ledger = FavaLedger(str(_ledger(tmp_path, bad)))

    with pytest.raises(ValueError, match=r"'days'.*-1"):
        OpenReceivablesReport(ledger).receivables(date(2026, 1, 20))


def test_report_page_renders(tmp_path: Path) -> None:
    app = create_app([_ledger(tmp_path, PLUGIN + EXTENSION)])
    app.testing = True

    (slug,) = app.config["LEDGERS"].ledgers_by_slug
    response = app.test_client().get(f"/{slug}/extension/OpenReceivablesReport/")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "^r1" in page
    assert "[unlinked]" in page
    assert "alice" in page


@pytest.mark.parametrize(
    ("plugin_line", "message"),
    [
        pytest.param("", MISSING_PLUGIN, id="missing plugin line"),
        pytest.param(
            PLUGIN.replace("'days': 30", "'days': -1"),
            "receivables 'days' must be a non-negative int: -1",
            id="invalid config",
        ),
    ],
)
def test_report_page_explains_a_config_problem(
    tmp_path: Path, plugin_line: str, message: str
) -> None:
    app = create_app([_ledger(tmp_path, plugin_line + EXTENSION)])

    (slug,) = app.config["LEDGERS"].ledgers_by_slug
    response = app.test_client().get(f"/{slug}/extension/OpenReceivablesReport/")

    assert response.status_code == 200
    page = html.unescape(response.get_data(as_text=True))
    assert message in page
    assert "Open items" not in page


SPLIT_BODY = """
2020-01-01 open Assets:AccountsReceivable
2020-01-01 open Liabilities:Card
2020-01-01 open Assets:Bank

2026-01-10 * "Clinic" "visit" ^r9
  Liabilities:Card          -175.00 CAD
  Assets:AccountsReceivable  140.00 CAD
    expect-from: "Insurer"
  Assets:AccountsReceivable   35.00 CAD
    expect-from: "Employer plan"

2026-01-20 * "Employer plan" "claim" ^r9
  Assets:Bank                35.00 CAD
  Assets:AccountsReceivable -35.00 CAD
"""


def test_report_page_shows_what_each_payer_still_owes(tmp_path: Path) -> None:
    path = tmp_path / "ledger.beancount"
    path.write_text(PLUGIN + EXTENSION + SPLIT_BODY, encoding="utf-8")
    app = create_app([path])
    app.testing = True
    (slug,) = app.config["LEDGERS"].ledgers_by_slug

    page = (
        app.test_client()
        .get(f"/{slug}/extension/OpenReceivablesReport/")
        .get_data(as_text=True)
    )

    assert '<span class="ar-part">Insurer 140.00</span>' in page
    assert "Employer plan 0.00" not in page
