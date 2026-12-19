# PA default pack (formerly ta-operating) — operating lessons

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
- **Without a PA:** not offered. A capability's bundled pack is never listed in `packs_loaded`: validate and the memory layer refuse it there (decision 2026-12-11-packs-and-plugins-rulings, ruling 9).

## Loading

The PA's enable writes it under the capability block, never in `packs_loaded`:

```yaml
capabilities:
  pa:
    pack: pa-default   # ta-operating, the old name, still loads this pack
```

## Before this pack can ship

1. Agree the new `provides` entries (`lessons`, `tracks`, `learner`) with the core pack spec.
2. Write the remaining 29 lesson files from the template.
3. Walk each lesson through on each surface it lists, then mark it `verified`.
4. Build the weekly upkeep check described in `manifest.yaml`.

Design: `../../../docs/06-teaching-assistant.md`.
