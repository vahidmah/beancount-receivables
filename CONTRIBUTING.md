# Contributing

The rules for changes, for people and AI agents alike, are in [AGENTS.md](AGENTS.md). How the package is built is in [docs/architecture.md](docs/architecture.md), and the decisions behind it are in [docs/adr/](docs/adr/).

## Setup

Requires [uv](https://docs.astral.sh/uv/) and [pre-commit](https://pre-commit.com/), which you can install with `uv tool install pre-commit`. Tool settings are in [`pyproject.toml`](pyproject.toml).

```shell
uv sync --all-extras   # a plain `uv sync` removes Fava, and the Fava tests then fail
pre-commit install     # commit and pre-push hooks
```

### Personal scan rules

[`scripts/betterleaks`](scripts/betterleaks) runs Betterleaks with your personal rules when `betterleaks/personal.toml` exists in `$XDG_CONFIG_HOME`, or in `~/.config` when that isn't set. A `BETTERLEAKS_CONFIG` you set yourself wins. Use the rules for words a secrets scanner can't know about: your names, other projects, employers, banks, places. The file stays outside the repository because its contents are private.

Each run prints which rules it used, so a missing file shows up as `betterleaks: built-in rules only`. A match is reported with the word redacted. Open the reported location, then remove the text or replace it with a generic placeholder.

```toml
[extend]
useDefault = true  # keep the built-in secret rules

[[rules]]
id = "private-term"
description = "Private term"
regex = '''(?i)\b(first-term|second-term)\b'''
keywords = ["first-term", "second-term"]  # lower case
filter = 'attributes["path"] == "LICENSE"'  # optional: allow the copyright line
```

Check the file with `scripts/betterleaks config check`. The rules only catch the words you list. They can't catch real ledger data such as payees or amounts, so the [synthetic-data rule](AGENTS.md#this-repository-is-public) still applies.

## Checks

```shell
uv lock --check      # fails if uv.lock is out of date
uv run ruff format .
uv run ruff check .
uv run mypy src tests
uv run shellcheck scripts/*
uv run pytest        # fails below 100% branch coverage
scripts/betterleaks git . --include=history,commit-messages --redact --no-banner
```

`pre-commit run --all-files` runs the commit hooks on every file, and `pre-commit run --all-files --hook-stage pre-push` runs the history scan.

## When the checks run

The hooks are defined in [`.pre-commit-config.yaml`](.pre-commit-config.yaml), and CI's steps in [`ci.yml`](.github/workflows/ci.yml).

- **On each commit**, a hook scans the staged changes for secrets. Each other check runs only when the commit changes the kinds of files the config lists for it, so after a change to documentation alone, run the checks yourself.
- **Before each push**, a hook scans the whole history and all commit messages.
- **In CI**, on every push to `main` and every pull request, every check above runs on all files, and `uv sync --all-extras --locked` does the lock check. Its `ruff format --check` fails on unformatted code instead of fixing it. CI covers commits made without the hooks.

## Releasing

Releases are published by [`release.yml`](.github/workflows/release.yml) with PyPI's trusted publishing, so no token is stored. Only the maintainer releases.

1. Set `version` in [`pyproject.toml`](pyproject.toml), run `uv lock`, and merge the change to `main`.
2. Tag the merged commit on `main` with `v` and the version, such as `v0.2.0`, and push the tag. The workflow fails if the tag isn't on `main` or doesn't match the version.
3. The workflow builds once and uploads to TestPyPI. Check the page it links to: the screenshot, the links, and in-page links such as `#common-cases`.
4. Approve the `pypi` deployment in the workflow run to upload the same files to PyPI. If the TestPyPI page is wrong, reject it, fix the problem, and release the next patch version: neither index accepts a version twice.
