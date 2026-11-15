---
name: project-walkthrough
description: "Make a narrated walkthrough of the demo project — 'a 40-second clip on key-person risk for the board', 'publish that demo', 'which walkthroughs do we have'. Public link + video."
map:
  tier: P2
  stage: generate
  requires: [memory]
  reads: [manifest]
  writes: [walkthroughs, log]
  delivers: [demo-lane, chat]
---

# Project Walkthrough (narrated tours of the demonstration project, made on request)

> **When to use — full trigger description.** The frontmatter carries a short, trigger-first
> description so all of the suite's skills fit Claude Code's skill-listing budget (see
> docs/SKILL-SPEC.md, *Description budget*). The complete version, kept here:
>
> Make, preview, publish, list or retire a walkthrough: a narrated, self-playing tour of the real
> Project State Console running on the fictional demonstration project (Tessera AI), for a demo, a
> sales conversation or a promotion. Trigger on 'make a walkthrough of …', 'a 30-second clip on …
> for investors', 'a demo of the PA for a prospect', 'a sales walkthrough of tenders', 'record a
> video of the portfolio', 'publish the walkthrough', 'retire that demo', 'what walkthroughs do we
> have', 'send me the link to the SR&ED demo'. The result is a public link anyone can open with no
> sign-in, playing in the house voice, and a video exported from it.
> Trigger: /project-walkthrough [make|publish|list|retire] [topic or id]

## What it is, and what it is not

- **The stage is the demonstration project only.** Six fictional projects of one fictional company,
  Tessera AI (`view_walkthroughs` → `cast`): a grant consortium, a client rollout, a growth desk
  with intel, tenders and research, an SR&ED claim, a portfolio over them, and one person's PA. Real
  projects are never a stage, and the server refuses a script that names a real person or company
  (the cast's deny list), because every published walkthrough is public.
- **It is the real app.** Each scene opens a real Console screen (`at`) recorded from the
  demonstration project; each step says one line and may point at or click one **named anchor**
  on that screen. No CSS selectors, no invented screens: `view_walkthroughs` lists what exists.
- **Publishing spends money.** New lines are recorded in the house voice (ElevenLabs), metered per
  org and month (`voice_budget`). Lines already recorded — in a shipped walkthrough or an earlier
  publish — are reused for free, so reuse good lines where they fit.

## Tools (the Project State connector, cloud only)

| Tool | Use |
|---|---|
| `view_walkthroughs` | first, every time: the hub (shipped and team walkthroughs, with links), the cast and each project's capabilities, every screen with its anchors (and the project each anchor shows best on), the formats and their length budgets, the voice and its say-as table, the org's voice budget, and an example script |
| `walkthrough_save` | check a script and store it as `walkthroughs/<id>.yaml` in the person's own project; returns a **draft preview link** (browser voice, unlisted) and how many new lines publishing will record |
| `walkthrough_publish` | record the new lines, put it on the public hub, return the link; `action: retire` takes it down |
| `walkthrough_list` | the walkthroughs a project holds, with status, links and unpublished edits |

These tools exist only on the hosted cloud (`cloud.project-state.app`); a local plugin server and
customer releases do not have them. If they are missing, say so plainly and stop.

## Making one

1. **Ask only what you need.** Topic, audience and length are usually in the request. Default to a
   `clip` (≤ 45 s, 9:16) for social or a teaser, a `feature` (≤ 90 s, 16:9) for a demo or a sales
   call. Ask which project of yours should hold it only if the person has more than one they edit
   (`project_list`); it is stored there, never in the demonstration project.
2. **Read `view_walkthroughs`.** Pick the cast project that fits the story (`project`, and a
   scene's own `project` to cross to another), the screens, and anchors that exist on them. A
   capability screen needs a project with that capability (`screens[].needs`).
3. **Write the script.** One idea per walkthrough. A `hook` (one line before the first screen), 2–4
   scenes, one or two steps per scene, an `end` line. Each `say` is one spoken sentence, under
   about 25 words, in the person's plain register: what the viewer sees and why it matters, never
   a feature list. `caption` only when the on-screen words should differ from the spoken ones
   (`<em>` allowed). `talk` slides carry an idea no screen shows; use them sparingly. Write SR&ED in
   the text: the voice says "shred" by itself (`say_as`). Keep the id short and descriptive.
4. **Save, then show the draft.** Call `walkthrough_save`. If it is refused, it lists every problem
   at once: fix them all and save again; do not show the person a broken draft. Then give them the
   **preview link** and the script itself, with the length and how many lines publishing would
   record (`to_record`). The preview plays in the browser's own voice; say so.
5. **Publish only on a yes.** On the person's go-ahead, `walkthrough_publish`. Give them the
   **public link** and the length. If it is refused for the voice budget, say what it would cost and
   what is left, and offer to shorten or to reuse recorded lines.
6. **The video.** On the link, **Export** records the walkthrough with its voice as a `.webm`
   (Chrome). For an MP4 to send or post, in Claude Code with the repository:
   `node walkthrough/bin/video.mjs '<public link>'` films it from the link and finishes it to
   video-forge's delivery settings (H.264, −16 LUFS, 1080p plus a 720p copy and a poster).

## Changing, listing, retiring

- **An edit after publishing** is saved as a draft of the same walkthrough
  (`unpublished_changes: true`); the public link keeps playing the published version until
  `walkthrough_publish` runs again, which replaces it **at the same link**.
- **"Which walkthroughs do we have"**: `view_walkthroughs` for the public hub, `walkthrough_list`
  for one project's own, drafts included.
- **Retire** only when asked: `walkthrough_publish` with `action: retire`. The link then answers
  "no walkthrough by that name"; the record stays, marked `retired`.

## Rules

- Never publish without the person's yes; publishing is public and spends the voice budget.
- Never write a real person, client or company into a script, even as an example; use the cast.
- Never claim what the screen does not show. If the story needs a screen or an anchor that does not
  exist, say so and offer what exists.
- Do not write `walkthroughs/*.yaml` with the memory tools; only the walkthrough tools write them,
  because they check the script and keep the public files in step.
- Spec: `docs/WALKTHROUGH-ENGINE-SPEC.md` (§4 the script, §9 making one ad hoc).
