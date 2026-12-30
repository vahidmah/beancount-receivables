# 0004: Suggestions carry the entry they were made for

**Status:** accepted (2026-12-30)

## Context

[`suggest_links`](../../src/beancount_receivables/suggest.py) returns suggestions that refer to the importer's new entries by their position in the list, and [`apply_suggestions`](../../src/beancount_receivables/suggest.py) applies each one to the entry at that position. Between the two calls the importer may inspect suggestions and drop some ([ADR 0002](0002-importer-matching.md)).

Until now `apply_suggestions` checked only that a position held a transaction. An importer that sorted, filtered or edited its entries between the two calls got each suggestion applied to whatever entry now held its position, with no error: wrong links and splits written into the ledger. Documenting the rule didn't stop the mistake ([#2](https://github.com/vahidmah/beancount-receivables/issues/2)).

## Decision

Each suggestion (`NewReceivable`, `Settlement`, `Review`) carries the transaction it was made for, in a keyword-only `entry` field. `apply_suggestions` raises `ValueError` unless the entry at the suggestion's position is equal to it. Equality is by value, so an unchanged copy of the list is accepted, and an edited entry is not. The rule stays the same: the same list, in the same order, unchanged.

## Options considered

| Option | For | Against |
|---|---|---|
| **Carry the entry and check it** (chosen) | Turns a silent wrong result into an error. A small change that keeps the current rule and call pattern. Can later be relaxed into a lookup by content. | Each suggestion type gets a required field, which breaks code that builds suggestions by hand. Filtering or sorting between the calls stays unsupported. |
| Look entries up by content instead of position | Sorting and filtering between the calls would work. | Needs a rule for two equal entries in one batch. Once callers rely on reordering, going back is a breaking change. Nobody has asked for it. |
| Fingerprint the whole list | Catches any change to the list. | Beancount entries hold dicts and lists, so they can't be hashed without a custom serializer that must decide which metadata counts. Changes the return type of `suggest_links`. |

## Consequences

- Building a suggestion by hand needs `entry=`. Tests that compare suggestions pass the expected entry too.
- An importer that edits an entry between the two calls gets a `ValueError` and has to call `suggest_links` again, since the suggestion was computed for the old entry.
- A second suggestion for the same entry is rejected too, because the first one changed it.
- `entry` is left out of `repr`, so error messages and printed suggestions stay short.
