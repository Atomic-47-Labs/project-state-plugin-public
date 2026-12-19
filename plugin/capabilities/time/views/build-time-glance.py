#!/usr/bin/env python3
"""build-time-glance — the Time screen's model (docs/TIMEKEEPING-SPEC.md §8; W-321).

    python3 build-time-glance.py <project-state> [--as-of D] [--viewer-email E] --json data.json [--out page.html]

Hours by milestone, work package, person, role and event type, for the current period and to date. Every row and total
shows attested time beside draft time (participations not yet attested), agent time apart, and its unassigned share.
Model cost comes from the one cost store (logs/costs.ndjson, source: session; W-320), on metered keys only. A work
package shows who worked on it, in which roles, for how long and what it produced.

My time is the viewer's own and nobody else's: their draft days, what needs a decision, and their open events. With no
viewer, or one the project does not know, it is left out. The time lead named for today also gets coverage and burn
(lead.py, W-322): counts and ages per person and week, and hours and fees against budget with a forecast. There is no per-person activity measure anywhere: hours only,
never counts of commits, prompts or messages.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import timecore as tc  # noqa: E402
from close import period_of  # noqa: E402
from costjoin import costs as cost_lines  # noqa: E402
from prblock import _person  # noqa: E402
from backfill import lead_on  # noqa: E402
import lead as ld  # noqa: E402

DIMS = ("milestone", "work_package", "person", "role", "type")
UN = tc.UNASSIGNED


def _zero() -> dict:
    return {"attested_s": 0, "draft_s": 0, "agent_s": 0, "unassigned_s": 0, "needs_hours": 0,
            "tokens": 0, "cost": 0.0, "metered": False}


def _keys(alloc: dict, person: str | None, role: str | None, typ: str | None) -> dict:
    return {"milestone": alloc.get("milestone") or UN, "work_package": alloc.get("work_package") or UN,
            "person": person or UN, "role": role or UN, "type": typ or UN}


def _split(total: int, alloc: list[dict]):
    """Seconds divided by allocation share, the last line taking the remainder (as timecore.entries_for does)."""
    alloc = alloc or [{"milestone": UN, "share": 1}]
    given = 0
    for i, a in enumerate(alloc):
        s = total - given if i == len(alloc) - 1 else int(round(total * float(a.get("share", 1))))
        given += s
        yield a, s


def window(ps: Path, lo: str | None, hi: str | None, evs: dict, live: list[dict], costs: list[dict]) -> dict:
    inside = lambda d: (not lo or d >= lo) and (not hi or d <= hi)  # noqa: E731
    tot, rows = _zero(), {d: defaultdict(_zero) for d in DIMS}
    wps: dict[str, dict] = defaultdict(lambda: {"people": defaultdict(lambda: {"roles": set(), **_zero()}),
                                                 "outputs": set(), "events": set(), **_zero()})

    def add(keys: dict, field: str, v, ev_id: str | None = None):
        for t in [tot, *(rows[d][keys[d]] for d in DIMS)]:
            t[field] += v
            if field in ("attested_s", "draft_s") and keys["milestone"] == UN:
                t["unassigned_s"] += v
        w = wps[keys["work_package"]]
        w[field] += v
        if field in ("attested_s", "draft_s") and keys["milestone"] == UN:
            w["unassigned_s"] += v
        if keys["person"] != UN and field != "tokens" and field != "cost":
            p = w["people"][keys["person"]]
            p[field] += v
            if keys["role"] != UN:
                p["roles"].add(keys["role"])
        if ev_id:
            w["events"].add(ev_id)
            w["outputs"].update(map(str, (evs.get(ev_id) or {}).get("outputs") or []))

    for x in live:  # attested: the worklog, netted
        if not inside(x["start"][:10]):
            continue
        add(_keys(x.get("allocation") or {}, x.get("person"), x.get("role"), x.get("type")), "attested_s", int(x["seconds"]), x.get("event"))
    for eid, ev in evs.items():  # draft and agent time: on the event, not yet attested
        if not inside(str(ev.get("start", ""))[:10]):
            continue
        for p in ev.get("participants") or []:
            if p.get("expired") or (p.get("attested") and p.get("mode") != "agent"):
                continue
            field = "agent_s" if p.get("mode") == "agent" else "draft_s"
            if field == "draft_s" and p.get("needs_hours"):
                for a, _ in _split(0, ev.get("allocation")):
                    add(_keys(a, p.get("person"), p.get("role"), ev.get("type")), "needs_hours", 1, eid)
                    break
                continue
            for a, s in _split(int(p.get("seconds") or 0), ev.get("allocation")):
                add(_keys(a, p.get("person"), p.get("role"), ev.get("type")), field, s, eid)
    seen = set()
    for c in costs:  # model cost: the one cost store
        if c.get("source") != "session" or c.get("id") in seen or c.get("event") not in evs:
            continue
        seen.add(c.get("id"))
        ev = evs[c["event"]]
        if not inside(str(ev.get("start", ""))[:10]):
            continue
        role = next((p.get("role") for p in ev.get("participants") or [] if p.get("person") == c.get("person")), None)
        alloc = ev.get("allocation") or [{"milestone": UN, "share": 1}]
        priced = c.get("cost_usd") is not None and c.get("metered") is not False
        for a in alloc:
            k, share = _keys(a, c.get("person"), role, ev.get("type")), float(a.get("share", 1))
            add(k, "tokens", int(round(int(c.get("total_tokens") or 0) * share)))
            if priced:
                add(k, "cost", float(c["cost_usd"]) * share)
                for t in [tot, *(rows[d][k[d]] for d in DIMS), wps[k["work_package"]]]:
                    t["metered"] = True

    def tidy(t: dict) -> dict:
        out = {k: v for k, v in t.items() if k not in ("people", "outputs", "events", "roles")}
        out["cost"] = round(out["cost"], 2) if out["metered"] else None
        out["hours"] = round((out["attested_s"] + out["draft_s"]) / 3600, 2)
        return out

    return {
        "from": lo, "to": hi, "totals": tidy(tot),
        "by": {d: sorted(({"key": k, **tidy(v)} for k, v in rows[d].items()),
                         key=lambda r: (r["key"] == UN, -(r["attested_s"] + r["draft_s"] + r["agent_s"]), str(r["key"])))
               for d in DIMS},
        "work_packages": {
            k: {**tidy(w), "outputs": sorted(w["outputs"]), "events": len(w["events"]),
                "people": sorted(({"person": p, "roles": sorted(v["roles"]), **{f: v[f] for f in ("attested_s", "draft_s", "agent_s", "needs_hours")}}
                                  for p, v in w["people"].items()), key=lambda r: -(r["attested_s"] + r["draft_s"]))}
            for k, w in wps.items()},
    }


def my_time(ps: Path, viewer: str, evs: dict, live: list[dict], today: str) -> dict:
    days = []
    for f in sorted((ps / "time" / "drafts" / viewer).glob("*.yaml")):
        d = tc.yload(f) or {}
        open_rows = [r for r in d.get("rows") or [] if r.get("state", "open") == "open"]
        if not open_rows:
            continue
        days.append({"date": d.get("date") or f.stem, "rows": len(open_rows),
                     "seconds": sum(int(r.get("seconds") or 0) for r in open_rows),
                     "needs_decision": sum(1 for r in open_rows if r.get("confidence") != "evidenced" or not r.get("milestone")),
                     "path": str(f.relative_to(ps))})
    mine = [x for x in live if x.get("person") == viewer]
    attested = defaultdict(int)
    for x in mine:
        attested[x["start"][:10]] += int(x["seconds"])
    open_events = []
    for eid, ev in sorted(evs.items()):
        p = next((p for p in ev.get("participants") or [] if p.get("person") == viewer and p.get("mode") != "agent"), None)
        if p and not p.get("attested") and not p.get("expired"):
            open_events.append({"id": eid, "title": ev.get("title") or eid, "type": ev.get("type"), "start": ev.get("start"),
                                "seconds": int(p.get("seconds") or 0), "needs_hours": bool(p.get("needs_hours")),
                                "path": ev.get("_path")})
    return {"person": viewer, "drafted_days": days, "needs_decision": sum(d["needs_decision"] for d in days),
            "attested_days": [{"date": k, "seconds": v} for k, v in sorted(attested.items(), reverse=True)[:14]],
            "open_events": open_events}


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


def lead_views(ps: Path, today: str) -> dict:
    """Coverage and burn for the lead. A fault in either is reported in its place, never the whole screen's failure."""
    out = {}
    for k, fn in (("coverage", ld.coverage), ("burn", ld.burn)):
        try:
            out[k] = fn(ps, today)
        except Exception as e:  # noqa: BLE001 — a malformed profile must not take My time and the totals down with it
            out[k] = {"error": f"{e.__class__.__name__}: {e}"}
    return out


SHEET_MAX = 5000  # rows sent to the screen; the newest are kept, and the screen says when it was cut


def timesheet(ps: Path, today: str, evs: dict, live: list[dict], lines: list[dict]) -> dict:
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
    return {"rows": rows[:SHEET_MAX], "total_rows": len(rows), "cut": len(rows) > SHEET_MAX}


# The two daily jobs (W-329) and what a person is told while one is off (W-334). The server adds who runs them on its
# side (the cloud scheduler, or the Desktop tick), each job's last run, and whether an org admin is looking.
JOBS = (
    ("time-nightly-draft", "Nightly draft", "joins yesterday's rows from everyone into draft events to attest",
     "Nobody's rows are joined into events overnight, so there are no new drafts to attest.",
     "Run '/time draft merge' for yesterday each morning"),
    ("time-morning-tick", "Morning tick", "closes stale drafts, marks an ended period closing and offers one-reply attestation of clean days",
     "Stale drafts stay open, an ended period is not marked closing, and nobody is offered a one-reply attestation.",
     "The time lead runs '/time tick' each morning"),
)


def automation(ps: Path, prof: dict, today: str, viewer: str | None) -> dict:
    """Each daily job's state in reporting-matrix.yaml (a missing entry is off), what is not happening while it is off,
    what to do by hand meanwhile, and who can switch it: the time lead named for today (the server adds org admins)."""
    matrix = tc.yload(ps / "reporting-matrix.yaml") or {}
    entries = {str(e.get("id")): e for e in (matrix.get("entries") or []) if isinstance(e, dict)}
    lead = lead_on(prof, today)
    jobs = []
    for jid, label, does, missing, by_hand in JOBS:
        e = entries.get(jid)
        on = bool(e) and e.get("enabled") is not False
        jobs.append({"id": jid, "label": label, "does": does, "at": (e or {}).get("at") or ("04:00" if "draft" in jid else "06:00"),
                     "on": on, "in_matrix": bool(e), **({} if on else {"while_off": missing, "by_hand": by_hand})})
    return {"jobs": jobs, "lead": lead, "can_switch": bool(viewer and lead and viewer == lead)}


def build(ps: Path, today: str, viewer_email: str | None = None) -> dict:
    prof = tc.profile(ps)
    evs = {k: v for k, v in tc.events(ps).items()}
    live = tc.live_entries(tc.worklog(ps))
    costs = cost_lines(ps)
    try:
        lo, hi = period_of(prof, today)
    except (ValueError, TypeError):
        lo, hi = (dt.date.fromisoformat(today) - dt.timedelta(days=13)).isoformat(), today
    viewer = _person(ps, prof, viewer_email) if viewer_email else None
    return {
        "as_of": today, "currency": (prof.get("budget") or {}).get("currency"),
        "period": window(ps, lo, hi, evs, live, costs),
        "to_date": window(ps, None, today, evs, live, costs),
        "labels": labels(ps, prof),
        **({"my_time": my_time(ps, viewer, evs, live, today)} if viewer else {}),
        # the time lead's coverage and burn (W-322): to the lead named for today, and nobody else
        **({"lead": lead_views(ps, today)} if viewer and viewer == lead_on(prof, today) else {}),
        "automation": automation(ps, prof, today, viewer),
        "timesheet": timesheet(ps, today, evs, live, tc.worklog(ps)),
    }


def page(d: dict) -> str:
    h = lambda s: html.escape(str(s))  # noqa: E731
    hrs = lambda s: f"{s / 3600:.1f}"  # noqa: E731
    p = d["period"]
    rows = "".join(f"<tr><td>{h(d['labels'].get(r['key'], r['key']))}</td><td>{hrs(r['attested_s'])}</td><td>{hrs(r['draft_s'])}</td>"
                   f"<td>{hrs(r['agent_s'])}</td><td>{'' if r['cost'] is None else r['cost']}</td></tr>" for r in p["by"]["milestone"])
    return (f"<!doctype html><meta charset=utf-8><title>Time</title><h1>Time, {h(p['from'])} to {h(p['to'])}</h1>"
            f"<table><tr><th>Milestone</th><th>Attested h</th><th>Draft h</th><th>Agent h</th><th>Model cost</th></tr>{rows}</table>")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ps")
    ap.add_argument("--as-of", default=dt.date.today().isoformat())
    ap.add_argument("--viewer-email")
    ap.add_argument("--json")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    d = build(Path(a.ps), a.as_of, a.viewer_email)
    if a.json:
        Path(a.json).write_text(json.dumps(d, indent=1, default=str), encoding="utf-8")
    if a.out:
        Path(a.out).write_text(page(d), encoding="utf-8")
    if not a.json and not a.out:
        print(json.dumps(d, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
