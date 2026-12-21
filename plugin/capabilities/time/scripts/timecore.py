#!/usr/bin/env python3
"""timecore — the time capability's deterministic engine (docs/TIMEKEEPING-SPEC.md).

Shared by the skills, the validator and the tests. No network; needs PyYAML.

    python3 timecore.py entries <project-state> <event-id> --person P [--attested-at ISO] [--seconds N]
                                 [--split W-01=0.5,W-02=0.5]          NDJSON lines to append for one attestation
    python3 timecore.py totals <project-state> [--from D] [--to D] [--by milestone|work_package|person|type]
    python3 timecore.py day <project-state> --person P [--date D]  a person's day: drafted, attested, unassigned
    python3 timecore.py attended <intervals.json> [--gap 600]      union of [start, end] pairs → seconds
    python3 timecore.py event-path <id>                             where an event lives

The engine never writes. Skills write what it prints through the memory layer: events with entity_put,
worklog lines with log_append (path time/worklog/YYYY-MM.ndjson), so the server checks and signs them.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

EVENT_TYPES = ["meeting", "discussion", "research", "design", "build", "review", "test", "document", "plan",
               "report", "onboard", "support", "travel"]
EVENT_ID = re.compile(r"^(\d{4})-(\d{2})-(\d{2})-[a-z0-9][a-z0-9-]*$")
UNASSIGNED = "unassigned"


# ── reading ─────────────────────────────────────────────────────────────────────────────────────────
def yload(p: Path):
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def profile(ps: Path) -> dict:
    return yload(ps / "time" / "profile.yaml") or {}


SETUP = ("lead", "period", "billable_default")


def setup_missing(prof: dict) -> list[str]:
    """The settings time cannot work without and never guesses (spec §9.2), still unset in this profile. Enable may
    leave them unset; until they are given, nothing drafts, ticks, attests, closes or reports."""
    out = []
    lead = prof.get("lead")
    if not lead or (isinstance(lead, list) and not any(isinstance(r, dict) and r.get("person") for r in lead)):
        out.append("lead")
    per = prof.get("period")
    if not isinstance(per, dict) or not per.get("first_start") or per.get("cadence") not in ("weekly", "fortnightly", "monthly"):
        out.append("period")
    if not isinstance(prof.get("billable_default"), bool):
        out.append("billable_default")
    return out


def refuse_unset(ps: Path) -> int | None:
    """Exit code 4 with the reason on stderr when time's setup is not finished; None when it is."""
    missing = setup_missing(profile(ps))
    if not missing:
        return None
    print(f"time's setup is not finished: {', '.join(missing)} not set (finish it on the Time screen, or with "
          "time-onboarding); nothing is done until then", file=sys.stderr)
    return 4


def event_path(event_id: str) -> str:
    m = EVENT_ID.match(event_id)
    if not m:
        raise ValueError(f"event id {event_id!r} is not YYYY-MM-DD-<slug>")
    return f"time/events/{m.group(1)}-{m.group(2)}/{event_id}.yaml"


def events(ps: Path) -> dict[str, dict]:
    out = {}
    for f in sorted((ps / "time" / "events").glob("*/*.yaml")):
        d = yload(f) or {}
        out[d.get("id") or f.stem] = d | {"_path": str(f.relative_to(ps))}
    return out


def worklog(ps: Path) -> list[dict]:
    """Every worklog line, oldest month first, in file order. Unparseable lines come back as {'_bad': text}."""
    lines = []
    for f in sorted((ps / "time" / "worklog").glob("*.ndjson")):
        for n, raw in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if not raw.strip():
                continue
            try:
                d = json.loads(raw)
            except json.JSONDecodeError:
                d = {"_bad": raw}
            d["_where"] = f"{f.relative_to(ps)}:{n}"
            lines.append(d)
    return lines


def is_entry(line: dict) -> bool:
    return "_bad" not in line and line.get("line", "entry") == "entry"


def live_entries(lines: list[dict]) -> list[dict]:
    """Entries netted: a superseded entry drops out; a superseding entry with seconds 0 is a discard."""
    entries = [x for x in lines if is_entry(x)]
    superseded = {s for x in entries for s in superseded_by(x)}
    return [x for x in entries if x.get("id") not in superseded and (x.get("seconds") or 0) > 0]


def superseded_by(x: dict) -> list[str]:
    """The ids one line replaces: `supersedes` is one id, or a list when a correction replaces a whole split."""
    s = x.get("supersedes")
    return [s] if isinstance(s, str) else [i for i in s or [] if i]


def live_lines(ps: Path, event_id: str, person: str) -> list[str]:
    """A person's live entry ids on one event: what a correction of that attestation must supersede, all of them."""
    return [x["id"] for x in live_entries(worklog(ps)) if x.get("event") == event_id and x.get("person") == person]


def stamped_periods(lines: list[dict]) -> dict[str, str]:
    """entry id → period start, from period.closed lines (a period is stamped by a line, never by an edit)."""
    out = {}
    for x in lines:
        if x.get("line") == "period.closed":
            for eid in x.get("entries", []):
                out[eid] = x.get("period")
    return out


# ── intervals ───────────────────────────────────────────────────────────────────────────────────────
def _ts(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()


def attended_seconds(intervals, gap: int = 600) -> int:
    """Union of [start, end] intervals across sessions; a gap up to `gap` seconds between two is kept.
    Three parallel sessions in one hour are one hour (spec §4)."""
    spans = sorted((_ts(a), _ts(b)) for a, b in intervals if _ts(b) > _ts(a))
    total, cur = 0.0, None
    for a, b in spans:
        if cur and a <= cur[1] + gap:
            cur[1] = max(cur[1], b)
        else:
            if cur:
                total += cur[1] - cur[0]
            cur = [a, b]
    if cur:
        total += cur[1] - cur[0]
    return int(round(total))


WINDOW_GAP = 1800


def window(intervals, gap: int = WINDOW_GAP) -> dict:
    """The working window: the stretches someone was on the work, on and off, with breaks longer than `gap` cut out.
    Unlike attended time it keeps the machine's own running time and the short pauses between turns: a day of
    sessions, builds and commits that ran from 09:00 to 12:30 with ten-minute pauses is one 3.5-hour block.
    A commit (start == end) is a point that can bridge two blocks. Returns {"blocks": [[start, end], ...], "seconds"}.
    It is a measure beside attended time, never a replacement for it: nobody attests a window."""
    spans = sorted((_ts(a), _ts(b if b else a)) for a, b in intervals if a)
    blocks: list[list[float]] = []
    for a, b in spans:
        b = max(a, b)
        if blocks and a <= blocks[-1][1] + gap:
            blocks[-1][1] = max(blocks[-1][1], b)
        else:
            blocks.append([a, b])
    iso = lambda x: dt.datetime.fromtimestamp(x, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    return {"blocks": [[iso(a), iso(b)] for a, b in blocks],
            "seconds": int(round(sum(b - a for a, b in blocks)))}


# ── writing (what to write; the memory layer writes it) ─────────────────────────────────────────────
def entry_id(event_id: str, person: str, alloc: dict, attested_at: str) -> str:
    h = hashlib.sha256(json.dumps([event_id, person, alloc, attested_at], sort_keys=True).encode()).hexdigest()[:8]
    return f"TE-{event_id[:10]}-{h}"


def billable_for(prof: dict, milestone: str | None) -> bool:
    if not milestone or milestone == UNASSIGNED:
        return False
    over = (prof.get("milestones") or {}).get(milestone) or {}
    return bool(over.get("billable", prof.get("billable_default", False)))


def entries_for(ev: dict, person: str, attested_at: str, prof: dict, seconds: int | None = None,
                split: list[dict] | None = None, supersedes: str | list[str] | None = None) -> list[dict]:
    """The lines one person's attestation of one event writes: one per allocation line, seconds divided by share."""
    part = next((p for p in ev.get("participants", []) if p.get("person") == person), None)
    if part is None:
        raise ValueError(f"{person} is not a participant in {ev.get('id')}")
    if part.get("mode") == "agent":
        raise ValueError("agent time is recorded on the event and never written as a person's entry")
    if seconds is None and (part.get("needs_hours") or part.get("seconds") is None):
        raise ValueError(f"{person}'s row on {ev.get('id')} has no hours yet: the person enters them before attesting")
    total = int(seconds if seconds is not None else part.get("seconds") or 0)
    alloc = split or ev.get("allocation") or [{"milestone": UNASSIGNED, "share": 1}]
    shares = [float(a.get("share", 1)) for a in alloc]
    if abs(sum(shares) - 1) > 1e-6:
        raise ValueError(f"allocation shares sum to {sum(shares)}, not 1")
    tags = sred_tags(ev)
    out, given = [], 0
    for i, a in enumerate(alloc):
        secs = total - given if i == len(alloc) - 1 else int(round(total * shares[i]))
        given += secs
        al = {"milestone": a.get("milestone") or UNASSIGNED, "work_package": a.get("work_package"),
              "refs": list(a.get("refs") or [])}
        out.append({
            "line": "entry",
            "id": entry_id(ev["id"], person, al | {"i": i}, attested_at),
            "event": ev["id"], "person": person, "role": part.get("role"),
            "start": str(ev.get("start")), "seconds": secs, "type": ev.get("type"), "stage": ev.get("stage"),
            "mode": "attended", "allocation": al, "billable": billable_for(prof, al["milestone"]),
            "evidence": list(ev.get("evidence") or []), "source": ev.get("source"),
            "confidence": ev.get("confidence"), "attested_by": person, "attested_at": attested_at,
            # SR&ED tags are frozen on the entry when it is attested (W-325): a later edit to the event never moves hours
            **({"sred": tags} if tags else {}),
            # the first new line carries every id it replaces, so a corrected split leaves no old line live
            "supersedes": (supersedes if isinstance(supersedes, str) or not supersedes
                           else (supersedes[0] if len(supersedes) == 1 else list(supersedes))) if i == 0 else None,
        })
    return out


def sred_tags(ev: dict) -> dict:
    """The SR&ED uncertainties (TU-NN) and experiments (EX-NN) an event is tagged with, from its `sred: {tu: [], ex: []}`.
    Not client references: they never go in an allocation's refs. Empty when there are none."""
    s = ev.get("sred") or {}
    return {k: sorted({str(v).upper() for v in s.get(k) or []}) for k in ("tu", "ex") if s.get(k)}


def worklog_path(attested_at: str) -> str:
    return f"time/worklog/{attested_at[:7]}.ndjson"


# ── totals ──────────────────────────────────────────────────────────────────────────────────────────
def totals(ps: Path, frm: str | None = None, to: str | None = None, by: str = "milestone") -> dict:
    lines = worklog(ps)
    live = [x for x in live_entries(lines) if (not frm or x["start"][:10] >= frm) and (not to or x["start"][:10] <= to)]
    rows: dict[str, int] = {}
    for x in live:
        key = (x.get("allocation") or {}).get(by) if by in ("milestone", "work_package") else x.get(by)
        rows[key or UNASSIGNED] = rows.get(key or UNASSIGNED, 0) + int(x["seconds"])
    drafted = 0
    for ev in events(ps).values():
        d = str(ev.get("start", ""))[:10]
        if (frm and d < frm) or (to and d > to):
            continue
        drafted += sum(int(p.get("seconds") or 0) for p in ev.get("participants", [])
                       if p.get("mode") != "agent" and not p.get("attested") and not p.get("expired"))
    return {"by": by, "attested_seconds": sum(rows.values()), "unassigned_seconds": rows.get(UNASSIGNED, 0),
            "unattested_seconds": drafted, "rows": dict(sorted(rows.items(), key=lambda kv: -kv[1]))}


def day(ps: Path, person: str, date: str) -> dict:
    attested = [x for x in live_entries(worklog(ps)) if x["person"] == person and x["start"][:10] == date]
    drafts = yload(ps / "time" / "drafts" / person / f"{date}.yaml") or {}
    open_rows = [r for r in drafts.get("rows", []) if r.get("state", "open") == "open"]
    return {"person": person, "date": date,
            "attested_seconds": sum(x["seconds"] for x in attested),
            "unassigned_seconds": sum(x["seconds"] for x in attested if x["allocation"]["milestone"] == UNASSIGNED),
            "needs_decision": [r for r in open_rows if r.get("confidence") != "evidenced" or not r.get("milestone")],
            "clean": [r for r in open_rows if r.get("confidence") == "evidenced" and r.get("milestone")],
            "entries": attested}


def hhmm(seconds: int) -> str:
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}"


# ── CLI ─────────────────────────────────────────────────────────────────────────────────────────────
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("entries"); e.add_argument("ps"); e.add_argument("event"); e.add_argument("--person", required=True)
    e.add_argument("--attested-at"); e.add_argument("--seconds", type=int); e.add_argument("--split"); e.add_argument("--supersedes")
    e.add_argument("--correct", action="store_true", help="supersede every live line of this person on this event")
    t = sub.add_parser("totals"); t.add_argument("ps"); t.add_argument("--from", dest="frm"); t.add_argument("--to")
    t.add_argument("--by", default="milestone", choices=["milestone", "work_package", "person", "type", "role"])
    d = sub.add_parser("day"); d.add_argument("ps"); d.add_argument("--person", required=True); d.add_argument("--date")
    a = sub.add_parser("attended"); a.add_argument("file"); a.add_argument("--gap", type=int, default=600)
    p = sub.add_parser("event-path"); p.add_argument("id")
    args = ap.parse_args(argv)

    if args.cmd == "event-path":
        print(event_path(args.id)); return 0
    if args.cmd == "attended":
        print(attended_seconds(json.loads(Path(args.file).read_text()), args.gap)); return 0
    ps = Path(args.ps)
    if args.cmd == "entries":
        evs = events(ps)
        if args.event not in evs:
            print(f"no event {args.event}", file=sys.stderr); return 1
        when = args.attested_at or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        split = None
        if args.split:
            split = []
            for part in args.split.split(","):
                wp, share = part.split("=")
                base = (evs[args.event].get("allocation") or [{}])[0]
                split.append({"milestone": base.get("milestone"), "work_package": wp, "refs": base.get("refs"), "share": float(share)})
        sup = args.supersedes
        if args.correct:
            sup = live_lines(ps, args.event, args.person)
            if not sup:
                print(f"{args.person} has no live entry on {args.event} to correct", file=sys.stderr); return 1
        for line in entries_for(evs[args.event], args.person, when, profile(ps), args.seconds, split, sup):
            print(json.dumps(line, ensure_ascii=False))
        return 0
    if args.cmd == "totals":
        print(json.dumps(totals(ps, args.frm, args.to, args.by), indent=1)); return 0
    if args.cmd == "day":
        print(json.dumps(day(ps, args.person, args.date or dt.date.today().isoformat()), indent=1, default=str)); return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
