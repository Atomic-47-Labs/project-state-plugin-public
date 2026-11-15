---
name: pa-learn
description: "Decide what the PA may do with less asking — 'what can you automate', 'make it a skill', 'not yet', 'never do that automatically', 'automation review'. Shows the ladder, takes the person's yes or no, writes and tests a skill when a task is promoted."
map:
  tier: capability
  stage: keep
  requires: [memory, python, local-fs]
  inputs: [operator]
  reads: [pa]
  writes: [pa]
  delivers: [chat]
  calls: [pa-state]
---

# PA learn

Rules: `docs/05-learning-ladder.md`. Every step up needs the person's yes. Demotion happens on its own.

## Show where things stand

```bash
python3 $PA/scripts/pa.py learn board
```

Say it plainly: how many tasks are at each stage, which one is waiting for a decision, and why ("prepared 14 times, 12 used unchanged").

## Take the decision

| Person says | Run |
|---|---|
| Make it a skill / yes | `pa.py learn promote <key> --to supervised` |
| Schedule it | `pa.py learn promote <key> --to scheduled` |
| Let it run itself | `pa.py learn promote <key> --to automatic` |
| Not yet | `pa.py learn hold <key>` |
| Never | `pa.py learn hold <key> --never` |

The CLI refuses a step the task has not earned, a skipped step, and anything its class forbids: messages to people outside the company never run on their own, and irreversible actions never get past "prepared". Pass the refusal on as it is.

## When a task becomes a skill (supervised)

1. Collect its past work orders: `pa.py wo list` and read the approved and edited ones, with their edit summaries.
2. Write a skill with the `skill-creator` conventions under `~/pa-state/skills/<key>/SKILL.md`. Write each correction the person made as a rule.
3. Hold back at least three past cases. Run the skill on them and show the person its output beside what they approved.
4. Only if they say it matches, record the skill path in the pattern file (`skill:`). It still presents every output for a decision.

## When a task is scheduled

Propose the cadence (from when its work orders were usually needed) and, on a yes, create a scheduled task that runs the skill and files its output as a work order. Ask before creating any scheduled task.

## Once: bring in work-state's patterns

```bash
python3 $PA/scripts/pa.py learn import-workstate --from ~/work-state
```

They arrive as "noticed" with no history, so none starts higher.

## The Monday review

On Mondays, include at most three items in the brief: one ready for a decision, one ready to schedule, one that stepped back and why.

## Memory

Restore the working copy before the first `pa.py` command of a session, and sync after any step here that changes a record. Both are in `pa-state`.
