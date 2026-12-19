---
name: time-close
description: "Close a time period — '/time close', 'approve the fortnight', '/time status'. Lead only: shows unattested and unassigned time, then stamps the period."
map:
  tier: capability
  stage: keep
  requires: [memory, python]
  inputs: [operator]
  reads: [time, milestones, people, manifest]
  writes: [time, log]
  calls: [project-state, time-report]
---

# time-close — the lead approves a period

> **When to use — full trigger description.** The gate of the time capability (docs/TIMEKEEPING-SPEC.md §7).
> Trigger on '/time close [<period start>]', 'close the period', 'approve the fortnight', 'are we ready to invoice',
> and '/time status' (coverage and burn without closing). The time lead only.

<!-- plugin -->
Engine: `capabilities/time/scripts/close.py`, which plans and never writes. Writes go through the memory layer.
When the project's server offers `time_close_plan`, it returns step 2's plan for a server project; approving is still
your own writes, on the lead's word.
For a project on the server, copy `manifest.yaml`, `time/` (profile, events, periods, worklog) into a scratch
folder keeping each path, as time-backfill does, and run the engine there.
<!-- /plugin -->
<!-- served
This copy is served by the Project State server, with no scripts. `time_close_plan` (`period`, `today`, `early`) is
the plan: it names the lead and returns everything below. Approving is your own writes, on the lead's word.
-->

## /time status

<!-- plugin -->
`close.py periods <ps>` lists the periods and which are closed. For the current one, `close.py plan <ps> --period
<start> --early` gives, per person, unattested seconds, and for the project attested and unassigned.
Add burn to date from `report.py invoice-pack --json` (`to_date_hours`, `markers_crossed`).
<!-- /plugin -->
<!-- served
`time_close_plan` with the current period's start and `early: true` gives, per person, unattested seconds, and for
the project attested and unassigned. Add burn to date from `time_report_numbers` with `kind: invoice-pack`
(`to_date_hours`, `markers_crossed`).
-->
Show counts and hours only; never anyone's evidence.

## /time close [<start>]

1. **Only the lead on the period's end date** (<!-- plugin -->`backfill.py lead <ps> --on <end>`<!-- /plugin --><!-- served the plan's `lead` -->). Anyone else → refuse and name
   the lead. No start given → the earliest period that has ended and is not closed.
2. **Plan:** <!-- plugin -->`close.py plan <ps> --period <start> --today <today>`<!-- /plugin --><!-- served `time_close_plan` with `period` and `today` -->. If `ready` is false, show the refusals and stop:
   a period that has not ended (unless the lead says to close early, `--early`), one already closed, or an earlier
   period still open.
3. **Show the lead before approving:**
   - attested hours, unassigned hours (never billed), and per person the hours still unattested;
   - adjustments: late or corrected entries from earlier periods that this period will carry;
   - whether any hours are reconstructed.
   Unattested time is not included by closing; it is the person's to attest, and the lead chases, never attests.
4. **Approve** on the lead's explicit yes:
   - `entity_put` the `period_file` at `time/periods/<start>.yaml`;
   - `log_append` the `worklog_line` with `path` = `worklog_path` (the `period.closed` line that stamps the entries);
   - `entity_patch` each of `events_to_approve` with `status: approved`;
   - log `time.period.approved` with `{period, entries, seconds, lead}`.
5. Offer `/time report <start>` for the time report and the invoice pack.

## One person: the close is one step (Solo)

When the plan says `one_person: true`, the lead is the project's only person (an external guest does not count), so
the lead's time is all there is to attest and nobody else can attest it. Step 3 also shows `own.clean_days` (evidenced,
on a milestone, with hours) and `own.days_to_decide`. Ask once: "attest your clean days as drafted and close the
period?" On that yes, attest each clean day (time-attest's one action for a clean day<!-- served : `time_attest` with
`day` -->), plan again, and approve (step 4). Days to decide are never attested on that yes: walk them with time-attest
first if the person wants them in, or close without them; they stay theirs to attest into a later period.

## After close

A closed period is never reopened or edited. A correction is a superseding entry (time-attest, time-log move); the
next period stamps it and its invoice pack lists it as an adjustment.
