---
status: delivered
issue: 3399
last_updated: 2026-12-11
summary: external clouds and internal clouds (RCP, SCITAS) do not share scope or methodology, but users compared their totals; a notice says so on the module page, in the Results-by-category drawer and in the IT focus section, with a "For more information" link to the module documentation
---

# 3399 — external clouds comparability notice

## Problem

For the same usage, internal clouds show more kg CO₂-eq than external
clouds. Users read this as "external clouds have a lower impact". The two
calculations do not share boundaries or methodology. The documentation
says so, but users do not read it.

## Decision (agreed on the issue)

One notice, same text in three places:

1. The External clouds & AI module page, at the bottom of the title card.
2. The Results page, at the bottom of the External clouds & AI drawer of
   "Results by category", under the three totals. It shows only when the
   module has results.
3. The Results page, in the IT focus section between the chart and the
   PNG download button, where external
   and internal clouds appear side by side. There the title names both
   sides: "External clouds are not comparable with internal
   clouds,", because the section is not about external
   clouds alone.

Text: "Not comparable with internal clouds, as the scope and methodology
are different." A "For more information" link, with the document icon
and the notice accent color, opens the module documentation
(`external-cloud-and-ai-documentation-link`) in a new tab. On the module
page this link replaces the title card's own "For more information"
link, so the page does not show the same link twice.

## Implementation

- `ModuleComparabilityNotice.vue` (molecule) takes a `module` and reads
  `<module>-comparability-notice-title`, `<module>-comparability-notice-text`
  and `<module>-documentation-link` from i18n. Colors come from
  `getModuleIconColors`, with the text darkened to pass WCAG AA.
- `ModuleConfig.hasComparabilityNotice` turns it on per module, like
  `hasDescriptionSubtext`. Only `externalCloudAndAi` sets it.
  `ModuleTitle` and the Results drawer read the flag.
- In `ModuleTitle` the notice cancels the `.container` padding with
  negative margins, so it runs edge to edge along the bottom of the card,
  as in the mockup. The parent sets `--notice-padding-x` so the icon lines
  up with its own content.
- `ItFocusSection` renders the notice for `ExternalCloudAndAI` directly,
  with `titleKey="it-focus-comparability-notice-title"`, on screen only:
  the print report has no clickable link. It shows only when the module is
  active for the year and the `external_cloud_and_ai` category is
  validated with a total above zero. The Reporting page passes
  `enforceModuleActivation=false`, as it does for the charts, because it
  has no single year config loaded.
- i18n: `en` and `fr` in `external_cloud.ts` and, for the IT focus
  title, in `results.ts`. The link label reuses
  `module_documentation_title`.

## Tests

`frontend/tests/unit/module-comparability-notice.spec.ts` was removed
from the branch during review. The branch has no test for the notice
until it is restored.
