#!/usr/bin/env python3
"""capture — one person's evidence rows, kept on their own machine (docs/TIMEKEEPING-SPEC.md §2, §3; W-315).

    python3 capture.py store --project ORG/NAME                                  where this person's rows live
    python3 capture.py sessions --project P --day D --folder PATH [--folder …] [--transcripts DIR]
    python3 capture.py git --project P --day D --clone PATH --author EMAIL [--author …]
    python3 capture.py ingest --project P --day D --lane calendar|meetings|slack|gmail|drive|jira|manual < items.json
    python3 capture.py list --project P --day D
    python3 capture.py prune --project P --through D                             drop days already attested

Evidence never enters the project. Rows are written to the person's own store,
    $PS_TIME_STORE (default ~/.project-state/time)/<org>__<name>/evidence/YYYY-MM-DD/<lane>.ndjson
one file per lane per day, rewritten whole on each run, so a re-run never duplicates. A row is
    {"lane", "start", "end", "pointer", ...only the attributes the drafter needs}
and every lane keeps an allowlist of attributes: message text, page content, mail bodies and code are never kept.
The project record is not a lane here: it is shared, and the drafter reads it from the project. The browser and VPN
lanes are local_lanes.py (W-323, W-324): off until the person turns them on.

A day is the person's own calendar day, in their time zone: $PS_TIME_TZ, else the `tz` the hook map records for this
machine (hook.py map sets it from the machine's zone), else UTC. An evening session in Vancouver is that day's work,
not the next day's.

Session transcripts are read for metadata only: timestamps, session id, folder, branch, model and token counts.
A human prompt opens a turn; the turn's run up to 10 minutes is attended, the rest is agent time (spec §4).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LANES = {
    "cc": ["session", "folder", "branch", "mode", "model", "tokens", "task", "task_from"],
    "git": ["commit", "repo", "branch", "subject"],
    "calendar": ["title", "attendees", "event_id"],
    "meetings": ["title", "attendees", "meeting_id"],
    "slack": ["channel", "thread", "count"],
    "gmail": ["thread", "domains", "count"],
    "drive": ["doc", "title"],
    "jira": ["key", "action"],
    "manual": ["what"],
    # local lanes, off until the person turns them on (local_lanes.py, W-323, W-324): never the URL, never the gateway
    "browser": ["domain", "title", "keys", "visits"],
    "vpn": ["profile"],
}
LOCAL = ("browser", "vpn")
AGENT_AFTER = 600
KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d+\b")


def store(project: str) -> Path:
    base = Path(os.environ.get("PS_TIME_STORE") or Path.home() / ".project-state" / "time")
    return base / project.replace("/", "__") / "evidence"


def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def zone() -> dt.tzinfo:
    """The person's time zone (see the module notes). An unknown name falls back to UTC, never fails a capture."""
    name = os.environ.get("PS_TIME_TZ")
    if not name:
        try:
            base = Path(os.environ.get("PS_TIME_STORE") or Path.home() / ".project-state" / "time")
            name = json.loads((base / "hook-map.json").read_text(encoding="utf-8")).get("tz")
        except (OSError, ValueError, AttributeError):
            name = None
    if name:
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(name)
        except Exception:  # noqa: BLE001  (no tz database on this machine, or a bad name)
            pass
    return dt.timezone.utc


def day_of(t: dt.datetime, tz: dt.tzinfo | None = None) -> str:
    return t.astimezone(tz or zone()).date().isoformat()


def day_start(day: str, tz: dt.tzinfo | None = None) -> dt.datetime:
    """Midnight starting `day` in the person's zone, as a UTC instant."""
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(), tz or zone()).astimezone(dt.timezone.utc)


def _t(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def keep(lane: str, row: dict) -> dict:
    allowed = LANES[lane]
    out = {"lane": lane, "start": row["start"], "end": row.get("end") or row["start"], "pointer": row["pointer"]}
    out.update({k: row[k] for k in allowed if row.get(k) not in (None, "", [])})
    return out


def save(project: str, day: str, lane: str, rows: list[dict]) -> Path:
    d = store(project) / day
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{lane}.ndjson"
    rows = sorted((keep(lane, r) for r in rows), key=lambda r: (r["start"], r["pointer"]))
    f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return f


# ── session transcripts ─────────────────────────────────────────────────────────────────────────────
def _is_prompt(x: dict) -> bool:
    if x.get("type") != "user" or x.get("isSidechain") or x.get("isMeta"):
        return False
    c = (x.get("message") or {}).get("content")
    if isinstance(c, str):
        return True
    return isinstance(c, list) and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c)


def _in(folder: str, roots: list[str]) -> bool:
    f = os.path.realpath(os.path.expanduser(folder or ""))
    return any(f == r or f.startswith(r.rstrip("/") + "/") for r in roots)


def sessions(day: str, folders: list[str], transcripts: Path) -> list[dict]:
    roots = [os.path.realpath(os.path.expanduser(f)) for f in folders]
    tz = zone()
    since = day_start(day, tz).timestamp()
    rows = []
    for f in sorted(transcripts.glob("*/*.jsonl")):
        if f.stat().st_mtime < since:
            continue  # untouched since before the day
        turns, cur, seen, meta = [], None, set(), {}
        for raw in f.open(encoding="utf-8", errors="replace"):
            try:
                x = json.loads(raw)
            except json.JSONDecodeError:
                continue
            ts = x.get("timestamp")
            if not ts or x.get("type") not in ("user", "assistant"):
                continue
            if not _in(x.get("cwd", ""), roots):
                continue
            meta = {"session": x.get("sessionId"), "folder": x.get("cwd"), "branch": x.get("gitBranch")}
            if _is_prompt(x):
                cur = {"start": _t(ts), "end": _t(ts), "tokens": 0, "model": None, **meta}
                turns.append(cur)
            elif cur and x["type"] == "assistant":
                cur["end"] = max(cur["end"], _t(ts))
                m = x.get("message") or {}
                if m.get("id") and m["id"] not in seen:
                    seen.add(m["id"])
                    u = m.get("usage") or {}
                    cur["tokens"] += sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens",
                                                                       "cache_creation_input_tokens", "cache_read_input_tokens"))
                    cur["model"] = m.get("model") or cur["model"]
        for t in turns:
            if day_of(t["start"], tz) != day:
                continue
            split = t["start"] + dt.timedelta(seconds=AGENT_AFTER)
            base = {"pointer": f"cc:{t['session']}", "session": t["session"], "folder": t["folder"],
                    "branch": t["branch"], "model": t["model"]}
            rows.append(base | {"start": _iso(t["start"]), "end": _iso(min(t["end"], split)), "mode": "attended",
                                "tokens": t["tokens"]})
            if t["end"] > split:
                rows.append(base | {"start": _iso(split), "end": _iso(t["end"]), "mode": "agent", "tokens": 0})
    return rows


# ── local clones ────────────────────────────────────────────────────────────────────────────────────
def commits(day: str, clone: Path, authors: list[str]) -> list[dict]:
    tz = zone()
    args = ["git", "-C", str(clone), "log", "--all", f"--since={_iso(day_start(day, tz))}",  # committer date: a rebase only moves it later; the day is the author's
            "--format=%H%x1f%ae%x1f%aI%x1f%s%x1f%D"]
    try:
        out = subprocess.run(args, capture_output=True, text=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []
    who = {a.lower() for a in authors}
    rows = []
    for line in out.splitlines():
        h, email, when, subj, refs = (line.split("\x1f") + [""])[:5]
        if email.lower() not in who:
            continue
        t = _iso(_t(when))
        if day_of(_t(when), tz) != day:
            continue
        branch = next((r.strip().replace("HEAD -> ", "") for r in refs.split(",") if r.strip() and "tag:" not in r), None)
        # the subject is kept only for its work-package id and ticket keys
        ids = re.findall(r"\bW-\d{2,}\b", subj) + KEY.findall(subj)
        rows.append({"start": t, "pointer": f"git:{clone.name}@{h[:12]}", "commit": h[:12], "repo": clone.name,
                     "branch": branch, "subject": " ".join(dict.fromkeys(ids)) or None})
    return rows


# ── connector lanes: Claude reads them with the person's own connectors and hands the items here ────
def ingest(lane: str, day: str, items: list[dict]) -> list[dict]:
    if lane not in LANES or lane in ("cc", "git", *LOCAL):
        raise ValueError(f"lane {lane!r} is not an ingest lane")
    rows = []
    for it in items:
        start = it.get("start")
        if not start or "T" not in str(start) or not it.get("pointer"):
            continue  # an all-day item (a date with no time) says nothing about how long anyone worked
        if day_of(_t(start)) != day:
            continue
        row = {"start": _iso(_t(start)), "end": _iso(_t(it["end"])) if it.get("end") else None, "pointer": it["pointer"]}
        if lane == "gmail" and it.get("participants"):
            row["domains"] = sorted({p.split("@")[-1].lower() for p in it["participants"] if "@" in p})
        row.update({k: it[k] for k in LANES[lane] if k in it})
        rows.append(row)
    return rows


def prune(project: str, through: str) -> list[str]:
    gone = []
    for d in sorted(store(project).glob("????-??-??")):
        if d.name <= through:
            for f in d.glob("*.ndjson"):
                f.unlink()
            d.rmdir()
            gone.append(d.name)
    # the session hook's own log (hook.py) is evidence too: kept only until attestation, like the rest
    for f in sorted((store(project).parent / "hooklog").glob("????-??-??.ndjson")):
        if f.stem <= through:
            f.unlink()
            if f.stem not in gone:
                gone.append(f.stem)
    return gone


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("store", "sessions", "git", "ingest", "list", "prune"):
        p = sub.add_parser(name); p.add_argument("--project", required=True)
        if name not in ("store", "prune"):
            p.add_argument("--day", required=True)
    sub.choices["sessions"].add_argument("--folder", action="append", required=True)
    sub.choices["sessions"].add_argument("--transcripts", default=str(Path.home() / ".claude" / "projects"))
    sub.choices["git"].add_argument("--clone", action="append", required=True)
    sub.choices["git"].add_argument("--author", action="append", required=True)
    sub.choices["ingest"].add_argument("--lane", required=True, choices=[l for l in LANES if l not in ("cc", "git", *LOCAL)])
    sub.choices["prune"].add_argument("--through", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "store":
        print(store(a.project)); return 0
    if a.cmd == "sessions":
        rows = sessions(a.day, a.folder, Path(a.transcripts)); f = save(a.project, a.day, "cc", rows)
    elif a.cmd == "git":
        rows = [r for c in a.clone for r in commits(a.day, Path(c), a.author)]; f = save(a.project, a.day, "git", rows)
    elif a.cmd == "ingest":
        rows = ingest(a.lane, a.day, json.load(sys.stdin)); f = save(a.project, a.day, a.lane, rows)
    elif a.cmd == "list":
        d = store(a.project) / a.day
        for f in sorted(d.glob("*.ndjson")) if d.exists() else []:
            print(f.read_text(), end="")
        return 0
    else:
        print(json.dumps(prune(a.project, a.through))); return 0
    print(f"{len(rows)} row(s) → {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
