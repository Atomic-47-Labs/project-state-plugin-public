---
name: intel-themes
description: "Themes, who plays where, and where we stand — 'landscape', 'who plays where', 'file the new claims', 'do our themes still fit', 'reframe', 'our stance on X', 'where do we stand'. Only a person changes a theme or a stance."
map:
  tier: capability
  stage: generate
  requires: [memory, python]
  inputs: [operator]
  reads: [intel, manifest]
  writes: [intel, log]
  produces: [intel-competitive]
  calls: [research-mandate]
---

# intel-themes — how the field divides, and who plays where

> **When to use — full trigger description.** The frontmatter carries a short, trigger-first
> description so all of the suite's skills fit Claude Code's skill-listing budget (see
> docs/SKILL-SPEC.md, *Description budget*). The complete version, kept here:
>
> The intel capability's themes and landscape (docs/INTEL-THEMES-SPEC.md §1–2). A theme
> (`intel/themes/INT-T-NNN.yaml`) is one way the field is divided: a definition and inclusion criteria, versioned.
> Which claim belongs where is recorded after the claim, in an append-only ledger (`intel/themes/ledger.ndjson`),
> because claims are never edited and themes change. A claim read against every theme that fits none is an
> **orphan** — the early sign that the themes no longer describe the field. The landscape
> (`intel/themes/landscape.md`) is computed from the ledger: per player and theme, leads · ships · signals ·
> absent, or blank where nobody looked. **Reframe** asks whether the themes still describe the field: five signals
> computed from the ledger become proposals (`intel/reframes/INT-R-NNN.yaml`: add, split, merge, redefine,
> retire), each with the objections a script can raise, and **only a person rules**. Verbs: `intel-themes init`
> (propose the first themes; a person confirms) · `assign` (file new claims) · `landscape` (generate) ·
> `orphans` · `reframe` (propose changes) · `rule INT-R-NNN accept|reject|withdraw` (the person's ruling) ·
> `stance <theme>` (record our position: parity, differentiate, gap or ignore, citing a decision) · `stances`
> (where we stand, what is missing, what is due a review).
> Trigger on 'what are our themes', 'landscape', 'who plays where', 'file the new claims', 'which claims fit no
> theme', 'do our themes still fit', 'reframe', 'rule on the theme proposals', 'what is our stance on', 'where
> do we stand', or the digest's intel.themes-missing / intel.claims-unfiled / intel.orphans-rising /
> intel.reframe-pending / intel.stance-missing / intel.stance-review. Writes intel/themes/, intel/reframes/ and
> intel/stances/ through project-state; never edits a claim or a generated landscape, and never changes a theme
> or a stance without a person's word.

Where a claim belongs is judgment, so this skill makes it once, in writing, with the criterion that admitted
the claim. Everything after that is arithmetic: `scripts/themes.py` sorts the claims into filed, orphan, never
read and to re-read, computes each player's level from the claims filed under a theme, diffs the levels against
the last generation, and refuses a line it cannot stand behind.

All commands below are `python3 <plugin>/capabilities/intel/scripts/themes.py <facility>/project-state …`.

## `init` — propose the first themes (only when none is active)

1. Read the focus, `competitive.dimensions` (or the shipped defaults), `competitive.maps[].components`, and the
   current claims about players and us.
2. Propose four to eight themes. Start from what is already declared — a dimension or a map component that
   names a part of the field is a candidate — and merge any two that describe one thing. For each: a `name` a
   seller would use, a `definition` (one to three sentences), `includes` (criteria a reader can apply to one
   claim; two to four), `excludes` where a neighbour would otherwise be confused with it, and `categories`.
   Say how many current claims would land in each. A theme no claim would land in is a guess: say so.
3. **Show them and confirm.** The operator renames, merges, drops and adds. Nothing is written before this.
   Themes are a person's decision (D4): this is the only time the skill writes one without a ruled proposal.
4. Write each as `intel/themes/INT-T-NNN.yaml` from `templates/entities/T.yaml` (`status: active`,
   `version: 1`, `history: []`, `since:` today), NNN from `state/intel.json → counters.theme`; advance the
   counter; log `intel.theme.added` `{id, name, version}` per theme.
5. Offer to link them: `dimensions[].theme` and `maps[].components[].theme` in the manifest (a manifest write;
   optional — the matrix and the map behave exactly as before without it).
6. Run `assign`, then `landscape`.

After `init`, a theme changes only through `reframe` and `rule` below. Never edit a theme file: the validator
fails a version with no accepted proposal behind it.

## `assign` — file the claims that need a line

1. `themes.py … plan --json`: the active themes with their criteria, and `to_read` — claims never read
   (`unassigned`) and claims read against themes that have since changed (`outdated`), each with the themes
   whose categories include it as a hint.
2. For each claim, read its statement against **every** active theme's `includes` and `excludes`. The category
   is where to look first, never the test.
   - It meets a criterion: name the theme, the criterion's index (0-based) and, in a few words, what in the
     claim meets it. A claim may sit in more than one theme.
   - It meets none: `themes: []` with a `note` saying what the claim is about that no theme covers. Do not
     stretch a criterion to avoid an orphan — orphans are the signal this ledger exists to produce.
3. Write the picks as JSON — `{"claims": [{"claim": "INT-C-212", "themes": [{"theme": "INT-T-003",
   "criterion": 0, "why": "weekly sponsor report built from the activity log"}]}, {"claim": "INT-C-219",
   "themes": [], "note": "a hiring freeze; no theme covers organisation"}]}` — and run
   `themes.py … assign <draft.json>`. It prints one ledger line per claim and **refuses** a claim that is
   missing, superseded or out of scope (deal lessons are not filed), a theme that is not active, a criterion
   the theme does not have, a pick with no reason, and an orphan with no note. Fix the pick.
4. Append the printed lines to `intel/themes/ledger.ndjson` through `project-state` (append-only: never
   rewrite a line; a correction is a new line, and the latest line for a claim wins). Log
   `intel.claims.assigned` `{lines, assigned, orphans, catalogue}`.
5. `themes.py … orphans`: report the count, the share and any cluster. At or over
   `competitive.themes.orphan_alert_share`, say so plainly: the themes may need reframing.

## `landscape` — generate

1. `assign` first if `plan` shows anything to read: the landscape only sees filed claims.
2. `themes.py … landscape > draft`, then write it to `intel/themes/landscape.md` through `project-state`.
   Record `{sha256, generated_at, claims, levels: {entity: {theme: level}}}` in
   `state/intel.json → projections["intel/themes/landscape.md"]` — the levels are what the next run diffs
   against. Log `intel.landscape.generated` `{path, health}` and one `intel.landscape.moved`
   `{entity, theme, from, to, claims}` per move.
3. `themes.py … check` — no problem. Re-render the report:
   `python3 <plugin>/capabilities/intel/views/build-intel-landscape.py <facility>/project-state`.

## `orphans`

`themes.py … orphans`: the claims that fit no theme, by player, category and month, and the clusters (one
category, two or more players). A cluster is not a theme; say what it might be and leave the decision.

## `reframe` — do the themes still describe the field?

Runs attended or unattended. Either way it ends with proposals on file and no theme changed.

1. `assign` first: signals computed over unread claims mislead. Then `themes.py … reframe --json`.
2. For each signal whose `state` is `open` (skip `pending`: it already has a proposal; skip `quiet`: a person
   rejected it and the evidence has not grown), read its evidence claims and decide whether it is a real change:
   - **orphan-cluster → add.** Do the orphans describe one part of the field, or do they merely share a
     category? Only the first is a theme. Write the theme they would form.
   - **overlap → merge.** Write the one theme the two become.
   - **sprawl → split.** Find the line inside the theme's claims and write the two or more themes it becomes.
   - **drift → redefine.** A criterion that admits nothing is dead; one that admits nearly everything is the
     theme. Rewrite the definition and the criteria.
   - **quiet → retire.** Nothing new has reached it.
   A signal that is not a real change gets no proposal; say why in the reply.
3. Write the draft as JSON — `{"kind_of_change": "add", "signal": "orphan-cluster:funding", "after": {"themes":
   [{"name": …, "definition": …, "includes": […], "excludes": […], "categories": […]}]}, "rationale": "one or two
   sentences about the claims"}` — and run `themes.py … propose <draft.json>`. It fills in the themes as they
   stand, the evidence, what accepting would touch and the **objections** (thin evidence, one player, one origin,
   stale, all inferred, vendor framing), and refuses a signal that is not on the ledger, already pending or
   quiet, a change of the wrong shape, a theme without a criterion, and a proposal with no rationale.
   A person may ask for a change no signal shows: leave `signal` out and name them in `requested_by`.
4. Write the printed record to `intel/reframes/INT-R-NNN.yaml` through `project-state` (never edited after);
   advance `counters.reframe`; log `intel.reframe.proposed` `{id, kind_of_change, themes, signal, objections}`.
5. **Stop.** An objection does not withdraw a proposal and its absence does not accept one. Report each proposal
   with its objections in one line and leave the ruling.

## `rule INT-R-NNN accept|reject|withdraw` — the person's ruling

**Attended only.** Never in a scheduled or unattended run, and never on your own reading of the evidence: the
person says the word in this conversation.

1. Show the proposal: before and after side by side, the evidence, the objections, what it touches.
2. On their word, run `themes.py … apply INT-R-NNN <decision> --by <their email> --reason "…"`. A reject or a
   withdraw needs the reason; it is what keeps the same signal quiet. It refuses a ruler that is not a person, a
   proposal already ruled, and one whose themes have changed since it was written (withdraw it and propose again).
3. Make the writes it prints, through `project-state`, in this order: each theme under `themes` (create or
   replace with the `doc` given), the `patch` on the reframe record, `counters`, then each event.
4. On an accept: run `assign` (the affected claims and every orphan are queued for re-reading) and `landscape`.
   Where the proposal touched a dimension, a map component or an offering, name them: the operator re-points
   them. For an `add`, offer to draft a standing research mandate on the new theme (`research-mandate propose`,
   a draft only, when research is enabled) and record its id in the theme's `mandate:` if they take it.

## `stance <theme>` — record where we stand

**Attended only.** A stance is a person's decision. The skill prepares it and never takes it.

1. Show what the decision rests on: the theme's definition, our row and each player's level on it from the
   landscape, the claims about us filed there, and the current stance if there is one
   (`themes.py … stances --json`).
2. Ask for the position, or propose one and wait for their word:
   - **parity** — we match the field here and say so.
   - **differentiate** — this is where we are meant to be chosen.
   - **gap** — we are behind, and it matters. Name the milestone or objective that closes it (`closes_with`:
     its id, such as `M07` or `O03`; it must be on file), or `none` when they choose to live with it.
   - **ignore** — deliberately not ours. It needs a rationale like any other.
   - **undecided** — recorded honestly; the digest counts it as missing.
3. Write the **decision** first, through `project-state`: `decisions/YYYY-MM-DD-stance-<theme-slug>.yaml`
   (what was decided, by whom, on what evidence, what it supersedes). A stance with no decision is refused.
4. Write the draft as JSON — `{"theme": "INT-T-003", "position": "differentiate", "rationale": "two or three
   sentences a seller could repeat", "offerings": […], "evidence": ["INT-C-101", …], "closes_with": null,
   "decision": "2026-11-24-stance-reports-from-the-record", "decided_by": "<their email>"}` — and run
   `themes.py … stance <draft.json>`. It sets `theme_version` and `supersedes`, and refuses a stance with no
   person or no decision on file, a gap that does not say what closes it, an offering that is not declared, a
   superseded claim, and a stance that says what the current one already says.
5. Write the printed record to `intel/stances/INT-P-NNN.yaml` through `project-state` (append-only: the old
   stance is never edited); advance `counters.stance`; log `intel.stance.set`
   `{id, theme, position, decision, supersedes}`. Run `landscape` so the stance shows beside our row.

## `offerings` — our product in parts (optional, once)

A stance may say which parts of our product it rests on. To make that checkable, declare them:
read the claims about us (`subject` = the self entity, categories product, feature, integration) and propose
three to eight offerings — `{id, name, themes: [INT-T-NNN, …]}` — each a part a buyer could name. Show the
list; on the operator's word, write it to `capabilities.intel.competitive.offerings` in the manifest through
`project-state`. A stance then cites them by `id`, and the validator refuses one that is not declared.

## `stances` — where we stand

`themes.py … stances`: per active theme the stance or its absence, where it disagrees with the landscape
(we say differentiate and a competitor leads; we say parity and nothing shows we are there; we say ignore and
three or more players ship it), and what is **due a review** — a material change in the theme since the stance,
a newer version of the theme, a mismatch. Report these and stop. Review due never changes a stance; the person
takes a new one with `stance`, or says the old one holds.

A stance on a theme that has since been split, merged or retired is listed as stranded with its successors:
the person takes a stance on each.

## Reply

The themes in one line each; per player, the levels with what changed since the last landscape; the orphan
count and share with any cluster; what has not been read yet.

## Human gate

The landscape is an internal file. Before it is shown outside the Project it goes through `project-notifier` /
`project-external-comms` and logs `intel.approval.logged`.

## Discipline

Themes and stances are a person's: a run proposes, a person rules or decides · a stance is superseded, never edited · a proposal is never edited · the ledger is append-only and every line names its criterion · an orphan is recorded,
never forced into a theme · levels are computed from filed claims, never authored, and nothing on the landscape
is verified · moves are listed, never silent · never edit a generated landscape — regenerate.
