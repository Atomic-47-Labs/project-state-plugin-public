#!/usr/bin/env python3
"""close — period boundaries and the lead's period close (docs/TIMEKEEPING-SPEC.md §7, W-314).

    python3 close.py periods <project-state> [--on D]                 the period containing D, and the ones before
    python3 close.py plan <project-state> --period START [--today D] [--early]

`plan` never writes. It returns what the lead must see, and what approving writes:

    {"period": {start, end}, "lead", "ready": bool, "refusals": [...],
     "unattested": {person: seconds}, "unassigned_seconds", "attested_seconds",
     "stamp": [entry ids], "adjustments": [entry ids dated before the period],
     "period_file": {"path", "data"}, "worklog_line": {...}, "events_to_approve": [paths]}

Approving (time-close) writes period_file with entity_put, appends worklog_line with log_append at
time/worklog/YYYY-MM.ndjson (the month of the period's end), and marks events_to_approve status: approved.

What a period stamps: every live entry dated on or before its end that no earlier period stamped. An entry dated
before the period's start is a late correction and is listed as an adjustment; a closed period is never reopened.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timecore as tc  # noqa: E402
from backfill import lead_on  # noqa: E402

DAYS = {"weekly": 7, "fortnightly": 14}


def _d(s) -> dt.date:
    return dt.date.fromisoformat(str(s)[:10])


def period_of(prof: dict, on: str) -> tuple[str, str]:
    """[start, end] (inclusive) of the period containing `on`, from the profile's cadence and first start."""
    per = prof.get("period") or {}
    first, cad, day = _d(per.get("first_start")), per.get("cadence", "fortnightly"), _d(on)
    if day < first:
        raise ValueError(f"{on} is before the first period ({first})")
    if cad in DAYS:
        n = (day - first).days // DAYS[cad]
        start = first + dt.timedelta(days=n * DAYS[cad])
        return start.isoformat(), (start + dt.timedelta(days=DAYS[cad] - 1)).isoformat()
    if cad == "monthly":
        months = (day.year - first.year) * 12 + day.month - first.month
        if day.day < first.day:
            months -= 1
        def add(m):
            y, mo = first.year + (first.month - 1 + m) // 12, (first.month - 1 + m) % 12 + 1
            return dt.date(y, mo, min(first.day, 28))
        return add(months).isoformat(), (add(months + 1) - dt.timedelta(days=1)).isoformat()
    raise ValueError(f"unknown cadence {cad!r}")


def periods_until(prof: dict, on: str) -> list[tuple[str, str]]:
    out, cur = [], (prof.get("period") or {}).get("first_start")
    while cur and _d(cur) <= _d(on):
        s, e = period_of(prof, cur)
        out.append((s, e))
        cur = (_d(e) + dt.timedelta(days=1)).isoformat()
    return out


def approved(ps: Path, start: str) -> bool:
    """A period file marked closing (the tick, pending the lead) is not closed; only an approved one is."""
    return (tc.yload(ps / "time" / "periods" / f"{start}.yaml") or {}).get("status") == "approved"


def plan(ps: Path, start: str, today: str, early: bool = False) -> dict:
    prof = tc.profile(ps)
    s, e = period_of(prof, start)
    refusals = []
    if s != start:
        refusals.append(f"{start} is not a period start; the period containing it starts {s}")
    if today <= e and not early:
        refusals.append(f"the period runs to {e}; close it after that, or pass --early")
    lead = lead_on(prof, e)
    lines = tc.worklog(ps)
    stamped = tc.stamped_periods(lines)
    if approved(ps, s):
        refusals.append(f"period {s} is already closed; a correction lands in the next period as an adjustment")
    earlier_open = [p for p, _ in periods_until(prof, s)[:-1] if not approved(ps, p)]
    if earlier_open:
        refusals.append(f"earlier period(s) still open: {', '.join(earlier_open)}; close them first")

    live = [x for x in tc.live_entries(lines) if x["start"][:10] <= e and x["id"] not in stamped]
    stamp = [x["id"] for x in live]
    adjustments = [x["id"] for x in live if x["start"][:10] < s or (x.get("supersedes") in stamped)]
    attested = sum(x["seconds"] for x in live)
    unassigned = sum(x["seconds"] for x in live if x["allocation"]["milestone"] == tc.UNASSIGNED)

    unattested: dict[str, int] = {}
    to_approve = []
    # one person (Solo, W-332): the lead is the project's only person, so the close is one step: their own clean days
    # are attested on the same yes, then the period is approved. Anyone else's time is never attested here.
    staff = [p for p in prof.get("people") or [] if isinstance(p, dict) and p.get("person") and not p.get("external")]
    one_person = len(staff) == 1 and staff[0]["person"] == lead
    own_days: dict[str, bool] = {}
    for ev in tc.events(ps).values():
        d = str(ev.get("start", ""))[:10]
        if not (s <= d <= e):
            continue
        for p in ev.get("participants") or []:
            if p.get("external") or p.get("mode") == "agent" or p.get("attested") or p.get("expired"):
                continue
            unattested[p["person"]] = unattested.get(p["person"], 0) + int(p.get("seconds") or 0)
            if one_person and p["person"] == lead:
                clean = (ev.get("confidence") == "evidenced" and not p.get("needs_hours") and int(p.get("seconds") or 0) > 0
                         and bool(ev.get("allocation")) and all(a.get("milestone") and a.get("milestone") != tc.UNASSIGNED
                                                                for a in ev.get("allocation") or []))
                own_days[d] = own_days.get(d, True) and clean
        if ev.get("status") != "approved" and any(x["event"] == ev["id"] for x in live):
            to_approve.append(ev["_path"])

    totals = {"attested_seconds": attested, "unassigned_seconds": unassigned,
              "unattested_seconds": sum(unattested.values()), "entries": len(stamp), "adjustments": len(adjustments)}
    return {
        "period": {"start": s, "end": e}, "lead": lead, "ready": not refusals, "refusals": refusals,
        "unattested": unattested, "unassigned_seconds": unassigned, "attested_seconds": attested,
        "stamp": stamp, "adjustments": adjustments,
        "period_file": {"path": f"time/periods/{s}.yaml", "data": {
            "id": s, "start": s, "end": e, "status": "approved", "approved_by": lead, "approved_on": today,
            "totals": totals, "reconstructed": any(x.get("source") == "reconstructed" for x in live)}},
        "worklog_line": {"line": "period.closed", "period": s, "end": e, "lead": lead, "at": today,
                         "entries": stamp, "seconds": attested},
        "worklog_path": f"time/worklog/{e[:7]}.ndjson",
        "events_to_approve": sorted(to_approve),
        "one_person": one_person,
        **({"own": {"person": lead, "clean_days": sorted(d for d, c in own_days.items() if c),
                    "days_to_decide": sorted(d for d, c in own_days.items() if not c)}} if one_person else {}),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("periods"); p.add_argument("ps"); p.add_argument("--on")
    c = sub.add_parser("plan"); c.add_argument("ps"); c.add_argument("--period", required=True)
    c.add_argument("--today"); c.add_argument("--early", action="store_true")
    a = ap.parse_args(argv)
    ps = Path(a.ps)
    today = getattr(a, "today", None) or getattr(a, "on", None) or dt.date.today().isoformat()
    if a.cmd == "periods":
        prof = tc.profile(ps)
        rows = [{"start": s, "end": e, "closed": approved(ps, s)} for s, e in periods_until(prof, today)]
        print(json.dumps(rows, indent=1)); return 0
    if (code := tc.refuse_unset(ps)) is not None:
        return code
    print(json.dumps(plan(ps, a.period, today, a.early), indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
