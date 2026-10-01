---
name: project-console
description: "Open Project State where it lives — 'open my console', 'where's my dashboard', 'open the admin', 'show me Runs'. Cloud projects: the Console, Admin and Runs pages. Local ones: the kanban or a snapshot. Both: says which is which."
map:
  tier: P2
  stage: generate
  requires: [memory]
  reads: [manifest]
  calls: [project-artifacts]
  delivers: [artifact, kanban, chat]
---

# Project Console (the front door: where each project opens)

> **When to use — full trigger description.** The frontmatter carries a short, trigger-first
> description so all of the suite's skills fit Claude Code's skill-listing budget (see
> docs/SKILL-SPEC.md, *Description budget*). The complete version, kept here:
>
> Find and open the place a person works on their projects. Cloud projects open in the Project State
> Console and its single pages (Today, Harvest, …; Admin and Runs for org admins), live through the
> Project State connector. Local projects open in the kanban (live and editable, on this machine) or
> as a snapshot (a private, read-only picture published by `/project-artifacts`). Someone who has
> both gets one answer that says which project opens where and where each one is changed. Trigger on
> 'open my console', 'open the project state console', 'where is my dashboard', 'how do I see my
> projects', 'open the admin', 'where do I manage people', 'show me the Runs page', 'open the
> kanban', 'what links do I have', 'where do I open project X'. Reads only. Trigger:
> /project-console [project | admin | runs | <page>]

Decision `2026-10-01-surfaces-directory-and-console-front-door`. The links come from the servers,
never from this file: each server's `project_list` (and the cloud's `whoami`) carries `surfaces`.

## 1. See what is connected

There are two servers a person can have, and either, both or neither may be present:

- **Local**: the plugin's own server (in Claude Code it is `plugin:project-state:project-state`).
  Its `project_list` rows carry a `folder`; its `surfaces` has `kanban` and `snapshots`.
- **Cloud**: the **Project State** connector (`cloud.project-state.app`). It has `whoami`; its
  `surfaces` has `connector`, `orgs[].pages` and, for admins, `web_admin`.

Call `project_list` on each one present, in parallel. In claude.ai only the cloud can be present.

With **neither**, say how to connect and stop:
- cloud: in claude.ai, Settings → Connectors → Add custom connector, named exactly **Project State**,
  URL `https://cloud.project-state.app/mcp`, then sign in by the emailed link;
- local: install the project-state plugin in Claude Code or the desktop app, in a folder that holds
  a `project-state/`.

A `surfaces` key missing from an answer means that server predates this skill (a plugin or server
from before it): say the links are not listed there yet and fall back to section 4's defaults.

## 2. Place each project

Every project has one **home**, and is changed only there:

| Seen as | Home | Opens in | Changed in |
|---|---|---|---|
| cloud row, `home: server` | cloud | the Console | the Console, or Claude through the connector |
| cloud row, `home: local` | someone's machine (a read-only **mirror**) | the Console, read-only | at its home: the kanban or Claude Code there |
| local row, `home: local` | this machine | the kanban, or a snapshot | the kanban, or Claude Code through the local server |
| local row, `moved_to` set | cloud | the Console | the Console (this folder is read-only) |

The same project on both servers is one project: match by `moved_to`, or by name when a cloud
mirror and a local folder carry the same one. Say it once, with its home.

## 3. Open the right thing

Use what the person asked for; with no target, open the Console for cloud work and name the
kanban for local work.

- **The Console or a page** (`today`, `harvest`, `queue`, …): take the URL from the cloud
  `surfaces.orgs[].pages` of the org the project belongs to. Open it with the Artifact tool
  (`action: "open"`) where there is one; otherwise give the link. Pages read live through the
  viewer's own connector and hold no data, so the person sees only their own projects.
- **Admin or Runs**: the same, from that org's pages; they are listed only for its admins. Also
  give `web_admin` (people, roles, project access, moves) when it is present. A person who is not an
  admin gets neither: say who can (their org's admins) rather than looking for a way round.
- **No page set for the org** (`note` on that org): read the note to the person. If they are an
  org admin, offer to set the links with `admin_org` `action: "links"` once they give you the
  published page URLs (the Console is built from `artifacts/project-state-views/`); this is a
  change, so confirm first. Meanwhile answer from the connector directly (`view_today`, …).
- **A local project**: the kanban at `surfaces.kanban.url`. In Claude Code you may check it is up
  (`curl -s -o /dev/null -w '%{http_code}' http://localhost:3355`); if it is not, offer
  `/project-kanban`. If `surfaces.snapshots` has this project, give that link and when it was
  taken, and offer to refresh it. If there is none and the person wants a page in Claude, hand
  over to **project-artifacts** (`make`), which records and publishes it only on their go-ahead.
- **A mirror**: open it in the Console, and say plainly that edits happen at its home.

## 4. Answer

Short: one line per project (name, where it opens, where it is changed) and the links. For someone
with both kinds, a small table is clearest. Never paste project data; the pages show it.

When a server gave no `surfaces`: cloud, give the connector URL and say an org admin can list the
pages once the server is updated; local, the kanban is `http://localhost:3355` (`/project-kanban`).

## Rules

- **Reads only.** The one change this skill can make is `admin_org` `links`, by an org admin, after
  they confirm.
- **Links come from the servers.** Never guess an artifact URL, and never reuse one from another
  org's answer.
- **Private pages.** A page opens for the people its publisher shared it with. If it will not open
  for someone, its publisher shares it from claude.ai; a snapshot holds data and is shared only by
  the person who made it.

## Not this skill

- **project-artifacts**: records and publishes a snapshot of a local project.
- **project-admin**: creates, pulls and lists local projects and their GitHub hub.
- **project-orchestrator**: "what should I do today" — the answer, not the place to see it.
