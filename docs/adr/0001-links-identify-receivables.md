# 0001: Links identify receivables

**Status:** accepted (2026-12-19), amended 2026-12-29

## Context

A ledger records money owed back through one account, usually `Assets:AccountsReceivable`. That account's balance shows *how much* is owed, but not *which* purchases are still waiting for money, *from whom*, or *since when*. Credits rarely match purchases one-to-one: insurers pay part of a claim, one payout covers several claims, and stores refund an amount that differs from the purchase. Without that tie, an unexplained balance can build up over the years.

## Decision

Each receivable is identified by a Beancount link. The debit that opens it and every credit that settles it (refund, payout, write-off) carry the same link. An item is open while its postings under that link sum to more than zero. A Beancount plugin reports problems, such as overdue or overpaid items and unlinked or ambiguous postings, as load errors, and an optional Fava page lists open items.

## Options considered

| Option | For | Against |
|---|---|---|
| **Links as item IDs + checking plugin** (chosen) | Native Beancount syntax. Handles partial, many-to-one and write-off settlements. Errors surface on their own. | Every receivable needs a link, which means manual work until an importer adds links. |
| One sub-account per payer (`Assets:AccountsReceivable:Insurer`) | No tooling needed | Shows who owes, but not for which purchase or since when. Nothing reminds you. |
| Pair postings by equal and opposite amount within a date window (the approach of the community [`zerosum`](https://github.com/redstreet/beancount_reds_plugins/tree/main/beancount_reds_plugins/zerosum) plugin) | No manual linking | Fails on partial payouts, one payout covering several claims, and refunds of a different amount. |
| Lots or cost basis on the receivables account | Uses Beancount's inventory booking | Not what lots are for; awkward for partial settlements; hard to undo. |

## Consequences

- Links and metadata (`expect-by`, `expect-from`, `receivable`) are ordinary Beancount syntax, so adopting the plugin is reversible: remove the `plugin` and `custom "fava-extension"` lines and nothing else changes.
- A `cutoff` date lets an existing ledger adopt the convention without linking its history.
- Linking by hand is the main cost. [ADR 0002](0002-importer-matching.md) adds importer support to reduce it.
