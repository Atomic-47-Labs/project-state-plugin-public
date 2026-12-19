---
name: time-tick
description: "Timekeeping's morning tick — '/time tick'. Lists unattested days, offers clean days for one-reply attest, marks ended periods closing, flags budget markers."
map:
  tier: capability
  stage: control
  requires: [memory, python]
  inputs: [operator]
  reads: [time, milestones, manifest, state]
  writes: [time, state, log]
  calls: [project-state, time-draft, time-attest, time-close]
---

# time-tick — what timekeeping does each morning

> **When to use — full trigger description.** The tick mode of docs/TIMEKEEPING-SPEC.md §4. Run it each morning
> with '/time tick', after '/time draft merge' for yesterday. The `time-morning-tick` and `time-nightly-draft`
> matrix entries ship switched on: on a cloud project the cloud scheduler runs them itself with no model (`time_merge`,
> `time_tick`), and on a project kept on disk the Desktop tick calls the same tools on the plugin's local server. Its
> briefing lines are what project-orchestrator shows through
> `capabilities/time/routine.yaml` — there is no second orchestrator.

Engine: `capabilities/time/scripts/tick.py plan <ps> --today <today>`. It plans and never writes. When the project's server offers `time_tick`, call it instead: it runs this
engine and does steps 1 to 4 below itself, returning `briefing`, `offers` and `alerts` for step 5. Otherwise, for a server
project, copy `manifest.yaml`, `milestones/`, `workloads/`, `state/time.json` and `time/` into a scratch folder
keeping each path, and run it there.

## Apply the plan

1. **Expire** (`expire`): `entity_put` each draft file and event it lists. A draft unattested for 7 days is marked
   `state: expired` (rows) or `expired: true` (participants): **closed and reported, never written** as an entry.
   The 7 days count from `drafted_on`, the day the item was first drafted, never from the day it describes: a
   backfill of last month is not expired the morning after it is drafted. An item with no `drafted_on` never expires.
2. **Closing** (`closing`): `entity_put` the period file with `status: closing`. That is all: only the lead
   approves (time-close), and close treats a closing period as open until then.
3. **State**: `entity_patch` `state/time.json` with `state` (`last_tick`, `alerted_markers`, so each marker alerts once).
4. **Log** each item of `log` (`time.draft.expired`, `time.period.closing`, `time.budget.marker`).
5. **Tell people**, never act for them:
   - `briefing` lines go to the morning briefing (and the project's Slack channel where its manifest turns
     auto-post on); counts and hours only, never anyone's evidence;
   - each `offers` item goes to that person alone: a direct message drafted for them, or their next morning
     briefing. The person replies `attest <day>` **in their own Claude**, which runs time-attest's one action for a
     clean day. Nobody attests for anyone; a reply read by someone else's Claude is not an attestation;
   - each `alerts` item is a draft for the lead. A marker whose action drafts a client notice drafts it for
     review; nothing is sent.

   `time_tick` does the drafting itself (W-331), whoever runs it: the cloud scheduler, a member's routine, the local
   host or a person's `/time tick`. It writes one rolling card per person with clean days,
   `outbox/queue/time-attest-<person>.meta.yaml` + `.md` (surface `slack`, channel `direct`, that person alone), rewritten
   each morning while it waits and withdrawn once their days are attested; and one card per budget marker for the lead,
   `outbox/queue/time-budget-<hours>h`. A day whose card left the queue (sent or discarded) is not offered again
   (`offered` in `state/time.json`). It returns `drafted` and `withdrawn_cards`: report those, never send them. Without
   the tool, write the same cards with `entity_put` and keep `offered` the same way. A person sends each card from the
   Queue; the notifier never sends a time card on its own, whatever auto-post says, because each is for one person.

## Switching the daily jobs — '/time automation'

`/time automation` shows whether the nightly draft and the morning tick are on; `/time automation on|off
[nightly-draft|morning-tick|both]` switches them. Call `time_automation` (`job`, `on`) when the project's server offers
it: it changes only `enabled` on those two entries of `reporting-matrix.yaml`, adds a missing entry from the
time-default pack, and logs `time.automation.switched`. Only the time lead named for today or an org admin may switch;
on a refusal, say who can. Without the tool, patch `enabled` on the entry yourself through the memory layer, after the
lead's yes. Projects that enabled time before the jobs shipped on still have both off until the lead switches them.

While a job is off, tell the person what is not happening and what to do by hand, as the Time screen does: the nightly
draft off means '/time draft merge' for yesterday each morning; the tick off means the lead runs '/time tick'.

Switched on, the jobs still need something to fire them. On the cloud the scheduler does. On a project kept on disk,
`/project-scheduler host setup --phase time` proposes a host (Desktop task, launchd, cron or Task Scheduler) that runs
the model-free runner each morning and catches up missed nights; it installs nothing without a yes.

## Never

- Attest, approve a period, or send anything. The tick lists and marks; people decide.
- Switch the daily jobs for anyone but the time lead or an org admin.
