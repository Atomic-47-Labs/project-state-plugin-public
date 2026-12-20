#!/usr/bin/env python3
"""report — the time report and the invoice pack, drafted from attested entries (docs/TIMEKEEPING-SPEC.md §8, W-314).

    python3 report.py time-report <project-state> --period START [--json]
    python3 report.py invoice-pack <project-state> --period START [--json]

Reads entries and events, never evidence. Prints markdown (or, with --json, the numbers behind it) for the skill to
write at time/reports/<kind>-<START>.md. A draft for the lead to review; nothing here is ever sent.

Which entries a period holds: those its period.closed line stamped, when it is closed (superseded later or not: a
closed period is never reopened, and its corrections appear in the next period as adjustments); otherwise the live
entries dated in it, and the report says the period is not approved.

Invoiced hours (ruling T-D6): each person's daily total per deliverable is rounded to the nearest quarter
hour. Recorded time is shown to the minute beside it, and the appendix lists every entry the totals are made of.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timecore as tc  # noqa: E402
from close import period_of, periods_until  # noqa: E402

QUARTER = 900


def quarter(seconds: int) -> float:
    """Nearest quarter hour, halves up, in hours."""
    return ((seconds + QUARTER // 2) // QUARTER) * QUARTER / 3600


def period_entries(ps: Path, start: str) -> tuple[list[dict], bool, dict]:
    prof = tc.profile(ps)
    s, e = period_of(prof, start)
    lines = tc.worklog(ps)
    closed = next((x for x in lines if x.get("line") == "period.closed" and x.get("period") == s), None)
    by_id = {x["id"]: x for x in lines if tc.is_entry(x) and x.get("id")}
    if closed:
        return [by_id[i] for i in closed.get("entries", []) if i in by_id], True, {"start": s, "end": e}
    stamped = tc.stamped_periods(lines)
    live = [x for x in tc.live_entries(lines) if s <= x["start"][:10] <= e and x["id"] not in stamped]
    return live, False, {"start": s, "end": e}


def titles(ps: Path) -> dict[str, str]:
    out = {}
    for f in (ps / "milestones").glob("*.yaml"):
        out[f.stem] = (tc.yload(f) or {}).get("title") or f.stem
    for f in (ps / "workloads").glob("W-*.yaml"):
        out[f.stem] = (tc.yload(f) or {}).get("title") or f.stem
    out[tc.UNASSIGNED] = "Unassigned"
    return out


def rate_for(prof: dict, person: str):
    for p in prof.get("people") or []:
        if p.get("person") == person and p.get("rate") is not None:
            return float(p["rate"])
    r = (prof.get("budget") or {}).get("rate")
    return float(r) if r is not None else None


def invoiced(entries: list[dict], prof: dict) -> dict:
    """{(person, milestone, day): seconds} → rounded hours and fees, billable entries only."""
    groups: dict[tuple, int] = defaultdict(int)
    for x in entries:
        if x.get("billable"):
            groups[(x["person"], x["allocation"]["milestone"], x["start"][:10])] += int(x["seconds"])
    rows = []
    for (person, ms, day), secs in sorted(groups.items()):
        h = quarter(secs)
        r = rate_for(prof, person)
        rows.append({"person": person, "milestone": ms, "day": day, "seconds": secs, "hours": h,
                     "fee": round(h * r, 2) if r is not None else None})
    return rows


def numbers(ps: Path, start: str) -> dict:
    prof = tc.profile(ps)
    entries, closed, per = period_entries(ps, start)
    evs = tc.events(ps)
    stamped = tc.stamped_periods(tc.worklog(ps))
    inv = invoiced(entries, prof)
    by_del: dict[str, dict] = {}
    for x in entries:
        if not x.get("billable"):
            continue
        row = by_del.setdefault(x["allocation"]["milestone"], {"seconds": 0, "hours": 0.0, "fee": 0.0, "entries": 0})
        row["seconds"] += int(x["seconds"]); row["entries"] += 1
    for r in inv:
        by_del[r["milestone"]]["hours"] += r["hours"]
        by_del[r["milestone"]]["fee"] = round(by_del[r["milestone"]]["fee"] + (r["fee"] or 0), 2)
    by_person_type: dict[tuple, float] = defaultdict(float)
    for x in entries:
        if x.get("billable"):
            by_person_type[(x["person"], x.get("type") or "-")] += int(x["seconds"])
    adjustments = []
    by_id = {x["id"]: x for x in tc.worklog(ps) if tc.is_entry(x) and x.get("id")}
    for x in entries:
        old = by_id.get(x.get("supersedes") or "")
        if old and stamped.get(old["id"]) and stamped[old["id"]] != per["start"]:
            adjustments.append({"entry": x["id"], "replaces": old["id"], "period": stamped[old["id"]],
                                "seconds_delta": int(x["seconds"]) - int(old["seconds"]), "person": x["person"]})
        elif x["start"][:10] < per["start"]:
            adjustments.append({"entry": x["id"], "replaces": None, "period": None, "seconds_delta": int(x["seconds"]),
                                "person": x["person"]})
    # to date: every period up to and including this one
    to_date_h, to_date_fee = 0.0, 0.0
    for s, _ in periods_until(prof, per["start"]):
        es, _, _ = period_entries(ps, s)
        for r in invoiced(es, prof):
            to_date_h += r["hours"]; to_date_fee += r["fee"] or 0
    markers = (prof.get("budget") or {}).get("markers") or []
    crossed = [m for m in markers if to_date_h >= float(m.get("hours", 1e12))]
    # materials come from the one cost store (logs/costs.ndjson, source: session; W-320), never from the event
    from costjoin import costs as cost_lines, event as event_cost  # noqa: PLC0415
    lines = cost_lines(ps)
    materials, schemes, event_titles = 0.0, defaultdict(int), {}
    for eid in sorted({x["event"] for x in entries}):
        ev = evs.get(eid) or {}
        mat = event_cost(ps, eid, lines)
        billable_here = any(x.get("billable") for x in entries if x["event"] == eid)
        if mat["metered"] and mat["cost"] and billable_here:  # materials follow billable time only, metered keys only
            materials += float(mat["cost"])
        for p in ev.get("evidence") or []:
            schemes[str(p).split(":", 1)[0]] += 1
        event_titles[eid] = ev.get("title") or eid
    return {
        "period": per, "closed": closed, "currency": (prof.get("budget") or {}).get("currency"),
        "reconstructed": any(x.get("source") == "reconstructed" for x in entries),
        "attested_seconds": sum(int(x["seconds"]) for x in entries),
        "billable_seconds": sum(int(x["seconds"]) for x in entries if x.get("billable")),
        "non_billable_seconds": sum(int(x["seconds"]) for x in entries if not x.get("billable")),
        "unassigned_seconds": sum(int(x["seconds"]) for x in entries if x["allocation"]["milestone"] == tc.UNASSIGNED),
        "by_deliverable": by_del, "invoiced_rows": inv,
        "by_person_type": {f"{p}|{t}": s for (p, t), s in by_person_type.items()},
        "to_date_hours": to_date_h, "to_date_fee": round(to_date_fee, 2), "markers_crossed": crossed,
        "materials_at_cost": round(materials, 2), "evidence_by_scheme": dict(schemes), "events": event_titles,
        "adjustments": adjustments, "entries": entries,
    }


def money(v, cur):
    return "—" if v is None else f"{cur + ' ' if cur else ''}{v:,.2f}"


def invoice_md(ps: Path, n: dict) -> str:
    t, cur = titles(ps), n["currency"]
    name = ((tc.yload(ps / "manifest.yaml") or {}).get("project") or {}).get("name") or "Project"
    p = n["period"]
    out = [f"# Invoice pack — {name}, {p['start']} to {p['end']}", "",
           f"**Draft for the time lead's review. Not sent.** Period {'approved' if n['closed'] else '**not yet approved**'}.", ""]
    if n["reconstructed"]:
        out += ["Some hours in this period were **reconstructed**: rebuilt from records and attested by each person after "
                "the fact, not captured as the work happened.", ""]
    out += ["## Time by deliverable", "", "| Deliverable | Recorded | Invoiced hours | Fees |", "|---|---|---|---|"]
    for ms, r in sorted(n["by_deliverable"].items()):
        out.append(f"| {t.get(ms, ms)} | {tc.hhmm(r['seconds'])} | {r['hours']:.2f} | {money(r['fee'], cur)} |")
    tot_h = sum(r["hours"] for r in n["by_deliverable"].values())
    tot_f = sum(r["fee"] for r in n["by_deliverable"].values())
    out += [f"| **Total** | {tc.hhmm(n['billable_seconds'])} | **{tot_h:.2f}** | **{money(round(tot_f, 2), cur)}** |", "",
            "Invoiced hours round each person's daily total per deliverable to the nearest quarter hour.", "",
            "## By person and type", "", "| Person | Type | Recorded |", "|---|---|---|"]
    for k, s in sorted(n["by_person_type"].items()):
        person, typ = k.split("|")
        out.append(f"| {person} | {typ} | {tc.hhmm(int(s))} |")
    out += ["", "## Position to date", "",
            f"Invoiced to date, this period included: **{n['to_date_hours']:.2f} h**, {money(n['to_date_fee'], cur)}."]
    for m in n["markers_crossed"]:
        out.append(f"- Marker crossed: {m.get('hours')} h ({m.get('action', 'alert')}).")
    out += ["", "## Materials at cost", "",
            f"Model usage on keys metered for this project: {money(n['materials_at_cost'], cur)}." if n["materials_at_cost"]
            else "No model usage on a key metered for this project.", ""]
    if n["adjustments"]:
        out += ["## Adjustments", "", "| Entry | Replaces | From period | Change |", "|---|---|---|---|"]
        for a in n["adjustments"]:
            sign = "+" if a["seconds_delta"] >= 0 else "−"
            out.append(f"| {a['entry']} | {a['replaces'] or '—'} | {a['period'] or 'late entry'} | {sign}{tc.hhmm(abs(a['seconds_delta']))} |")
        out.append("")
    if n["non_billable_seconds"]:
        out += [f"Not invoiced: {tc.hhmm(n['non_billable_seconds'])} of non-billable or unassigned time.", ""]
    out += ["## Evidence index", "", "Pointers behind these hours, by kind: " +
            (", ".join(f"{k} {v}" for k, v in sorted(n["evidence_by_scheme"].items())) or "none (manual entries)") + ".", ""]
    out += [f"- {title}" for title in sorted(set(n["events"].values()))]
    out += ["", "## Appendix: every entry", "", "| Date | Person | Deliverable | Work package | References | Type | Recorded | Billable |",
            "|---|---|---|---|---|---|---|---|"]
    for x in sorted(n["entries"], key=lambda x: (x["start"], x["person"])):
        a = x["allocation"]
        out.append(f"| {x['start'][:10]} | {x['person']} | {t.get(a['milestone'], a['milestone'])} | {a.get('work_package') or '—'} | "
                   f"{', '.join(a.get('refs') or []) or '—'} | {x.get('type') or '—'} | {tc.hhmm(int(x['seconds']))} | {'yes' if x.get('billable') else 'no'} |")
    return "\n".join(out) + "\n"


def time_report_md(ps: Path, n: dict) -> str:
    t = titles(ps)
    p = n["period"]
    entries = n["entries"]
    def table(key, label):
        rows = defaultdict(int)
        for x in entries:
            k = x["allocation"].get(key) if key in ("milestone", "work_package") else x.get(key)
            rows[k or "—"] += int(x["seconds"])
        lines = [f"| {label} | Attested |", "|---|---|"]
        lines += [f"| {t.get(k, k)} | {tc.hhmm(s)} |" for k, s in sorted(rows.items(), key=lambda kv: -kv[1])]
        return lines + [""]
    from close import plan
    pending = plan(ps, p["start"], "9999-12-31", early=True)["unattested"] if not n["closed"] else {}
    out = [f"# Time report, {p['start']} to {p['end']}", "",
           f"Internal. Period {'approved' if n['closed'] else 'not yet approved'}. Attested {tc.hhmm(n['attested_seconds'])}, "
           f"of which unassigned {tc.hhmm(n['unassigned_seconds'])}"
           + (f"; still unattested {tc.hhmm(sum(pending.values()))}" if pending else "") + ".", ""]
    if n["reconstructed"]:
        out += ["Some hours were reconstructed from records and attested after the fact.", ""]
    out += ["## By milestone", ""] + table("milestone", "Milestone")
    out += ["## By work package", ""] + table("work_package", "Work package")
    out += ["## By person", ""] + table("person", "Person")
    out += ["## By role", ""] + table("role", "Role")
    out += ["## By type", ""] + table("type", "Type")
    outputs = sorted({o for eid in n["events"] for o in (tc.events(ps).get(eid) or {}).get("outputs") or []})
    out += ["## Outputs", ""] + ([f"- {o}" for o in outputs] or ["- none recorded"]) + [""]
    out += [f"Model usage on metered keys: {n['materials_at_cost']:.2f}." if n["materials_at_cost"] else "No metered model usage recorded."]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["time-report", "invoice-pack"])
    ap.add_argument("ps"); ap.add_argument("--period", required=True); ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    ps = Path(a.ps)
    if (code := tc.refuse_unset(ps)) is not None:
        return code
    period = a.period
    if period == "latest-closed":
        closed = sorted(f.stem for f in (ps / "time" / "periods").glob("*.yaml")
                        if (tc.yload(f) or {}).get("status") == "approved")
        if not closed:
            print("no closed period yet: nothing to report", file=sys.stderr)
            return 3
        period = closed[-1]
    n = numbers(ps, period)
    if a.json:
        print(json.dumps({k: v for k, v in n.items() if k != "entries"}, indent=1, default=str))
    else:
        print(invoice_md(ps, n) if a.kind == "invoice-pack" else time_report_md(ps, n), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
