---
id: <track>.<lesson-id>            # must match catalog.yaml
title: "<What the person will be able to do>"
minutes: 2
status: draft                      # draft | verified | needs_check
verified_against: null             # e.g. { plugin: "5.1.3", console_build: "cbb283b25676", by: "<person>", on: "YYYY-MM-DD" }
surfaces: [email, chat, console]   # the surfaces this lesson has steps for
covers: []                         # tools, skills and screens, as in catalog.yaml
prerequisites: []
---

# <Title>

## Why now

<One sentence. Use the slots the PA fills from the real item.>
`{item_title}` has been waiting `{days_waiting}` days. `{who_is_waiting}` is waiting on it.

## Steps

Write three to five steps for each surface the lesson supports. One action per step. Use the exact words the person will see or say.

### By email

1. …

### In chat

1. …

### In the Console

1. …

## Check

<How the person knows it worked, in one line.>

## If stuck

<The single most likely snag and what to do.>

## Go deeper

<Optional. One pointer: a related lesson, or `project-educator explain <topic>` for the reason behind the practice.>

<!--
Writing rules
- Newcomer level: short spoken sentences, plain words, names before codes, humanised numbers.
- Practising level: the PA drops "Why now" to a clause and shows steps only.
- Fluent level: the lesson is not shown unprompted.
- Never more than five steps. If it needs more, it is two lessons.
- Do not mark `verified` until someone has done the steps on each listed surface.
-->
