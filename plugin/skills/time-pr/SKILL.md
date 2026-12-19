---
name: time-pr
description: "The PR time block — '/time pr', 'add my time to the PR'. Writes your rows from your sessions; on merge, the build event."
map:
  tier: capability
  stage: ingest
  requires: [memory, python]
  inputs: [operator]
  reads: [time, milestones, manifest]
  writes: [time, log]
  calls: [project-state, time-attest]
---

# time-pr — the PR time block

> **When to use — full trigger description.** docs/TIMEKEEPING-SPEC.md §5 (ruling T-D4). Every PR or merge request
> on a project with `time` on ends with a plain-text block, so it works from any tool, on GitHub or GitLab. A person
> runs '/time pr' when opening a PR for review (develop rows) or on approving one (`--role review`). On merge the
> harvester's GitHub or local-clone lane hands the merged PR to `prblock.py build`.

Engine: `capabilities/time/scripts/prblock.py`. It plans and prints; it never writes to the project and never edits
a PR.

## Write your rows (on your own machine)

1. Read the PR: its branch, description, created time, and first commit time
   (`gh pr view <n> --json headRefName,body,createdAt,commits`, or `git log` in a local clone). "Picked up" is when
   the work package or ticket was taken, if the person knows it; otherwise leave it out.
2. Save the description to a scratch file and run
   `prblock.py write --project <org/project> --person <you> --branch <branch> --work-package W-NN --refs <a,b>
   --first-commit <t> --opened <t> --body <file>`, adding `--role review` when approving, `--extra during=0:30` for
   stated time outside a session, and `--prices <file>` **only** when the time profile's `materials.metered` is true
   (the per-model prices from the profile).
3. Numbers come only from your own session hook log (W-318): attended is the union of your prompt-to-stop intervals
   on the branch, gaps of 10 minutes or less kept; agent is run time past 10 minutes with no prompt. Your rows are
   replaced; everyone else's are kept.
4. Show the updated description. On the person's yes, update the PR (`gh pr edit <n> --body-file <file>`). Nothing
   from the sessions but these numbers leaves the machine.

## On merge (the tick, or the lead)

1. Write the merged PR as JSON `{repo, number, title, url, head, author, body, created_at, merged_at}` and run
   `prblock.py build <ps> --pr <file> --today <today>`.
2. `entity_put` each `write` and `entity_delete` each `withdraw`; `log_append` each `log` item (`time.pr.merged`,
   `time.pr.no_block`). The first write is the PR's `build` event (per-person attended and agent rows with their
   stages). The block now carries each person's session time on its work package for its window (`since:` to the
   merge), so the others take those people's unattested rows off their day drafts for that work package (a draft left
   with nobody is withdrawn), and the nightly drafter stops drafting them. Someone who already attested a day draft
   there is left out of the PR event instead, and told (`time_already_attested`): time is never counted twice.
3. **A PR merged without a block** is drafted from the record for its author with `seconds: 0, needs_hours: true`
   (the author is found by GitHub login or email in the profile's people rows or `people/<id>.yaml`), and each
   `flags` item goes to the lead's morning briefing. The author fills the hours from their own evidence at attestation.

## At attestation (each person, own machine)

`prblock.py check --project <org/project> --person <you> --event <event file>` compares your row with your own
sessions on the branch. A difference over 15 minutes is shown to you: keep the block's figure, use the sessions', or
set your own. Never corrected silently.

## Never

- Write another person's rows, or edit a PR without the person's yes.
- Put prompt text, file names or code in the block. It holds numbers, a work package and references.
