# Architecture

For contributors and importer authors. It explains how the package is put together and the rules it keeps. How to use it is in the [README](../README.md).

## Goals and constraints

- **Make it impossible to forget a refund.** Problems surface as Beancount errors, which `bean-check` and Fava both show without the user going to look.
- **Read-only.** The plugin and the Fava page never change or add entries. Only an importer, under the user's control, writes links.
- **Usable without Fava.** The core and the plugin depend only on `beancount`. Fava is an optional extra (`[fava]`), and a test checks that importing the plugin never imports Fava.
- **Strict checks.** ruff formats and lints, mypy runs in strict mode, and tests must reach 100% branch coverage. All are configured in `pyproject.toml`. pre-commit runs them on every commit, with a secrets scan of the staged changes, and scans the whole history and all commit messages before each push. [CI](../.github/workflows/ci.yml) runs the same checks, history scan included, on every push to `main` and every pull request, so they also cover commits made without the hooks.
- **Exact money.** Amounts are `Decimal`, and totals are kept per currency, never added across currencies.

## Components

```mermaid
flowchart TB
  LEDGER[(ledger files)]
  IMP["an importer<br/>(user's own code)"]
  subgraph pkg [beancount_receivables]
    PLUGIN["plugin<br/>Beancount plugin"]
    EXT["fava_extension<br/>Expected Refunds page"]
    MATCH["suggest, splits, matching<br/>suggest_links()"]
    CORE["core<br/>analyze_receivables()"]
  end
  ERR["load errors<br/>bean-check / Fava Errors page"]
  PAGE["HTML<br/>Fava page"]
  LEDGER -->|"parsed entries"| PLUGIN
  LEDGER -->|"all entries + plugin config"| EXT
  IMP -->|"ledger + new entries"| MATCH
  PLUGIN -->|"entries + config"| CORE
  EXT -->|"entries + config"| CORE
  MATCH -->|"shared rules"| CORE
  PLUGIN --> ERR
  EXT --> PAGE
```

| Module | Depends on | Responsibility |
|---|---|---|
| [`core`](../src/beancount_receivables/core.py) | beancount | Parses the config, groups receivable postings by link, and builds open items and issues. Pure: the clock is passed in as `today`. |
| [`plugin`](../src/beancount_receivables/plugin.py) | core | Beancount plugin entry point. Turns issues into load errors and returns the entries unchanged. |
| [`fava_extension`](../src/beancount_receivables/fava_extension.py) | core, plugin, fava | Finds the plugin directive in the ledger options, reuses its config, and renders [`templates/OpenReceivablesReport.html`](../src/beancount_receivables/templates/OpenReceivablesReport.html). |
| [`splits`](../src/beancount_receivables/splits.py) | core | Learns how payers shared each payee's last fully paid item (`learn_splits`), and divides a new amount the same way (`apply_split`). |
| [`matching`](../src/beancount_receivables/matching.py) | core | Finds the combinations of a payer's open parts that add up to a credit (`match_credit`). |
| [`suggest`](../src/beancount_receivables/suggest.py) | core, splits, matching | Walks an importer's new entries and returns suggestions (`suggest_links`), and applies them to the entries (`apply_suggestions`). See [Importer integration](#importer-integration). |

The public API is whatever [`__init__.py`](../src/beancount_receivables/__init__.py) exports. Everything else may change without notice.

## How a ledger is analysed

`analyze_receivables` makes one pass over the entries in date order:

1. For every posting to the configured account, it adds the amount to that currency's balance.
2. **Before the cutoff:** it records the transaction's links as legacy and stops there.
3. **Attribution:** it finds which link the posting belongs to. The posting's `receivable` metadata wins, and must name one of the transaction's links. Otherwise the transaction's only link is used. No link gives `unlinked`; several links without metadata give `ambiguous-link`.
4. **Legacy links:** a posting on a legacy link is ignored. If it's a new debit, it raises `legacy-link-reused`, so a new receivable can't vanish into old history.
5. **Grouping:** it groups postings by (link, currency). A group that sums to zero is closed. A positive group is an open item, overdue once `today` is past its due date. A negative group, or one with no debit, is `overpaid`.

Each debit posting is a **part** with one payer: the posting's `expect-from`, else the transaction's, else the payee, else the narration. Credits are spread over the parts: first to parts whose payer matches the credit's payee (ignoring case and surrounding spaces), then to the remaining parts oldest first. So the parts always add up to the item's outstanding amount, and a write-off booked under any name still closes the item. An item's displayed payer is every payer whose part is still unpaid. Its tags are all the tags on its debits.

### Lifecycle of one receivable

```mermaid
stateDiagram-v2
  [*] --> Open: debit with link
  Open --> Open: partial credit
  Open --> Overdue: today > expected_by
  Overdue --> Open: expect-by moved later
  Open --> Closed: credits = debits
  Overdue --> Closed: credits = debits
  Open --> Overpaid: credits > debits
  Overdue --> Overpaid: credits > debits
  Closed --> Open: another debit on the same link
  Overpaid --> Closed: correction
```

## Importer integration

The decision record is [ADR 0002](adr/0002-importer-matching.md). The examples use the entries of the [demo ledger](demo.beancount).

Importers produce new entries before they're written to the ledger. `suggest_links` takes the existing entries plus the new ones and returns **suggestions**. `apply_suggestions` turns them into edited entries. The importer decides whether to use them, and supplies its own link format through a `new_link` function. The package never edits files.

Two ideas carry the whole design:

- **A part** is one debit posting to the receivables account, with one payer (`expect-from` on the posting, else on the transaction, else the payee). An item, meaning one link, can have several parts: a 175.00 visit can be a 140.00 part for `Insurer` and a 35.00 part for `Employer plan`.
- **A split** is how a payee's past items were divided between payers. It's learned from history and written into each new purchase as parts. The importer never computes shares behind your back: you see them in the ledger and can edit them.

### One import, end to end

```mermaid
sequenceDiagram
  autonumber
  participant I as Importer
  participant S as suggest_links
  participant L as learn_splits
  participant M as match_credit
  participant A as apply_suggestions
  I->>S: existing entries, new entries, new_link
  S->>S: open parts from the linked existing entries, all dates
  S->>L: existing entries
  L-->>S: split per payee, e.g. Clinic = 80% Insurer + 20% Employer plan
  loop each new entry without links, oldest first
    alt debit to receivables
      S->>I: new_link(entry)
      I-->>S: link
      S->>S: parts from the payee's split, added to the open parts
    else credit to receivables
      S->>M: open parts, payer, amount, currency, date
      M-->>S: combinations that add up exactly, and whether the search finished
      alt exactly one combination, search finished
        S->>S: Settlement, and those parts are no longer open
      else several, or the search stopped early
        S->>S: Review with the combinations
      end
    end
  end
  Note over S: An entry that already has links only updates the open parts
  S-->>I: suggestions
  I->>A: new entries + suggestions
  A-->>I: entries with links and split postings, reviews flagged "!" with receivable-candidates
```

Entries are handled in date order, whatever order the importer passes them in, and the open parts are updated after each one. That's what lets a purchase and its refund in the same import find each other (step 7, then step 8). It also stops two deposits in one import from settling the same part (step 11).

### How a split is learned

```mermaid
sequenceDiagram
  participant L as learn_splits
  participant H as Ledger history
  participant N as New purchase
  L->>H: closed items with payee "Clinic", newest first
  H-->>L: ^visit-3: debit 175.00 USD on 2026-11-12
  L->>H: credits on ^visit-3
  H-->>L: 140.00 from Insurer, other leg Assets:Bank
  H-->>L: 35.00 from Employer plan, other leg Assets:Bank
  Note over L: Both credits come from cash accounts, so both are payments.<br/>They add up to the whole 175.00, so the item was fully paid by payers.<br/>Split: Insurer 140/175 = 80%, Employer plan 35/175 = 20%
  L->>N: Clinic visit on 2026-12-01, 175.00 USD
  Note over N: Insurer part = 175.00 × 80% = 140.00<br/>Employer plan part = 175.00 − 140.00 = 35.00<br/>(the last part takes the rounding remainder, so the parts always add up)<br/>These are the two parts of ^visit-1 in the demo.
```

Which past item is used:

```mermaid
flowchart TD
  A["Closed items with the same payee,<br/>newest first"] -- "next item" --> B{"Every credit's other leg<br/>is a cash or card account?"}
  B -- "no: a write-off such as Expenses:Health" --> X["Skip this item:<br/>it wasn't fully paid by payers"]
  X --> A
  B -- yes --> D["Use it: each payer's share =<br/>what it paid ÷ amount owed"]
  A -- "none left" --> E["No split: one part,<br/>payer = expect-from or payee"]
```

Only the **most recent** fully paid item counts. When coverage changes, the next fully paid item teaches the new split, and nothing older needs correcting.

### How a deposit is matched

```mermaid
flowchart TD
  A["Credit to receivables, no link"] --> B["Open parts whose payer matches the credit's payee,<br/>same currency, dated on or before the credit"]
  B --> C["Group the parts by amount. For Insurer's 292.00 payout<br/>on 2026-11-30: 152.00 × 1, 140.00 × 1"]
  C --> D{"Combinations of amounts<br/>that add up exactly"}
  D -- "exactly one, here 152.00 + 140.00" --> E["Apply: oldest parts within each amount,<br/>one receivable posting per part"]
  D -- none --> F["No change: the plugin reports it as unlinked"]
  D -- "two or more,<br/>or search stopped early" --> G["Review: flagged !, nothing linked,<br/>receivable-candidates lists them"]
```

Parts with the same amount are interchangeable: whichever ones are chosen, every total comes out the same. So "only one combination" is decided on amounts, not on individual parts. That keeps the search small when one payer has many identical claims open.

| New entry | Suggestion |
|---|---|
| Debit, no link | New link; parts from the payee's learned split, or one part when there is none |
| Credit, exactly one combination | Links, plus one posting per part with `receivable` metadata |
| Credit, several combinations | `Review`: flagged `!`, with `receivable-candidates: "a | b+c"` listing them |
| Credit, no combination | Nothing; the plugin reports it as `unlinked` |
| Entry with a debit and a credit to receivables, or in two currencies | Nothing |

Linked items from before the plugin's `cutoff` take part in matching, because payers often settle old claims late. An importer gets the account from the ledger's plugin line with `config_from_options`, so there is one configuration.

Two limits keep a single deposit from slowing an import: at most 5 combinations are collected, and the search stops after 100,000 steps. A search that stops early is never treated as unique, even if it had found only one combination so far.

## Demo ledger

The README's screenshot and its ledger examples come from [`demo.beancount`](demo.beancount), a synthetic ledger with one example of each case. [`tests/test_demo_ledger.py`](../tests/test_demo_ledger.py) checks three things:

- what the page should show on the date the screenshot was taken, so a change that alters the page fails the test;
- that every entry in the README's `beancount` blocks appears word for word in the demo;
- that each README Python example followed by a `text` block prints exactly that text when it runs on the demo, saved as `demo.beancount` as the README says.

Fava uses the real date, so items turn overdue as time passes. To retake the screenshot:

1. Move the demo's dates, the README's example dates and the test's `SCREENSHOT_DATE` forward to the day you take it. The test fails until the README and the demo agree again.
2. Run `uv run fava docs/demo.beancount` and open Expected Refunds.
3. In the browser's responsive design mode, set the width to 1200, the height to about 600 (just enough for the sidebar), and the device pixel ratio to 2, so the text stays sharp on high-density screens. Capture the full page, which gives an image 2400 px wide, and save it as [`images/fava-page.png`](images/fava-page.png).

## Risks and technical debt

- **README links point to `main`.** PyPI shows the README without the repository, so its links and image are absolute URLs to the `main` branch, and a test rejects relative ones. Every release's PyPI page therefore shows the current docs and screenshot, which may describe newer behaviour. Revisit at 1.0: link to the release tag, or rewrite the links when building. Before the first upload, check the rendered page on TestPyPI, including in-page links such as `#common-cases`.

- **Type checking** uses Beancount's own type information. The package passes `mypy --strict` with only its own config, tested with Beancount 3.2.3. Older 3.x releases haven't been checked.
- **Python version:** `requires-python = ">=3.13"` because that's the only version tested. Widen it once CI runs more versions.
- **Licence:** MIT. It is compatible with Beancount's GPL-2.0-only, but a distribution that bundles both is covered by the GPL. Apache-2.0 was rejected because it is incompatible with GPL-2.0-only.
- **Payer matching uses text** (payee names). Banks rename payees, and a renamed payee won't match until `expect-from` is updated.

## Decisions

- [ADR 0001: Links identify receivables](adr/0001-links-identify-receivables.md)
- [ADR 0002: Importer matching rules](adr/0002-importer-matching.md)
