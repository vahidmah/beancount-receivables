"""Beancount plugin: report open receivables as load errors.

Enable with, for example::

    plugin "beancount_receivables.plugin" "{'cutoff': '2026-10-01', 'days': 30}"

Overdue, unlinked and over-refunded receivables then fail `bean-check` and
show up on Fava's Errors page, so an expected refund cannot be forgotten.
The plugin never changes entries.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from typing import Any, NamedTuple

from beancount.core.data import Directive

from beancount_receivables.core import (
    ReceivablesConfig,
    analyze_receivables,
    parse_config,
)

__plugins__ = ("open_receivables",)


def config_from_options(options_map: Mapping[str, Any]) -> ReceivablesConfig | None:
    """The config of this plugin's line in a loaded ledger, or None if absent.

    Raises ValueError if the plugin line's config is invalid.
    """
    for name, config_str in options_map.get("plugin", ()):
        if name == __name__:
            return parse_config(config_str)
    return None


class OpenReceivableError(NamedTuple):
    source: dict[str, Any]
    message: str
    entry: Directive | None


def open_receivables(
    entries: list[Directive],
    options_map: dict[str, Any],
    config_str: str | None = None,
    today: Callable[[], date] = date.today,
) -> tuple[list[Directive], list[OpenReceivableError]]:
    del options_map
    try:
        config = parse_config(config_str)
    except ValueError as exc:
        return entries, [
            OpenReceivableError(
                {"filename": "<beancount_receivables>", "lineno": 0}, str(exc), None
            )
        ]
    report = analyze_receivables(entries, config, today())
    errors = [
        OpenReceivableError(
            dict(issue.entry.meta), f"[{issue.kind.value}] {issue.message}", issue.entry
        )
        for issue in report.issues
    ]
    return entries, errors
