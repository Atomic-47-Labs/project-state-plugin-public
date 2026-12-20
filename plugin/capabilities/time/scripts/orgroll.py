#!/usr/bin/env python3
"""orgroll — the time roll-up across a portfolio's member projects (docs/TIMEKEEPING-SPEC.md §8.1, W-339).

    python3 orgroll.py member <project-state> [--as-of D]                 one member's rows, people and labels (JSON)
    python3 orgroll.py join <members.json> [--crm-people crm.json]        the members joined into one row set (JSON)

The portfolio collector reads each member, materialises the member's own time files (events, worklog, profile,
milestones, work packages, people) and calls member_rows(); then join() puts every member's rows into one set shaped
like the Time screen's timesheet.rows plus a `project` field. The rows are the member Time screen's own (sheet.py), so
the portfolio and the three Time screens agree to the second.

People across projects (T-D17, T-D18): one person is one email, lower-cased and trimmed. A member's person id is joined
to an email from that member's time profile (people[].email / emails) or its people/<id>.yaml. Names come from the CRM
where one is connected (a read-only list the caller hands in; nothing is ever written to it), else the people records.
A participant with no email on their project (or who is not one of its people) is listed under not_matched with the
project it came from, and is never merged with anyone by name. Agent time stays apart: its rows keep status "agent" and
a key of their own ("~<project>:<id>"), never a person's email, even when the agent ran under a person's id.

Never evidence: rows carry no evidence pointers, and nothing below reads the events' evidence lists.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import timecore as tc  # noqa: E402
import sheet  # noqa: E402

UN = tc.UNASSIGNED


def norm_email(v) -> str | None:
    s = str(v or "").strip().lower()
    return s if "@" in s and " " not in s else None


def _emails(rec: dict) -> list[str]:
    out = [norm_email(rec.get("email"))] + [norm_email(e) for e in (rec.get("emails") or []) if isinstance(rec.get("emails"), list)]
    return [e for e in out if e]


def people_of(ps: Path, prof: dict) -> dict:
    """person id → {email, name, roles, week_hours}: the member's own records, the time profile first."""
    out: dict[str, dict] = {}
    for f in sorted((ps / "people").glob("*.yaml")):
        d = tc.yload(f) or {}
        pid = str(d.get("id") or f.stem)
        em = _emails(d)
        wk = d.get("working_hours_per_week", d.get("week_hours"))
        out[pid] = {"email": em[0] if em else None, "name": d.get("name") or None,
                    "roles": [d["role"]] if isinstance(d.get("role"), str) else list(d.get("roles") or []),
                    "week_hours": float(wk) if isinstance(wk, (int, float)) and not isinstance(wk, bool) and wk > 0 else None}
    for r in prof.get("people") or []:
        if not isinstance(r, dict) or not r.get("person"):
            continue
        pid = str(r["person"])
        cur = out.setdefault(pid, {"email": None, "name": None, "roles": [], "week_hours": None})
        em = _emails(r)
        if em:
            cur["email"] = em[0]
        if r.get("name"):
            cur["name"] = r["name"]
        if r.get("roles"):
            cur["roles"] = list(r["roles"])
    return out


def member_rows(ps: Path, today: str) -> dict:
    """One member's rows, exactly as its own Time screen lists them (sheet.timesheet, uncut), with its people and labels.
    A member whose time setup is not finished contributes no rows and says why."""
    prof = tc.profile(ps)
    missing = tc.setup_missing(prof)
    people = people_of(ps, prof)
    labels = sheet.labels(ps, prof)
    if missing:
        return {"setup_pending": missing, "rows": [], "people": people, "labels": labels}
    evs = tc.events(ps)
    lines = tc.worklog(ps)
    live = tc.live_entries(lines)
    ts = sheet.timesheet(ps, today, evs, live, lines, limit=None)
    tags = growth_tags(ps)
    # each row carries its event's outputs (pr:, doc: references: what the work made, never its evidence), for the
    # person page; an attested row finds its event through its entry
    ev_of = {x.get("id"): x.get("event") for x in live}
    for r in ts["rows"]:
        ev = evs.get(ev_of.get(r["id"]) or str(r["id"] or "").split("#")[0]) or {}
        r["outputs"] = [str(o) for o in ev.get("outputs") or [] if str(o).strip().lower().startswith(OUTPUT_KINDS)]
    return {"rows": ts["rows"], "people": people, "labels": labels, "tags": tags,
            "explore_types": _list(prof.get("explore_types")) or list(EXPLORE_DEFAULT)}


# what the work made, and nothing that points at how it was observed (meet:, web:, cal:, cc:, mail: … are evidence)
OUTPUT_KINDS = ("pr:", "doc:", "ps:", "release:", "issue:")
def _list(v) -> list[str]:
    return [str(v)] if isinstance(v, str) else [str(x) for x in v or []]


TAG_FIELDS = ("objective", "ip_asset", "innovation_track")
EXPLORE_DEFAULT = ("research", "spike", "experiment")


def growth_tags(ps: Path) -> dict:
    """The growth-track tags set on milestones and work packages (§8.2, T-D21), never on entries: read fresh on every
    collect and joined to the rows only when a view is built, so re-tagging a work package moves its whole history.
    {key: {objective?, ip_asset?, innovation_track?, milestone?}}; a work package names its milestone, whose tags it
    falls back to field by field."""
    out = {}
    for f in (ps / "milestones").glob("*.yaml"):
        d = tc.yload(f) or {}
        t = {k: str(d[k]) for k in TAG_FIELDS if d.get(k)}
        if t:
            for key in entity_keys(f.stem, d.get("id"), r"M\d+"):
                out.setdefault(key, t)
    for f in (ps / "workloads").glob("W-*.yaml"):
        d = tc.yload(f) or {}
        t = {k: str(d[k]) for k in TAG_FIELDS if d.get(k)}
        if d.get("milestone"):
            t["milestone"] = str(d["milestone"])
        if t:
            for key in entity_keys(f.stem, d.get("id"), r"W-\d+"):
                out.setdefault(key, t)
    return out


def entity_keys(stem: str, eid, prefix: str) -> list[str]:
    """Every name an entry may use for a milestone or work package: its id, its file name, and the file name's prefix
    before the slug (W-14 for workloads/W-14-sync.yaml; kinds.md: "file name, or its prefix before a dash")."""
    keys = [str(eid)] if eid else []
    keys.append(stem)
    m = re.match(prefix, stem)
    if m:
        keys.append(m.group(0))
    return list(dict.fromkeys(keys))


def _q(project: str, key):
    """A member's milestone or work package, made unique across members; unassigned stays one key everywhere."""
    k = str(key if key is not None else UN)
    return k if k == UN else f"{project}:{k}"


def join(members: list[dict], crm: list[dict] | None = None) -> dict:
    """members: [{project, name, time: bool, rows, people, labels, setup_pending?}]. → the portfolio's row set.

    Row keys are made unique per member (project:M02, project:W-14); a matched person's key is their email, an unmatched
    one's is "?<project>:<person id>". labels name every key the rows use. Totals by project equal each member's own."""
    crm_by = {}
    for c in crm or []:
        e = norm_email((c or {}).get("email"))
        if e:
            crm_by[e] = {"name": c.get("name") or None, "role": c.get("role") or c.get("title") or None,
                         "organisation": c.get("organisation") or c.get("organization") or c.get("company") or None}
    rows, labels, people, not_matched, status = [], {UN: "Unassigned"}, {}, {}, []
    tags, explore = {}, {}
    for m in sorted(members, key=lambda x: str(x.get("project"))):
        proj = str(m["project"])
        labels[proj] = m.get("name") or proj
        if not m.get("time"):
            status.append({"project": proj, "time": False, "rows": 0, "note": "time is not enabled on this project"})
            continue
        if m.get("setup_pending"):
            status.append({"project": proj, "time": True, "rows": 0, "setup_pending": m["setup_pending"],
                           "note": f"time's setup is not finished ({', '.join(m['setup_pending'])})"})
            continue
        if m.get("error"):
            status.append({"project": proj, "time": True, "rows": 0, "note": m["error"]})
            continue
        ppl = m.get("people") or {}
        for k, t in (m.get("tags") or {}).items():
            tags[_q(proj, k)] = {**t, **({"milestone": _q(proj, t["milestone"])} if t.get("milestone") else {})}
        explore[proj] = list(m.get("explore_types") or EXPLORE_DEFAULT)
        for k, v in (m.get("labels") or {}).items():
            if k != UN and k not in ppl:
                labels[_q(proj, k)] = v
        key_of = {}
        for pid, p in ppl.items():
            e = p.get("email")
            if e:
                key_of[pid] = e
                d = people.setdefault(e, {"email": e, "name": None, "source": None, "organisation": None, "role": None,
                                          "week_hours": None, "projects": {}})
                d["projects"][proj] = {"id": pid, "roles": p.get("roles") or []}
                if p.get("week_hours") and not d["week_hours"]:
                    d["week_hours"] = p["week_hours"]
                if p.get("name") and not d["name"]:
                    d["name"], d["source"] = p["name"], "people"
        n = 0
        for r in m.get("rows") or []:
            pid = str(r.get("person") or UN)
            agent = r.get("status") == "agent"
            if agent:
                # agent time is never a person, even when it ran under a person's id: its own key, never their email
                who = f"~{proj}:{pid}"
                labels[who] = f"{(ppl.get(pid) or {}).get('name') or (m.get('labels') or {}).get(pid) or pid} (agent)"
            elif pid in key_of:
                who = key_of[pid]
            else:
                who = f"?{proj}:{pid}"
                if not agent:
                    nm = not_matched.setdefault(who, {"key": who, "project": proj, "person": pid,
                                                      "name": (ppl.get(pid) or {}).get("name") or (m.get("labels") or {}).get(pid) or pid,
                                                      "why": "no email on their people record" if pid in ppl else "not one of the project's people",
                                                      "seconds": 0})
                    nm["seconds"] += int(r.get("seconds") or 0)
                labels[who] = (ppl.get(pid) or {}).get("name") or (m.get("labels") or {}).get(pid) or pid
            rows.append({**r, "id": f"{proj}:{r.get('id')}", "project": proj, "person": who, "local_person": pid,
                         "milestone": _q(proj, r.get("milestone")), "work_package": _q(proj, r.get("work_package"))})
            n += 1
        status.append({"project": proj, "time": True, "rows": n})
    for e, d in people.items():
        c = crm_by.get(e)
        if c:
            d.update({"name": c["name"] or d["name"], "source": "crm", "organisation": c["organisation"], "role": c["role"]})
        d["name"] = d["name"] or e
        d["source"] = d["source"] or "email"
        labels[e] = d["name"]
    rows.sort(key=lambda r: (r["date"], r["project"], r["person"], r["id"]), reverse=True)
    return {"rows": rows, "labels": labels, "people": people, "not_matched": sorted(not_matched.values(), key=lambda x: (x["project"], x["person"])),
            "members": status, "crm": bool(crm_by), "tags": tags, "explore_types": explore}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("member"); a.add_argument("ps"); a.add_argument("--as-of", default=dt.date.today().isoformat())
    b = sub.add_parser("join"); b.add_argument("members"); b.add_argument("--crm-people")
    args = ap.parse_args(argv)
    if args.cmd == "member":
        print(json.dumps(member_rows(Path(args.ps), args.as_of), default=str))
    else:
        crm = json.loads(Path(args.crm_people).read_text(encoding="utf-8")) if args.crm_people else None
        print(json.dumps(join(json.loads(Path(args.members).read_text(encoding="utf-8")), crm), default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
