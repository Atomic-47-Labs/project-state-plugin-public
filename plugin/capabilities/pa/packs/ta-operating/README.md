# Teaching Assistant pack — Operating Project State

Short operating lessons for people who use Project State, the Atomic 47 CRM and a PA. Status: **draft**. No lesson has been walked through on a live surface yet.

## What is here

| File | Purpose |
|---|---|
| `manifest.yaml` | Pack identity, defaults and upkeep settings |
| `catalog.yaml` | 30 lessons in 6 tracks, each with a trigger, a done signal and what it covers |
| `profiles/learner.yaml` | The per-person learner record template |
| `lessons/_template.md` | The format every lesson follows |
| `lessons/approve-a-draft.md` | One worked lesson, as a pattern for the rest |

## How it is used

- **With a PA:** the `pa-ta` skill evaluates the catalog's triggers against one person's data each morning and puts at most one lesson in their brief, attached to the real item that triggered it.
- **Without a PA:** a project loads the pack and the daily digest carries the lesson as its one teaching nudge, addressed to the item's owner.

## Loading

```yaml
project:
  packs_loaded: [work-sales-pursuit, ta-operating]
```

## Before this pack can ship

1. Agree the new `provides` entries (`lessons`, `tracks`, `learner`) with the core pack spec.
2. Write the remaining 29 lesson files from the template.
3. Walk each lesson through on each surface it lists, then mark it `verified`.
4. Build the weekly upkeep check described in `manifest.yaml`.

Design: `../../../docs/06-teaching-assistant.md`.
