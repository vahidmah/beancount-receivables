# AGENTS.md

Rules for AI coding agents working on this repository, and a summary of them for human contributors. What the package does is in the [README](README.md); how it is built is in [docs/architecture.md](docs/architecture.md).

## Setup and checks

Setup and the check commands are in the README's [Development](README.md#development) section. Use them as written, and keep these points in mind:

- Sync with `uv sync --all-extras`. A plain `uv sync` removes Fava, and the Fava tests then fail.
- Every check must pass before a change is finished: ruff format, ruff check, mypy, ShellCheck, and pytest with 100% branch coverage. Report a failure as it is; don't work around it.
- The pre-commit hooks are part of the checks. Never bypass them (`--no-verify`, `SKIP=`, `PRE_COMMIT_ALLOW_NO_CONFIG`).

## This repository is public

Everything committed is published: file contents, file names, commit messages and history. Issues, pull requests and review comments are public too. Write all of them as if they were already published.

- **Synthetic data only.** Tests, docs and examples use made-up ledgers: generic payees (`Clinic`, `Insurer`, `Shop`), generic accounts (`Assets:Bank`, `Liabilities:Card`), placeholder amounts, and placeholder identifiers such as `example.com` and `123456789012`.
- **Never copy from a real ledger.** That includes entries, payees, amounts, account names, links and tags. To reproduce a bug from a real ledger, reduce it to a minimal synthetic case first, and put only that case in code, tests, commit messages or issues.
- **No references to anything outside this repository** that isn't public: other projects or repositories, the project a change was motivated by, machines, user names, home-directory paths, hostnames, or anyone's personal setup.
- **No personal data.** The only exceptions are the copyright line in [LICENSE](LICENSE) and git authorship, which uses a GitHub no-reply email.
- **No credentials**, real or realistic-looking, anywhere. Betterleaks scans every commit, and the full history and all commit messages before each push.
- **Scan text before posting it to GitHub.** Hooks never see issues, pull request descriptions or comments. Before posting one, run its text through `scripts/betterleaks stdin --redact --no-banner` and post only if that passes.
- **Never silence a finding.** Don't add allow markers, ignore files or rule exclusions to get a check to pass. Change the content, or ask the maintainer.
- **If something private was already committed, stop and tell the maintainer.** A follow-up commit doesn't remove it from history.

### Personal rules

[`scripts/betterleaks`](scripts/betterleaks) runs Betterleaks with a contributor's personal rules when `~/.config/betterleaks/personal.toml` exists (or `$XDG_CONFIG_HOME/betterleaks/personal.toml`). Use them for words a secrets scanner can't know about: your names, other projects, employers, banks, places. The file stays outside the repository because its contents are private. Agents never read, print, edit or ask about it.

Each run prints which rules it used, so a missing file shows up as `betterleaks: built-in rules only`. A match is reported with the word redacted. Open the reported location, then remove the text or replace it with a generic placeholder. Without the file, only the built-in rules run.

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

Check the file with `BETTERLEAKS_CONFIG=~/.config/betterleaks/personal.toml uv run betterleaks config check`. The rules only catch exact words. They can't catch real ledger data such as payees or amounts, so the synthetic-data rule above still applies.

## Design rules

These come from [docs/architecture.md](docs/architecture.md#goals-and-constraints) and the [ADRs](docs/adr/). A change that breaks one needs a new ADR first.

- The plugin and the Fava page are read-only: they never change or add entries.
- Only `fava_extension.py` imports Fava. The core and the plugin depend on `beancount` alone.
- Money is `Decimal`, totalled per currency and never added across currencies.
- Links identify receivables ([ADR 0001](docs/adr/0001-links-identify-receivables.md)).
- Problems in a ledger are reported as Beancount errors, not raised as exceptions. This includes a bad plugin configuration.
- The clock is a parameter (`today`). Code and tests never read the current date themselves.
- The public API is what `beancount_receivables` exports. Renaming or removing an export, configuration key or metadata name is a breaking change: say so in the change and update the README.

## Python

Tool settings in [`pyproject.toml`](pyproject.toml) are the source of truth. Don't loosen them to make a change pass.

- **Python 3.13+.** Use current syntax: `X | None`, built-in generics, `match` where it reads better.
- **Types:** hints on everything, and mypy strict. Avoid `Any` outside Beancount's own untyped interfaces. Every `cast`, `# type: ignore[code]` or `# noqa: CODE` carries the error code and a comment with the reason.
- **Data:** frozen dataclasses and pure functions by default, as in `core.py`, `matching.py` and `splits.py`.
- **Errors:** validate input at the boundary (`parse_config`) and fail with a message that names the bad value. Never swallow an exception.
- **Names:** use the domain terms from the architecture doc, such as receivable, item, part, payer, link, write-off, cutoff and grace period. Use one word per concept, and no generic names (`data`, `result`, `helper`).
- **Comments** explain why, never what. Public functions get docstrings that state what the signature can't: valid input, errors raised, side effects.
- **Dependencies:** the runtime dependencies are `beancount` and the optional `fava` extra. Adding one needs the maintainer's agreement first. Dev tools go in `[dependency-groups]`. Run `uv lock` after any change to dependencies, and keep the updated `uv.lock` in the same change.

## Tests

- **Test first.** A bug fix starts with a test that fails because of the bug.
- **Small synthetic ledgers.** Build them from Beancount strings with `loader.load_string`, as in [`tests/test_core.py`](tests/test_core.py).
- **Behaviour, not internals.** Tests are deterministic, offline and independent. Pass dates explicitly.
- **Coverage stays at 100% branch.** `# pragma: no cover` is allowed only with a comment saying why the line can't be tested.

## Documentation

- The README is for users, `docs/architecture.md` is for contributors, and `docs/adr/` records decisions. Update the right one in the same change as the behaviour it describes.
- A new decision gets the next ADR number and follows the existing sections: Context, Decision, Options considered, Consequences. Supersede an accepted ADR with a new one; don't rewrite it.
- Diagrams are Mermaid.
- **README links are absolute** URLs to the `main` branch, because PyPI shows the README without the repository. A test rejects relative links.
- **Examples come from the demo ledger.** The README's ledger examples and its screenshot are taken from [`docs/demo.beancount`](docs/demo.beancount), with the same entries, dates and amounts, so a reader can relate each example to the screenshot. To change an example, change the demo first, then copy the entries. [`tests/test_demo_ledger.py`](tests/test_demo_ledger.py) fails when a README entry isn't in the demo, or when a README Python example no longer prints the output shown below it. Other documentation uses the demo's payees, accounts and currency. The importer examples are the exception: their new entries must not be in the demo, so they show a statement dated after it, with the demo's payees, accounts and amounts.
- Callouts use GitHub's alert syntax (`> [!NOTE]`, `> [!WARNING]`), never emoji, and only for what a reader must not miss: at most one or two per document. Explanations stay in the main text.

## Git and releases

- Agents don't commit, push, tag, change the version or publish to PyPI unless the maintainer asks.
- When a commit is made, by a contributor or by an agent that was asked to, it holds one focused change. Write the subject in the imperative, and use the body to explain why.
- Versions follow semantic versioning. The package is alpha (`0.x`) until its configuration keys and metadata names are stable.
