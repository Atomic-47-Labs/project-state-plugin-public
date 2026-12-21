#!/usr/bin/env python3
"""sheet — the Time screen's rows and labels, shared by the project's Time screen (views/build-time-glance.py) and the
portfolio roll-up (orgroll.py, W-339), so the two read the same time to the second.

One row per piece of time to date: each live attested entry, and each draft or agent participation on an event not yet
attested. No evidence, no text beyond event titles.
"""
from __future__ import annotations

from pathlib import Path

import timecore as tc
from close import period_of  # noqa: F401  (re-exported for callers that window the rows)

UN = tc.UNASSIGNED


def _split(total: int, alloc: list[dict]):
    """Seconds divided by allocation share, the last line taking the remainder (as timecore.entries_for does)."""
    alloc = alloc or [{"milestone": UN, "share": 1}]
    given = 0
    for i, a in enumerate(alloc):
        s = total - given if i == len(alloc) - 1 else int(round(total * float(a.get("share", 1))))
        given += s
        yield a, s


def labels(ps: Path, prof: dict) -> dict:
    out = {UN: "Unassigned"}
    for f in (ps / "milestones").glob("*.yaml"):
        d = tc.yload(f) or {}
        out[f.stem] = d.get("title") or f.stem
        if d.get("id"):
            out.setdefault(str(d["id"]), d.get("title") or f.stem)
    for f in (ps / "workloads").glob("W-*.yaml"):
        out[f.stem] = (tc.yload(f) or {}).get("title") or f.stem
    for f in (ps / "people").glob("*.yaml"):
        d = tc.yload(f) or {}
        out.setdefault(d.get("id") or f.stem, d.get("name") or f.stem)
    for p in prof.get("people") or []:
        if p.get("person") and p.get("name"):
            out[p["person"]] = p["name"]
    return out


SHEET_MAX = 5000  # rows sent to the screen; the newest are kept, and the screen says when it was cut


def timesheet(ps: Path, today: str, evs: dict, live: list[dict], lines: list[dict], limit: int | None = SHEET_MAX) -> dict:
    """One row per piece of time to date (W-335), the same time the totals count: each live attested entry, and each
    draft or agent participation on an event not yet attested. Totals of the rows equal the screen's totals. No evidence,
    no text beyond event titles; attested entries are what the invoice pack's appendix already lists."""
    stamped = tc.stamped_periods(lines)
    rows = []
    for x in live:
        d = str(x.get("start") or "")[:10]
        if not d or d > today:
            continue
        a = x.get("allocation") or {}
        ev = evs.get(x.get("event")) or {}
        rows.append({"id": x.get("id"), "date": d, "person": x.get("person") or UN, "role": x.get("role") or UN,
                     "milestone": a.get("milestone") or UN, "work_package": a.get("work_package") or UN,
                     "event": ev.get("title") or x.get("event") or "", "type": x.get("type") or ev.get("type") or UN,
                     "seconds": int(x.get("seconds") or 0), "status": "attested",
                     "billable": x.get("billable"), "refs": [str(r) for r in a.get("refs") or []],
                     "source": x.get("source") or ev.get("source"), "confidence": x.get("confidence") or ev.get("confidence"),
                     "period": stamped.get(x.get("id"))})
    for eid, ev in evs.items():
        d = str(ev.get("start", ""))[:10]
        if not d or d > today:
            continue
        for i, p in enumerate(ev.get("participants") or []):
            if p.get("expired") or (p.get("attested") and p.get("mode") != "agent") or p.get("needs_hours"):
                continue
            for j, (a, s) in enumerate(_split(int(p.get("seconds") or 0), ev.get("allocation"))):
                rows.append({"id": f"{eid}#{i}.{j}", "date": d, "person": p.get("person") or UN, "role": p.get("role") or UN,
                             "milestone": a.get("milestone") or UN, "work_package": a.get("work_package") or UN,
                             "event": ev.get("title") or eid, "type": ev.get("type") or UN, "seconds": s,
                             "status": "agent" if p.get("mode") == "agent" else "draft", "billable": None,
                             "refs": [str(r) for r in a.get("refs") or []], "source": ev.get("source"),
                             "confidence": ev.get("confidence"), "period": None})
    rows.sort(key=lambda r: (r["date"], r["person"], r["id"] or ""), reverse=True)
    lim = len(rows) if limit is None else limit
    return {"rows": rows[:lim], "total_rows": len(rows), "cut": len(rows) > lim}


def windows(evs: dict, today: str, gap: int = tc.WINDOW_GAP, person: str | None = None) -> list[dict]:
    """Each person's working window per day (the stretches they were on this project's work, on and off; drafted by
    draft.py from sessions, agent runs and commits) beside the attended time of the same events. A measure, never
    attested and never billed. The day is the drafted day, which is the person's own calendar day. With `person`, only
    theirs, with the blocks (when they worked); without, every person's totals and no blocks, since hours are shared on
    this screen but the hours of someone's day are theirs."""
    by: dict[tuple[str, str], dict] = {}
    for ev in evs.values():
        d = str((ev.get("drafted") or {}).get("day") or ev.get("start") or "")[:10]
        if not d or d > today:
            continue
        for p in ev.get("participants") or []:
            if p.get("mode") == "agent" or p.get("expired") or (person and p.get("person") != person):
                continue
            c = by.setdefault((d, p.get("person") or UN), {"spans": [], "attended_s": 0, "events": 0})
            c["spans"] += (p.get("window") or {}).get("blocks") or []
            c["attended_s"] += int(p.get("seconds") or 0)
            c["events"] += 1
    out = []
    for (d, who), c in sorted(by.items(), reverse=True):
        w = tc.window(c["spans"], gap)
        row = {"date": d, "person": who, "window_s": w["seconds"], "attended_s": c["attended_s"], "events": c["events"]}
        if person:
            row["blocks"] = w["blocks"]
        out.append(row)
    return out
