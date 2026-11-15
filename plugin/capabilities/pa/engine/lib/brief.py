"""The morning brief: horizon + proposals → sections (docs/03-spec.md section 6) → Markdown and HTML.

Phase 1 is read-only, so 'Prepared for you', 'Started', 'One thing to learn' and
'Automation review' are not shown yet; the page says what phase 1 does not do.
"""
from __future__ import annotations

import datetime as dt
import html
import re
from typing import Optional

from pa_lib import parse_date

SECTION_CAPS = {"start": 1, "meetings": 8, "due_today": 3, "decisions": 3, "week": 6, "risk": 4, "housekeeping": 3}
# When the brief is over its cap, these sections give up items first, in this order.
# Start here, Decisions needed and Housekeeping are never cut. Long-overdue work is the
# least likely to change today, so At risk goes first.
TRIM_ORDER = ("risk", "today", "week")
# Project State's own day counts ("overdue 14d", "1d to due") repeat the When column, sometimes off by one.
_DAYCOUNT = re.compile(r"^(overdue \d+d|\d+d to due)$")

KIND_LABEL = {
    "meeting": "Meeting", "report": "Report", "milestone": "Milestone", "decision": "Decision",
    "crm-task": "CRM task", "objective": "Objective", "item": "Item",
}


def _short(project: Optional[str]) -> str:
    return (project or "").split("/")[-1]


def _when(date: Optional[str], time: Optional[str], today: dt.date) -> str:
    d = parse_date(date)
    if d is None:
        return ""
    days = (d - today).days
    if days == 0:
        day = "Today"
    elif days == 1:
        day = "Tomorrow"
    elif days == -1:
        day = "Yesterday"
    elif days < 0:
        day = f"{-days} days late"
    elif days < 7:
        day = d.strftime("%a")
    else:
        day = d.strftime("%b %-d")
    return f"{day} {time}" if time else day


def _line(s: dict, today: dt.date) -> dict:
    meta = [KIND_LABEL.get(s["kind"], s["kind"].replace("-", " ").capitalize()) + (" starts" if s.get("starts") else "")]
    if s.get("project"):
        meta.append(_short(s["project"]))
    if s.get("ownership") == "unowned":
        meta.append("no owner")
    elif s.get("ownership") == "other" and s.get("owner"):
        meta.append(f"owner {s['owner']}")
    if s["kind"] == "meeting" and s.get("attendees"):
        ext = s.get("external_attendees") or 0
        meta.append(f"{s['attendees']} people" + (f", {ext} external" if ext else ""))
    d = parse_date(s.get("date"))
    late = d is not None and d < today
    return {"title": s["title"], "when": _when(s.get("date"), s.get("time"), today), "meta": " · ".join(meta),
            "why": ", ".join(r for r in (s.get("reasons") or []) if not _DAYCOUNT.match(str(r))
                             and r not in ("unowned", "yours", "today", "tomorrow", "due today")),
            "score": s.get("score"), "late": late,
            "ref": s.get("ref") if str(s.get("ref") or "").startswith("http") else None}


def sections(horizon: dict, proposals: list[dict], profile: dict, intake_report: list[dict]) -> dict:
    today = parse_date(horizon["today"])
    cap_total = int((profile.get("delivery") or {}).get("brief_cap") or 12)
    cands = horizon["candidates"]

    # Meetings are fixed in time and go in Today; the start item is the most important thing to *do*.
    start = [s for s in cands if s["kind"] != "meeting"][:1]
    used = {s["id"] for s in start}

    def pick(pred, cap):
        out = [s for s in cands if s["id"] not in used and pred(s)][:cap]
        used.update(s["id"] for s in out)
        return out

    day = lambda s: parse_date(s.get("date"))
    # CRM tasks more than two weeks overdue are summarised once under Housekeeping instead of listed.
    long_overdue = lambda s: s["kind"] == "crm-task" and (today - day(s)).days > 14

    # Today is the day sheet: every meeting today in time order, then what falls due today.
    meetings = pick(lambda s: s["kind"] == "meeting" and day(s) == today, SECTION_CAPS["meetings"])
    meetings.sort(key=lambda s: s.get("time") or "99:99")
    due_today = pick(lambda s: s["kind"] != "meeting" and day(s) == today, SECTION_CAPS["due_today"])
    today_items = meetings + due_today
    # At risk: my own overdue work first, then overdue items on my projects that someone else owns.
    risk = pick(lambda s: day(s) is not None and day(s) < today and not long_overdue(s), SECTION_CAPS["risk"])
    risk += [s for s in horizon["info"] if day(s) and day(s) < today][:max(SECTION_CAPS["risk"] - len(risk), 0)]
    decisions = horizon["questions"][:SECTION_CAPS["decisions"]]
    week = pick(lambda s: day(s) is not None and day(s) > today, SECTION_CAPS["week"])
    week.sort(key=lambda s: (s["date"], s.get("time") or "99:99"))
    house = proposals[:SECTION_CAPS["housekeeping"]]

    # Enforce the total cap by trimming the most deferrable sections first; what is cut is reported.
    kept = {"start": start, "today": today_items, "decisions": decisions, "week": week, "risk": risk, "housekeeping": house}
    cut = 0
    for name in TRIM_ORDER:
        over = sum(len(v) for v in kept.values()) - cap_total
        if over <= 0:
            break
        n = min(over, len(kept[name]))
        if n:
            kept[name] = kept[name][:len(kept[name]) - n]
            cut += n

    overflow = len([s for s in cands if s["id"] not in used])
    not_done = []
    for r in intake_report:
        if r.get("error"):
            not_done.append(f"Could not read {r['file']}: {r['error']}")
    fed = {r["source"] for r in intake_report if not r.get("error")}
    for src, label in (("gcal", "calendar"), ("ps-today", "Project State"), ("crm-tasks", "CRM tasks")):
        if src not in fed:
            not_done.append(f"No {label} data this morning; anything from it is missing")
    if overflow:
        not_done.append(f"{overflow} lower-ranked item{'s' if overflow != 1 else ''} in the next {profile.get('horizon_days', 10)} days not shown")
    if cut:
        not_done.append(f"{cut} item{'s' if cut != 1 else ''} cut to keep the brief to {cap_total}")
    not_done.append("Phase 1 is read-only: nothing was drafted, sent or changed")

    return {
        "today": horizon["today"],
        "start": [_line(s, today) for s in kept["start"]],
        "today_items": [_line(s, today) for s in kept["today"]],
        "decisions": [_line(s, today) for s in kept["decisions"]],
        "week": [_line(s, today) for s in kept["week"]],
        "risk": [_line(s, today) for s in kept["risk"]],
        "housekeeping": kept["housekeeping"],
        "context": [{"project": _short(c["project"]), "text": c["title"]} for c in horizon.get("context", [])][:6],
        "not_done": not_done,
    }


# ─── Markdown ─────────────────────────────────────────────────────────────────

def to_markdown(sec: dict, profile: dict) -> str:
    name = (profile.get("person") or {}).get("name", "")
    d = parse_date(sec["today"])
    out = [f"# Morning brief — {name}, {d.strftime('%A %B %-d, %Y')}", ""]

    def block(title: str, items: list[dict], empty: str):
        out.append(f"## {title}")
        if not items:
            out.append(f"_{empty}_")
        for i in items:
            when = f"**{i['when']}** — " if i["when"] else ""
            out.append(f"- {when}{i['title']}  \n  {i['meta']}" + (f" · _{i['why']}_" if i["why"] else ""))
        out.append("")

    block("Start here", sec["start"], "Nothing stands out today.")
    block("Today", sec["today_items"], "Nothing else dated today.")
    block("Decisions needed", sec["decisions"], "No ownership questions.")
    block("The week ahead", sec["week"], "Nothing dated in the horizon.")
    block("At risk", sec["risk"], "Nothing overdue on your projects that belongs to someone else.")
    out.append("## Housekeeping")
    if not sec["housekeeping"]:
        out.append("_Nothing to tidy._")
    for p in sec["housekeeping"]:
        out.append(f"- **{p['title']}** — {p['detail']}  \n  Proposed: {p['action']}")
    out.append("")
    if sec["context"]:
        out.append("## What the project digests said")
        for c in sec["context"]:
            out.append(f"- **{c['project']}**: {c['text']}")
        out.append("")
    out.append("## Not done, and why")
    out += [f"- {n}" for n in sec["not_done"]]
    return "\n".join(out) + "\n"


# ─── HTML ─────────────────────────────────────────────────────────────────────

