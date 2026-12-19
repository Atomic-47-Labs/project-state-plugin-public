---
name: time-report
description: "Draft a time report or invoice pack — '/time report', 'invoice pack for the last period', 'hours by deliverable'. From attested entries; never sent."
map:
  tier: capability
  stage: generate
  requires: [memory, python]
  inputs: [operator]
  reads: [time, milestones, manifest]
  writes: [time, log]
  calls: [project-state]
  produces: [time-reports]
---

# time-report — the time report and the invoice pack

> **When to use — full trigger description.** Drafts, from attested entries and confirmed events, the internal
> time report and the client invoice pack for a period (docs/TIMEKEEPING-SPEC.md §8). Trigger on '/time report
> <period start>', 'invoice pack for the fortnight', 'time report for November', 'hours by deliverable', 'where are we
> against the ceiling'. Never reads evidence. Never sends anything.

<!-- plugin -->
Engine: `capabilities/time/scripts/report.py` (`time-report` or `invoice-pack`, `--period <start>`). When the project's
server offers `time_report_numbers`, it returns the `--json` numbers for a server project. Otherwise, for a server
project, run it over a scratch copy of `manifest.yaml`, `milestones/`, `workloads/`, `state/time.json` and `time/`.
<!-- /plugin -->
<!-- served
This copy is served by the Project State server, with no scripts. `time_report_numbers` (`period`, `kind`:
`time-report` or `invoice-pack`) returns every number below; draft from those numbers only.
-->

## Method

1. **Which period.** Given a start, use it; otherwise the latest closed period. An open period can be drafted, and
   the report says on its first line that it is not approved; an invoice pack for an open period is a preview only.
2. **Draft** both:
   - **time report** (internal): attested hours by milestone, work package, person, role and type, unassigned and
     still-unattested beside the total, outputs produced, metered model cost;
   - **invoice pack** (for the client, through the lead): time by deliverable with recorded and invoiced hours
     (each person's daily total per deliverable rounded to the nearest quarter hour) and fees at the profile's
     rates; by person and type; position to date against the budget markers; materials at cost on metered keys
     only; adjustments from earlier periods; an evidence index of counts by kind and event titles; and an appendix
     listing every entry the totals are made of.
   Every number comes from the engine. Never edit a figure by hand: if a number is wrong, the entry is wrong, and the
   fix is a superseding entry and a fresh draft.
3. **Write** each with `entity_put` at `time/reports/time-report-<start>.md` and `time/reports/invoice-pack-<start>.md`;
   log `time.report.drafted` with `{kind, period, path}`.
4. **Hand over.** Tell the lead where they are. What the client sees is the profile's `client_visibility` (default
   the invoice pack only). Sending it is a person's act: offer an email draft for review if asked, never send.

## Never

- Include message text, page content, code or anyone's raw evidence. Counts and titles only.
- Present reconstructed hours as captured live: the pack says so whenever any are included.
