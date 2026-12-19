---
name: time-capture
description: "Stage my time evidence — '/time capture', 'capture today's time'. Run by the harvest on time-enabled projects. Rows stay on this machine."
map:
  tier: capability
  stage: ingest
  requires: [memory, python, shell, git, connector:gcal, connector:slack, connector:gmail, connector:gdocs]
  inputs: [operator, gcal, slack, gmail, gdocs, git, github]
  reads: [time, manifest, people]
  writes: []
  calls: []
---

# time-capture — one person's evidence, staged where it belongs

> **When to use — full trigger description.** Collects the raw material the drafter turns into time events
> (docs/TIMEKEEPING-SPEC.md §2, §3). Not a second harvest: the person's existing harvest (the claude.ai routine or
> the Desktop nightly task from project-harvest-setup) runs this at its end for every project whose manifest has
> `capabilities.time.enabled`. Run by hand with '/time capture [<day>]', 'capture my time for yesterday'.

Engine: `capabilities/time/scripts/capture.py`. It writes **only** to the person's own store,
`~/.project-state/time/<org>__<project>/evidence/<day>/<lane>.ndjson` (override with `PS_TIME_STORE`), one file per
lane per day, rewritten whole on a re-run. **Nothing here writes to the project.** The project sees events only
after the person drafts and attests them (time-log, time-attest).

## Who and what

- **The person is the caller.** Their emails come from `people/<id>.yaml` and the time profile's `people` rows;
  their folders and clones from the profile's `folders` and the manifest's `surfaces.github.local_repos`.
- **Only lanes the profile enables** (`capture.lanes`, default all below). A lane whose connector is missing is
  skipped and named in the report; never guessed.
- The shared project record (activity log, decisions, the project calendar) is **not** captured: the drafter reads
  it from the project.

## Lanes, for one day (default yesterday, UTC)

| Lane | How | What is kept |
|---|---|---|
| `cc` agent sessions | the session hook's log when it is set up (`hook.py rows --project P --day D --save`), otherwise `capture.py sessions --folder <each project folder>` | session, folder, branch, model, tokens; attended vs agent split at 10 min per prompt. Never message text. |
| `git` local clones | `capture.py git --clone <each> --author <each email>` | sha, repo, branch, W-NN and ticket keys from the subject only |
| `calendar` | the person's Calendar connector: events that day whose attendees include project people or whose title carries a project key; pipe `[{start, end, pointer: "gcal:<id>", title, attendees, event_id}]` to `capture.py ingest --lane calendar` | title, attendee emails |
| `meetings` | the Meetings connector's list for the day | title, attendees, meeting id. Never the transcript. |
| `slack` | the person's own messages in the project's channels: one item per thread per hour, `count` of their messages | channel, thread ts, count. Never the text. |
| `gmail` | threads the person sent in that touch the project's domains | thread id, domains of participants, count. Never subject or body. |
| `drive` | revisions by the person to the project's documents | doc id, title |
| `jira` | issues the person changed, via the Atlassian connector | key, action |

Each connector item must carry `start`, `pointer` and, where known, `end`. `capture.py ingest` keeps only the
lane's allowlisted attributes and drops items dated outside the day.

## Someone who works only in claude.ai (no machine of their own)

Their store is on the server instead, kept for them alone (W-333): their own harvest routine (project-harvest-setup)
captures it. `harvest_context` gives each project with time on where they are one of the profile's people a `time`
block (`person`, `lanes` from the surfaces they already harvest, `days` not yet captured), and the routine then calls
**`time_capture`** per day and lane with metadata items as in the table above, and **`time_draft_rows`** per day.
`time_draft_rows` redrafts only the lanes the server keeps: rows the person drafted on a machine (sessions, commits,
browser) stay as they are. It then merges the day at once, so rows drafted after the nightly draft still join their
events. A `manual` item (`{start, end, pointer, what}`) becomes one row of its own; with no `end` it needs hours.

- Only the caller's own rows: every call is keyed by the caller's verified email. No other member, no org admin or
  superadmin, no service token and no scheduled job reads or deletes them; nothing in the project's files, views,
  exports or logs carries them until the person drafts their rows.
- The same allowlist as `capture.py ingest` (the server runs it). Kept for the life of the project, in its database
  and so in its backups. It outlives the person's membership: leaving the org or the project deletes nothing (nobody
  can open it while they are out). It stays through the trash (a restore
  brings it back) and goes when an admin archives the project or it is finally erased.
- **`time_evidence`** lets the person `list`, `show`, `prune` (once attested) or `delete` their own (`list` and `delete`
  even after they are taken off the profile's people).
- On a folder served by the plugin's local server these three tools refuse: a person with a machine keeps their
  evidence in the store above, with the lanes only a machine has.

## The session hook (real time, optional)

`scripts/hook.py` records Claude Code sessions as they happen, so the `cc` lane needs no transcript scan. It is
off until the person turns it on, and **never on a client machine until that client has agreed** (the time
profile's `session_hook.client_machines` must be `true`; on a machine the client owns or manages, if it is not, stop and say so).

1. Map this machine's folders to the project, for this person only:
   `hook.py map --person <id> --project <org/project> --folder <path> [--folder …]` (written to
   `~/.project-state/time/hook-map.json`, mode 0600). Folders not in the map are never recorded.
2. `hook.py install` copies the hook to `~/.project-state/time/bin` (the plugin's folder changes at every update; re-run it after one to refresh the copy) and prints the `hooks` block (SessionStart, UserPromptSubmit, Stop, SessionEnd) with this
   machine's own Python and script path, so it runs the same on macOS and Windows. Show it, and on the person's
   yes merge it into their **user** settings (`~/.claude/settings.json`), keeping any hooks already there.
3. Each event appends one line of metadata (time, event, session id, folder, branch, person; at Stop the turn's
   token counts from the transcript's usage fields) to `<store>/<project>/hooklog/<day>.ndjson`. The prompt
   text the UserPromptSubmit event carries is dropped, never written.
4. `capture.py prune` clears the hook log with the evidence. To stop: remove the block from settings and, if they want, delete the hooklog folder.

## Browser history and VPN (local, off until the person turns them on)

For browser-only client tools (Jira, Confluence, Teams, GitLab behind a VPN). Per person, never by default:
`python3 scripts/local_lanes.py on --project <org/project> --ps <project-state> --lane browser|vpn --machine own|client`.
On a machine the client owns or manages it is refused unless the profile records that client's agreement
(`local_lanes.client_machines`). Then, for a day:

- `local_lanes.py browser --project … --ps … --day D`: the day's Chrome, Edge or Safari visits to the profile's
  `browser.domains` only, as spans; the domain and ticket keys kept, the URL never, the title as `browser.titles` says.
- `local_lanes.py vpn --project … --ps … --day D`: connect and disconnect spans from the VPN client's log, for the
  connection profiles in `vpn.profiles`, never the gateway. Juniper Secure Connect on macOS is read from
  /Library/Logs/Juniper (about ten days kept); elsewhere pass `--log`. A VPN span is never time by itself: a browser row
  outside every span of its day is marked `outside_vpn` for the person to look at.

Rows stay in the person's own store like every lane; `off` turns a lane off again.

## After

- Report counts per lane and the store path. Nothing else.
- Then time-draft **rows** turns the day's evidence into the person's draft rows for the project.
- **Prune** a day once every draft of that day is attested or discarded: `capture.py prune --through <day>`
  (spec §2: evidence is kept only until attestation).

## Never

- Copy rows into the project, a shared folder, Slack or an inbox document.
- Read another person's accounts, or capture for anyone but the caller.
