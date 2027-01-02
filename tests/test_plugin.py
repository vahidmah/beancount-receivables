from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from beancount import loader

from beancount_receivables import ReceivablesConfig
from beancount_receivables.plugin import config_from_options, open_receivables

BODY = """
2020-01-01 open Assets:AccountsReceivable
2020-01-01 open Liabilities:Card

2026-01-10 * "Shop" "purchase" ^r1
  Liabilities:Card          -20.00 CAD
  Assets:AccountsReceivable  20.00 CAD
"""


def test_plugin_reports_overdue_item_as_load_error(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.beancount"
    ledger.write_text(
        'plugin "beancount_receivables.plugin" '
        "\"{'cutoff': '2026-01-01', 'days': 0}\"\n" + BODY,
        encoding="utf-8",
    )

    entries, errors, _ = loader.load_file(str(ledger))

    assert len(entries) == 3
    (error,) = errors
    assert error.message.startswith("[overdue] ^r1: 20.00 CAD from Shop")
    assert error.source["filename"] == str(ledger)
    assert error.source["lineno"] == 6


def test_plugin_uses_injected_clock() -> None:
    entries, errors, options = loader.load_string(BODY)
    assert not errors

    _, early = open_receivables(
        entries, options, "{'cutoff': '2026-01-01'}", lambda: date(2026, 2, 9)
    )
    _, late = open_receivables(
        entries, options, "{'cutoff': '2026-01-01'}", lambda: date(2026, 2, 10)
    )

    assert early == []
    assert len(late) == 1


@pytest.mark.parametrize(
    ("config_str", "message"),
    [
        pytest.param("{'days': 3}", "needs a 'cutoff' date", id="missing cutoff"),
        pytest.param(
            "{{'cutoff': '2026-01-01'}}", "must look like", id="doubled braces"
        ),
        pytest.param(
            "{'typo': 1, 2: 3}", "unknown receivables config keys", id="mixed key types"
        ),
    ],
)
def test_plugin_reports_invalid_config_without_crashing(
    config_str: str, message: str
) -> None:
    entries, _, options = loader.load_string(BODY)

    returned, errors = open_receivables(entries, options, config_str)

    assert returned is entries
    (error,) = errors
    assert message in error.message


def test_config_is_read_from_the_plugin_line() -> None:
    _, _, options = loader.load_string(
        'plugin "beancount.plugins.auto_accounts"\n'
        'plugin "beancount_receivables.plugin" '
        "\"{'cutoff': '2026-01-01', 'days': 9}\"\n"
    )

    assert config_from_options(options) == ReceivablesConfig(date(2026, 1, 1), 9)


def test_config_is_none_when_the_plugin_is_not_enabled() -> None:
    _, _, options = loader.load_string("")

    assert config_from_options(options) is None
