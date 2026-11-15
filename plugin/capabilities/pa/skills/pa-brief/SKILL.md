---
name: pa-brief
description: "Show or explain the latest morning brief — 'show my brief', 'why is this first', 'what did the PA skip'. Reads what pa-orchestrator produced; does not fetch."
map:
  tier: capability
  stage: generate
  requires: [memory, python, local-fs]
  inputs: [operator]
  reads: [pa]
  produces: [pa-my-day]
  delivers: [chat]
  calls: [pa-state]
---

# PA brief

Shows and explains the brief `pa-orchestrator` built. It does not fetch or rebuild; to rebuild, run `pa-orchestrator`.

| Ask | Do |
|---|---|
| Show my brief | Open the published artifact from `~/pa-state/delivery.json`, or show `briefs/<latest>.md` |
| Why is X first / ranked here | Find X in `horizon/<date>.json` and give its score and `reasons`. Scoring rules: docs/03-spec.md section 5 |
| What did it skip | Read "Not done, and why" and the lower part of `horizon/<date>.json` `candidates` |
| Rebuild from today's data without fetching | `python3 scripts/pa.py run` (reuses saved signals when no intake is waiting) |

## Sections (phase 1)

Start here · Today · Decisions needed · The week ahead · At risk · Housekeeping · What the project digests said · Not done, and why.

Prepared work, builds, lessons and the automation review are added in later phases.

## Memory

Restore the working copy before the first `pa.py` command of a session, and sync after any step here that changes a record. Both are in `pa-state`.
