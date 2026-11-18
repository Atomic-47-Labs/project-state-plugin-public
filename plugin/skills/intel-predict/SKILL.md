---
name: intel-predict
description: "Keep a scored record of forecasts about competitors — 'predict what X will do', 'make a forecast', 'which forecasts are due', 'did that prediction hold', 'how good are our forecasts'. A person confirms every outcome."
map:
  tier: capability
  stage: generate
  requires: [memory, python]
  inputs: [operator]
  reads: [intel, manifest]
  writes: [intel, log]
  produces: [intel-competitive]
  calls: [intel-monitor]
---

# intel-predict — forecasts about players, scored when they come due

> **When to use — full trigger description.** The frontmatter carries a short, trigger-first
> description so all of the suite's skills fit Claude Code's skill-listing budget (see
> docs/SKILL-SPEC.md, *Description budget*). The complete version, kept here:
>
> The intel capability's prediction ledger (docs/INTEL-THEMES-SPEC.md §5). A prediction
> (`intel/predictions/INT-F-NNN.yaml`) is a dated, falsifiable forecast about a player — never about us —
> reasoned from cited claims, given one of a few probabilities, with the observation that settles it written
> down in advance. When it comes due, or a claim settles it, a run **proposes** the outcome with that claim and
> a person **confirms** it; only confirmed outcomes are scored. The score is the Brier score and, per
> probability band, how many held of how many were made, kept apart for the run's forecasts and a person's.
> Verbs: `intel-predict make [<entity>]` · `resolve [INT-F-NNN]` · `score`. Trigger on 'predict what X will
> do', 'make a forecast about X', 'which forecasts are due', 'did that prediction hold', 'how good are our
> forecasts', or the digest's intel.prediction-due / intel.prediction-unconfirmed. Writes intel/predictions/
> through project-state; never edits a forecast, and never confirms an outcome on its own.

Evidence can be graded when it arrives. Judgment can only be graded later, and only if it was written down in a
form that can turn out wrong. That is what this skill keeps. `scripts/predict.py` holds the rules: what makes a
forecast scorable, who may resolve it, and the arithmetic of the score.

All commands below are `python3 <plugin>/capabilities/intel/scripts/predict.py <facility>/project-state …`.

## `make [<entity>]` — write a forecast down

1. `predict.py … plan --json`: the bands, and `room` — how many forecasts about each player are open against
   the cap. A player with no room gets none; more forecasts is not better judgment.
2. Find something worth forecasting: a recent material change (`intel/changes/`), a `moving` component on a
   map, a level that moved on the landscape, a claim that says something is "in progress" or "coming". Forecast
   the next observable step, not the trend.
3. Write it so it can be wrong:
   - **statement** — what will be observably true, of which player, by when. One thing.
   - **settles_on** — the observation that decides it, checkable by someone else (a page listing a price, a
     published report, a named customer). If you cannot write this, there is no forecast.
   - **due** — a date in the future. **probability** — one of the bands, and mean it: across many forecasts at
     0.8, about four in five should hold.
   - **basis** — the current claims it is reasoned from. **theme** when it belongs to one. **watch** — the page
     where the settling observation would appear, when there is one.
4. Write the draft as JSON — `{"statement": …, "subject": "INT-E-004", "theme": "INT-T-003", "basis":
   ["INT-C-188"], "probability": 0.6, "due": "2027-03-31", "settles_on": …, "watch": "https://…"}` — and run
   `predict.py … make <draft.json>`. It refuses a forecast with no due date or one already past, no settling
   observation, a probability off the bands, no claim behind it, a subject that is us, a duplicate, and one over
   the cap. A person's own forecast: `"made_by": "manual", "author": "<their email>"`; it is not capped.
5. Write the printed record to `intel/predictions/INT-F-NNN.yaml` through `project-state` (never edited
   after); advance `counters.prediction`; log `intel.prediction.made` `{id, subject, probability, due, made_by}`.
   When it names a `watch` page, hand it to `/intel-monitor watch` as a proposed source — the operator confirms.
   `plan` lists every open forecast whose page is still not on the watch list (`unwatched`), and the digest
   raises it: a forecast nothing watches is only checked when someone remembers.

## `resolve [INT-F-NNN]` — say how it turned out

Two steps, on purpose: the score must not grade the run with the run's own verdict.

**Propose** (attended or unattended).
1. `predict.py … plan --json`: `overdue` (past due, still open) and `may_be_settled` (open forecasts with claims
   logged about their subject since).
2. For each, read the claims against `settles_on`, strictly. **held**: a claim shows the observation. **failed**:
   the due date has passed and a claim records that we looked and it was not there — refresh the `watch` page
   first (`intel-harvester … --stale-only` or the monitor) so that claim exists; before the due date, only with a
   reason it can no longer come true. **void**: the question stopped making sense (the product was renamed, the
   company was acquired); say why. A forecast that "sort of" held has failed.
3. `predict.py … resolve INT-F-NNN <outcome> --claim INT-C-NNN --by intel-predict --propose`. It refuses a claim
   logged on or before the day the forecast was made. Write the printed `patch` to the record through
   `project-state` and log the event (`stage: proposed`). The forecast stays open.

**Confirm** (attended only — the person's word, in this conversation).
4. Show the forecast, the settling observation, the proposed outcome and its claim.
5. On their word — theirs, whatever was proposed — `predict.py … resolve INT-F-NNN <outcome> --by <their
   email>`, write the `patch`, log the event (`stage: confirmed`). It refuses a skill as the confirmer.

## `score`

`predict.py … score`: per maker, the Brier score and one line per band — "of 9 forecasts made at 0.8, 4 held".
Below `competitive.predictions.min_sample` confirmed outcomes there is a count and no score; say so rather than
reading meaning into three forecasts. State the line for any band that is badly off: it is what the next
forecast at that band is written against.

## Reply

`make`: the forecast in one line with its probability, due date and what settles it. `resolve`: what was
proposed and why, and what waits for the person. `score`: the lines above, and what is not yet scored.

## Discipline

A forecast is about a player, never us · falsifiable or refused · the forecast is never edited · a run
proposes an outcome, a person confirms it · only confirmed outcomes are scored · the run's forecasts and a
person's are never averaged together · a few probabilities, honestly used.
