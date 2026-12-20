#!/usr/bin/env python3
"""check — the time capability's executable validator (docs/TIMEKEEPING-SPEC.md §9.1).

    python3 check.py <project-state> [--json] [--strict] [--no-history]

Fails only records in the `time` namespace. Exit 0 clean, 1 errors (or warnings with --strict), 2 no facility.

  profile      time/profile.yaml exists with lead, period and billable_default; manifest block not REQUIRED
  events       required fields; id is the file name and dates its YYYY-MM folder; type in the thirteen plus the
               profile's extras; allocation shares sum to 1; milestone and work package resolve; reference
               schemes known; evidence present unless source is manual; agent rows carry no attestation
  worklog      every line parses; entry lines carry id, event, person, seconds, allocation; attested_by equals
               person (and the server's actor, where the profile maps the person to an email); ids unique;
               event resolves; supersedes names an earlier entry of the same person; the milestone resolves
  append-only  every worklog file is its committed self plus new lines at the end (needs git; --no-history skips)
  periods      a period.closed line names a period file; an entry is stamped by at most one period
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CAP = HERE.parent.parent
sys.path.insert(0, str(CAP / "scripts"))
import timecore as tc  # noqa: E402

EVENT_REQUIRED = ["id", "title", "type", "start", "participants", "allocation", "source", "confidence", "status"]
ENUMS = {"stage": ["before", "during", "after"], "source": ["harvested", "live", "manual", "reconstructed"],
         "confidence": ["evidenced", "inferred", "manual"], "status": ["draft", "confirmed", "approved"]}
ENTRY_REQUIRED = ["id", "event", "person", "start", "seconds", "allocation", "attested_by", "attested_at"]


class Report:
    def __init__(self):
        self.errors, self.warnings = [], []

    def err(self, where, msg):
        self.errors.append({"where": where, "problem": msg})

    def warn(self, where, msg):
        self.warnings.append({"where": where, "problem": msg})


def milestone_ids(ps: Path) -> set[str]:
    out = set()
    for f in (ps / "milestones").glob("*.yaml"):
        out.add(f.stem)
        out.add(f.stem.split("-")[0])
    return out


def workload_ids(ps: Path) -> set[str]:
    return {f.stem for f in (ps / "workloads").glob("W-*.yaml")}


def milestone_ok(m, ms) -> bool:
    return m in (None, tc.UNASSIGNED) or m in ms


def check_refs(refs, schemes, where, r):
    for ref in refs or []:
        scheme = str(ref).split(":", 1)[0] if ":" in str(ref) else None
        if not scheme:
            r.err(where, f"client reference {ref!r} has no scheme (scheme:id)")
        elif schemes and scheme not in schemes:
            r.err(where, f"client reference scheme {scheme!r} is not in the profile's reference_schemes")


def check(ps: Path, history: bool = True) -> Report:
    r = Report()
    prof = tc.profile(ps)
    manifest = tc.yload(ps / "manifest.yaml") or {}
    block = (manifest.get("capabilities") or {}).get("time") or {}
    for k in ("lead", "period", "billable_default"):
        if block.get(k) == "REQUIRED":
            r.err("manifest.yaml", f"capabilities.time.{k} is still REQUIRED: enable must not have written it")
    if not (ps / "time" / "profile.yaml").exists():
        r.err("time/profile.yaml", "missing: enable writes it")
    else:
        for k in ("lead", "period", "billable_default"):
            if prof.get(k) in (None, "", "REQUIRED"):
                r.err("time/profile.yaml", f"required setting {k} missing")
    types = set(tc.EVENT_TYPES) | set(prof.get("event_types_extra") or [])
    schemes = set(prof.get("reference_schemes") or [])
    from backfill import people_index
    who = people_index(ps, prof)  # email (lower case) → person id, from people/ and the profile
    ms, wps = milestone_ids(ps), workload_ids(ps)

    evs = tc.events(ps)
    for eid, ev in evs.items():
        w = ev["_path"]
        for k in EVENT_REQUIRED:
            if ev.get(k) in (None, ""):
                r.err(w, f"required field {k} missing")
        stem = Path(w).stem
        if ev.get("id") != stem:
            r.err(w, f"id {ev.get('id')!r} is not the file name {stem!r}")
        if not tc.EVENT_ID.match(stem):
            r.err(w, "file name is not YYYY-MM-DD-<slug>")
        elif Path(w).parent.name != stem[:7]:
            r.err(w, f"filed under {Path(w).parent.name}, but the event starts in {stem[:7]}")
        if ev.get("type") and ev["type"] not in types:
            r.err(w, f"type {ev['type']!r} is not an event type of this project")
        for k, vals in ENUMS.items():
            if ev.get(k) is not None and ev[k] not in vals:
                r.err(w, f"{k} {ev[k]!r} not in {vals}")
        alloc = ev.get("allocation") or []
        if alloc:
            s = sum(float(a.get("share", 1)) for a in alloc)
            if abs(s - 1) > 1e-6:
                r.err(w, f"allocation shares sum to {s:g}, not 1")
        for a in alloc:
            if not milestone_ok(a.get("milestone"), ms):
                r.err(w, f"allocation milestone {a.get('milestone')!r} does not resolve")
            if a.get("work_package") and a["work_package"] not in wps:
                r.err(w, f"work package {a['work_package']!r} does not resolve to workloads/")
            check_refs(a.get("refs"), schemes, w, r)
        if ev.get("source") != "manual" and not ev.get("evidence"):
            r.err(w, "no evidence pointer, and the event is not manual")
        for p in ev.get("participants") or []:
            if not p.get("person"):
                r.err(w, "a participant has no person")
            if p.get("mode") == "agent" and p.get("attested"):
                r.err(w, f"agent row for {p.get('person')} is marked attested: an agent never attests")

    lines = tc.worklog(ps)
    seen: dict[str, dict] = {}
    replaced: dict[str, str] = {}
    stamped: dict[str, str] = {}
    for x in lines:
        w = x["_where"]
        if "_bad" in x:
            r.err(w, "line does not parse as JSON")
            continue
        if x.get("line") == "period.closed":
            per = x.get("period")
            if not per or not (ps / "time" / "periods" / f"{per}.yaml").exists():
                r.err(w, f"period.closed names {per!r}, which has no time/periods file")
            from backfill import lead_on
            want = lead_on(prof, str(x.get("end") or per or ""))
            if want and x.get("lead") != want:
                r.err(w, f"period {per} closed by {x.get('lead')!r}, but the lead then was {want!r}")
            for eid in x.get("entries", []):
                if eid in stamped:
                    r.err(w, f"entry {eid} already stamped by period {stamped[eid]}")
                stamped[eid] = per
            continue
        for k in ENTRY_REQUIRED:
            if x.get(k) in (None, ""):
                r.err(w, f"entry missing {k}")
        if x.get("attested_by") != x.get("person"):
            r.err(w, f"attested_by {x.get('attested_by')!r} is not the person {x.get('person')!r}: nobody attests for anyone else")
        # the server stamps appended_by on every log_append; the local server and older lines may say actor
        writer = str(x.get("appended_by") or x.get("actor") or "")
        if writer and "@" in writer:
            wid = who.get(writer.lower())
            if wid != x.get("person"):
                r.err(w, f"written by {writer}" + (f" ({wid})" if wid else ", who is not on the project")
                      + f", not by {x.get('person')}: nobody writes anyone else's time")
        if x.get("mode") == "agent":
            r.err(w, "agent time is never a person's entry")
        if x.get("id") in seen:
            r.err(w, f"entry id {x.get('id')} repeated")
        if x.get("event") and x["event"] not in evs:
            r.err(w, f"event {x['event']} does not resolve")
        for sup in tc.superseded_by(x):
            prev = seen.get(sup)
            if not prev:
                r.err(w, f"supersedes {sup}, which is not an earlier entry")
            elif prev.get("person") != x.get("person"):
                r.err(w, f"supersedes {sup}, an entry of {prev.get('person')}: only your own")
            elif sup in replaced:
                r.err(w, f"supersedes {sup}, already superseded by {replaced[sup]}: correct the newest entry instead")
            replaced.setdefault(sup, x.get("id"))
        a = x.get("allocation") or {}
        if not milestone_ok(a.get("milestone"), ms):
            r.err(w, f"milestone {a.get('milestone')!r} does not resolve")
        if a.get("work_package") and a["work_package"] not in wps:
            r.err(w, f"work package {a['work_package']!r} does not resolve")
        check_refs(a.get("refs"), schemes, w, r)
        if isinstance(x.get("seconds"), (int, float)) and x["seconds"] < 0:
            r.err(w, "negative seconds")
        if x.get("id"):
            seen[x["id"]] = x

    growth_tags(ps, r)
    if history:
        append_only(ps, r)
    return r


def growth_tags(ps: Path, r: Report):
    """Growth-track tags on milestones and work packages (§8.2, T-D21) resolve: an objective to the goal tracker's
    objectives/, an IP asset to the IP tracker's records (ip/IP-NN-<slug>.yaml, or ip/disclosures/). Innovation tracks are the portfolio's list, checked
    where the portfolio reads them. Warnings, not errors: a tag that does not resolve still counts its hours."""
    def ids(*dirs: Path, prefix: str):
        out = set()
        for d in dirs:
            for f in d.glob("*.yaml"):
                out.add(f.stem)
                out.add(str((tc.yload(f) or {}).get("id") or f.stem))
                m = re.match(prefix, f.stem)
                if m:
                    out.add(m.group(0))
        return out
    objectives = ids(ps / "objectives", prefix=r"O\d+")
    ips = ids(ps / "ip", ps / "ip" / "disclosures", prefix=r"IP-\d+")
    for f in sorted([*(ps / "milestones").glob("*.yaml"), *(ps / "workloads").glob("W-*.yaml")]):
        d = tc.yload(f) or {}
        where = str(f.relative_to(ps))
        if d.get("objective") and str(d["objective"]) not in objectives:
            r.warn(where, f"objective {d['objective']} is not one of objectives/: its hours show under a tag nothing names")
        if d.get("ip_asset") and str(d["ip_asset"]) not in ips:
            r.warn(where, f"ip_asset {d['ip_asset']} is not one of ip/: its hours show under a tag nothing names")


def append_only(ps: Path, r: Report):
    """Each worklog file must start with exactly what git last committed for it."""
    try:
        top = subprocess.run(["git", "-C", str(ps), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        r.warn("time/worklog", "not in git: the append-only check was skipped")
        return
    for f in sorted((ps / "time" / "worklog").glob("*.ndjson")):
        rel = f.resolve().relative_to(Path(top).resolve()).as_posix()
        old = subprocess.run(["git", "-C", top, "show", f"HEAD:{rel}"], capture_output=True, text=True)
        if old.returncode != 0:
            continue  # new file
        now = f.read_text(encoding="utf-8")
        if not now.startswith(old.stdout):
            r.err(str(f.relative_to(ps)), "a committed worklog line was changed or removed: correct by superseding")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ps")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--no-history", action="store_true")
    a = ap.parse_args(argv)
    ps = Path(a.ps)
    if not (ps / "manifest.yaml").exists():
        print(f"no project-state facility at {ps}", file=sys.stderr)
        return 2
    r = check(ps, history=not a.no_history)
    if a.json:
        print(json.dumps({"errors": r.errors, "warnings": r.warnings}, indent=1))
    else:
        for e in r.errors:
            print(f"ERROR  {e['where']}: {e['problem']}")
        for w in r.warnings:
            print(f"warn   {w['where']}: {w['problem']}")
        print(f"time: {len(r.errors)} error(s), {len(r.warnings)} warning(s)")
    return 1 if r.errors or (a.strict and r.warnings) else 0


if __name__ == "__main__":
    sys.exit(main())
