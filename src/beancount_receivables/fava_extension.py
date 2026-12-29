"""Fava page listing refunds and reimbursements still expected.

Enable with::

    2026-01-01 custom "fava-extension" "beancount_receivables.fava_extension"
"""

from __future__ import annotations

from datetime import date

from fava.ext import FavaExtensionBase

from beancount_receivables import plugin
from beancount_receivables.core import (
    ReceivablesConfig,
    ReceivablesReport,
    analyze_receivables,
)


class OpenReceivablesReport(FavaExtensionBase):
    """Reads its settings from the ledger's plugin line.

    Sharing one config keeps this page and the Errors page in agreement.
    Uses all entries, ignoring Fava's filters: a receivable is open or not
    regardless of the period being viewed.
    """

    report_title = "Expected Refunds"

    def receivables_config(self) -> ReceivablesConfig:
        """The config of the ledger's plugin line.

        Raises ValueError if the ledger has no such line, or its config is invalid.
        """
        config = plugin.config_from_options(self.ledger.options)
        if config is None:
            raise ValueError(
                f'enable it with: plugin "{plugin.__name__}" '
                "\"{'cutoff': 'YYYY-MM-DD', 'days': 30}\""
            )
        return config

    def receivables(self, today: date | None = None) -> ReceivablesReport:
        """The report as of `today`, else the real date.

        Raises ValueError as `receivables_config` does.
        """
        return analyze_receivables(
            self.ledger.all_entries, self.receivables_config(), today or date.today()
        )
