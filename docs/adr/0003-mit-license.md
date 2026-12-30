# 0003: MIT license

**Status:** accepted (2026-12-27), recorded 2026-12-28

## Context

The package is a Beancount plugin, a Fava page and an importer API that other people call from their own importers. It imports Beancount, licensed GPL-2.0-only, and for the Fava page, Fava, licensed MIT. Its releases hold only its own files. Installers get Beancount and Fava from their own projects.

Whether code that imports a GPL library must itself be licensed under the GPL is disputed. The license must work under either reading, so it must be compatible with GPL-2.0-only.

Keeping other people's changes to the package open isn't a goal, so a copyleft license would add obligations without a benefit.

## Decision

The package is licensed MIT.

## Options considered

| Option | For | Against |
|---|---|---|
| **MIT** (chosen) | Permissive and widely recognized, the same license as Fava. Compatible with GPL-2.0-only. Puts no terms on importers that call the API. | No explicit patent grant. Others may keep their changes closed, which isn't a concern here. |
| Apache-2.0 | Permissive, with an explicit patent grant. | Incompatible with GPL-2.0-only in the FSF's view, so it couldn't be part of a combined work with Beancount. |

## Consequences

- The decision holds whichever reading of the GPL is right. If the GPL reaches the plugin, a combined work with Beancount can be licensed GPL-2.0-only as a whole, because MIT allows that.
- Shipping the package next to Beancount, for example in one container image, is mere aggregation: the GPL doesn't extend to the package.
- Users get no patent grant.
- Under GitHub's terms of service, contributions come under the repository's license, so they are MIT too. Changing the license later needs every contributor's agreement.
