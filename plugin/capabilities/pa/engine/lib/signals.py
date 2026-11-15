"""Intake: turn the payloads a Claude session fetched into one list of signals.

The connectors (Project State, CRM, Google Calendar) are only reachable from
inside a Claude session, so — as in work-state's harvest_gcal.py — the session
does the fetching and saves each tool result as JSON under
`intake/<date>/<source>__<label>.json`. This module does everything else.

Sources, by filename prefix:
  ps-today   Project State view_today for one project (with as=<person id>)
  ps-due     Project State due_between for one project
  crm-tasks  CRM tasks (find or aggregate result: {"documents": [...]})
  crm-opps   CRM opportunities (same shape)
  gcal       Google Calendar list_events (any of the common shapes)

Minimal storage: a signal keeps titles, dates, ids, counts and paths. It never
keeps message text, task bodies, event descriptions or attendee addresses.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any, Iterable, Optional

from pa_lib import local_clock, local_date_of, parse_date, parse_ts, short_hash

SOURCES = ("ps-today", "ps-due", "crm-tasks", "crm-opps", "gcal")


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _mongo_date(v: Any) -> Optional[str]:
    """CRM dates arrive as {"$date": "..."} or a plain string."""
    if isinstance(v, dict):
        v = v.get("$date")
    return str(v) if v else None


def _documents(payload: Any) -> list[dict]:
    if isinstance(payload, list):
        return [d for d in payload if isinstance(d, dict)]
    if isinstance(payload, dict):
        for key in ("documents", "items", "results"):
            if isinstance(payload.get(key), list):
                return [d for d in payload[key] if isinstance(d, dict)]
    return []


def _waiting_days_from_path(path: str, today: dt.date) -> Optional[int]:
    """Queue files are named YYYY-MM-DD-<slug>.md; the prefix is when they were filed."""
    name = Path(path or "").name
    d = parse_date(name[:10])
    return (today - d).days if d else None


def _signal(**kw: Any) -> dict:
    base = {
        "id": None, "source": None, "kind": None, "project": None, "title": "",
        "date": None, "time": None, "owner": None, "owner_known": False,
        "status": None, "ref": None, "ps_score": None, "ps_reasons": [],
        "external": False, "attendees": 0, "external_attendees": 0,
        "stage": None, "op_types": [], "updated": None, "waiting_days": None,
        "audience": None, "crucial": False, "item": None, "starts": False,
        "event_id": None, "start_at": None, "end_at": None, "recurring": False, "series": None, "notes_ref": None,
    }
    base.update(kw)
    base["id"] = base["id"] or f"{base['source']}:{short_hash(base['kind'] or '', base['project'] or '', base['title'], base['date'] or '')}"
    return base


# ─── Project State ────────────────────────────────────────────────────────────

def from_ps_today(payload: dict, today: dt.date) -> list[dict]:
    project = payload.get("project")
    out: list[dict] = []
    briefing = payload.get("briefing") or {}

    for c in briefing.get("crucial") or []:
        # Keys are "report:<id>" for reporting duties, the bare id for milestones, decisions and risks.
        key = str(c.get("key") or "")
        item_id = key.split(":", 1)[1] if ":" in key else key
        kind = c.get("type") or (key.split(":", 1)[0] if ":" in key else "item")
        out.append(_signal(
            id=f"ps-today:{project}:{key}", source="ps-today", kind=kind, item=item_id,
            project=project, title=c.get("title") or item_id, owner=c.get("owner"), owner_known=True,
            ps_score=c.get("score"), ps_reasons=list(c.get("reasons") or []), crucial=True,
            ref=(c.get("open") or {}).get("path") or key, audience=(c.get("context") or "").split(" · ")[0] or None,
            status=(c.get("context") or "").split(" · ")[1] if " · " in (c.get("context") or "") else None,
        ))

    for d in payload.get("decisions_open") or []:
        out.append(_signal(
            id=f"ps-today:{project}:decision:{d.get('id')}", source="ps-today", kind="decision", item=d.get("id"),
            project=project, title=d.get("title") or d.get("id") or "Open decision",
            date=str(d.get("needed_by") or "")[:10] or None, owner=d.get("owner"),
            owner_known="owner" in d, status=d.get("status") or "open", ref=d.get("path"),
        ))

    outbox = payload.get("outbox") or {}
    for w in outbox.get("waiting") or []:
        out.append(_signal(
            id=f"ps:{project}:queue:{w.get('path')}", source="ps-today", kind="queue-item",
            project=project, title=w.get("title") or "Draft waiting", ref=w.get("path"),
            waiting_days=_waiting_days_from_path(w.get("path") or "", today), status="waiting",
        ))

    inbox = payload.get("inbox_documents")
    if isinstance(inbox, int) and inbox > 0:
        out.append(_signal(
            id=f"ps:{project}:inbox", source="ps-today", kind="inbox", project=project,
            title=f"{inbox} unsettled inbox document{'s' if inbox != 1 else ''}", status=str(inbox),
        ))

    # The cloud scheduler's latest morning read for this project, as context.
    for a in payload.get("activity") or []:
        if a.get("event") == "orchestrator.digest":
            out.append(_signal(
                id=f"ps:{project}:digest", source="ps-today", kind="digest-note", project=project,
                title=a.get("summary") or "", date=(a.get("ts") or "")[:10] or None,
            ))
            break
    return out


def from_ps_due(payload: dict, today: dt.date) -> list[dict]:
    project = payload.get("project")
    out: list[dict] = []
    for bucket, overdue in (("items", False), ("overdue", True)):
        for it in payload.get(bucket) or []:
            kind = it.get("kind") or "item"
            date = str(it.get("date") or "")[:10] or None
            what = str(it.get("what") or "")
            out.append(_signal(
                id=f"ps-due:{project}:{kind}:{it.get('id')}:{date}", source="ps-due", kind=kind, item=it.get("id"),
                project=project, title=it.get("title") or it.get("id") or kind, date=date,
                status=it.get("status") or ("overdue" if overdue else None),
                owner=it.get("owner"), owner_known="owner" in it,
                ref=it.get("path"), audience=it.get("audience"),
                starts="start" in what,  # "milestone planned to start": a start date, not a deadline
            ))
    for nc in payload.get("not_computed") or []:
        out.append(_signal(
            id=f"ps:{project}:undated:{nc.get('id')}", source="ps-due", kind="undated-duty",
            project=project, title=nc.get("report") or nc.get("id") or "Reporting duty",
            status=nc.get("cadence"), ref=nc.get("id"),
        ))
    return out


# ─── CRM ──────────────────────────────────────────────────────────────────────

def from_crm_tasks(payload: Any, today: dt.date) -> list[dict]:
    out = []
    for t in _documents(payload):
        if str(t.get("status") or "").upper() == "DONE":
            continue
        due = _mongo_date(t.get("dueAt"))
        out.append(_signal(
            id=f"crm:task:{t.get('_id')}", source="crm-tasks", kind="crm-task",
            title=t.get("title") or "CRM task", date=(due or "")[:10] or None,
            owner=t.get("assigneeId"), owner_known=True, status=t.get("status"),
            ref=f"crm:tasks/{t.get('_id')}", updated=(_mongo_date(t.get("updatedAt")) or "")[:10] or None,
        ))
    return out


def from_crm_opps(payload: Any, today: dt.date) -> list[dict]:
    out = []
    for o in _documents(payload):
        op_types = o.get("opType") or []
        if isinstance(op_types, str):
            op_types = [op_types]
        out.append(_signal(
            id=f"crm:opp:{o.get('_id')}", source="crm-opps", kind="opportunity",
            title=o.get("name") or "Opportunity", stage=o.get("stage"), op_types=list(op_types),
            owner=o.get("ownerId"), owner_known=True,
            updated=(_mongo_date(o.get("updatedAt")) or "")[:10] or None,
            ref=f"crm:opportunities/{o.get('_id')}",
        ))
    return out


# ─── Calendar ─────────────────────────────────────────────────────────────────

def _start_of(ev: dict) -> Optional[str]:
    s = ev.get("start") or ev.get("startTime") or ev.get("start_time")
    if isinstance(s, dict):
        return s.get("dateTime") or s.get("date")
    return s


def from_gcal(payload: Any, today: dt.date, tz: Optional[str], org_domains: Iterable[str]) -> list[dict]:
    domains = {d.lower() for d in org_domains}
    events = payload if isinstance(payload, list) else []
    if isinstance(payload, dict):
        for key in ("events", "items", "results", "data"):
            if isinstance(payload.get(key), list):
                events = payload[key]
                break
    out = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        if str(ev.get("status") or "").lower() == "cancelled":
            continue
        attendees = [a for a in (ev.get("attendees") or []) if isinstance(a, dict)]
        me_declined = any(a.get("self") and a.get("responseStatus") == "declined" for a in attendees)
        if me_declined:
            continue
        emails = [str(a.get("email") or "").lower() for a in attendees if not a.get("resource")]
        external = [e for e in emails if e and "@" in e and e.split("@", 1)[1] not in domains]
        start = _start_of(ev)
        end = ev.get("end") or ev.get("endTime")
        end = end.get("dateTime") or end.get("date") if isinstance(end, dict) else end
        all_day = bool(start) and len(str(start)) == 10
        # Meeting notes are referenced by their document id only, never copied in.
        notes = [a for a in (ev.get("attachments") or []) if isinstance(a, dict)
                 and str(a.get("title") or "").lower().startswith("notes by")]
        notes_ref = None
        if notes:
            url = str(notes[-1].get("fileUrl") or notes[-1].get("fileId") or "")
            m = re.search(r"/d/([A-Za-z0-9_-]+)", url)
            notes_ref = f"gdoc:{m.group(1)}" if m else (url or None)
        out.append(_signal(
            id=f"gcal:{ev.get('id') or short_hash(str(ev.get('summary')), str(start))}",
            source="gcal", kind="meeting",
            title=ev.get("summary") or ev.get("title") or "(no title)",
            date=local_date_of(start, tz).isoformat() if local_date_of(start, tz) else None,
            time=None if all_day else local_clock(start, tz),
            attendees=len(emails), external_attendees=len(external), external=bool(external),
            status="all-day" if all_day else None, ref=ev.get("htmlLink"),
            event_id=ev.get("id"), start_at=None if all_day else _utc(start), end_at=None if all_day else _utc(end),
            recurring=bool(ev.get("recurringEventId")), series=ev.get("recurringEventId"), notes_ref=notes_ref,
        ))
    return out


def _utc(ts: Any) -> Optional[str]:
    d = parse_ts(str(ts)) if ts else None
    return d.strftime("%Y-%m-%dT%H:%M:%SZ") if d else None


# ─── Watching: what is addressed to the owner (docs/PA-FRONT-DOOR-SPEC.md section 7) ───────────

SLACK_KINDS = ("mention", "dm", "thread-reply", "channel")
REPO_KINDS = ("review-request", "assigned-pr", "assigned-issue", "failed-check", "repo")


def _watch(source: str, kind: str, where: str, link: Optional[str], author: Optional[str], reason: str,
           at: Optional[str], count: int = 1, title: Optional[str] = None) -> dict:
    """One thing addressed to the owner. It keeps where, a link, who, how many and one line of why.
    It never keeps what was said: the session reads the message again when it needs it."""
    return {"id": f"{source}:{short_hash(kind, where, link or '', at or '')}", "source": source, "kind": kind, "where": where,
            "link": link, "author": author, "count": max(1, int(count or 1)), "reason": reason, "title": title, "at": _utc(at)}


def _rows(payload: Any) -> list[dict]:
    if isinstance(payload, dict):
        for key in ("hits", "items", "results", "messages", "data"):
            if isinstance(payload.get(key), list):
                payload = payload[key]
                break
    return [r for r in payload if isinstance(r, dict)] if isinstance(payload, list) else []


def from_slack(payload: Any) -> list[dict]:
    """Rows the session trimmed from Slack: {kind, channel, author, link, at, count}. Message text, if a
    row still carries any, is dropped here and never stored."""
    out = []
    for r in _rows(payload):
        kind = r.get("kind")
        if kind not in SLACK_KINDS:
            continue
        chan = str(r.get("channel") or r.get("channel_name") or ("a direct message" if kind == "dm" else "Slack")).lstrip("#")
        who = r.get("author") or r.get("user_name") or "someone"
        n = int(r.get("count") or 1)
        reason = {"mention": f"{who} mentioned you in #{chan}", "dm": f"{who} sent you a direct message",
                  "thread-reply": f"{n} repl{'y' if n == 1 else 'ies'} in your thread in #{chan}",
                  "channel": f"{n} new message{'' if n == 1 else 's'} in #{chan}"}[kind]
        out.append(_watch("slack", kind, chan, r.get("link") or r.get("permalink"), who, reason, r.get("at") or r.get("ts"), n))
    return out


def from_repo(payload: Any) -> list[dict]:
    """Rows the session trimmed from GitHub: {kind, repo, number, title, author, link, at, branch}."""
    out = []
    for r in _rows(payload):
        kind = r.get("kind")
        if kind not in REPO_KINDS or not r.get("repo"):
            continue
        repo, num, who = str(r["repo"]), r.get("number"), r.get("author") or "someone"
        ref = f"{repo}#{num}" if num else repo
        reason = {"review-request": f"{who} asked for your review on {ref}", "assigned-pr": f"Pull request {ref} is assigned to you",
                  "assigned-issue": f"Issue {ref} is assigned to you",
                  "failed-check": f"A check failed on your branch {r.get('branch') or ''} in {repo}".replace("  ", " "),
                  "repo": f"New activity in {repo}"}[kind]
        out.append(_watch("repo", kind, repo, r.get("link") or r.get("url"), who, reason, r.get("at") or r.get("updated_at"),
                          r.get("count") or 1, title=(str(r["title"])[:140] if r.get("title") else None)))
    return out


# ─── Intake directory → signals ───────────────────────────────────────────────

def ingest_dir(intake: Path, today: dt.date, tz: Optional[str], org_domains: Iterable[str]) -> tuple[list[dict], list[dict]]:
    """Read every intake file. Returns (signals, report) where report says what each file gave."""
    signals: list[dict] = []
    report: list[dict] = []
    seen: set[str] = set()
    for f in sorted(intake.glob("*.json")):
        source = f.name.split("__", 1)[0].removesuffix(".json")
        entry = {"file": f.name, "source": source, "signals": 0, "error": None}
        try:
            payload = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError) as e:
            entry["error"] = f"unreadable: {e.__class__.__name__}"
            report.append(entry)
            continue
        if source == "ps-today":
            got = from_ps_today(payload, today)
        elif source == "ps-due":
            got = from_ps_due(payload, today)
        elif source == "crm-tasks":
            got = from_crm_tasks(payload, today)
        elif source == "crm-opps":
            got = from_crm_opps(payload, today)
        elif source == "gcal":
            got = from_gcal(payload, today, tz, org_domains)
        else:
            entry["error"] = "unknown source prefix"
            report.append(entry)
            continue
        for s in got:
            if s["id"] in seen:
                continue
            seen.add(s["id"])
            signals.append(s)
            entry["signals"] += 1
        report.append(entry)
    return signals, report
