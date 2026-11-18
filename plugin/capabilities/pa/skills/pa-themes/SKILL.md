---
name: pa-themes
description: "Surface the person's own themes for the week — 'my themes this week', 'what was my week about', 'what keeps coming up', 'refresh my themes'. Measures the week first, then names the themes. Private to the owner."
map:
  tier: capability
  stage: generate
  requires: [memory, python, local-fs]
  inputs: [operator]
  reads: [pa]
  writes: [pa]
  produces: [pa-flight-log]
  delivers: [artifact, chat]
  calls: [pa-state]
---

# PA personal themes

> **When to use — full trigger description.** The frontmatter carries a short, trigger-first
> description so all of the suite's skills fit Claude Code's skill-listing budget (see
> docs/SKILL-SPEC.md, *Description budget*). The complete version, kept here:
>
> Surface the person's own themes for the week — 'my themes this week', 'what was my week about', 'what keeps coming up', 'what am I carrying', 'where did my week go', 'refresh my themes'. Measures the week's flight log first (no model), then names and describes the themes, checked against the measurement. Private: themes stay in the person's private project and never go into the flight log.

What the week was about, for the person alone. The method is notella's (`notella-themes`): **measure first, describe second.** The engine counts the evidence and measures how each footprint moved since last week. You write the words, and `check` refuses any theme that cites evidence that does not exist, or disagrees with the measured weight or trajectory without saying why.

Runs after the weekly flight log is built (step 4 of `pa-weekly`), or whenever the person asks. One snapshot per ISO week: `~/pa-state/themes/<week>.json`.

## 1. Measure

```bash
python3 $PA/scripts/pa.py themes measure > /tmp/pa-themes-measured.json
```

This reads `weekly/<this week>.json` (items, meetings, build sessions: each a unit with an id such as `i3`, `m2`, `b5`), earlier weeks, earlier theme snapshots, and the person's notella themes if `~/notella/longitudinal/themes.json` exists (profile key `notella` to point elsewhere, `notella: null` to switch it off).

You get:

- `candidates`: footprints, each with `key`, `kind` (`thread` = a workstream, `topic` = a recurring phrase across workstreams or days, `person` = a recurring name), `units`, `share`, measured `weight` (primary, secondary, emerging) and `trajectory` (rising, steady, declining, new), `evidence` ids, `threads`, `hours` in meetings, and `notebook` (the matching notella theme, if any).
- `delta`: new, gone, weight and trajectory changes since last week's snapshot.
- `fading`: last week's footprints that went quiet.
- `loops`: carried items and how many weeks each has been carried.
- `time`: meetings, hours, builds and items per workstream.

## 2. Write the themes

Read the measured candidates and the units they cite. Write `~/pa-state/themes/draft.json`:

```json
{
  "week": "2026-W46", "label": "W46",
  "themes": [
    {"key": "topic:pilot", "name": "Turning pilots into paid work",
     "description": "One or two plain sentences: what this was, across which workstreams.",
     "so_what": "One sentence for next week: what to do about it, or what to stop.",
     "weight": "secondary", "trajectory": "new", "evidence": ["i4", "m7", "i12"], "related": ["thread:brightline"]}
  ],
  "emerging": [{"name": "…", "why": "…"}],
  "fading": [{"key": "…", "name": "…", "why_it_matters": "…"}],
  "loops": [],
  "momentum": "One paragraph: what is accelerating, what is stabilising, what is pivoting. Use the delta.",
  "delta_notes": ""
}
```

- **3 to 5 themes**, 7 at most. A theme is a pattern, not a workstream restated: prefer a `topic` or `person` key that crosses workstreams, and use a `thread` key only when one workstream genuinely dominated the week.
- **Name it in the person's words**, not the key: "Getting Brightline over the line", not "thread:brightline".
- **Copy `weight` and `trajectory` from the measurement.** If you believe a measurement is wrong (a word that means two things, a renamed workstream), keep your value and say why in `delta_notes`, naming the key.
- **Evidence**: at least 2 unit ids per theme, all from the measurement.
- **so_what**: one sentence the person could act on Monday. Never advice about their wellbeing or character.
- **loops**: leave empty to keep the measured ones, or keep the ones worth naming.
- When a candidate has `notebook`, say "also in your notebooks" in the description: the theme shows up in their handwritten notes too.

## 3. Check and save

```bash
python3 $PA/scripts/pa.py themes check ~/pa-state/themes/draft.json
python3 $PA/scripts/pa.py themes save ~/pa-state/themes/draft.json
```

Fix everything `check` reports, once. If it still fails, tell the person what disagreed and save nothing.

## 4. The themes page

`save` also writes `~/pa-state/themes/<week>.html` and `latest.html`: the themes with their evidence, how the week moved, where the time went, and what is carried. Each week gets a new themes page, beside the earlier weeks. Run `pa.py pages for-week --kind themes --week <week>`: a link means publish to it (a rerun); nothing means publish a new artifact and record it with `pa.py pages add --kind themes --week <week> --url <link> --title "<First name>'s Week <n> Themes"`. Then `pa.py pages render` and publish `~/pa-state/pages.html` to `pages_url` in `~/pa-state/delivery.json`. It is private: never share it unless the person does.

## 5. Sync

`pa.py sync-plan` now lists `pa/themes/<week>.json`. Upload it with `entity_put` to the person's private project, as in `pa-orchestrator` step 6. The Console's PA screen shows the themes on the Themes tab, the top three on My day, and on the Week map as bands that build up through the week from their evidence.

## Rules

- Memory: restore the working copy before the first `pa.py` command of a session, and sync after any step here that changes a record. Both are in `pa-state`.
- **Private.** Themes describe a person. They go only into that person's private project and their own pages. Never into the flight log, a status report, a team project, or anything shared.
- **Measured, not asserted.** Never write "rising" or "new" that the measurement does not say, without a `delta_notes` line.
- Read only what the flight log already holds. Themes never fetch mail, calendar or chat themselves.
