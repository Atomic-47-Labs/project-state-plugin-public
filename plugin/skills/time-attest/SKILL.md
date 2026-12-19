---
name: time-attest
description: "Attest your drafted time — '/time attest', 'approve my week', 'that meeting was only 30 minutes'. Approve, edit, split, reassign or discard your own rows."
map:
  tier: capability
  stage: keep
  requires: [memory, python]
  inputs: [operator]
  reads: [time, milestones, manifest]
  writes: [time, log]
  calls: [project-state]
---

# time-attest — a person vouches for their own time

> **When to use — full trigger description.** Walks one person through their drafted participations for a
> day or a week and writes the entries they approve (docs/TIMEKEEPING-SPEC.md §7). Trigger on '/time attest',
> '/time attest week', 'review my time', 'approve my day', 'my time for Tuesday is right', 'split that review
> between W-14 and W-15', 'I wasn't in that meeting', or a one-word reply to the Slack digest. Never for
> someone else's time; never by an agent on its own.

**Only the person whose time it is attests it.** The caller is identified by `whoami` (connector) or the
project's people list (local server). A request to attest for someone else is refused, and so is the lead's:
the lead closes periods, never attests anyone else's time. The lead attests their own, like anyone; on a one-person
project (Solo) they are the only person, and time-close attests their clean days on the same yes that closes the
period. An agent running unattended never attests.
<!-- served
This copy is served by the Project State server, with no scripts. `time_attest` does step 4 for you: with `day` for a
clean day in one action, with `event` (and `seconds`, `split` or `correct`) for one row. It refuses anyone else's row.
-->

## Method

1. **Gather** the caller's rows for the window: `time/drafts/<me>/<date>.yaml` and every event in the window
   where the caller is a participant with `attested: false` and `mode: attended`, and not `expired` (a draft older than 7 days is closed by the tick and never attested). A reply `attest <day>` to the tick's offer means: that clean day, approved as drafted, in one action. For a PR's build event (`pr:` block), first run time-pr's check against the caller's own sessions and show any difference over 15 minutes. A row with `needs_hours: true` is attested only with a figure the person enters; never as drafted. On a project with `sred` enabled, ask whether the work served an uncertainty or experiment and tag the event before attesting (`sred: {tu: [TU-02], ex: [EX-03]}` on the event; never in refs, which are client references): the tags are frozen on the entry at attestation and are what the SR&ED claim reads. <!-- plugin -->After attesting an event, post its agent runs to the one cost store: `costjoin.py rows --project <org/project> --person <you> --event <file> --have <the project's logs/costs.ndjson>` (add `--metered --prices <file>` only when the profile meters this person's key), then `log_append` each line to `logs/costs.ndjson`. Tokens always; cost only on a metered key; never the session id. Skip agent rows: agent time
   stays on the event and is never an entry.<!-- /plugin --><!-- served Agent runs stay on the event and are never an entry; their cost is posted where scripts run. -->
2. **Clean day?** If every row is `evidenced` and has a milestone, offer one action: "approve all N rows,
   h:mm". Otherwise show rows needing a decision first (inferred, unassigned), then the rest.
3. **Each row**, the person chooses:
   - **approve** as drafted;
   - **edit** the seconds (their own seconds only; the event's span is shared);
   - **split** across work packages with shares that sum to 1;
   - **reassign** to another milestone or work package;
   - **discard**: they were not there, or it was not this project. Nothing is written for them.
   A row with no seconds (a reconstructed decision, a meeting with no length) cannot be approved as drafted:
   ask the person how long it took, and pass it with `--seconds`.
   Corrections to shared facts (title, type, outputs, allocation for everyone) are an event edit: write the
   event with `entity_put` and log `time.event.confirmed` with the fields changed and the person's name.
4. **Write.**
<!-- plugin -->
   For each approved row run `timecore.py entries <ps> <event> --person <me> [--seconds N]
   [--split W-A=0.5,W-B=0.5]` and append every printed line with `log_append` (path
   `time/worklog/YYYY-MM.ndjson`). Then set the person's participant row `attested: true` on the event
   (`entity_patch`), and mark the draft rows `state: attested` or `state: discarded`. Writing twice is
   prevented by that flag: an attested row is never offered again.
<!-- /plugin -->
<!-- served
   `time_attest` for each approved row: `event`, with `seconds` or `split` (`"W-A=0.5,W-B=0.5"`) when the person
   changed them, or `day` for a clean day as drafted. It writes the entries, flags your row on the event and closes
   your draft rows; an attested row is never offered again. A discarded row: set its draft row `state: discarded`
   with `entity_patch`; nothing is written for it.
-->
5. **Agent output.** An event with agent runs records, on attestation, that this person reviewed its output
   (`reviewed: [{person, at}]` on the event).
6. **Log** `time.entry.attested` with `{person, window, entries, seconds}` and reply with the day's attested
   total, what went to `unassigned`, and anything left undecided.

## After a period closes

An entry stamped by a closed period is still correctable: write a superseding line as above. It lands in the
next period as an adjustment; the closed period is never reopened.
