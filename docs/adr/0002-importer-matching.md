# 0002: Importer matching rules

**Status:** accepted (2026-12-20), amended 2026-12-29

## Context

[ADR 0001](0001-links-identify-receivables.md) makes every receivable carry a link. Adding links by hand is the main cost: a month of entries can need dozens of links, several of them on payouts split across items. Two patterns make it harder than matching equal amounts:

- **Several payers share one item.** An insurer pays 80% of a visit and a second plan pays the rest.
- **One payout pays several items, often only part of each.** A single 292.00 payout covered one claim in full (152.00) and the insurer's 140.00 share of another.

Importers already create these entries, so they're the natural place to suggest links. The rules should work for any importer.

## Decision

The package provides **pure suggestion functions**. Their input is the existing entries plus an importer's new entries. Their output is suggestions, which the importer applies. The diagrams are in [architecture.md](../architecture.md#importer-integration).

1. **Parts.** A debit posting to the receivables account is a *part* with one payer: the posting's `expect-from`, else the transaction's, else the payee, else the narration. An item (one link) may have several parts.
2. **Learned split.** For a new debit, copy the split of the most recent closed item with the same payee, where every credit came from an `Assets:` or `Liabilities:` account. Items closed by a write-off are skipped. Only a purchase with one receivable posting and no `expect-from` is split. The split is written as parts, so the user can see and edit it. The last part takes the rounding remainder.
3. **Matching.** For a new credit, take the open parts from the same payer and currency, dated on or before the credit, including linked items from before the cutoff. Group them by amount and find the combinations of amounts that add up exactly to the credit.
   - **Exactly one combination:** suggest its links, taking the oldest parts within each amount. When it settles several links, the credit gets one posting per link.
   - **Several, or any found by a search that stopped early:** flag the entry `!` and list the candidates in `receivable-candidates` metadata. Nothing is linked.
   - **None found:** suggest nothing; the plugin reports the credit as `unlinked`.
4. **Order.** New entries are processed oldest first, and the open parts are updated after each one.
5. **One configuration.** The importer reads the account from the ledger's plugin line (`config_from_options`). The cutoff doesn't apply: old linked items can still be paid.

## Options considered

| Option | For | Against |
|---|---|---|
| **Learned split written as parts + exact combination matching** (chosen) | Shares are visible and editable. Matches partial multi-claim payouts. No guessing. | Needs posting-level `expect-from` in the core. A payee without a fully paid history gets one part. |
| Learn shares, but apply them only at match time | No core change | Shares are hidden and recomputed on every run, so the user can't see or fix them |
| Match full outstanding amounts only, up to N items | Simplest | Misses partial payouts. Any fixed N is arbitrary: too low misses payouts, too high allows accidental matches. |
| A Beancount plugin that adds links at load time | No importer changes | Links are never saved, and silently changing entries at load time is surprising |
| Fuzzy matching (amount tolerance, similar payees) | Matches more automatically | Wrong links are worse than none: they hide money still owed |

## Consequences

- The core gains posting-level `expect-from` and tracks the outstanding amount per part, so the plugin and the Fava page can say which payer still owes what.
- Payer matching compares payee text, ignoring case and surrounding spaces. A renamed payee needs `expect-from` updated.
- A payout that differs by a few cents from the learned split, or an installment payout, isn't matched. By design it's left unlinked for the user, and the plugin reports it as `unlinked`.
