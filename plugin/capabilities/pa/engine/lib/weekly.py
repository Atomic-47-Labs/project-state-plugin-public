"""The weekly flight log: data → page, checks, and carry-over into the next week.

The page is David's own W46 flight log turned into a template (capability/templates/
weekly-flight-log.html); its data object is the same shape the log already used, so a week
written by hand and a week drafted by the PA render identically.

Data shape (keys the template reads): week, label, title, monday, today, written, headline,
intro, meta, tip, countdown{label,date}, days[5], now{day,h}, threads{key:{name,color}},
meetings[{day,start,end,thread,title}], builds[{day,at,thread,title}], band|null,
items[{lane: win|wip|challenge, th, t, d, w?, due?, dl?, carried?, status?}],
runway[{d,t,away?}], footer.
"""
from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path
from typing import Optional

TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "weekly-flight-log.html"
COLORS = {"ps", "violet", "cyan", "green", "amber", "ventures", "funding", "extra1", "extra2",
          "extra3", "bd", "internal", "community"}
LANES = {"win", "wip", "challenge"}


def iso_week(d: dt.date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def monday_of(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def check(data: dict) -> list[str]:
    """Problems that would make the page wrong or blank. Empty list = fine."""
    errs = []
    for k in ("week", "label", "title", "monday", "today", "headline", "days", "threads", "items", "runway", "footer"):
        if k not in data:
            errs.append(f"missing {k}")
    if errs:
        return errs
    if len(data["days"]) != 5:
        errs.append("days must list Monday to Friday")
    threads = data["threads"]
    for k, v in threads.items():
        if v.get("color") not in COLORS:
            errs.append(f"thread {k}: unknown colour {v.get('color')!r}")
    for i, it in enumerate(data["items"]):
        if it.get("lane") not in LANES:
            errs.append(f"item {i}: lane must be win, wip or challenge")
        if it.get("th") not in threads:
            errs.append(f"item {i} ({it.get('t', '')[:30]}): unknown thread {it.get('th')!r}")
        if it.get("lane") == "wip" and not it.get("due"):
            errs.append(f"item {i} ({it.get('t', '')[:30]}): work in progress needs a due date")
    for i, m in enumerate(data.get("meetings") or []):
        if m.get("thread") not in threads:
            errs.append(f"meeting {i}: unknown thread {m.get('thread')!r}")
        if not (0 <= int(m.get("day", -1)) <= 4):
            errs.append(f"meeting {i}: day must be 0 to 4")
    for i, b in enumerate(data.get("builds") or []):
        if b.get("thread") not in threads:
            errs.append(f"build {i}: unknown thread {b.get('thread')!r}")
    return errs


def render(data: dict) -> str:
    errs = check(data)
    if errs:
        raise ValueError("flight log data has problems:\n  " + "\n  ".join(errs))
    tpl = TEMPLATE.read_text()
    # Every fill lands in element text, never in an attribute, so quotes need no escaping.
    e = lambda s: html.escape(str(s or ""), quote=False)
    away = ' class="away"'
    runway = "\n".join(
        f'      <div{away if r.get("away") else ""}><span class="d">{e(r["d"])}</span><span class="t">{e(r["t"])}</span></div>'
        for r in data["runway"])
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    fills = {
        "{{TITLE}}": e(data["title"]), "{{ORG}}": e(data.get("org") or "Atomic47 · CIO log"),
        "{{LABEL}}": e(data["label"]), "{{META}}": e(data.get("meta")), "{{HEADLINE}}": e(data["headline"]),
        "{{INTRO}}": e(data.get("intro")), "{{TIP}}": e(data.get("tip") or "Hover a block to read it."),
        "{{COUNTDOWN_LABEL}}": e((data.get("countdown") or {}).get("label") or "days to go"),
        "{{RUNWAY}}": runway, "{{FOOTER}}": e(data["footer"]), "{{DATA}}": blob,
    }
    for k, v in fills.items():
        tpl = tpl.replace(k, v)
    return tpl


def carry(prev: dict, done_titles: Optional[set] = None, today: Optional[dt.date] = None) -> dict:
    """Start next week's data from last week's: unfinished work carries over, wins and meetings
    start empty, runway entries that are still ahead are kept."""
    done_titles = done_titles or set()
    last_monday = dt.date.fromisoformat(prev["monday"])
    monday = last_monday + dt.timedelta(days=7)
    today = today or monday
    y, w, _ = monday.isocalendar()
    days = [(monday + dt.timedelta(days=i)).strftime("%a %-d").upper() for i in range(5)]
    items = []
    for it in prev["items"]:
        if it["lane"] == "wip" and it["t"] not in done_titles:
            items.append(dict(it, carried=True))
        elif it["lane"] == "challenge":
            items.append(dict(it, carried=True))

    def still_ahead(r: dict) -> bool:
        """Runway dates are written like "Fri 13 Nov" or "Dec 7 → Jan 3". Keep an entry when its
        (first) date is on or after the new Monday; keep it too when the date cannot be read."""
        when = _first_date(r["d"], monday.year)
        if when is None:
            return True
        if when < last_monday - dt.timedelta(days=60):
            when = when.replace(year=when.year + 1)     # "Jan 3" written in November
        return when >= monday or bool(r.get("away"))

    return {
        "week": f"{y}-W{w:02d}", "label": f"W{w}", "title": f"Week {w} Flight Log",
        "monday": monday.isoformat(), "today": today.isoformat(), "written": None,
        "headline": "", "intro": f"Covers everything since the W{w - 1} log.",
        "meta": f"MON {monday.day} {monday.strftime('%b').upper()} → FRI {(monday + dt.timedelta(days=4)).day} "
                f"{(monday + dt.timedelta(days=4)).strftime('%b').upper()} {monday.year}",
        "tip": "Hover a block to read it.", "countdown": prev.get("countdown"), "days": days,
        "now": {"day": min(max((today - monday).days, 0), 4), "h": 7.75},
        "threads": prev["threads"], "meetings": [], "band": None, "builds": [], "items": items,
        "runway": [r for r in prev["runway"] if still_ahead(r)], "footer": "",
        "org": prev.get("org"),
    }


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _first_date(text: str, year: int) -> Optional[dt.date]:
    import re
    # "Fri 13 Nov" must read as 13 Nov, not month "Fri": take the first pair whose word is a month.
    for m in re.finditer(r"(?=(\d{1,2})\s+([A-Za-z]{3})|([A-Za-z]{3})\s+(\d{1,2}))", text):
        day, mon = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        mi = _MONTHS.get(mon.lower())
        if mi:
            try:
                return dt.date(year, mi, int(day))
            except ValueError:
                return None
    return None


def summary(data: dict) -> dict:
    """The numbers and short lists the Weekly figure shows."""
    items = data.get("items") or []
    today = dt.date.fromisoformat(data["today"])
    wips = sorted([i for i in items if i["lane"] == "wip"], key=lambda i: i.get("due") or "9999")

    def sev(i):
        d = dt.date.fromisoformat(i["due"]) if i.get("due") else None
        if d is None:
            return "watch"
        return "critical" if d < today else "at-risk" if d == today else "watch"

    cd = data.get("countdown") or {}
    days_to = (dt.date.fromisoformat(cd["date"]) - today).days if cd.get("date") else None
    return {
        "meetings": len(data.get("meetings") or []), "builds": len(data.get("builds") or []),
        "wins": [i for i in items if i["lane"] == "win"],
        "wips": [dict(i, sev=sev(i)) for i in wips],
        "challenges": [i for i in items if i["lane"] == "challenge"],
        "carried": sum(1 for i in wips if i.get("carried")),
        "countdown": {"label": cd.get("label"), "days": days_to},
    }
