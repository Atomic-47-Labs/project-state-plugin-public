---
name: pa-ta
description: "The PA's teaching assistant — 'show me how', 'what should I learn', 'stop teaching me that', 'walk me through it', 'teach me by email'. One two-minute Project State step at a time, tied to something real that is waiting."
map:
  tier: capability
  stage: generate
  requires: [memory, python, local-fs]
  inputs: [operator]
  reads: [pa]
  writes: [pa]
  produces: [teaching-briefing]
  delivers: [chat, gmail-draft]
---

# PA teaching assistant

Design: `docs/06-teaching-assistant.md`. Lessons: `capabilities/pa/packs/pa-default/` (formerly ta-operating).

The daily run already picks at most one lesson and puts it in the brief. This skill handles everything the person asks about it.

| Ask | Do |
|---|---|
| What am I learning / how am I doing | `pa.py lesson status`; say it in one or two lines per track |
| Show me how (today's lesson) | Read the lesson in the brief, then the lesson file in the pack if it has one; give the steps for their surface |
| Walk me through it | Do the step together on the real item. Read with the Project State tools; before any write, say exactly what will change and wait for their yes |
| Stop teaching me that | `pa.py lesson mute <lesson id or track>` |
| Teach me by email / in chat / in the Console | `pa.py lesson set surface email|chat|console` |
| Fewer lessons | `pa.py lesson set pace weekly` or `on-request` |
| I know this already | `pa.py lesson set level practicing` (or `fluent` for nothing unprompted) |

## Rules

- Memory: restore the working copy before the first `pa.py` command of a session, and sync after any step here that changes a record. Both are in `pa-state`.
- A lesson is marked learned only when the step is done later without being shown it. Never mark it by hand.
- A lesson shown three times without the step being done is a problem with the lesson. Offer a walk-through instead of repeating it, and tell David which lesson it was so it can be rewritten.
- Lessons with `status: draft` in the catalog have not been walked through on the live Console. Say so if the steps do not match what the person sees.
- For "why do we do this at all", hand over to `project-educator explain`.
