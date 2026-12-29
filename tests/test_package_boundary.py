"""Guards on what the package's code may depend on: Fava, and the real date."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
CLOCK = re.compile(r"\b(?:date|datetime)\.(?:today|now|utcnow)\b")


def test_plugin_and_core_work_without_fava() -> None:
    # The fava extra is optional: importing the plugin must not pull it in.
    code = (
        "import sys, beancount_receivables, beancount_receivables.plugin; "
        "assert 'fava' not in sys.modules, 'fava imported'"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_only_the_entry_points_read_the_clock() -> None:
    # Everything else takes `today`, so only the entry points' results depend
    # on the real date. Each entry point reads the clock once, so a second
    # reader in the same file is caught too.
    sources = [*(ROOT / "src").rglob("*.py"), *(ROOT / "tests").rglob("*.py")]

    reads = {
        path.relative_to(ROOT).as_posix(): count
        for path in sources
        if (count := len(CLOCK.findall(path.read_text(encoding="utf-8"))))
    }

    assert reads == {
        "src/beancount_receivables/fava_extension.py": 1,
        "src/beancount_receivables/plugin.py": 1,
    }
