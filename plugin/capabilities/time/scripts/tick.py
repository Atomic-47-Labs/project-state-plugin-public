#!/usr/bin/env python3
"""tick — what the time capability does each morning (docs/TIMEKEEPING-SPEC.md §4 Tick, §7; W-317).

    python3 tick.py plan <project-state> --today D

Plans, never writes. Returns:

    {"briefing": [lines for project-orchestrator's morning briefing],
     "people": {person: {"unattested_days": [...], "unattested_seconds", "unassigned_seconds", "clean_days": [...]}},
     "offers": [{person, day, seconds, text}]           one-reply attestation for a clean day (the person replies)
     "expire": {"drafts": [{path, data}], "events": [{path, data}], "count"}   drafts unattested 7 days: closed, never written
     "closing": {path, data} | null                     a period that has ended: marked closing, pending the lead
     "alerts": [{hours, action, text}]                  budget markers crossed since the last alert
     "state": {...}                                     the new state/time.json values to patch
     "log": [{event, fields}]}

Nothing here attests, approves or sends. An offer is answered by the person in their own Claude (time-attest, one
action for a clean day); the close is approved only by the lead (time-close); an alert drafts, never sends.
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
from backfill import lead_on  # noqa: E402
from close import period_of, plan as close_plan  # noqa: E402
from report import invoiced  # noqa: E402

EXPIRE_DAYS = 7


def _d(s) -> dt.date:
    return dt.date.fromisoformat(str(s)[:10])


def plan(ps: Path, today: str) -> dict:
    prof = tc.profile(ps)
    state = tc.yload(ps / "state" / "time.json") or {}
    cutoff = (_d(today) - dt.timedelta(days=EXPIRE_DAYS)).isoformat()
    people: dict[str, dict] = defaultdict(lambda: {"unattested_days": set(), "unattested_seconds": 0,
                                                   "unassigned_seconds": 0, "clean_days": []})
    expire_events, expire_drafts = [], []
    n_expired = 0

    # unattested participation, from the events (what close and the reports read). The 7 days run from when an
    # item was drafted (drafted_on), so a backfill of October is not expired the morning after it is drafted.
    def stale(*stamps):
        return next((str(s)[:10] for s in stamps if s), today) < cutoff
    for ev in tc.events(ps).values():
        day = str(ev.get("start", ""))[:10]
        if not day or day >= today:
            continue
        changed = False
        parts = []
        for p in ev.get("participants") or []:
            q = dict(p)
            if not (q.get("external") or q.get("mode") == "agent" or q.get("attested") or q.get("expired")):
                if stale(q.get("drafted_on"), ev.get("drafted_on")):
                    q["expired"] = True  # closed and reported, never written as an entry
                    changed = True
                    n_expired += 1
                else:
                    row = people[q["person"]]
                    row["unattested_days"].add(day)
                    row["unattested_seconds"] += int(q.get("seconds") or 0)
            parts.append(q)
        if changed:
            data = {k: v for k, v in ev.items() if k != "_path"} | {"participants": parts}
            expire_events.append({"path": ev["_path"], "data": data})

    # each person's own draft rows: clean days get a one-reply offer; old open rows expire
    offers = []
    all_events = tc.events(ps)
    for f in sorted((ps / "time" / "drafts").glob("*/*.yaml")):
        person, day = f.parent.name, f.stem
        doc = tc.yload(f) or {}
        rows = doc.get("rows") or []
        open_rows = [r for r in rows if r.get("state", "open") == "open"]
        if not open_rows or day >= today:
            continue
        old = [r for r in open_rows if stale(r.get("drafted_on"))]
        if old:
            gone = {id(r) for r in old}
            doc = dict(doc, rows=[dict(r, state="expired") if id(r) in gone else r for r in rows])
            n_expired += len(old)
            expire_drafts.append({"path": f"time/drafts/{person}/{day}.yaml", "data": doc})
            open_rows = [r for r in open_rows if id(r) not in gone]
            if not open_rows:
                continue
        people[person]["unattested_days"].add(day)
        # clean is judged on the day's events, which is what `attest <day>` attests (time_attest, time-attest): every
        # open row merged into an event, and every one of the person's unattested rows on those events evidenced, on a
        # milestone and with hours. A row not merged yet, or merged into an event the attendees disagree on, is not clean
        on_day = [ev for ev in all_events.values() if str(ev.get("start", ""))[:10] == day]
        merged_keys = {k for ev in on_day for k in ((ev.get("drafted") or {}).get("keys") or [])}
        mine = [(ev, p) for ev in on_day for p in ev.get("participants") or []
                if p.get("person") == person and p.get("mode") != "agent" and not p.get("attested") and not p.get("expired")]
        clean = bool(mine) and all(r.get("key") in merged_keys for r in open_rows) and all(
            ev.get("confidence") == "evidenced" and not p.get("needs_hours") and int(p.get("seconds") or 0) > 0
            and (ev.get("allocation") or []) and all(a.get("milestone") and a.get("milestone") != tc.UNASSIGNED
                                                     for a in ev.get("allocation") or [])
            for ev, p in mine)
        if clean:
            secs = sum(int(p.get("seconds") or 0) for _, p in mine)
            open_rows = [p for _, p in mine]
            people[person]["clean_days"].append(day)
            offers.append({"person": person, "day": day, "seconds": secs, "text": (
                f"Your {day} is clean: {tc.hhmm(secs)} across {len(open_rows)} item(s), every one on a milestone "
                f"from the record. Reply `attest {day}` to approve it as drafted, or run /time attest {day} to change it.")})

    # unassigned attested time in the current period
    try:
        ps_start, ps_end = period_of(prof, today)
    except (ValueError, TypeError):
        ps_start = ps_end = None
    live = tc.live_entries(tc.worklog(ps))
    if ps_start:
        for x in live:
            if ps_start <= x["start"][:10] <= ps_end and x["allocation"]["milestone"] == tc.UNASSIGNED:
                people[x["person"]]["unassigned_seconds"] += int(x["seconds"])

    # a period that has ended and is not approved: mark it closing, pending the lead
    closing = None
    log = []
    if ps_start:
        prev_end = (_d(ps_start) - dt.timedelta(days=1)).isoformat()
        try:
            p_start, p_end = period_of(prof, prev_end)
        except ValueError:
            p_start = None
        if p_start:
            pf = ps / "time" / "periods" / f"{p_start}.yaml"
            have = tc.yload(pf) or {}
            if have.get("status") != "approved" and have.get("status") != "closing":
                cp = close_plan(ps, p_start, today)
                closing = {"path": f"time/periods/{p_start}.yaml", "data": {
                    "id": p_start, "start": p_start, "end": p_end, "status": "closing", "lead": cp["lead"],
                    "since": today, "preview": {"attested_seconds": cp["attested_seconds"],
                                                "unassigned_seconds": cp["unassigned_seconds"],
                                                "unattested_seconds": sum(cp["unattested"].values()),
                                                "entries": len(cp["stamp"])}}}
                log.append({"event": "time.period.closing", "fields": {"period": p_start, "lead": cp["lead"]}})

    # budget markers on invoiced hours to date, each alerted once
    to_date = sum(r["hours"] for r in invoiced([x for x in live if x["start"][:10] <= today], prof))
    done = {float(h) for h in state.get("alerted_markers") or []}
    alerts = []
    for m in (prof.get("budget") or {}).get("markers") or []:
        h = float(m.get("hours", 0))
        if h and to_date >= h and h not in done:
            alerts.append({"hours": h, "action": m.get("action", "alert_lead"),
                           "text": f"Invoiced hours to date are {to_date:.2f}, past the {h:g} h marker. "
                                   f"Draft for the lead ({lead_on(prof, today)}); nothing is sent."})
            log.append({"event": "time.budget.marker", "fields": {"hours": h, "to_date": round(to_date, 2)}})

    if expire_events or expire_drafts:
        log.append({"event": "time.draft.expired", "fields": {"count": n_expired, "before": cutoff}})

    briefing = []
    for person, row in sorted(people.items()):
        if row["unattested_days"] or row["unassigned_seconds"]:
            briefing.append(f"{person}: {len(row['unattested_days'])} day(s) to attest ({tc.hhmm(row['unattested_seconds'])})"
                            + (f", {len(row['clean_days'])} clean" if row["clean_days"] else "")
                            + (f"; {tc.hhmm(row['unassigned_seconds'])} unassigned this period" if row["unassigned_seconds"] else ""))
    if closing:
        pv = closing["data"]["preview"]
        briefing.append(f"Period {closing['data']['start']}–{closing['data']['end']} has ended: {tc.hhmm(pv['unattested_seconds'])} "
                        f"unattested, {tc.hhmm(pv['unassigned_seconds'])} unassigned. Waiting for {closing['data']['lead']} to close it.")
    briefing += [a["text"] for a in alerts]
    if n_expired:
        briefing.append(f"{n_expired} drafted item(s) older than {EXPIRE_DAYS} days were closed unattested; none was written.")

    return {
        "briefing": briefing,
        "people": {p: dict(r, unattested_days=sorted(r["unattested_days"])) for p, r in sorted(people.items())},
        "offers": offers,
        "expire": {"drafts": expire_drafts, "events": expire_events, "count": n_expired},
        "closing": closing, "alerts": alerts,
        "state": {"last_tick": today, "alerted_markers": sorted(done | {a["hours"] for a in alerts})},
        "log": log,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("ps"); p.add_argument("--today")
    a = ap.parse_args(argv)
    print(json.dumps(plan(Path(a.ps), a.today or dt.date.today().isoformat()), indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
