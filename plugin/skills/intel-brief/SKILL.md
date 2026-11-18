---
name: intel-brief
description: "Write the recurring competitive brief for an audience — 'competitive brief', 'what changed with competitors this month', 'intel digest'. From change events and claims."
map:
  tier: capability
  stage: generate
  requires: [memory]
  inputs: [operator]
  reads: [intel, manifest]
  writes: [intel, log]
  produces: [intel-competitive]
---

# intel-brief — the period's competitive picture, honestly sized

> **When to use — full trigger description.** The frontmatter carries a short, trigger-first
> description so all of the suite's skills fit Claude Code's skill-listing budget (see
> docs/SKILL-SPEC.md, *Description budget*). The complete version, kept here:
>
> The intel capability's competitive brief (OCI §7.6 competitive-brief) — a recurring digest for a named audience (exec, sales, product) built from the period's change events (noise suppressed), new material claims and deal briefs: what changed · why it matters · deals affected · recommended actions · what we are watching next. Prioritizes significance over volume, states the period, carries provenance (claim and change ids on every line), and is allowed to say 'nothing material changed this period'. Usage: 'intel-brief [--period YYYY-MM] [--audience exec|sales|product]'. Trigger on 'competitive brief', 'what changed with competitors this month', 'brief leadership on the competitive picture', or the intel-monthly-competitive-brief matrix entry. Writes intel/reports/brief-YYYY-MM.md through project-state; PL review before it leaves the Project.

A brief that always finds five things is a brief nobody reads by month three. This one
reports what the claim set and the change events actually say about the period, and says
*nothing material changed* when that is true. Spec: `docs/INTEL-CI-SPEC.md` §5.4, OCI §7.6.

## Inputs

Via `project-state`: the period (default: the previous calendar month); `intel/changes/`
with `detected_at` in the period and `significance` material or notable — **noise is
suppressed by default**; claims created in the period with `material: true`; deal briefs
generated in the period (`intel/deals/*/brief.md` frontmatter); the audience. From 1.2 also the
monitor's runs in the period (`intel/monitor/runs/*.md` — which change events it detected, which
sources it could not read) and the win-loss records closed in the period (`intel/winloss/`), with
the numbers from `python3 <plugin>/capabilities/intel/scripts/winloss.py <facility>/project-state
--since <period start> --until <period end> --json`.

From 1.2.4, when the project has themes: `python3 <plugin>/capabilities/intel/scripts/themes.py
<facility>/project-state stances --json` (each theme's stance, its mismatches and what is due a review) and the
landscape's `moves` (`intel/themes/landscape.md` frontmatter) — both computed, never restated from memory.

## Sections

1. **What changed** — one line per material change, then notable: date · entity · change
   type · significance · the delta as claim ids `[before → after]` and the change id.
2. **Why it matters** — for this audience: sales sees positioning and objections; product
   sees feature and product-gap; exec sees market, funding, leadership, pricing.
3. **Deals affected** — deal briefs in the period naming the changed competitor; open tenders
   where the competitor is a known bidder (when the tender capability is enabled).
4. **Recommended actions** — by team, each traceable to a change or claim.
5. **What closed deals said** (1.2) — deals closed in the period: outcome, competitor, the
   buyer's reason beside the seller's `[INT-W-…]`; a pattern only with its k of n. Omit the
   section when no deal closed.
5a. **By theme** (1.2.4; omit when no theme is active) — the period's changes grouped under the themes their
   claims are filed in, and each change of level on the landscape: player · theme · from → to, citing the
   claims. A change whose claims fit no theme is listed last, as unfiled.
5b. **What this does to our stance** (1.2.4; omit when no theme is active) — one line per stance that is due a
   review: the theme, the stance and its date, the reason from `themes.py stances`, citing the change or the
   claims. Then the themes with no stance. Report; never recommend a position and never change one — a stance
   is a person's decision. When nothing is due: "No stance is due a review." A line that cites no claim
   (that one, or a theme with no stance) ends with `<!-- non-material -->`.
5c. **Forecasts** (1.2.4; omit when no forecast exists) — from `python3 <plugin>/capabilities/intel/scripts/
   predict.py <facility>/project-state score --json` and `plan --json`: forecasts confirmed in the period
   (the statement, held or failed, the claim), those past due or waiting for a person, and each maker's line
   per band ("of 9 forecasts made at 0.8, 4 held"), or the count when there are too few to score.
6. **What we are watching next** — open unknowns on P0 competitors, contested categories,
   claims about to cross their half-life, watched sources the monitor could not read.
7. **What this brief does not cover** — entities out of scope, categories with no claims,
   competitors nothing watches.

## MUST

Prioritize significance over volume · state the period covered · cite ids on every material
line · return the one-line brief when `material_changes == 0` rather than padding · never
present an inferred or hypothesis claim in the register of fact.

## Output

Write `intel/reports/brief-YYYY-MM.md` from `templates/brief.md`; record its hash in
`state/intel.json → projections` and stamp `last_brief`; log `intel.brief.generated`
`{period, material_changes}`. Re-render the Competitive report. The matrix entry carries
`review: PL`: the brief is a file until a person sends it, through `project-notifier`
(Slack) or a Gmail draft, logged `intel.approval.logged`.
