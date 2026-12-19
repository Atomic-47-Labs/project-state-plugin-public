#!/usr/bin/env python3
"""backfill — the retroactive run's shared-record pass (docs/TIMEKEEPING-SPEC.md §4, W-313).

    python3 backfill.py plan <project-state> --from D [--to D] [--git <clone> ...] [--today D] [--out plan.json]
    python3 backfill.py lead <project-state> [--on D]          who the time lead is on a date

`plan` reads only what the project already holds for the window and returns what to write. It never writes:

    {"run": {...}, "write": [{"path", "data"}], "withdraw": [path], "kept": [{"path", "why"}],
     "people": {person: {"events", "seconds"}}, "unmapped_actors": [...], "prompts": [{"path", "person", "text"}]}

The skill writes `write` with entity_put, removes `withdraw` with entity_delete, and writes each prompt.

Sources (pass 1, the shared record):
  calendar events   events/*.yaml dated in the window → meeting events with their attendees
  decisions         decisions/*.yaml dated in the window → discussion events for who decided
  activity log      logs/activity.ndjson → one event per person per day for record-keeping, timed by clusters
  local clones      --git: commits per author per day → build events, the work package from W-NN in the message

Every drafted event carries source: reconstructed and a `backfill` block. Re-running a window:
  - a drafted event nobody has attested, still a draft, is replaced by the new draft (same id) or withdrawn;
  - an event with any attested participant, or not a draft, is kept untouched;
  - events the run did not draft (manual, live, harvested) are never touched.
Ids are deterministic, so a re-run over the same record changes nothing.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timecore as tc  # noqa: E402

WP = re.compile(r"\bW-\d{2,}\b")
MS_TAG = re.compile(r"\[(M\d{2,}[A-Za-z0-9-]*)\]")
SKIP_EVENTS = re.compile(r"^(time\.|capability\.|scheduler\.|harvest\.|project\.moved|substrate\.)")
BLOCK = 300            # one activity line stands for five minutes of record-keeping
UNKNOWN_MEETING = 1800  # a meeting with no duration is drafted at 30 minutes, inferred


# ── people and the lead ─────────────────────────────────────────────────────────────────────────────
def people_index(ps: Path, prof: dict) -> dict[str, str]:
    """email or name (lower case) → person id, from people/ and the profile."""
    idx = {}
    for f in (ps / "people").glob("*.yaml"):
        d = tc.yload(f) or {}
        pid = d.get("id") or f.stem
        for k in ("email", "full_name"):
            if d.get(k):
                idx[str(d[k]).lower()] = pid
        idx[pid.lower()] = pid
    for p in prof.get("people") or []:
        if p.get("person"):
            idx[p["person"].lower()] = p["person"]
            if p.get("email"):
                idx[p["email"].lower()] = p["person"]
    return idx


def lead_on(prof: dict, on: str) -> str | None:
    rows = prof.get("lead")
    if isinstance(rows, str):
        return rows
    best = None
    for r in rows or []:
        if str(r.get("from") or "0000") <= on and (not r.get("to") or on < str(r["to"])):
            if best is None or str(r.get("from")) >= str(best.get("from")):
                best = r
    return best and best.get("person")


# ── allocation ──────────────────────────────────────────────────────────────────────────────────────
def resolver(ps: Path):
    ms = {f.stem: f.stem for f in (ps / "milestones").glob("*.yaml")}
    short = {s.split("-")[0]: s for s in ms}
    wps = {}
    for f in (ps / "workloads").glob("W-*.yaml"):
        d = tc.yload(f) or {}
        wps[f.stem] = d.get("milestone")

    def milestone(x):
        if not x:
            return None
        return ms.get(x) or short.get(str(x).split("-")[0])

    def from_text(text: str) -> list[dict]:
        found = WP.findall(text or "")
        if found and found[0] in wps and milestone(wps[found[0]]):
            return [{"milestone": milestone(wps[found[0]]), "work_package": found[0], "refs": [], "share": 1}]
        m = MS_TAG.search(text or "") or re.search(r"\b(M\d{2,})\b", text or "")
        if m and milestone(m.group(1)):
            return [{"milestone": milestone(m.group(1)), "work_package": None, "refs": [], "share": 1}]
        return []

    def from_ids(ids: list[str]) -> list[dict]:
        hits = Counter()
        for i in ids:
            if i in wps and milestone(wps[i]):
                hits[(milestone(wps[i]), i)] += 1
            elif milestone(i):
                hits[(milestone(i), None)] += 1
        if not hits:
            return []
        (m, w), _ = hits.most_common(1)[0]
        return [{"milestone": m, "work_package": w, "refs": [], "share": 1}]

    return from_text, from_ids


def unassigned():
    return [{"milestone": tc.UNASSIGNED, "work_package": None, "refs": [], "share": 1}]


# ── drafting ────────────────────────────────────────────────────────────────────────────────────────
def slug(s: str, n: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")[:n].strip("-") or "x"


def eid(date: str, key: str, title: str) -> str:
    return f"{date}-bf-{slug(title, 30)}-{hashlib.sha256(key.encode()).hexdigest()[:6]}"


def draft(date, key, title, type_, start, end, parts, alloc, evidence, confidence, run, outputs=None):
    return {"id": eid(date, key, title), "title": title, "type": type_, "start": start, "end": end,
            "participants": parts, "allocation": alloc or unassigned(), "outputs": outputs or [],
            "evidence": evidence, "source": "reconstructed",
            "confidence": confidence if alloc else "inferred", "status": "draft",
            "backfill": {"run": run, "key": key}}


def in_window(d: str, frm: str, to: str) -> bool:
    return frm <= d[:10] <= to


def from_calendar(ps, frm, to, who, from_text, run):
    out = []
    for f in sorted((ps / "events").glob("*.yaml")):
        d = tc.yload(f) or {}
        date = str(d.get("date") or "")[:10]
        if not date or not in_window(date, frm, to):
            continue
        secs = int(d["duration_min"]) * 60 if d.get("duration_min") else UNKNOWN_MEETING
        start = f"{date}T{d.get('time') or '09:00'}:00Z"
        end = (dt.datetime.fromisoformat(start.replace("Z", "+00:00")) + dt.timedelta(seconds=secs)).strftime("%Y-%m-%dT%H:%M:%SZ")
        parts = []
        for a in d.get("attendees") or []:
            pid = who.get(str(a).lower())
            parts.append({"person": pid, "role": "attend", "seconds": secs, "mode": "attended", "attested": False}
                         if pid else {"person": str(a), "external": True, "role": "attend"})
        if not any(not p.get("external") for p in parts):
            continue  # nobody on the project: not our time
        conf = "evidenced" if d.get("duration_min") and d.get("time") else "inferred"
        out.append(draft(date, f"cal:{f.stem}", d.get("title") or f.stem, "meeting", start, end, parts,
                         from_text(d.get("title", "") + " " + str(d.get("notes", ""))), [f"ps:events/{f.name}"], conf, run))
    return out


def from_decisions(ps, frm, to, who, from_text, from_ids, run):
    out = []
    for f in sorted((ps / "decisions").glob("*.yaml")):
        d = tc.yload(f) or {}
        date = str(d.get("date") or "")[:10]
        if not date or not in_window(date, frm, to):
            continue
        deciders = d.get("decided_by") or d.get("owner") or []
        deciders = deciders if isinstance(deciders, list) else re.split(r"[;,]\s*", str(deciders))
        parts = [{"person": who[x.lower()], "role": "decide", "seconds": None, "mode": "attended", "attested": False}
                 for x in deciders if x and x.lower() in who]
        if not parts:
            continue
        text = f"{d.get('title', '')} {d.get('decision', '')}"
        alloc = from_text(text) or from_ids([str(r) for r in (d.get("related") or [])])
        out.append(draft(date, f"decision:{f.stem}", f"Decision: {d.get('title') or f.stem}"[:160], "discussion",
                         f"{date}T00:00:00Z", None, parts, alloc, [f"ps:decisions/{f.name}"], "inferred", run,
                         outputs=[f"ps:decisions/{f.name}"]))
    return out


def from_activity(ps, frm, to, who, from_ids, run, unmapped):
    by = defaultdict(list)
    log = ps / "logs" / "activity.ndjson"
    if not log.exists():
        return []
    for raw in log.read_text(encoding="utf-8").splitlines():
        try:
            x = json.loads(raw)
        except json.JSONDecodeError:
            continue
        ts, actor, ev = str(x.get("ts") or ""), str(x.get("actor") or ""), str(x.get("event") or "")
        if not ts or not in_window(ts, frm, to) or SKIP_EVENTS.match(ev) or "@" not in actor:
            continue
        pid = who.get(actor.lower())
        if not pid:
            unmapped.add(actor)
            continue
        by[(pid, ts[:10])].append(x)
    out = []
    for (pid, date), lines in sorted(by.items()):
        stamps = sorted(tc._ts(l["ts"]) for l in lines)
        secs = tc.attended_seconds([(t, t + BLOCK) for t in stamps], gap=600)
        kinds = Counter(l["event"].split(".")[0] for l in lines)
        what = ", ".join(f"{n} {k}" for k, n in kinds.most_common(3))
        start = dt.datetime.fromtimestamp(stamps[0], dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        end = dt.datetime.fromtimestamp(stamps[-1] + BLOCK, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(draft(date, f"activity:{pid}:{date}", f"Project record kept: {what}", "plan", start, end,
                         [{"person": pid, "role": "record", "seconds": secs, "mode": "attended", "attested": False}],
                         from_ids([str(l.get("id") or "") for l in lines]),
                         [f"ps:logs/activity.ndjson@{l['ts']}" for l in lines[:20]], "inferred", run))
    return out


def from_git(clone: Path, frm, to, who, from_text, run, unmapped):
    try:
        # --since bounds the committer date, which a rebase only moves later; the window is the author's day (UTC)
        raw = subprocess.run(["git", "-C", str(clone), "log", "--all", f"--since={frm}T00:00:00Z",
                              "--format=%H%x1f%ae%x1f%aI%x1f%s"],
                             capture_output=True, text=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []
    by = defaultdict(list)
    for line in raw.splitlines():
        h, email, when, subj = line.split("\x1f")
        pid = who.get(email.lower())
        if not pid:
            unmapped.add(email)
            continue
        utc = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(dt.timezone.utc)
        if not in_window(utc.strftime("%Y-%m-%d"), frm, to):
            continue
        by[(pid, utc.strftime("%Y-%m-%d"))].append((utc, h, subj))
    out = []
    for (pid, date), commits in sorted(by.items()):
        commits.sort()
        secs = tc.attended_seconds([(c[0].timestamp() - 1800, c[0].timestamp()) for c in commits], gap=600)
        alloc = next((a for a in (from_text(c[2]) for c in commits) if a), [])
        out.append(draft(date, f"git:{clone.name}:{pid}:{date}", f"Code on {clone.name}: {len(commits)} commit(s)",
                         "build", commits[0][0].strftime("%Y-%m-%dT%H:%M:%SZ"), commits[-1][0].strftime("%Y-%m-%dT%H:%M:%SZ"),
                         [{"person": pid, "role": "develop", "seconds": secs, "mode": "attended", "attested": False}],
                         alloc, [f"git:{clone.name}@{c[1][:12]}" for c in commits[:20]], "inferred", run))
    return out


# ── the plan ────────────────────────────────────────────────────────────────────────────────────────
def attested_any(ev: dict) -> bool:
    return any(p.get("attested") for p in ev.get("participants") or [])


def prompt_text(person: str, frm: str, to: str, project: str) -> str:
    return f"""# Your part of the time backfill, {frm} to {to}

Run this in your own Claude, on your own machine, with the Project State connector or local server that serves
**{project}**. It reads only your own accounts and machine; nothing raw leaves it.

> /time-backfill contribute {frm} {to}

What it does (time-backfill, *Contribute*):

1. Reads, for this project and window only: your calendar, your mail thread metadata, your Slack messages in the
   project's channels, your Claude session transcripts and your local clones. Browser history and the VPN log only
   if you have turned those lanes on for this project.
2. Proposes events: it adds you to the drafts the lead's pass already made (meetings you attended, decisions you
   took part in) and drafts the rest as new events with you as the participant, `source: reconstructed`.
3. Shows you every proposal before anything is written, then writes only what you approve.

Then attest your reconstructed weeks with `/time attest week` for each week in the window. Nobody else can attest
your time, and the lead sees only counts: drafted, attested, unassigned.
"""


def plan(ps: Path, frm: str, to: str, clones: list[Path], today: str, project: str = "this project") -> dict:
    prof = tc.profile(ps)
    who = people_index(ps, prof)
    from_text, from_ids = resolver(ps)
    run = f"{frm}..{to}"
    unmapped: set[str] = set()
    drafts = (from_calendar(ps, frm, to, who, from_text, run) + from_decisions(ps, frm, to, who, from_text, from_ids, run)
              + from_activity(ps, frm, to, who, from_ids, run, unmapped))
    for c in clones:
        drafts += from_git(c, frm, to, who, from_text, run, unmapped)

    existing = tc.events(ps)
    write, kept, withdraw = [], [], []
    new_ids = {d["id"] for d in drafts}
    for d in drafts:
        path = tc.event_path(d["id"])
        old = existing.get(d["id"])
        if old and (attested_any(old) or old.get("status") != "draft"):
            kept.append({"path": path, "why": "attested or confirmed: a re-run never touches it"})
            continue
        # the 7-day attestation clock runs from when the run first drafted the event, not from its date
        d = dict(d, drafted_on=(old or {}).get("drafted_on") or today)
        if old:
            # people the contribute pass added to this draft stay on it: the shared pass only refreshes its own
            mine = {p.get("person") for p in d["participants"]}
            added = [p for p in old.get("participants") or [] if p.get("person") not in mine]
            if added:
                d = dict(d, participants=d["participants"] + added,
                         evidence=sorted(set(d.get("evidence") or []) | set(old.get("evidence") or [])))
        if old and {k: v for k, v in old.items() if k != "_path" and not k.startswith("last_modified") and k not in ("created", "created_by")} == d:
            continue  # unchanged
        write.append({"path": path, "data": d})
    for eid_, old in existing.items():
        bf = old.get("backfill") or {}
        if not bf or eid_ in new_ids or not in_window(str(old.get("start", "")), frm, to):
            continue
        if attested_any(old) or old.get("status") != "draft":
            kept.append({"path": old["_path"], "why": "attested or confirmed: a re-run never touches it"})
        else:
            withdraw.append(old["_path"])

    people: dict[str, dict] = {}
    for d in drafts:
        for p in d["participants"]:
            if p.get("external") or not p.get("person"):
                continue
            row = people.setdefault(p["person"], {"events": 0, "seconds": 0})
            row["events"] += 1
            row["seconds"] += int(p.get("seconds") or 0)
    roster = sorted(set(people) | {p["person"] for p in prof.get("people") or [] if p.get("person")})
    prompts = [{"person": p, "path": f"time/reports/backfill-{frm}/{p}.md", "text": prompt_text(p, frm, to, project)}
               for p in roster]
    return {"run": {"from": frm, "to": to, "today": today, "lead": lead_on(prof, today), "drafted": len(drafts)},
            "write": write, "withdraw": sorted(withdraw), "kept": kept, "people": people,
            "unmapped_actors": sorted(unmapped), "prompts": prompts}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("ps"); p.add_argument("--from", dest="frm", required=True)
    p.add_argument("--to"); p.add_argument("--git", action="append", default=[]); p.add_argument("--today")
    p.add_argument("--project", default="this project"); p.add_argument("--out")
    l = sub.add_parser("lead"); l.add_argument("ps"); l.add_argument("--on")
    a = ap.parse_args(argv)
    today = getattr(a, "today", None) or getattr(a, "on", None) or dt.date.today().isoformat()
    ps = Path(a.ps)
    if a.cmd == "lead":
        print(lead_on(tc.profile(ps), today) or ""); return 0
    result = plan(ps, a.frm, a.to or today, [Path(g) for g in a.git], today, a.project)
    text = json.dumps(result, indent=1, default=str)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        r = result
        print(f"drafted {r['run']['drafted']}: write {len(r['write'])}, withdraw {len(r['withdraw'])}, kept {len(r['kept'])}, "
              f"unmapped {len(r['unmapped_actors'])}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
