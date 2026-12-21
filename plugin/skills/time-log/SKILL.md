---
name: time-log
description: "Log or tag time — 'log two hours on W-14', '/time log', '/time start W-14', '/time task W-14', '/time today', 'move that to W-12'. Your own time only."
map:
  tier: capability
  stage: keep
  requires: [memory, python]
  inputs: [operator]
  reads: [time, milestones, manifest]
  writes: [time, state, log]
  calls: [project-state]
---

# time-log — the slash commands that write time

> **When to use — full trigger description.** Handles `/time log <duration> <what> [W-NN] [refs]`,
> `/time start <W-NN>`, `/time stop`, `/time today`, `/time week` and `/time move <entry> <W-NN>`, and the same
> words without the slash ('log 90 minutes on the design review', 'I'm working on W-14', 'what have I logged
> today', 'that should have gone to W-12'). Spec: docs/TIMEKEEPING-SPEC.md §4. Attesting drafts is
> time-attest; backfill, close and reports arrive with later packages.

The caller is the person whose time this is. Identify them from the server's `whoami` (connector) or the
project's people list (local server) and **never write time for anyone else**. `time` disabled → say so and
stop. Writes go through the memory layer<!-- plugin -->; the engine (`capabilities/time/scripts/timecore.py`) computes,
it never writes<!-- /plugin -->.
<!-- served
This copy is served by the Project State server, with no scripts: the engine runs inside the server's tools.
`time_attest` writes your entries (it knows who you are, and refuses anyone else's row); `view_capability` with
`capability: time` shows your time.
-->

## `/time log <duration> <what> [W-NN] [refs]`

1. Parse the duration (`2h`, `90m`, `1:30`) to seconds and the date (default today, or as said). Type from
   the words (meeting, review, research …, the thirteen in spec §2.4 plus the profile's extras); ask if unclear.
2. **Allocation.** `W-NN` → read `workloads/W-NN.yaml` for its milestone. No work package → ask for the
   milestone; if the person does not know, allocate to `unassigned` and say it will not be billed until moved.
   Refs must use a scheme in `time/profile.yaml → reference_schemes`.
<!-- plugin -->
3. **Write the event** with `entity_put` at `timecore.py event-path <id>` (`time/events/YYYY-MM/YYYY-MM-DD-<slug>.yaml`):
   `title` written for an invoice reader, `type`, `start` (the time given, else 09:00 local as a placeholder the
   person may correct), `participants: [{person, role, seconds, mode: attended, attested: true}]`,
   `allocation`, `source: manual`, `confidence: manual`, `status: confirmed`, `evidence: []`.
4. **Write the entry**: run `timecore.py entries <ps> <event-id> --person <me>` and append each printed line
   with `log_append` (path `time/worklog/YYYY-MM.ndjson`). Log `time.event.logged`.
<!-- /plugin -->
<!-- served
3. **Write the event** with `entity_put` at `time/events/YYYY-MM/YYYY-MM-DD-<slug>.yaml` (the id is the date and a
   short slug of the title): `title` written for an invoice reader, `type`, `start` (the time given, else 09:00 local
   as a placeholder the person may correct), `participants: [{person, role, seconds, mode: attended, attested: false}]`,
   `allocation`, `source: manual`, `confidence: manual`, `status: confirmed`, `evidence: []`.
4. **Write the entry**: `time_attest` with `event: <id>`. It writes the entry, flags your row attested, and logs
   `time.entry.attested`. Log `time.event.logged`.
-->
5. Reply with one line: what was logged, against what, billable or not.

## `/time start <W-NN>` and `/time stop`

`start` records the session tag in `state/time.json → session_tags[<session or 'manual'>] = {person, work_package, since}`
and logs `time.session.tagged`. `stop` closes it: the elapsed time becomes a `/time log` with
`source: live`, `confidence: evidenced`, evidence `cc:<session-id>` when known. Live hook capture is W-318;
until then start/stop is the live mode.

## `/time task <W-NN>` (and `/time task` to show, `/time task --clear`)

The work package you are on, on this machine, for the project this folder maps to (T-D28). It writes the person's own
marker, which the session hook stamps on every turn until it is cleared:
<!-- plugin -->
`python3 <capability>/scripts/hook.py task W-NN` (`--clear` to stop, no argument to show; `--project ORG/P` from
outside a mapped folder).
<!-- /plugin -->
<!-- served
It needs the session hook on the person's machine: say so, and that `/time start` is the way without one.
-->
Without a marker the hook takes a W-NN from the branch name, and the drafter one from a commit made during the turn.
Reply with one line: the task, or none, and where it came from.

## `/time today` and `/time week`

<!-- plugin -->
`timecore.py day <ps> --person <me> --date D` for each day.
<!-- /plugin -->
<!-- served
`view_capability` with `capability: time` and the day as `today`: its timesheet rows for you, that day or week.
-->
Show unassigned first, then rows needing a decision, then attested totals by work package (`h:mm`). Only the
caller's own time, never anyone else's.

## `/time move <entry> <W-NN>`

Find the caller's live entry (must be theirs).
<!-- plugin -->
Write a superseding line: `timecore.py entries <ps> <event>
--person <me> --seconds <same> --split W-NN=1 --supersedes <entry-id>` (to redo a whole attestation, split or not, use `--correct`: it supersedes every live line you have on that event; always correct your newest entry, never one already superseded), append with `log_append`, log
`time.entry.superseded`.
<!-- /plugin -->
<!-- served
`time_attest` with `event`, `seconds` (the same), `split: "W-NN=1"` and `correct: true`: it supersedes every live
line you have on that event. Log `time.entry.superseded`.
-->
Never edit a worklog line.
