#!/usr/bin/env python3
"""hook — the real-time session adapter (docs/TIMEKEEPING-SPEC.md §4 real time, ruling T-D3; W-318).

Claude Code runs it on four hook events, with the event's JSON on stdin:

    SessionStart  UserPromptSubmit  Stop  SessionEnd

    python3 hook.py                      (as the hook command: reads stdin, appends one line, prints nothing)
    python3 hook.py map --person P --project ORG/P --folder PATH [--folder …] [--tz ZONE]   folder → project map
    python3 hook.py install              print the settings.json "hooks" block for this machine (merged on the person's yes)
    python3 hook.py rows --project P --day D                                  the day's cc-lane rows, from the log
    python3 hook.py task [W-NN | --clear] [--project P | --folder PATH]       the work package you are on (T-D28)

Only metadata is kept, one line per event: time, event, session id, folder, branch, person and, at Stop, the turn's
token counts read from the transcript's usage fields, and the turn's work package (`task`): the person's own marker
(`hook.py task W-NN`), else a W-NN in the branch name. Only the code is kept. Never the prompt (UserPromptSubmit carries it; it is dropped),
never a reply, a tool call or a file. A folder that is not in this machine's map is not recorded at all, and with no
map the hook does nothing: nothing is captured until the person sets it up, and never on a client machine until that
client agrees (the time profile records the agreement).

The log is private: <store>/<project>/hooklog/<day>.ndjson under ~/.project-state/time (PS_TIME_STORE overrides),
mode 0600. `rows` turns a day of it into the same cc-lane rows capture.py derives from transcripts: prompt to stop is
a turn; the first 10 minutes are attended and the rest of a longer unprompted run is agent time. Parallel sessions
are counted once later, when timecore unions the person's intervals (gaps of 10 minutes or less kept).

Plain Python, no shell: the same file runs on macOS, Linux and Windows. The hook never fails a session: any error is
swallowed and the hook exits 0.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cp  # noqa: E402

EVENTS = {"SessionStart": "start", "UserPromptSubmit": "prompt", "Stop": "stop", "SessionEnd": "end"}
TASK = re.compile(r"\bW-(\d{2,})\b", re.I)
USAGE = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def base() -> Path:
    return Path(os.environ.get("PS_TIME_STORE") or Path.home() / ".project-state" / "time")


def map_file() -> Path:
    return base() / "hook-map.json"


def log_dir(project: str) -> Path:
    return base() / project.replace("/", "__") / "hooklog"


def task_file(project: str) -> Path:
    return base() / project.replace("/", "__") / "task.json"


def task_of(project: str, branch: str | None) -> tuple[str | None, str | None]:
    """The turn's work package and where it came from: the person's marker, else a W-NN in the branch name."""
    mk = cp_yload_json(task_file(project))
    if mk.get("task"):
        return mk["task"], "marker"
    hit = TASK.search(branch or "")
    return (f"W-{hit.group(1)}", "branch") if hit else (None, None)


def set_task(project: str, task: str | None) -> dict:
    """Set (or, with None, clear) the person's marker for a project on this machine."""
    f = task_file(project)
    if not task:
        f.unlink(missing_ok=True)
        return {"project": project, "task": None}
    hit = TASK.fullmatch(task.strip())
    if not hit:
        raise SystemExit(f"not a work package: {task!r} (expected W-NN)")
    m = {"project": project, "task": f"W-{hit.group(1)}", "since": cp._iso(_now())}
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(m) + "\n", encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return m


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _real(p: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.expanduser(p or "")))


def project_for(folder: str, m: dict) -> tuple[str, str] | None:
    """The project and person this folder belongs to; the longest matching folder wins."""
    f = _real(folder)
    best = None
    for p in m.get("projects") or []:
        for root in p.get("folders") or []:
            r = _real(root)
            if f == r or f.startswith(r.rstrip(os.sep) + os.sep):
                if best is None or len(r) > best[0]:
                    best = (len(r), p["project"], p.get("person") or m.get("person"))
    return (best[1], best[2]) if best and best[2] else None


def branch_of(folder: str) -> str | None:
    """The checked-out branch, read from .git/HEAD (a worktree's .git file points at its gitdir). No git process."""
    d = Path(_real(folder))
    for cand in [d, *d.parents]:
        g = cand / ".git"
        try:
            if g.is_file():
                line = g.read_text(encoding="utf-8").strip()
                if not line.startswith("gitdir:"):
                    return None
                g = Path(line[7:].strip())
                if not g.is_absolute():
                    g = (cand / g).resolve()
            if (g / "HEAD").is_file():
                head = (g / "HEAD").read_text(encoding="utf-8").strip()
                return head[16:] if head.startswith("ref: refs/heads/") else None
        except OSError:
            return None
    return None


def turn_tokens(transcript: str) -> dict:
    """Token counts of the last turn: assistant messages after the last real prompt, each message id once."""
    out = {k: 0 for k in USAGE}
    try:
        lines = Path(transcript).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    seen, msgs, model = set(), [], None
    for raw in reversed(lines):
        try:
            x = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if x.get("isSidechain"):
            continue
        if cp._is_prompt(x):
            break
        m = (x.get("message") or {}) if x.get("type") == "assistant" else {}
        model = m.get("model") or model  # a message is streamed as several lines; any of them may carry the model
        if m.get("id") and m["id"] not in seen:
            seen.add(m["id"])
            msgs.append(m)
    for m in msgs:
        u = m.get("usage") or {}
        for k in USAGE:
            out[k] += int(u.get(k) or 0)
    out["model"] = model
    return out


def record(payload: dict, now: dt.datetime | None = None) -> Path | None:
    """Append one metadata line for a hook event; returns the log file, or None when nothing is recorded."""
    ev = EVENTS.get(payload.get("hook_event_name"))
    if not ev:
        return None
    m = cp_yload_json(map_file())
    if not m:
        return None
    folder = payload.get("cwd") or os.getcwd()
    hit = project_for(folder, m)
    if not hit:
        return None
    project, person = hit
    now = now or _now()
    line = {"ts": cp._iso(now), "event": ev, "session": payload.get("session_id"), "folder": folder,
            "branch": branch_of(folder), "person": person}
    if ev in ("prompt", "stop"):
        task, source = task_of(project, line["branch"])
        if task:
            line["task"], line["task_from"] = task, source
    if ev == "stop" and payload.get("transcript_path"):
        t = turn_tokens(payload["transcript_path"])
        line["tokens"] = sum(t[k] for k in USAGE)
        line["usage"] = {k: t[k] for k in USAGE if t[k]}
        if t.get("model"):
            line["model"] = t["model"]
    if ev == "end" and payload.get("reason"):
        line["reason"] = str(payload["reason"])[:40]
    d = log_dir(project)
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{line['ts'][:10]}.ndjson"
    fresh = not f.exists()
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    if fresh:
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
    return f


def cp_yload_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def rows(project: str, day: str) -> list[dict]:
    """A day of hook lines → cc-lane rows (capture.py's shape). A turn belongs to the day of its prompt; its Stop may
    be in the next day's file (UTC midnight falls mid-afternoon in the Americas), so that file is read too."""
    d = dt.date.fromisoformat(day)
    lines = []
    # the log is filed by UTC day; the person's day (capture.zone) can start or end in either neighbour
    for f in (log_dir(project) / f"{d + dt.timedelta(days=k)}.ndjson" for k in (-1, 0, 1)):
        if f.exists():
            for raw in f.read_text(encoding="utf-8").splitlines():
                try:
                    lines.append(json.loads(raw))
                except json.JSONDecodeError:
                    continue
    by: dict[str, list[dict]] = {}
    for x in sorted(lines, key=lambda x: x["ts"]):
        by.setdefault(x.get("session") or "?", []).append(x)
    out = []
    for sid, evs in by.items():
        cur = None
        for x in evs:
            if x["event"] == "prompt":
                if cur:  # a prompt while a turn is open: the earlier one was interrupted (no Stop fires then)
                    out += _turn(cur, x["ts"], None, sid, day, interrupted=True)
                cur = x
            elif x["event"] in ("stop", "end") and cur:
                out += _turn(cur, x["ts"], x if x["event"] == "stop" else None, sid, day, interrupted=x["event"] == "end")
                cur = None
        if cur:  # no stop yet (still running, or killed): count the prompt instant only; the next run fills it in
            out += _turn(cur, cur["ts"], None, sid, day)
    return sorted(out, key=lambda r: (r["start"], r["pointer"]))


def _turn(p: dict, end_ts: str, stop: dict | None, sid: str, day: str, interrupted: bool = False) -> list[dict]:
    if cp.day_of(cp._t(p["ts"])) != day:
        return []
    s, e = cp._t(p["ts"]), max(cp._t(end_ts), cp._t(p["ts"]))
    split = s + dt.timedelta(seconds=cp.AGENT_AFTER)
    if interrupted:  # no Stop: when it ended is unknown, so count at most the first 10 minutes, and no agent time
        e = min(e, split)
    b = {"pointer": f"cc:{sid}", "session": sid, "folder": p.get("folder"), "branch": p.get("branch"),
         "model": (stop or {}).get("model")}
    # the turn serves the task set when it was prompted; a Stop line carries one only when the prompt had none
    src = p if p.get("task") else (stop or {})
    if src.get("task"):
        b["task"], b["task_from"] = src["task"], src.get("task_from")
    r = [b | {"start": cp._iso(s), "end": cp._iso(min(e, split)), "mode": "attended",
              "tokens": int((stop or {}).get("tokens") or 0)}]
    if e > split:
        r.append(b | {"start": cp._iso(split), "end": cp._iso(e), "mode": "agent", "tokens": 0})
    return r


def bin_dir() -> Path:
    return base() / "bin"


def install_block() -> dict:
    """Copy the hook (and capture.py, which it imports) to a folder no plugin update removes, and point at the copy:
    the plugin's own folder is versioned and goes away at the next update."""
    import shutil
    here = Path(__file__).resolve().parent
    bin_dir().mkdir(parents=True, exist_ok=True)
    for name in ("hook.py", "capture.py"):
        shutil.copyfile(here / name, bin_dir() / name)
    cmd = f'"{sys.executable}" "{bin_dir() / "hook.py"}"'
    return {"hooks": {name: [{"hooks": [{"type": "command", "command": cmd, "timeout": 10}]}] for name in EVENTS}}


def local_zone() -> str | None:
    """This machine's IANA zone name (macOS and Linux read /etc/localtime; elsewhere $TZ), or None."""
    name = os.environ.get("TZ")
    if not name:
        real = os.path.realpath("/etc/localtime")
        name = real.split("zoneinfo/", 1)[1] if "zoneinfo/" in real else None
    return name or None


def set_map(person: str, project: str, folders: list[str], tz: str | None = None) -> dict:
    m = cp_yload_json(map_file()) or {"person": person, "projects": []}
    m["person"] = m.get("person") or person
    zone_name = tz or m.get("tz") or local_zone()
    if zone_name:  # the person's day is cut in this zone (capture.zone)
        m["tz"] = zone_name
    m["projects"] = [p for p in m.get("projects") or [] if p.get("project") != project]
    m["projects"].append({"project": project, "person": person, "folders": sorted(set(folders))})
    map_file().parent.mkdir(parents=True, exist_ok=True)
    map_file().write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
    try:
        os.chmod(map_file(), 0o600)
    except OSError:
        pass
    return m


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:  # the hook itself: never fail the session, never print
        try:
            record(json.loads(sys.stdin.read() or "{}"))
        except Exception:  # noqa: BLE001
            pass
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("map"); m.add_argument("--person", required=True); m.add_argument("--project", required=True)
    m.add_argument("--folder", action="append", required=True)
    m.add_argument("--tz", help="the person's time zone, e.g. America/Vancouver (default: this machine's)")
    sub.add_parser("install")
    r = sub.add_parser("rows"); r.add_argument("--project", required=True); r.add_argument("--day", required=True)
    r.add_argument("--save", action="store_true", help="write them as the day's cc lane")
    t = sub.add_parser("task", help="set, clear or show the work package you are on")
    t.add_argument("task", nargs="?"); t.add_argument("--clear", action="store_true")
    t.add_argument("--project"); t.add_argument("--folder")
    a = ap.parse_args(argv)
    if a.cmd == "task":
        project = a.project
        if not project:
            hit = project_for(a.folder or os.getcwd(), cp_yload_json(map_file()))
            if not hit:
                raise SystemExit("this folder is not mapped to a project: pass --project, or run hook.py map first")
            project = hit[0]
        if a.clear:
            print(json.dumps(set_task(project, None)))
        elif a.task:
            print(json.dumps(set_task(project, a.task)))
        else:
            print(json.dumps(cp_yload_json(task_file(project)) or {"project": project, "task": None}))
        return 0
    if a.cmd == "map":
        print(json.dumps(set_map(a.person, a.project, a.folder, a.tz), indent=1))
    elif a.cmd == "install":
        print(json.dumps(install_block(), indent=1))
    else:
        rs = rows(a.project, a.day)
        if a.save:
            print(cp.save(a.project, a.day, "cc", rs))
        else:
            print(json.dumps(rs, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
