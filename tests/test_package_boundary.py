"""Guards that keep the package publishable on its own."""

from __future__ import annotations

import subprocess
import sys


def test_plugin_and_core_work_without_fava() -> None:
    # The fava extra is optional: importing the plugin must not pull it in.
    code = (
        "import sys, beancount_receivables, beancount_receivables.plugin; "
        "assert 'fava' not in sys.modules, 'fava imported'"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
