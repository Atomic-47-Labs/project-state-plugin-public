#!/usr/bin/env python3
"""lead — what the time lead sees: coverage and burn (docs/TIMEKEEPING-SPEC.md §8, "The time lead"; W-322).

    python3 lead.py coverage <project-state> [--today D] [--weeks 4]
    python3 lead.py burn <project-state> [--today D]

Coverage is per person and week, as counts and ages only: days drafted, days attested, unassigned items, the age of
the oldest open draft row, and each lane's age (days since that person's newest row from it), fresh or stale. It is
read from the shared record (drafts and events) and never from anyone's evidence: the lead sees no apps, pages, titles,
messages or counts of messages.

Burn is hours and fees against the budget, to date, with the same rounding and rates as the invoice pack (report.py),
a forecast and the markers crossed. The forecast is hours to date plus the trailing ten-working-day rate carried to
the milestone's planned end, per billable milestone and for the project to its last billable milestone's end.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timecore as tc  # noqa: E402
from close import periods_until  # noqa: E402
from report import invoiced, period_entries  # noqa: E402

TRAILING = 10        # working days in the forecast's rate
STALE_DAYS = 3       # a lane quiet longer than this many working days is stale


def _d(s) -> dt.date:
    return dt.date.fromisoformat(str(s)[:10])


def working_days(a: dt.date, b: dt.date) -> int:
    """Working days in (a, b]: Monday to Friday."""
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        n += d.weekday() < 5
    return n


def back_working(today: dt.date, n: int) -> dt.date:
    """The day n working days before today (today counted as the first)."""
    d, left = today, n
    while True:
        if d.weekday() < 5:
            left -= 1
            if left == 0:
                return d
        d -= dt.timedelta(days=1)


def _week(day: str) -> str:
    y, w, _ = _d(day).isocalendar()
    return f"{y}-W{w:02d}"


# evidence pointer schemes that differ from the lane that captured them: one source, one name, one age
SCHEME_LANE = {"cal": "calendar", "meet": "meetings", "mail": "gmail", "web": "browser"}


def _lane(pointer: str) -> str:
    s = str(pointer).split(":", 1)[0]
    return SCHEME_LANE.get(s, s)


# ── coverage ────────────────────────────────────────────────────────────────────────────────────────
def coverage(ps: Path, today: str, weeks: int = 4) -> dict:
    prof = tc.profile(ps)
    stale = int((prof.get("coverage") or {}).get("stale_days") or STALE_DAYS)
    t = _d(today)
    start = (t - dt.timedelta(days=t.weekday()) - dt.timedelta(weeks=weeks - 1)).isoformat()
    people = {p["person"] for p in prof.get("people") or [] if p.get("person")}
    cells: dict[tuple, dict] = defaultdict(lambda: {"drafted_days": set(), "attested_days": set(), "unassigned": 0})
    oldest: dict[str, str] = {}
    lane_seen: dict[str, dict[str, str]] = defaultdict(dict)

    def seen(person, lane, day):
        if lane and (lane not in lane_seen[person] or day > lane_seen[person][lane]):
            lane_seen[person][lane] = day

    for f in sorted((ps / "time" / "drafts").glob("*/*.yaml")):
        d = tc.yload(f) or {}
        person, day = d.get("person") or f.parent.name, str(d.get("date") or f.stem)[:10]
        people.add(person)
        for r in d.get("rows") or []:
            seen(person, r.get("lane"), day)
        open_rows = [r for r in d.get("rows") or [] if r.get("state", "open") == "open"]
        if day >= start and open_rows:
            c = cells[(person, _week(day))]
            c["drafted_days"].add(day)
            c["unassigned"] += sum(1 for r in open_rows if not r.get("milestone"))
        for r in open_rows:
            since = str(r.get("drafted_on") or day)[:10]
            if person not in oldest or since < oldest[person]:
                oldest[person] = since
    for ev in tc.events(ps).values():
        day = str(ev.get("start", ""))[:10]
        for p in ev.get("participants") or []:
            if p.get("mode") == "agent" or not p.get("person"):
                continue
            people.add(p["person"])
            for ptr in ev.get("evidence") or []:
                seen(p["person"], _lane(ptr), day)
    for x in tc.live_entries(tc.worklog(ps)):
        day = x["start"][:10]
        if day >= start:
            c = cells[(x["person"], _week(day))]
            c["attested_days"].add(day)
            c["unassigned"] += (x.get("allocation") or {}).get("milestone") == tc.UNASSIGNED
    weeks_list = sorted({_week((t - dt.timedelta(weeks=i)).isoformat()) for i in range(weeks)})
    rows = []
    for person in sorted(people):
        lanes = {lane: {"age_days": (t - _d(day)).days, "fresh": working_days(_d(day), t) <= stale}
                 for lane, day in sorted(lane_seen[person].items())}
        rows.append({
            "person": person,
            "weeks": [{"week": w, "drafted_days": len(cells[(person, w)]["drafted_days"]),
                       "attested_days": len(cells[(person, w)]["attested_days"]),
                       "unassigned": cells[(person, w)]["unassigned"]} for w in weeks_list],
            "oldest_open_days": (t - _d(oldest[person])).days if person in oldest else None,
            "lanes": lanes,
            "stale_lanes": sum(1 for v in lanes.values() if not v["fresh"]),
        })
    return {"today": today, "weeks": weeks_list, "stale_after_working_days": stale, "people": rows}


# ── burn ────────────────────────────────────────────────────────────────────────────────────────────
def _to_date(ps: Path, prof: dict, today: str) -> list[dict]:
    """Every entry the invoice pack counts up to today: each period's own, closed or live, as report.numbers does."""
    out = []
    for s, _ in periods_until(prof, today):
        es, _, _ = period_entries(ps, s)
        out += [x for x in es if x["start"][:10] <= today]
    return out


def burn(ps: Path, today: str) -> dict:
    prof = tc.profile(ps)
    t = _d(today)
    budget = prof.get("budget") or {}
    entries = _to_date(ps, prof, today)
    inv = invoiced(entries, prof)
    since = back_working(t, TRAILING).isoformat()
    ends = {}
    for f in (ps / "milestones").glob("*.yaml"):
        d = tc.yload(f) or {}
        if d.get("planned_end"):
            ends[f.stem] = str(d["planned_end"])[:10]
            if d.get("id"):
                ends.setdefault(str(d["id"]), str(d["planned_end"])[:10])

    def line(rows: list[dict], end: str | None) -> dict:
        hours = round(sum(r["hours"] for r in rows), 2)
        fee = round(sum(r["fee"] or 0 for r in rows), 2) if any(r["fee"] is not None for r in rows) else None
        recent = sum(r["hours"] for r in rows if r["day"] >= since)
        rate = recent / TRAILING
        left = working_days(t, _d(end)) if end and _d(end) > t else 0
        f_hours = round(hours + rate * left, 2)
        return {"hours": hours, "fee": fee, "rate_per_working_day": round(rate, 2), "end": end, "working_days_left": left,
                "forecast_hours": f_hours}

    milestones = defaultdict(list)
    for r in inv:
        milestones[r["milestone"]].append(r)
    per_ms = {ms: line(rs, ends.get(ms)) for ms, rs in sorted(milestones.items())}
    billable_ends = [ends[m] for m in ends if tc.billable_for(prof, m)]
    total = line(inv, max(billable_ends) if billable_ends else None)
    rate = budget.get("rate")
    b_hours = budget.get("hours")
    b_fees = budget.get("fees") if budget.get("fees") is not None else (round(float(b_hours) * float(rate), 2) if b_hours and rate else None)
    if b_hours:
        total["budget_hours"] = float(b_hours)
        total["used_share"] = round(total["hours"] / float(b_hours), 3)
        total["forecast_share"] = round(total["forecast_hours"] / float(b_hours), 3)
    if b_fees is not None:
        total["budget_fees"] = float(b_fees)
    markers = sorted(budget.get("markers") or [], key=lambda m: float(m.get("hours", 0)))
    crossed = [m for m in markers if total["hours"] >= float(m.get("hours", 1e12))]
    ahead = [m for m in markers if total["hours"] < float(m.get("hours", 1e12)) <= total["forecast_hours"]]
    return {"today": today, "currency": budget.get("currency"), "trailing_working_days": TRAILING, "since": since,
            "total": total, "milestones": per_ms, "markers_crossed": crossed, "markers_forecast": ahead,
            "next_marker": next((m for m in markers if total["hours"] < float(m.get("hours", 1e12))), None)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["coverage", "burn"])
    ap.add_argument("ps")
    ap.add_argument("--today", default=dt.date.today().isoformat())
    ap.add_argument("--weeks", type=int, default=4)
    a = ap.parse_args(argv)
    ps = Path(a.ps)
    out = coverage(ps, a.today, a.weeks) if a.cmd == "coverage" else burn(ps, a.today)
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
