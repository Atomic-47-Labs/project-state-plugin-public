---
name: time-draft
description: "Draft time events from a day's evidence — '/time draft', 'draft my day'. Joins each person's rows into one event per meeting or task."
map:
  tier: capability
  stage: keep
  requires: [memory, python]
  inputs: [operator]
  reads: [time, milestones, people, manifest, state]
  writes: [time, log]
  calls: [project-state, time-capture, time-attest]
---

# time-draft — from evidence to draft events

> **When to use — full trigger description.** Step 1 of the gate (docs/TIMEKEEPING-SPEC.md §7): proposes events for
> people to attest. Trigger on '/time draft [<day>]', 'draft my time for yesterday', 'turn today into time events'.
> On the tick the person's harvest runs **rows** after time-capture, and the cloud scheduler runs **merge** after the
> harvest window (W-317 wires the schedule).

Engine: `capabilities/time/scripts/draft.py`. It plans and never writes; writes go through the memory layer.
When the project's server offers `time_merge`, call it for **merge** instead: it runs this engine and applies the
plan itself, through the memory layer, and logs `time.event.drafted` (step 2 below is then done). Otherwise, for a
server project, read `manifest.yaml`, `milestones/`, `workloads/`, `state/time.json` and `time/` into a
scratch folder keeping each path, and run the engine there.

## Rows — on the person's own machine

1. Day defaults to yesterday. The person is the caller; their evidence is in their own store (time-capture). If the
   store has nothing for the day, run time-capture first.
2. `draft.py rows <ps> --project <org/name> --person <me> --day <day>` → the `time.draft` document: one row per
   meeting, per work package's build work (sessions and commits together), per channel, mail thread, document or
   ticket. Each row has a join key, title, span, the person's own seconds, agent seconds, its working window (the
   blocks it ran, on and off, breaks over 30 minutes cut out), a proposed allocation and its basis (`evidenced`,
   `inferred`, `unassigned`), and evidence pointers; the document also has the day's window. Nothing else of the evidence.
3. Show the person the rows (title, time, window, allocation, basis), then `entity_put` `time/drafts/<me>/<day>.yaml`.
   Their rows are theirs: write only the caller's own file. A re-run keeps each row's `state` (attested, discarded),
   so a discarded row is never offered again.

## Merge — wherever the project is (scheduler, or the lead by hand)

The nightly draft merges yesterday and redrafts the six days before it (`time_merge` with `window: 7`), so rows a
person drafts late join their events; the drafter never touches an attested row, so a re-run is harmless.

1. `draft.py merge <ps> --day <day>` joins everyone's rows for the day:
   - the same calendar or meeting id, or the same title overlapping by 80%, is **one meeting with every attendee**;
   - the same work package on the same day is one build event; the same channel, thread, document or ticket is one
     discussion, mail, document or ticket event;
   - each participant keeps their own seconds; agent time is its own `mode: agent` row, never an entry.
   - each person's own overlapping rows count once, not twice; rows they discarded are left out;
   - an event already drafted for any of the group's keys keeps its id, so a late attendee joins it;
   - a draft file whose `person` is not its folder is **refused** and listed, never credited to anyone.
2. Apply the plan: `entity_put` each `write`, `entity_delete` each `withdraw`; leave `kept` alone; tell the lead about
   each `refused` file. Log
   `time.event.drafted` with `{day, written, withdrawn, kept}`.
3. Then each person attests their own rows with time-attest.

## Rules the engine keeps, and you must not override

- **Allocation, first match wins:** a W-NN in branch, PR or commit, a `[W-NN]`/`[M-NN]` title tag, or a session
  tagged with `/time start` → evidenced; the profile's `allocation_patterns` → inferred; otherwise unassigned. A W-NN
  counts only if its workload names a milestone that exists. **Never pick a milestone yourself**, and never set
  `billable` on an event.
- **Re-runs** draft the same event ids from the same evidence, never a second copy. An attested row is kept exactly;
  a draft no row supports any more is withdrawn unless someone attested it; an event the drafter did not make
  (manual, live, reconstructed) is never touched.
- Where joined people disagree on allocation the event is `inferred`; their attestation settles it.
