---
name: time-backfill
description: "Rebuild a project's time from a date — '/time backfill 2026-10-05', '/time-backfill contribute'. The lead drafts from the record; each person adds their own part."
map:
  tier: capability
  stage: ingest
  requires: [memory, python]
  inputs: [operator, gcal, gmail, slack, git, github]
  reads: [time, log, decisions, milestones, people, manifest]
  writes: [time, log]
  calls: [project-state, time-attest]
---

# time-backfill — the retroactive run

> **When to use — full trigger description.** The retroactive mode of the time capability
> (docs/TIMEKEEPING-SPEC.md §4). Two halves. **Run** (the time lead only): `/time backfill <from> [<to>]`, 'backfill
> our time since 5 October', 'reconstruct the hours for last fortnight', 're-run the backfill for November'.
> **Contribute** (any member, on their own machine): `/time-backfill contribute <from> <to>`, 'do my part of the
> backfill', 'add my calendar to the reconstructed time'. Attesting the result is time-attest.

Every event this skill writes carries `source: reconstructed`, and every report built on it says so. Writes go
through the memory layer (local server or Project State connector). The engine is
`capabilities/time/scripts/backfill.py`; it plans, it never writes.

## Run — the lead's shared-record pass

1. **Only the lead.** `python3 backfill.py lead <ps> --on <today>` (or read `time/profile.yaml → lead`, the row
   whose `from ≤ today < to`). The caller is not that person → refuse and name the lead. `time` disabled → stop.
2. **Get the record onto disk.** A project on disk: use its `project-state/` folder. A project on the server:
   copy into a scratch folder, keeping each path, what the engine reads — `manifest.yaml`, `time/` (profile,
   events), `people/`, `milestones/`, `workloads/`, `decisions/`, `events/` (calendar meetings) and
   `logs/activity.ndjson` from `<from>` (`get_entity` with `since`). Hosted repositories the person has cloned can
   be passed with `--git <clone>`; code that is only on a client's server waits for that person's contribute pass.
3. **Plan.** `python3 backfill.py plan <folder> --from <from> --to <to> --today <today> --project <org/project>
   [--git <clone> …] --out plan.json`. It drafts:
   - meetings from the project calendar, with their attendees (people outside the project are listed as
     `external` and never attest);
   - decisions, with who decided, duration left for the person to state;
   - one record-keeping event per person per day from the activity log, timed by clusters of changes;
   - one build event per person per day from each clone, the work package taken from `W-NN` in commit messages.
4. **Show the plan before writing:** events to write, to withdraw, kept untouched, people and their drafted hours,
   and actors the record names who are not in `people/` (offer to add them; never guess who an address is).
5. **Write** on the lead's yes: each `write` item with `entity_put` at its path; each `withdraw` path with
   `entity_delete` (only drafts this skill made that nobody attested); each prompt with `entity_put` at
   `time/reports/backfill-<from>/<person>.md`. Log `time.backfill.run` with `{from, to, events, people}`.
6. **Hand out the prompts.** Tell the lead where each person's prompt is. Sending it to them is the lead's
   choice: draft a Slack message or email for review if asked, never send it.
7. **Coverage.** Report per person: drafted events and hours, attested, unassigned. Counts only; the lead never
   sees anyone's evidence.

**Re-running a window** replaces this skill's own unattested drafts and withdraws the ones the record no longer
supports. It never touches an attested entry, an event someone confirmed, or an event it did not draft.

## Contribute — one person's own pass

Runs on the person's own machine, for themselves only.

1. Read, for the project and window: their calendar, mail thread metadata (counterparty domains, no bodies),
   their Slack messages in the project's channels, their Claude session transcripts (folder and timestamps), their
   local clones (`git log --author <their email>`). Browser history and the VPN log only if they turned those
   lanes on in the profile (W-323, W-324).
2. **Join, don't duplicate.** A meeting already drafted by the lead's pass (same date, overlapping time, similar
   title) gets the person added as a participant with their own seconds. Everything else becomes a new event,
   id `YYYY-MM-DD-bf-<slug>-<hash>`, `source: reconstructed`, `confidence: evidenced` when a timestamped source
   supports it, `inferred` otherwise, with evidence pointers by scheme (`cal:`, `slack:`, `mail:`, `cc:`, `git:`).
   Stamp `drafted_on: <today>` on each new event and on each participant row you add: the tick's 7-day expiry
   counts from that day, not from the event's date.
   Never copy message text, page content or code into an event; titles say what was done.
3. Show every proposal; write only what the person approves (`entity_put`, or `entity_patch` to add them to an
   existing event). Then offer `/time attest week` for each week of the window.

## Never

- Run the shared pass for anyone but the lead, or the contribute pass for anyone but the caller.
- Attest anything: drafting and attesting are separate, and attestation is the person's own act.
- Send raw evidence to the project. Events and their pointers only.
