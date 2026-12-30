# Architecture

For contributors and importer authors: how the package is put together, the ideas behind it and the rules it keeps. How to use it is in the [README](../README.md). This document explains concepts and reasons. The exact rules are in the docstrings of the functions it names, and the tests pin them.

## Goals and constraints

- **No refund forgotten quietly.** Problems surface as Beancount errors, so `bean-check` fails and Fava shows them on its Errors page.
- **Read-only.** The plugin and the Fava page never change or add entries. Only an importer, under the user's control, writes links.
- **Usable without Fava.** The core and the plugin depend only on `beancount`. Fava is an optional extra (`[fava]`), and [a test](../tests/test_package_boundary.py) checks that importing the plugin never imports Fava.
- **Strict checks.** ruff formats and lints, mypy runs in strict mode, and tests must reach 100% branch coverage, as configured in [`pyproject.toml`](../pyproject.toml). When they run is in [CONTRIBUTING.md](../CONTRIBUTING.md#when-the-checks-run).
- **Exact money.** Amounts are `Decimal`, and totals are kept per currency, never added across currencies.

## Terms

The code and the docs use these words, one per concept.

| Term | Meaning | In the code |
|---|---|---|
| Receivables account | The account tracked, `Assets:AccountsReceivable` unless configured. | `ReceivablesConfig.account` |
| Receivable | Money expected back. Each one is tracked as an item. | |
| Link | A Beancount link (`^…`) shared by every entry of one item. | |
| Item | What one link owes in one currency: its debits less its credits. Open while that's above zero; below zero it's overpaid. | `OpenItem` |
| Part | One debit posting of an item, owed by one payer. | `Part` |
| Payer | Who owes a part: usually `expect-from`, else the payee. `analyze_receivables` gives the full order. | `Part.payer` |
| Credit | A posting that reduces an item: a refund, a payout or a write-off. Not "deposit", which the examples keep for money paid and expected back, such as a hotel deposit. | |
| Write-off | A credit for money that won't come back, posted to an account outside `Assets:` and `Liabilities:`, usually an expense. | |
| Cutoff | The date the plugin checks from. Earlier postings, and links first used earlier, are legacy: they count towards the balance but aren't tracked as items. | `ReceivablesConfig.cutoff` |
| Due date | When an item turns overdue: its `expect-by`, else its first debit's date plus the grace period. | `OpenItem.expected_by` |
| Grace period | The `days` configuration key. | `ReceivablesConfig.grace_days` |
| Split | How a payee's last fully paid item was shared between payers, used to divide a new purchase into parts. | `learn_splits` |
| Combination | Open parts of the credit's payer whose amounts add up to it exactly. | `match_credit` |
| Settlement | A suggestion that links a new credit to the one combination it fits. | `Settlement` |
| Review | A suggestion that flags a new entry for the user, listing the combinations it fits, if any. | `Review` |

## Components

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 70, "rankSpacing": 70}}}%%
flowchart TB
  IMP["an importer<br/>(user's own code)"]
  LEDGER[(ledger files)]
  subgraph pkg [beancount_receivables]
    SUGGEST["suggest, splits, matching<br/>suggest_links(), apply_suggestions()"]
    PLUGIN["plugin<br/>Beancount plugin, config_from_options()"]
    EXT["fava_extension<br/>Expected Refunds page"]
    CORE["core<br/>analyze_receivables()"]
  end
  ERR["load errors<br/>bean-check / Fava Errors page"]
  PAGE["HTML<br/>Fava page"]
  IMP <-->|"entries ⇄ suggestions"| SUGGEST
  IMP --->|"options"| PLUGIN
  LEDGER -->|"entries + plugin line"| PLUGIN
  LEDGER -->|"entries + options"| EXT
  EXT -->|"options"| PLUGIN
  SUGGEST -->|"link, payer and<br/>credit rules"| CORE
  PLUGIN -->|"entries + config"| CORE
  EXT -->|"entries + config"| CORE
  PLUGIN -->|"issues as errors"| ERR
  EXT -->|"open items<br/>and issues"| PAGE
```

| Module | Depends on | Responsibility |
|---|---|---|
| [`core`](../src/beancount_receivables/core.py) | beancount | Parses the config, groups receivable postings into items, and builds open items and issues. Pure: the clock is passed in as `today`. |
| [`plugin`](../src/beancount_receivables/plugin.py) | core | Beancount plugin entry point. Turns issues into load errors and returns the entries unchanged. Also reads a loaded ledger's plugin line (`config_from_options`) for the Fava page and importers. |
| [`fava_extension`](../src/beancount_receivables/fava_extension.py) | core, plugin, fava | Reuses the plugin line's config and renders [`templates/OpenReceivablesReport.html`](../src/beancount_receivables/templates/OpenReceivablesReport.html). |
| [`splits`](../src/beancount_receivables/splits.py) | core | Learns each payee's split (`learn_splits`) and divides a new amount by it (`apply_split`). |
| [`matching`](../src/beancount_receivables/matching.py) | core | Finds the combinations of a payer's open parts that fit a credit (`match_credit`). |
| [`suggest`](../src/beancount_receivables/suggest.py) | core, splits, matching | Suggests links and parts for an importer's new entries (`suggest_links`) and applies them (`apply_suggestions`). |

What is public, and what counts as a breaking change, is in [AGENTS.md](../AGENTS.md#design-rules).

## How a ledger is analyzed

[`analyze_receivables`](../src/beancount_receivables/core.py) groups the postings to the receivables account into items by link and currency, and reports what is wrong as issues. The plugin turns the issues into load errors, and the Fava page lists the open items. The docstring of `analyze_receivables` lists the rules: legacy postings, how a posting finds its link, when an item is closed, open or overpaid, its due date, and who owes each part. Three ideas explain them:

- **Every posting that isn't legacy belongs to exactly one item**, or the account's balance can't be explained. A posting without a link, or with several links and no `receivable` metadata, is therefore an issue, not a guess.
- **An item can be owed by several payers.** Each debit posting is a part with its own payer, and a credit goes first to the parts of the payer who sent it. The rest goes to the other parts, so any credit under the link counts, a write-off included.
- **The cutoff lets an existing ledger adopt links** without linking its history ([ADR 0001](adr/0001-links-identify-receivables.md)).

### Lifecycle of one item

```mermaid
stateDiagram-v2
  state "Not yet due" as NotDue
  state Open {
    direction LR
    NotDue --> Overdue: past its due date
    Overdue --> NotDue: expect-by moved later
  }
  [*] --> Open: debit with a link
  [*] --> Overpaid: credit on a link<br/>with no debit
  Open --> Open: partial credit
  Open --> Closed: credits = debits
  Open --> Overpaid: credits > debits
  Closed --> Open: another debit
  Closed --> Overpaid: another credit
  Overpaid --> Closed: correction
  Overpaid --> Open: a debit that<br/>exceeds the credits
```

## Importer integration

The decision records are [ADR 0002](adr/0002-importer-matching.md) for the matching rules and [ADR 0004](adr/0004-suggestions-carry-their-entry.md) for how suggestions point at entries.

An importer produces new entries before they're written to the ledger. [`suggest_links`](../src/beancount_receivables/suggest.py) takes the existing entries and the new ones and returns suggestions, and [`apply_suggestions`](../src/beancount_receivables/suggest.py) returns the new entries with them applied. Their docstrings say what each kind of entry gets. The importer decides which suggestions to keep, and supplies its own link format through a `new_link` function. The package never edits files. The README's [importer examples](../README.md#using-it-from-an-importer) show a run on the demo ledger.

Two ideas carry the design:

- **Parts.** Because an item can have [several payers](#how-a-ledger-is-analyzed), a payout can be matched to the share it pays.
- **A split** is learned from history and written into each new purchase as parts. The user sees the shares in the ledger and can edit them, instead of the package recomputing them unseen on every run.

### One import, end to end

```mermaid
sequenceDiagram
  participant I as Importer
  participant S as suggest_links
  participant L as learn_splits
  participant M as match_credit
  participant A as apply_suggestions
  I->>S: existing entries, new entries, new_link
  S->>S: open parts of every linked existing entry
  S->>L: existing entries
  L-->>S: split per payee
  loop each new transaction, oldest first
    alt has links
      S->>S: its postings update the open parts
    else debits to receivables only
      S->>I: new_link(entry)
      I-->>S: link
      S->>S: parts from the payee's split, added to the open parts
    else credits to receivables only, in one currency
      S->>M: open parts, payer, amount, currency, date
      M-->>S: combinations, and whether the search finished
      alt one combination, search finished
        S->>S: Settlement, and its parts are no longer open
      else other combinations found
        S->>S: Review listing them
      else none
        S->>S: no suggestion
      end
    end
  end
  S-->>I: suggestions
  I->>A: new entries + suggestions
  A-->>I: entries with links and parts, reviews flagged "!"
```

New entries are taken in date order, whatever order the importer passes them in (entries on the same day keep theirs), and the open parts are updated after each one. That lets a purchase and its refund in the same import find each other, and stops two credits in one import from settling the same part.

### How a split is learned

```mermaid
flowchart TD
  A["Closed items with the same payee,<br/>newest first"] -- "next item" --> B{"Every credit a payment:<br/>its other postings under Assets: or Liabilities:?"}
  B -- "no, for example a write-off to Expenses:Health" --> X["Skip this item:<br/>payers didn't pay all of it"]
  X --> A
  B -- yes --> D["Use it: each payer's share =<br/>what it paid ÷ what was owed"]
  A -- "none left" --> E["No split: the purchase keeps its own parts"]
```

Only the most recent fully paid item counts. When coverage changes, the next fully paid item teaches the new split, and nothing older needs correcting.

### How a credit is matched

```mermaid
flowchart TD
  A["New credit, no link,<br/>one currency"] --> B["Open parts of the credit's payer,<br/>same currency, dated on or before the credit"]
  B --> C["Group the parts by amount still owed"]
  C --> D{"Combinations of amounts<br/>that add up exactly"}
  D -- "exactly one, search finished" --> E["Settlement: the oldest parts of each amount"]
  D -- "none found" --> F["No suggestion: the plugin reports it as unlinked"]
  D -- "two or more, or any found by a search<br/>that stopped early" --> G["Review: flagged !, nothing linked,<br/>receivable-candidates lists them"]
```

Parts that still owe the same amount count as one choice, and the oldest are taken. Taking another would settle a different item but leave the payer owing the same total, so it isn't treated as a second combination that needs review. Counting amounts instead of parts also keeps the search small when one payer has many identical claims open.

Two limits keep a single credit from slowing an import: a cap on the combinations collected and a step budget for the search (`DEFAULT_OPTION_LIMIT` and `DEFAULT_MAX_STEPS` in [`matching.py`](../src/beancount_receivables/matching.py)). A search that stops early is never treated as unique.

Matching and split learning ignore the cutoff: payers often settle old claims late, and a split is best learned from all the history there is. An importer gets the account from the ledger's plugin line with `config_from_options`, so there is one configuration.

## Demo ledger

The README's screenshot and its ledger examples come from [`demo.beancount`](demo.beancount), a synthetic ledger with one example of each case. [`tests/test_demo_ledger.py`](../tests/test_demo_ledger.py) fails when they no longer match it; its test names say what each one checks.

Fava uses the real date, so items turn overdue as time passes. To retake the screenshot:

1. Move these dates forward by the same number of days, so that the screenshot's date becomes the day you take it:
   - every date in the demo, and the date in its header comment;
   - the README's copies of demo entries, the date its first importer example passes, and the dates in its prose;
   - the README's importer statement, which must stay dated after the demo, and the output shown below it;
   - `SCREENSHOT_DATE` in the test.

   The test fails until the entries, the Python output and the checked open items agree again. It doesn't read the README's prose, so check those dates by hand.
2. Run `uv run fava docs/demo.beancount` and open Expected Refunds.
3. In the browser's responsive design mode, set the width to 1200, the height to about 600 (just enough for the sidebar), and the device pixel ratio to 2, so the text stays sharp on high-density screens. Capture the full page, which gives an image 2400 px wide, and save it as [`images/fava-page.png`](images/fava-page.png).

## Risks and technical debt

- **README links point to `main`.** PyPI shows the README without the repository, so its links and image are absolute URLs to the `main` branch, as [AGENTS.md](../AGENTS.md#documentation) requires. Every release's PyPI page therefore shows the current docs and screenshot, which may describe newer behavior. Revisit at 1.0: link to the release tag, or rewrite the links when building. Checking the rendered page before the first upload is on the [go-public checklist](https://github.com/vahidmah/beancount-receivables/issues/3).
- **Type checking** uses Beancount's own type information. The package passes `mypy --strict` with only its own config, checked against the Beancount version locked in [`uv.lock`](../uv.lock). [`pyproject.toml`](../pyproject.toml) also allows older releases, which haven't been checked.
- **Python version:** `requires-python` has no upper bound, but [CI](../.github/workflows/ci.yml) tests only its lowest version. Add versions to CI as they come out.
- **Payer matching uses text** (payee names), so a renamed payee won't match until `expect-from` is updated ([ADR 0002](adr/0002-importer-matching.md#consequences)).

## Decisions

The decisions behind the design, and the options rejected, are recorded in [docs/adr/](adr/).
