---
name: pa-dev
description: "Hand development work to Claude Code through cc4ps and bring it back — 'get this fixed in the repo', 'dispatch that', 'where is the workload', 'reconcile it'. Triage, dispatch, status and reconcile for a PA dev work order."
map:
  tier: capability
  stage: control
  requires: [memory, python, local-fs]
  inputs: [operator, git]
  reads: [pa]
  writes: [pa]
  delivers: [chat]
  calls: [pa-state, pa-ask]
---

# PA dev

The PA's only route into code. The PA never edits a repository: it hands the work to **cc4ps** (Claude Code for Project State, a separate plugin), reads what cc4ps's files say, and brings results and questions back to its owner. Design: `docs/PA-FRONT-DOOR-SPEC.md` section 6.

`$PA` is `${CLAUDE_PLUGIN_ROOT}/capabilities/pa/engine`. Restore before the first command and sync after each change (`pa-state`).

## Before anything

1. **cc4ps must be installed in this host.** If the `cc4ps:project-code-*` skills are not available, say so and stop. Do not write a spec by hand.
2. **The repository must be in the profile.** `python3 $PA/scripts/pa.py workloads repos` lists each project's repository, its folder, whether the folder is on this machine, and where it keeps workloads. No entry for the project: ask the owner for the repository and its folder, add `- { project: org/project, repo: owner/name, path: ~/code/name }` under `repos:` in their profile, and `pa.py init --profile <file> --force`.
3. **Where you are.** cc4ps plans in Cowork and executes in Claude Code. The owner has ruled that the PA may plan from Claude Code too, but cc4ps's own skills decide: if triage, dispatch or reconcile stops because of the host, do not work around it. Leave the work order as it is and say it must be done from Cowork.

## The path

Each step is one cc4ps skill, run as that skill says. The PA adds only the bookkeeping after it.

| Step | cc4ps skill | Then |
|---|---|---|
| 1 Triage | `cc4ps:project-code-triage`, with the work order's title and the owner's words | By verdict, below |
| 2 Dispatch | `pa.py workloads brief <WO-ID>` first, then `cc4ps:project-code-dispatch` | `pa.py workloads link <WO-ID> --workload-id <W-NN-slug>` |
| 3 Fly, or wait | `cc4ps:project-code-autopilot`, only when `link` says to ask | `pa.py workloads flight <WO-ID> --record …` |
| 4 Execute | a flight does it; otherwise a Claude Code session in the repository runs `/cc4ps:project-code-execute` | `pa.py workloads refresh` (the tick does this) |
| 5 Reconcile | `cc4ps:project-code-reconcile`, when the work order is `reported` or its decision says "Reconcile it now" | `pa.py workloads refresh`, then the verdict |

### 1. Triage verdicts

| Verdict | Do |
|---|---|
| `claude_code` | Go on to dispatch |
| `split` | File the Cowork half as its own request (`pa-ask`), then dispatch the Claude Code half |
| `cowork` | `pa.py wo move <WO-ID> --lane <lane> --kind <kind>` and hand it to `pa-ask`'s routing. It was never development work |
| `too_small` | `pa.py wo close <WO-ID> --reason "<triage's reason>"`. Offer to do it in the conversation if the owner wants |

### 2. Before dispatch: the brief

`pa.py workloads brief <WO-ID>` prints the repository, its folder, where it keeps workloads, the owner's words, and `flight_note`. Give all of it to cc4ps dispatch.

`flight_note` is the one thing the PA adds to a spec, and only by telling dispatch: with autopilot on in the owner's profile it says to include `flight: {max_minutes: <N>}` as **the owner's standing decision**, taken from `dev.flight_minutes`. Say it to dispatch in those words. With autopilot off, or no flight length chosen, it says to include no flight block; then do not.

Never pick the number yourself, never raise it, and never add or change a flight block after the spec is written.

### 2a. After dispatch

cc4ps writes the spec into the repository's mailbox and sets it to `dispatched`. `workloads link` finds that spec, copies its id, mailbox and status onto the work order, and prints `pa.workload.dispatched`: log it, then sync. If link cannot find the spec, it says where it looked; do not set the status by hand.

### 3. Fly, or wait to be picked up

`link` prints `flight_plan`. (`pa.py workloads flight <WO-ID>` prints it again.)

- **`ask` is true:** record that you are asking, `pa.py workloads flight <WO-ID> --record asked`, then invoke `cc4ps:project-code-autopilot` for that workload and step back. That skill runs its own envelope, prints what the owner would be handing over word for word, and takes the yes itself.
  - It launched after the owner's yes: `--record cleared`.
  - The envelope refused, the tool failed, or the owner did not give a clear yes: `--record refused`. Say what cc4ps said, exactly.
- **`ask` is false:** say `why` in one line. The workload waits to be picked up: open Claude Code in the repository and run `/cc4ps:project-code-execute`.

Rules that come from how autopilot is built:

- The PA never chooses a workload to fly, never summarises or softens the envelope, and never answers for the owner. A yes the owner gave the PA earlier, in this conversation or any other, is not a yes to a flight.
- A refusal is final for that workload. `flight` refuses to record `asked` twice; do not look for another way to launch.
- If the envelope refuses because no ceiling is configured for the repository, say which file it named and stop. Setting the ceiling is the owner's step in the repository; the PA never writes it.
- Autopilot runs in Cowork. In Claude Code, cc4ps refuses it by design: record `refused`, and the owner runs execute themselves.

### 3. While it runs

`pa.py workloads refresh` reads each open workload's `spec.yaml`, `claim.yaml` and `report.yaml` and moves the work order: a live claim is `running`, a report is `reported` or `failed`, and a report that stopped for its owner files a decision and parks the work order on it. It prints what changed and any event to log. `unreadable` means the repository folder is not on this machine or the spec cannot be read: say so, and leave the work order alone.

Never write to a workload's files, and never copy a status from anywhere but them.

### 4. Reconcile and close

Reconcile is cc4ps's: it re-runs the acceptance checks, shows the owner each proposed change to project state, and applies what they accept. Do not summarise its questions or answer them. When it has finished and the spec says `reconciled`, `workloads refresh` closes the work order. Then record how it went, which is what the PA learns from:

```bash
python3 $PA/scripts/pa.py verdict <WO-ID> approved            # accepted as it came back
python3 $PA/scripts/pa.py verdict <WO-ID> edited --summary "<what had to change>"
python3 $PA/scripts/pa.py verdict <WO-ID> dismissed --summary "<why it was dropped>"   # any time
```

If the owner answered a parked workload's decision with "Drop it", record `dismissed` and tell them the branch and the spec are still in the repository; removing them is theirs or cc4ps's to do.

## Rules

- The PA never edits a repository, never commits, never pushes, and never merges. The executor commits to the workload's branch; reconcile merges after the owner's yes.
- A work order's state for development work only follows the workload's files. `pa.py wo start`, `wo wait` and `wo report` refuse a dev work order on purpose.
- Development tasks stop at "you approve each one" on the learning ladder. Nothing here runs on a schedule.
- Autopilot on in the profile does not remove the yes. cc4ps asks for it on every flight.
- cc4ps is someone else's plugin. If one of its steps fails or refuses, report what it said and stop; do not patch around it.
