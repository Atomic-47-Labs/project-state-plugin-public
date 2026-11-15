---
name: pa-review
description: "Record what the person did with their PA's drafts — 'I sent it', 'drop that draft', 'I changed the tone', 'check what I sent'. Captures decisions from sent mail and from what the person says, and feeds the learning ledger."
map:
  tier: capability
  stage: keep
  requires: [memory, python, local-fs, "connector:gmail"]
  inputs: [operator, gmail]
  reads: [pa]
  writes: [pa]
  delivers: [chat]
---

# PA review

Every prepared work order ends with the person's decision: used as written (`approved`), used after changes (`edited`), or dropped (`dismissed`). Unanswered ones expire on their own. Those decisions are the only thing the PA learns from.

## Capture from sent mail (run before each daily run)

```bash
python3 $PA/scripts/pa.py wo list --state presented
```

For each `comms` work order whose artifact is a Gmail draft:

1. Look the draft up with the Gmail connector's `get_draft`.
2. If it still exists, it has not been sent: leave it.
3. If it is gone, search the person's sent mail for the same thread or subject since the work order was created.
   - Sent, and the text is the same apart from whitespace and signature: `approved`.
   - Sent with changes: `edited`. Summarise the kind of change in a few words (tone, length, facts, recipients, added a next step). Do not store the text.
   - Not sent anywhere: `dismissed`.

```bash
python3 $PA/scripts/pa.py verdict WO-20261113-002 edited --summary "shorter, named the next step"
```

## Capture from what the person says

| They say | Record |
|---|---|
| "Sent it", "used it", "done" | `approved` |
| "Changed it, then sent" | `edited`, with their words as the summary |
| "Drop it", "not needed", "wrong" | `dismissed` |
| "Not yet" | nothing; it stays waiting until it expires |

Pass `--seconds` only when you know how long they looked before deciding. Approvals in under ten seconds do not count toward automation.

## Handing a draft to someone else

When the person says it belongs to a colleague, do not forward anything. Tell them to file it to that person's queue in Project State (the `queue_action` tool, after they confirm), then record `dismissed` with the summary "handed to <name>".

## After recording

The CLI prints where the task now stands. If it says a promotion is proposed, tell the person once, in one line, and point them to Improve. Do not promote anything yourself.

## Memory

Restore the working copy before the first `pa.py` command of a session, and sync after any step here that changes a record. Both are in `pa-state`.
