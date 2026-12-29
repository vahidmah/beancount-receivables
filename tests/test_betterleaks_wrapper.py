"""Behaviour of scripts/betterleaks: personal rules are added only when present."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts" / "betterleaks"
TERM = "Zebracorn"
PERSONAL_RULES = f"""
[extend]
useDefault = true

[[rules]]
id = "private-term"
description = "Private term"
regex = '''(?i)\\b{TERM}\\b'''
keywords = ["{TERM.lower()}"]
"""


@pytest.fixture
def config_home(tmp_path: Path) -> Path:
    path = tmp_path / "config"
    (path / "betterleaks").mkdir(parents=True)
    return path


def _scan(text: str, env_overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
    # Each test sets where the config comes from, so none of yours is read.
    ignored = ("BETTERLEAKS_CONFIG", "XDG_CONFIG_HOME")
    env = {k: v for k, v in os.environ.items() if k not in ignored}
    return subprocess.run(
        [str(SCRIPT), "stdin", "--redact", "--no-banner"],
        cwd=ROOT,
        input=text,
        env={**env, **env_overrides},
        capture_output=True,
        text=True,
        check=False,
    )


def test_uses_personal_rules_when_present(config_home: Path) -> None:
    (config_home / "betterleaks" / "personal.toml").write_text(PERSONAL_RULES)
    outcome = _scan(f"see {TERM} here\n", {"XDG_CONFIG_HOME": str(config_home)})
    assert outcome.returncode == 1
    assert TERM.lower() not in (outcome.stdout + outcome.stderr).lower()


@pytest.mark.parametrize("xdg_config_home", [None, ""], ids=["unset", "empty"])
def test_falls_back_to_config_in_home(
    tmp_path: Path, xdg_config_home: str | None
) -> None:
    personal_config = tmp_path / ".config" / "betterleaks" / "personal.toml"
    personal_config.parent.mkdir(parents=True)
    personal_config.write_text(PERSONAL_RULES)
    overrides = {"HOME": str(tmp_path)}
    if xdg_config_home is not None:
        overrides["XDG_CONFIG_HOME"] = xdg_config_home

    outcome = _scan(f"see {TERM} here\n", overrides)

    assert outcome.returncode == 1
    assert f"betterleaks: personal rules from {personal_config}" in outcome.stderr


def test_uses_default_rules_without_personal_config(config_home: Path) -> None:
    outcome = _scan(f"see {TERM} here\n", {"XDG_CONFIG_HOME": str(config_home)})
    assert outcome.returncode == 0


def test_explicit_config_wins_over_personal_config(
    config_home: Path, tmp_path: Path
) -> None:
    (config_home / "betterleaks" / "personal.toml").write_text(PERSONAL_RULES)
    defaults_only = tmp_path / "defaults.toml"
    defaults_only.write_text("[extend]\nuseDefault = true\n")
    outcome = _scan(
        f"see {TERM} here\n",
        {"XDG_CONFIG_HOME": str(config_home), "BETTERLEAKS_CONFIG": str(defaults_only)},
    )
    assert outcome.returncode == 0


def test_reports_personal_rules_in_use(config_home: Path) -> None:
    personal_config = config_home / "betterleaks" / "personal.toml"
    personal_config.write_text(PERSONAL_RULES)
    outcome = _scan("nothing here\n", {"XDG_CONFIG_HOME": str(config_home)})
    assert f"betterleaks: personal rules from {personal_config}" in outcome.stderr


def test_reports_built_in_rules_only_without_personal_config(
    config_home: Path,
) -> None:
    outcome = _scan("nothing here\n", {"XDG_CONFIG_HOME": str(config_home)})
    assert "betterleaks: built-in rules only" in outcome.stderr


def test_reports_explicit_config_in_use(config_home: Path, tmp_path: Path) -> None:
    explicit_config = tmp_path / "explicit.toml"
    explicit_config.write_text("[extend]\nuseDefault = true\n")
    outcome = _scan(
        "nothing here\n",
        {
            "XDG_CONFIG_HOME": str(config_home),
            "BETTERLEAKS_CONFIG": str(explicit_config),
        },
    )
    assert f"betterleaks: rules from BETTERLEAKS_CONFIG={explicit_config}" in (
        outcome.stderr
    )
