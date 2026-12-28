# beancount-receivables

Track money you expect back in [Beancount](https://github.com/beancount/beancount): store returns, insurance claims, employer reimbursements, deposits and money lent. A Beancount plugin reports every refund that is overdue or can't be traced. An optional [Fava](https://github.com/beancount/fava) page, Expected Refunds, lists everything you're still owed.

> [!WARNING]
> Alpha. The configuration keys and metadata names below may still change before 1.0.

## How it works

Each receivable is identified by a **link** (`^…`). The purchase that debits your receivables account and every refund, payout or write-off that credits it share the same link. An item is open while its postings under that link don't sum to zero.

```beancount
2026-11-02 * "Shop" "laptop, employer reimburses" ^laptop #work
  expect-from: "Employer"
  Liabilities:Card           -1400.00 USD
  Assets:AccountsReceivable   1400.00 USD
```

The laptop is an open item: 1400.00 USD expected from Employer, due on 2026-12-02, 30 days after the purchase. On 2026-12-26, the date of the Fava page below, the ledger is past that due date and has no payment under `^laptop`, so the item is shown in red and reported as `overdue`. A refund, payout or write-off under `^laptop` that brings its postings to zero would close it, as the [common cases](#common-cases) below show for other items.

The Expected Refunds page in Fava for the [demo ledger](https://github.com/vahidmah/beancount-receivables/blob/main/docs/demo.beancount), with the laptop in red:

![The Fava page: open items with payer, due date and amount outstanding, one of them overdue, and a receivable posting with no link listed under "Needs fixing"](https://raw.githubusercontent.com/vahidmah/beancount-receivables/main/docs/images/fava-page.png)

## Install

Requires Python 3.13 or later and Beancount 3. The Fava page needs Fava 1.31 or later.

```shell
pip install beancount-receivables          # plugin only
pip install "beancount-receivables[fava]"  # plugin + Fava page
```

## Enable and configure

```beancount
plugin "beancount_receivables.plugin" "{'cutoff': '2026-10-01', 'days': 30}"
2026-01-01 custom "fava-extension" "beancount_receivables.fava_extension"
```

| Key | Required | Default | Meaning |
|---|---|---|---|
| `cutoff` | yes | — | Postings before this date, and links first used before it, are legacy: they count towards the balance but are never flagged. Pick the date from which you'll keep links tidy. |
| `days` | no | `30` | How long after the purchase a receivable is due, unless `expect-by` says otherwise. |
| `account` | no | `Assets:AccountsReceivable` | The account to track. |

The `custom` line adds **Expected Refunds** to Fava's sidebar. The page reads the plugin's configuration, so there is only one place to configure it. The page ignores Fava's time filter, because whether an item is open doesn't depend on the period you're viewing.

## Metadata

| Key | Where | Example | Meaning |
|---|---|---|---|
| `expect-by` | transaction | `expect-by: 2027-03-31` | Due date for this item, overriding `days`. Must be an unquoted date. |
| `expect-from` | receivable posting or transaction | `expect-from: "Insurer"` | Who pays it back, when that isn't the payee. For example, a clinic visit reimbursed by an insurer. On a posting it applies to that posting only, which is how one item is split between several payers. |
| `receivable` | posting | `receivable: "visit-2"` | Which link a posting settles, when the transaction has several links. |

## Common cases

Each example shows only the entries that matter for the case. All of them come from [`docs/demo.beancount`](https://github.com/vahidmah/beancount-receivables/blob/main/docs/demo.beancount), the ledger behind the screenshot, which also has the entries left out here, such as the two visits that the 292.00 payout settles.

**Partial payout.** An insurer pays 140 of a 175 claim, and nobody pays the other 35. Close the remainder with a write-off under the same link:

```beancount
2026-11-05 * "Clinic" "visit" ^visit-4
  expect-from: "Insurer"
  Liabilities:Card            -175.00 USD
  Assets:AccountsReceivable    175.00 USD

2026-11-25 * "Insurer" "claim" ^visit-4
  Assets:Bank                  140.00 USD
  Assets:AccountsReceivable   -140.00 USD

2026-11-25 * "Insurer" "not covered" ^visit-4
  Expenses:Health               35.00 USD
  Assets:AccountsReceivable    -35.00 USD
```

**Several payers for one item.** Two plans share a visit: book one receivable posting per payer. A credit is applied to the part of the payer named as its payee first. Anything left over goes to the other parts, oldest first. The Fava page shows who still owes what.

```beancount
2026-12-01 * "Clinic" "visit" ^visit-1
  Liabilities:Card            -175.00 USD
  Assets:AccountsReceivable     35.00 USD
    expect-from: "Employer plan"
  Assets:AccountsReceivable    140.00 USD
    expect-from: "Insurer"

2026-12-10 * "Employer plan" "claim" ^visit-1
  Assets:Bank                   35.00 USD
  Assets:AccountsReceivable    -35.00 USD
```

After the second entry, `^visit-1` is open for 140.00 USD from Insurer, as the screenshot shows.

**One payout for several items.** Give the payout every link, and split its receivable posting with `receivable` metadata:

```beancount
2026-11-30 * "Insurer" "claims" ^visit-2 ^visit-3
  Assets:Bank                  292.00 USD
  Assets:AccountsReceivable   -152.00 USD
    receivable: "visit-2"
  Assets:AccountsReceivable   -140.00 USD
    receivable: "visit-3"
```

**Receivable in a transaction that also has an unrelated link.** Here `^trip-2026` groups the trip's expenses and `^hotel-deposit` is the item. Without `receivable`, the plugin can't tell which link is the item and reports `ambiguous-link`. Add `receivable: "<link>"` to the receivable posting to name it:

```beancount
2026-11-20 * "Hotel" "deposit" ^trip-2026 ^hotel-deposit
  Liabilities:Card            -300.00 USD
  Assets:AccountsReceivable    300.00 USD
    receivable: "hotel-deposit"
```

**Money lent.** Link the outgoing transfer. It stays open until the person pays you back, and `expect-by` sets when that's due:

```beancount
2026-12-20 * "Friend" "money lent" ^loan-1
  expect-by: 2027-03-31
  Assets:Bank                 -200.00 USD
  Assets:AccountsReceivable    200.00 USD
```

## Errors

The plugin reports each of these as a Beancount error. That means `bean-check` fails and the error appears on Fava's Errors page.

| Error | Meaning | Fix |
|---|---|---|
| `overdue` | Still outstanding after its due date | Chase the payment, link the payout, write off the rest, or set a later `expect-by`. |
| `unlinked` | Receivable posting after the cutoff with no link | Add a link shared with its refund. |
| `ambiguous-link` | Several links and no valid `receivable` posting metadata | Add `receivable: "<link>"` to the posting. |
| `overpaid` | More credited than debited under one link | Link the original purchase, or correct the amount. |
| `legacy-link-reused` | A new receivable reuses a link first used before the cutoff | Give it a new link. |
| `invalid-metadata` | `expect-by` isn't a date | Write it unquoted: `expect-by: 2027-03-31`. |

## Using it from an importer

`beancount_receivables` exports the analysis as a Python API, so an importer can see what's open before it writes new entries. To run the examples below, save the [demo ledger](https://github.com/vahidmah/beancount-receivables/blob/main/docs/demo.beancount) as `demo.beancount`. With your own ledger, load that file instead.

This lists the open items on a given date:

```python
from datetime import date

from beancount import loader

from beancount_receivables import analyze_receivables, config_from_options

ledger, _, options = loader.load_file("demo.beancount")
config = config_from_options(options)
if config is None:
    raise SystemExit("add the beancount_receivables plugin line to the ledger")
report = analyze_receivables(ledger, config, date(2026, 12, 26))
for item in report.open_items:
    print(item.link, item.payer, item.outstanding, item.currency)
```

An importer passes `date.today()` instead. `config_from_options` reads the ledger's plugin line, so the importer and the plugin agree on what's open and overdue. On the date of the screenshot, it prints the screenshot's four rows:

```text
laptop Employer 1400.00 USD
visit-1 Insurer 140.00 USD
return-1 Shop 60.00 USD
loan-1 Friend 200.00 USD
```

An importer can also have new entries linked before it writes them. It passes its whole ledger and the new entries, read from a statement without links. Here the new entries are a statement that follows the demo ledger:

```python
from beancount import loader
from beancount.parser import parser, printer

from beancount_receivables import apply_suggestions, config_from_options, suggest_links

ledger, _, options = loader.load_file("demo.beancount")
config = config_from_options(options)
if config is None:
    raise SystemExit("add the beancount_receivables plugin line to the ledger")

new, _, _ = parser.parse_string("""
2027-01-05 * "Insurer" "claim"
  Assets:Bank                 140.00 USD
  Assets:AccountsReceivable  -140.00 USD

2027-01-08 * "Clinic" "visit"
  Liabilities:Card           -175.00 USD
  Assets:AccountsReceivable   175.00 USD
""")

used = {link for entry in [*ledger, *new] for link in getattr(entry, "links", ())}


def new_link(tx):
    n = 1
    while (link := f"r-{tx.date:%Y%m%d}-{n}") in used:
        n += 1
    used.add(link)
    return link


suggestions = suggest_links(ledger, new, new_link, config.account)
for entry in apply_suggestions(new, suggestions, config.account):
    print(printer.format_entry(entry))
```

```text
2027-01-05 * "Insurer" "claim" ^visit-1
  Assets:Bank                 140.00 USD
  Assets:AccountsReceivable  -140.00 USD

2027-01-08 * "Clinic" "visit" ^r-20270108-1
  Liabilities:Card           -175.00 USD
  Assets:AccountsReceivable    35.00 USD
    expect-from: "Employer plan"
  Assets:AccountsReceivable   140.00 USD
    expect-from: "Insurer"
```

Insurer's payment matches the 140.00 it still owes on `^visit-1`, the open item in the screenshot, and gets that link. The new visit gets a new link and is split between payers the way `^visit-3`, the last fully paid Clinic visit, was paid. A payout that matches more than one combination of open items gets no link: it's flagged `!` with a `receivable-candidates` list. How it decides is described in [docs/architecture.md](https://github.com/vahidmah/beancount-receivables/blob/main/docs/architecture.md#importer-integration).

`suggest_links` changes nothing: it returns a list of suggestions, each a `NewReceivable`, `Settlement` or `Review` naming the entry it's for. `apply_suggestions` returns the new entries with those suggestions applied. Between the two, an importer can inspect or drop suggestions, for example to show the reviews to the user. Suggestions refer to entries by their position in the list, so pass `apply_suggestions` the same list of new entries that `suggest_links` got, in the same order.

`suggest_links` calls `new_link` once for each new item, and the link it returns must be unused anywhere in the ledger or the new batch. The example collects the links in both, and records each link it hands out, so two purchases on the same day get different links. The format is up to you.

Only names exported from `beancount_receivables` are public.

## Development

Requires [uv](https://docs.astral.sh/uv/) and [pre-commit](https://pre-commit.com/). Tool settings are in [`pyproject.toml`](https://github.com/vahidmah/beancount-receivables/blob/main/pyproject.toml).

```shell
uv sync --all-extras   # a plain `uv sync` removes Fava
pre-commit install     # commit and pre-push hooks
```

Checks:

```shell
uv run ruff format .
uv run ruff check .
uv run mypy src tests
uv run shellcheck scripts/*
uv run pytest        # fails below 100% branch coverage
```

The same checks run as pre-commit hooks on every commit, along with a secrets scan that can include your own private terms. CI runs them again, with the secrets scan over the whole history, on every push to `main` and every pull request. Contributor and agent rules are in [AGENTS.md](https://github.com/vahidmah/beancount-receivables/blob/main/AGENTS.md).

Design and decisions: [docs/architecture.md](https://github.com/vahidmah/beancount-receivables/blob/main/docs/architecture.md) and [docs/adr/](https://github.com/vahidmah/beancount-receivables/tree/main/docs/adr/).

## License

MIT. See [LICENSE](https://github.com/vahidmah/beancount-receivables/blob/main/LICENSE).
