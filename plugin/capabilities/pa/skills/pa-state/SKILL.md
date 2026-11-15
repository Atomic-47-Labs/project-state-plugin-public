---
name: pa-state
description: "Set up or inspect a person's PA — 'set up my PA', 'pa status', 'change my PA profile', 'what does my PA know about me', 'validate my PA'. The memory layer every pa-* skill goes through."
map:
  tier: capability
  stage: keep
  requires: [memory, python, local-fs]
  inputs: [operator]
  reads: [pa]
  writes: [pa]
  delivers: [chat]
---

# PA state

The PA's memory for one person. The records live under `pa/` in the person's private Project State project (`capabilities/pa/schema/entities.yaml`); org admins cannot read it. `~/pa-state/` (or `$PA_STATE_DIR`) is a working copy for the session: restore it from the project before working, and sync it back after every change (below).

Every pa-* skill reads and writes through `python3 $PA/scripts/pa.py`. Nobody edits these files by hand except `profile.yaml`, which the person owns. `$PA` is `${CLAUDE_PLUGIN_ROOT}/capabilities/pa/engine` in the installed Project State plugin.

## Layout

```
pa-state/
  profile.yaml           who the PA serves and how (docs/03 section 2)
  state.json             counters, last run, last weekly
  delivery.json          pa_project, artifact_url (My day), weekly_url (flight log); travels inside state.json
  intake/<date>/         raw fetched payloads; deleted once read
  signals/<date>.json    titles, dates, ids, counts. No message, note or event text
  horizon/<date>.json    ranked candidates, ownership questions, information
  housekeeping/<date>.json  tidying proposals
  briefs/<date>.html|.md, latest.html, latest.json
  work-orders/WO-*.yaml  prepared work and the person's decision on each
  decisions/D-*.yaml     questions running work brought back; only the owner answers
  patterns/*.yaml        the learning ledger
  learner.yaml           the teaching assistant's record
  drafts/                drafts the lane agents wrote
  weekly/<week>.json|.html, latest.html
  routines/              routine records (weekly flight log)
  runs/<date>.ndjson     one line per step
  locks/
  conflicts/<stamp>/     local versions set aside when the project's copy won at restore
```

## Start of a session: restore

Every pa-* skill does this before its first `pa.py` command, once per session.

1. Find the PA project. `delivery.json → pa_project` if the working copy exists. Otherwise ask the Project State connector: `private_project` action `list` in the person's org, and take the project with PA switched on. None: this person has no PA yet; use "Set up my PA" below.
2. `get_entity` the project's `state/pa.json` and save its `raw` text to a scratch file. If the reply is `truncated`, read on from `next_offset` until it is whole.
3. `python3 $PA/scripts/pa.py restore-plan <that file>`. It prints `working_copy` (`missing` or `present`), `fetch`, `conflicts` and `upload`.
4. `fetch` is empty: the working copy is current; go on. Otherwise `get_entity` each path under `fetch` and save its `raw` text into a scratch folder at the same path (`<folder>/pa/work-orders/WO-….yaml`, `<folder>/state/pa.json`), then `python3 $PA/scripts/pa.py restore --from <folder>`.
5. Tell the person in one line if `kept_aside` is not empty: the project's version won, and their local version is in `conflicts/`. Stop if `problems` is not empty.

If the project has no `state/pa.json` yet (a PA set up before this rule), run `sync-plan --all` and upload everything once.

No Project State connector in this session: say so, work from the working copy if one exists, and sync at the next session that has the connector. Never start a fresh PA because the folder is missing.

## After a change: sync

The private project is the truth, so a change that stays in the working copy is not saved. After any step that changes a record (a work order, a verdict, a pattern, a routine, the profile, a weekly log, themes, a lesson):

```bash
python3 $PA/scripts/pa.py sync-plan
```

Write each file under `changed`, in the order listed, to the PA project with `entity_put` at its `cloud` path. A file that already exists needs `base_sha256`: `get_entity` it first. Then `python3 $PA/scripts/pa.py sync-mark <cloud path> ...` for the ones written. `state/pa.json` is listed last because it names the others. A refused write stops the sync: name the file, mark the ones that went, and run the restore above before retrying, since another session may have written it.

## Commands

| Ask | Do |
|---|---|
| Set up my PA | 1. Create the person's private project with the Project State connector: `private_project` action `create`, org, a short name such as `pa-<first name>`, and an intake record (the project's long name, `work_pack: work-general`, their timezone). 2. Switch PA on there: `private_project` action `enable_pa`. 3. Copy `capabilities/pa/templates/profile.yaml`, go through role, goals, projects and stances with them, and `pa.py init --profile <file>`. 4. Write `pa_project: <org>/<name>` into `delivery.json`. 5. Sync, so the project holds the profile |
| PA status | `pa.py status` |
| What is running for me | `pa.py running` (the `pa-ask` skill answers this) |
| Validate | `pa.py validate` |
| Change my profile | Edit their profile file with them, then `pa.py init --profile <file> --force`, then sync |
| What does my PA know | Show `profile.yaml`, the latest signals report section, `pa.py learn board` and `pa.py lesson status`. Never paste signals in bulk |

## Rules

- Stances: `owner` and `sponsor` get ownership questions and tidying for that project; `contributor` items are ranked; `watcher` projects only surface what is overdue.
- Project ids are `org/project`, exactly as Project State's `project_list` returns them.
- Never store message bodies, task bodies, notes or attendee addresses.
- One PA per person. A PA never reads another person's accounts.
