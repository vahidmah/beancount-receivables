# AGENTS.md

Rules for changes to this repository, for contributors and AI coding agents alike. What the package does is in the [README](README.md); how it is built is in [docs/architecture.md](docs/architecture.md).

## Setup and checks

Setup and the check commands are in [CONTRIBUTING.md](CONTRIBUTING.md). Use them as written.

- Every check in CONTRIBUTING.md must pass before a change is finished. Report a failure as it is; don't work around it.
- The pre-commit hooks are part of the checks. Never bypass them (`--no-verify`, `SKIP=`, `PRE_COMMIT_ALLOW_NO_CONFIG`).

## This repository is public

Everything committed is published: file contents, file names, commit messages and history. Issues, pull requests and review comments are public too. Write all of them as if they were already published.

- **Synthetic data only.** Tests, docs and examples use made-up ledgers: generic payees (`Clinic`, `Insurer`, `Shop`), generic accounts (`Assets:Bank`, `Liabilities:Card`), placeholder amounts, and placeholder identifiers such as `example.com` and `123456789012`.
- **Never copy from a real ledger.** That includes entries, payees, amounts, account names, links and tags. To reproduce a bug from a real ledger, reduce it to a minimal synthetic case first, and put only that case in code, tests, commit messages or issues.
- **No references to anything outside this repository** that isn't public: other projects or repositories, the project a change was motivated by, machines, user names, home-directory paths, hostnames, or anyone's personal setup.
- **No personal data.** The only exceptions are the copyright line in [LICENSE](LICENSE) and git authorship, which uses a GitHub no-reply email.
- **No credentials**, real or realistic-looking, anywhere. Betterleaks looks for them on commit, before push and in CI ([when the checks run](CONTRIBUTING.md#when-the-checks-run)).
- **Scan text before posting it to GitHub.** Hooks never see issues, pull request descriptions or comments. Before posting one, run its text through `scripts/betterleaks stdin --redact --no-banner` and post only if that passes.
- **Never silence a finding.** Don't add allow markers, ignore files or rule exclusions to get a check to pass. Change the content, or ask the maintainer.
- **If something private was already committed, stop and tell the maintainer.** A follow-up commit doesn't remove it from history.
- **Personal rules.** Contributors keep private words in a personal Betterleaks rules file outside the repository ([setup](CONTRIBUTING.md#personal-scan-rules)). Agents never read, print, edit or ask about it.

## Design rules

Some come from the [goals](docs/architecture.md#goals-and-constraints) and the [ADRs](docs/adr/); the rest are owned here. A change that breaks one needs a new ADR first.

- The plugin and the Fava page are read-only: they never change or add entries.
- Only `fava_extension.py` imports Fava. The core and the plugin depend on `beancount` alone.
- Money is `Decimal`, totaled per currency and never added across currencies.
- Links identify receivables ([ADR 0001](docs/adr/0001-links-identify-receivables.md)).
- The plugin's entry point, `open_receivables`, reports problems as Beancount errors and never raises, even for a bad configuration. Other code may raise `ValueError` for a bad configuration, and its docstring says so.
- Only the entry points read today's date: the plugin and the Fava page. Everything else takes it as a parameter (`today`), and a test checks that no other code calls `date.today` or `datetime.now`.
- The public API is what `beancount_receivables` exports, plus what a ledger or its user sees: the module paths `beancount_receivables.plugin` and `beancount_receivables.fava_extension`, the configuration keys, the metadata names (`receivable-candidates` included) and the error kinds. Renaming or removing any of them is a breaking change: say so in the change and update the README.

## Python

Tool settings in [`pyproject.toml`](pyproject.toml) are the source of truth. Don't loosen them to make a change pass.

- **Python 3.13+.** Use current syntax: `X | None`, built-in generics, `match` where it reads better.
- **Types:** hints on everything, and mypy strict. Avoid `Any` outside Beancount's own untyped interfaces. Every `# type: ignore[code]` and `# noqa: CODE` names its error code, which ruff and mypy check, and each of them, like every `cast`, has a comment with the reason.
- **Data:** frozen dataclasses and pure functions by default, as in `core.py`, `matching.py` and `splits.py`.
- **Errors:** validate input at the boundary (`parse_config`) and fail with a message that names the bad value. Never swallow an exception.
- **Names:** use the [terms in the architecture doc](docs/architecture.md#terms), one word per concept, and no generic names (`data`, `result`, `helper`).
- **Comments** explain why, never what. Public functions get docstrings that state what the signature can't: valid input, errors raised, side effects.
- **Dependencies:** the runtime dependencies are `beancount` and the optional `fava` extra. Adding one needs the maintainer's agreement first. Dev tools go in `[dependency-groups]`. Run `uv lock` after any change to dependencies, and keep the updated `uv.lock` in the same change.

## Tests

- **Test first.** A bug fix starts with a test that fails because of the bug.
- **Small synthetic ledgers.** Build them from Beancount strings with `loader.load_string`, as in [`tests/test_core.py`](tests/test_core.py).
- **Behavior, not internals.** Tests are deterministic, offline and independent.
- **Dates are passed in.** A test passes a date wherever the code takes one. A test that runs the plugin through Beancount's loader gets the real date, so its result must not depend on it.
- **Coverage stays at 100% branch.** `# pragma: no cover` is allowed only with a comment saying why the line can't be tested.

## Documentation

Each fact has one owner. Other documents link to the owner instead of repeating it, and a change updates the owner in the same commit as the behavior it describes.

| Kind of fact | Owner | What keeps it true |
|---|---|---|
| What a public function does: valid input, outcomes, edge cases | Its docstring | Review, which checks that each rule it states has a test |
| Why a line or branch exists | A comment beside it | Review of the same diff |
| How to use the package, with examples | The README | [`tests/test_demo_ledger.py`](tests/test_demo_ledger.py) |
| Names users write or see: configuration keys, metadata, error kinds | The code | The README's tables copy them for users; update both in one change |
| Which checks run, and when | [`.pre-commit-config.yaml`](.pre-commit-config.yaml) and [`ci.yml`](.github/workflows/ci.yml), described in [CONTRIBUTING.md](CONTRIBUTING.md) | Review: a change to either file updates CONTRIBUTING.md in the same commit |
| Goals, components, concepts, terms, trade-offs | [docs/architecture.md](docs/architecture.md) | Review; it names functions instead of restating their rules |
| Decisions and the options rejected | [docs/adr/](docs/adr/) | Read as history, not as current behavior |
| Rules for changes | This file | Links to the owners above |

- **The architecture doc explains, the code specifies.** It doesn't restate a rule that a docstring owns, a number the code holds, or a step of a diagram. Diagrams show concepts, without worked numbers.
- **Links and names are tested.** [`tests/test_docs.py`](tests/test_docs.py) fails when a link to a file or `#anchor` in this repository doesn't resolve, whether relative or an absolute URL to `main`, or when the architecture doc or the README names code that doesn't exist.
- **README links are absolute** URLs to the `main` branch, because PyPI shows the README without the repository. A test rejects relative links.
- **Examples come from the demo ledger.** The README's ledger examples and its screenshot are taken from [`docs/demo.beancount`](docs/demo.beancount), with the same entries, dates and amounts, so a reader can relate each example to the screenshot. To change an example, change the demo first, then copy the entries. [`tests/test_demo_ledger.py`](tests/test_demo_ledger.py) fails when they no longer match. Other documentation uses the demo's payees, accounts and currency. Runnable importer examples are the exception: their new entries must not be in the demo, so they show a statement dated after it, with the demo's payees, accounts and amounts.
- **A new or changed decision gets a new ADR.** It takes the next number and the sections Context, Decision, Options considered and Consequences. When it replaces an accepted ADR, the old one's status becomes `superseded by NNNN`, and its text stays as it was. When an ADR's text is wrong or stale about a decision that still holds, such as a misdescription, a stale cross-reference or a missing link, fix the text in place, add `amended YYYY-MM-DD` to its status line, and say what changed in the commit message. Git history keeps the original.
- Diagrams are Mermaid.
- Callouts use GitHub's alert syntax (`> [!NOTE]`, `> [!WARNING]`), never emoji, and only for what a reader must not miss: at most one or two per document. Explanations stay in the main text.

## Git and releases

- Agents don't commit, push, tag, change the version or publish to PyPI unless the maintainer asks.
- When a commit is made, by a contributor or by an agent that was asked to, it holds one focused change. Write the subject in the imperative, and use the body to explain why. Don't restate what the issue, an ADR or a docstring holds: link to it.
- Versions follow semantic versioning. The package is alpha (`0.x`) until its configuration keys and metadata names are stable.
