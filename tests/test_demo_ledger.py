"""The README's examples, screenshot and links stay valid.

The plugin's own load errors depend on the real date, so they are left out of
the load check, and the analysis runs with a fixed date instead.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from beancount import loader

from beancount_receivables import IssueKind, analyze_receivables, config_from_options
from beancount_receivables.plugin import OpenReceivableError

ROOT = Path(__file__).parents[1]
DEMO_LEDGER = ROOT / "docs" / "demo.beancount"
README = ROOT / "README.md"
SCREENSHOT_DATE = date(2026, 12, 26)
BEANCOUNT_BLOCK = re.compile(r"```beancount\n(.*?)```", re.DOTALL)
# A Python block, at most one paragraph of prose, then the output it prints.
PYTHON_WITH_OUTPUT = re.compile(
    r"```python\n(.*?)```\n\n(?:[^\n]+\n\n)?```text\n(.*?)```", re.DOTALL
)


def test_demo_ledger_loads_and_shows_every_case() -> None:
    entries, errors, options = loader.load_file(str(DEMO_LEDGER))
    assert [e for e in errors if not isinstance(e, OpenReceivableError)] == []
    config = config_from_options(options)
    assert config is not None

    report = analyze_receivables(entries, config, SCREENSHOT_DATE)

    open_items = {
        item.link: (item.payer, item.outstanding, item.is_overdue(SCREENSHOT_DATE))
        for item in report.open_items
    }
    assert open_items == {
        "laptop": ("Employer", Decimal("1400.00"), True),
        "visit-1": ("Insurer", Decimal("140.00"), False),
        "return-1": ("Shop", Decimal("60.00"), False),
        "loan-1": ("Friend", Decimal("200.00"), False),
    }
    assert sorted((issue.kind.value, issue.entry.date) for issue in report.issues) == [
        (IssueKind.OVERDUE.value, date(2026, 11, 2)),
        (IssueKind.UNLINKED.value, date(2026, 12, 18)),
    ]
    assert report.untracked_balance() == {"USD": Decimal("75.00")}


def _readme_entries() -> list[str]:
    """Each blank-line-separated chunk of the README's beancount blocks."""
    blocks = BEANCOUNT_BLOCK.findall(README.read_text(encoding="utf-8"))
    return [chunk.strip("\n") for block in blocks for chunk in block.split("\n\n")]


def test_readme_examples_are_taken_from_the_demo_ledger() -> None:
    demo = DEMO_LEDGER.read_text(encoding="utf-8")
    entries = _readme_entries()
    assert entries

    missing = [entry for entry in entries if entry not in demo]

    assert missing == []


def test_readme_python_examples_print_the_output_shown_below_them(
    tmp_path: Path,
) -> None:
    examples = PYTHON_WITH_OUTPUT.findall(README.read_text(encoding="utf-8"))
    assert len(examples) >= 2
    # The README tells readers to save the demo under this name.
    shutil.copy(DEMO_LEDGER, tmp_path / "demo.beancount")

    for code, shown in examples:
        run = subprocess.run(
            [sys.executable, "-c", code],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert run.returncode == 0, run.stderr
        assert run.stdout.strip() == shown.strip()


def test_readme_links_are_absolute() -> None:
    """PyPI shows the README without the repository, so relative links break."""
    targets = re.findall(r"\]\(([^)]+)\)", README.read_text(encoding="utf-8"))
    assert targets

    relative = [t for t in targets if not t.startswith(("https://", "#"))]

    assert relative == []
