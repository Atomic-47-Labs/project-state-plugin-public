#!/usr/bin/env python3
"""local_lanes — the browser-history and VPN lanes: per person, off until they turn them on, kept on their machine
(docs/TIMEKEEPING-SPEC.md §3, ruling T-D8; W-323, W-324).

    python3 local_lanes.py on  --project ORG/P --lane browser|vpn --machine own|client
    python3 local_lanes.py off --project ORG/P --lane browser|vpn
    python3 local_lanes.py status --project ORG/P
    python3 local_lanes.py browser --project ORG/P --ps <project-state> --day D [--history FILE …]
    python3 local_lanes.py vpn     --project ORG/P --ps <project-state> --day D [--log FILE …]

Both lanes refuse to run until the person turns them on. On a machine a client owns or manages, turning one on is
refused unless the project's profile records that client's agreement (`local_lanes.client_machines: true`).

Browser: reads a copy of the local Chrome, Edge or Safari history for one day, keeps visits to the profile's allowlisted
domains only (`browser.domains`, a domain or any of its subdomains) and drops every other visit as it is read. The URL is
never kept: the domain is. The page title is kept, cut to ticket keys, or dropped, as `browser.titles` says (default
ticket_keys). Visits to one domain with gaps under ten minutes form one span; ticket keys become client references.

VPN: reads the VPN client's own log for connect and disconnect spans. Only connections whose profile name the project
lists (`vpn.profiles`) are kept, by that name; the gateway's address is never kept. A span bounds the time the person
could have been on a client's systems; it never becomes time by itself: the drafter marks a browser row that falls
outside every VPN span of its day.

Juniper Secure Connect (NCP) is read first: on macOS its daily logs are /Library/Logs/Juniper/ncpmonYYMMDD.log, lines
"DD.MM.YY HH:MM:SS  text" in local time, kept about ten days. Its Windows location is not yet confirmed: pass --log.
Rows go to the person's own evidence store (capture.py), one file per lane per day, 0600, never sent raw.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cp  # noqa: E402
import timecore as tc  # noqa: E402

GAP = 600
CHROME_EPOCH = dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc)
SAFARI_EPOCH = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc)
TITLES = ("keep", "ticket_keys", "drop")


# ── the person's switches ───────────────────────────────────────────────────────────────────────────
def _switch_file(project: str) -> Path:
    return cp.store(project).parent / "lanes.json"


def switches(project: str) -> dict:
    f = _switch_file(project)
    try:
        return json.loads(f.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def turn(project: str, lane: str, on: bool, machine: str | None = None, prof: dict | None = None) -> dict:
    if lane not in ("browser", "vpn"):
        raise ValueError(f"{lane!r} is not a local lane")
    s = switches(project)
    if on:
        if machine not in ("own", "client"):
            raise ValueError("say whose machine this is: --machine own or --machine client")
        if machine == "client" and not ((prof or {}).get("local_lanes") or {}).get("client_machines"):
            raise PermissionError("this is a client's machine and the project records no agreement from that client "
                                  "(time/profile.yaml local_lanes.client_machines): the lane stays off")
        s[lane] = {"on": True, "machine": machine, "since": dt.date.today().isoformat()}
    else:
        s.pop(lane, None)
    f = _switch_file(project)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(s, indent=1))
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return s


def _require(project: str, lane: str, prof: dict) -> None:
    sw = switches(project).get(lane) or {}
    if not sw.get("on"):
        raise PermissionError(f"the {lane} lane is off for you on {project}: turn it on with `local_lanes.py on --lane {lane}`")
    if sw.get("machine") == "client" and not (prof.get("local_lanes") or {}).get("client_machines"):
        raise PermissionError(f"the {lane} lane was turned on for a client's machine and the project no longer records "
                              "that client's agreement: nothing was read")


def _day_bounds(day: str) -> tuple[dt.datetime, dt.datetime]:
    """The day as a UTC day, as every other lane files it (capture.ingest, the drafter): a row lands in the folder of
    the UTC date it starts on, whatever the machine's time zone."""
    lo = dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc)
    return lo, lo + dt.timedelta(days=1)


# ── browser history ─────────────────────────────────────────────────────────────────────────────────
def history_files() -> list[Path]:
    home = Path.home()
    pats = [home / "Library/Application Support/Google/Chrome/*/History",
            home / "Library/Application Support/Microsoft Edge/*/History",
            home / "Library/Safari/History.db"]
    if os.environ.get("LOCALAPPDATA"):
        la = Path(os.environ["LOCALAPPDATA"])
        pats += [la / "Google/Chrome/User Data/*/History", la / "Microsoft/Edge/User Data/*/History"]
    return [Path(p) for pat in pats for p in sorted(glob.glob(str(pat)))]


def allowed(host: str, domains: list[str]) -> str | None:
    host = (host or "").lower().rstrip(".")
    for d in domains:
        d = str(d).lower().strip().lstrip(".")
        if d and (host == d or host.endswith("." + d)):
            return d
    return None


def visits(path: Path, lo: dt.datetime, hi: dt.datetime) -> list[tuple[dt.datetime, str, str]]:
    """(when, url, title) for one day, from a copy of the history file (the browser holds a lock on the original).
    The write-ahead log and journal are copied beside it: Safari keeps its newest visits in History.db-wal until a
    checkpoint, and a copy without it would miss them."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "h.db"
        shutil.copy2(path, copy)
        for suffix in ("-wal", "-shm", "-journal"):
            side = Path(str(path) + suffix)
            if side.exists():
                shutil.copy2(side, Path(str(copy) + suffix))
        con = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
            if "urls" in tables and "visits" in tables:  # Chrome, Edge
                a = int((lo - CHROME_EPOCH).total_seconds() * 1e6); b = int((hi - CHROME_EPOCH).total_seconds() * 1e6)
                rows = con.execute("select v.visit_time, u.url, u.title from visits v join urls u on v.url = u.id "
                                   "where v.visit_time >= ? and v.visit_time < ?", (a, b)).fetchall()
                return [(CHROME_EPOCH + dt.timedelta(microseconds=t), u or "", ti or "") for t, u, ti in rows]
            if "history_items" in tables and "history_visits" in tables:  # Safari
                a = (lo - SAFARI_EPOCH).total_seconds(); b = (hi - SAFARI_EPOCH).total_seconds()
                rows = con.execute("select v.visit_time, i.url, v.title from history_visits v join history_items i "
                                   "on v.history_item = i.id where v.visit_time >= ? and v.visit_time < ?", (a, b)).fetchall()
                return [(SAFARI_EPOCH + dt.timedelta(seconds=t), u or "", ti or "") for t, u, ti in rows]
            return []
        finally:
            con.close()


def browser(day: str, files: list[Path], domains: list[str], titles: str = "ticket_keys") -> list[dict]:
    if titles not in TITLES:
        raise ValueError(f"browser.titles must be one of {', '.join(TITLES)}")
    if not domains:
        return []
    lo, hi = _day_bounds(day)
    kept = []
    for f in files:
        try:
            got = visits(f, lo, hi)
        except (OSError, sqlite3.Error) as e:
            # one browser's history unreadable (macOS protects Safari's without Full Disk Access): skip it, keep the rest
            print(f"skipped {f}: {e.__class__.__name__}: {e}", file=sys.stderr)
            continue
        for when, url, title in got:
            d = allowed(urlsplit(url).hostname or "", domains)
            if d:  # every other visit is dropped here, as it is read
                kept.append((when, d, title))
    rows = []
    for d in sorted({k[1] for k in kept}):
        vs = sorted((w, t) for w, dd, t in kept if dd == d)
        span = [vs[0]]
        for v in vs[1:] + [None]:
            if v is not None and (v[0] - span[-1][0]).total_seconds() < GAP:
                span.append(v)
                continue
            s, e = span[0][0], max(span[-1][0], span[0][0] + dt.timedelta(seconds=60))
            ts = [t for _, t in span if t]
            keys = sorted({k for t in ts for k in cp.KEY.findall(t)})
            row = {"start": cp._iso(s), "end": cp._iso(e), "pointer": f"web:{d}:{cp._iso(s)}", "domain": d,
                   "visits": len(span), "keys": keys if titles != "drop" else []}
            if titles == "keep" and ts:
                row["title"] = ts[-1][:200]
            rows.append(row)
            if v is not None:
                span = [v]
    return rows


# ── VPN log ─────────────────────────────────────────────────────────────────────────────────────────
NCP_LINE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{2}) (\d{2}):(\d{2}):(\d{2})\s+(.*)$")
NCP_UP = re.compile(r"IPSec: Connected to \S*?/(?P<profile>[^\s/]+) on channel (?P<ch>\d+)")
NCP_DOWN = re.compile(r"IPSec: Disconnected from \S*?/(?P<profile>[^\s/]+) on channel (?P<ch>\d+)")


def vpn_logs(day: str) -> list[Path]:
    """Juniper Secure Connect's daily logs on macOS, named by local date: the day before, the day and the day after,
    since a UTC day straddles two local days and a connection can span midnight."""
    d = dt.date.fromisoformat(day)
    out = []
    for x in (d - dt.timedelta(days=1), d, d + dt.timedelta(days=1)):
        f = Path("/Library/Logs/Juniper") / f"ncpmon{x.strftime('%y%m%d')}.log"
        if f.exists():
            out.append(f)
    return out


def vpn(day: str, files: list[Path], profiles: list[str]) -> list[dict]:
    want = {str(p).casefold() for p in profiles or []}
    if not want:
        return []
    lo, hi = _day_bounds(day)
    events, last = [], None
    for f in files:
        for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
            m = NCP_LINE.match(raw)
            if not m:
                continue
            dd, mo, yy, H, M, S, text = m.groups()
            when = dt.datetime(2000 + int(yy), int(mo), int(dd), int(H), int(M), int(S)).astimezone()  # local time
            last = max(last, when) if last else when
            for kind, rx in (("up", NCP_UP), ("down", NCP_DOWN)):
                x = rx.search(text)
                if x and x["profile"].casefold() in want:
                    events.append((when.astimezone(dt.timezone.utc), kind, x["profile"], x["ch"]))
    events.sort()
    rows, open_ = [], {}
    for when, kind, prof_name, ch in events:
        k = (prof_name.casefold(), ch)
        if kind == "up":
            open_.setdefault(k, (when, prof_name))
        elif k in open_:
            s, name = open_.pop(k)
            rows.append((s, when, name))
    # still connected when the log ends: up to now if that is today; otherwise to the log's last line, since a client
    # that stopped writing (a sleep, a crash) says nothing about the hours after it
    now = dt.datetime.now(dt.timezone.utc)
    last_utc = last.astimezone(dt.timezone.utc) if last else lo
    for s, name in open_.values():
        rows.append((s, min(hi, now) if lo <= now < hi else min(hi, max(s, last_utc)), name))
    out = []
    for s, e, name in sorted(rows):
        s, e = max(s, lo), min(e, hi)  # the part inside this day
        if e > s:
            out.append({"start": cp._iso(s), "end": cp._iso(e), "pointer": f"vpn:{name}:{cp._iso(s)}", "profile": name})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("on", "off", "status", "browser", "vpn"):
        p = sub.add_parser(name); p.add_argument("--project", required=True)
        if name in ("on", "off"):
            p.add_argument("--lane", required=True, choices=["browser", "vpn"])
        if name in ("on", "browser", "vpn"):
            p.add_argument("--ps", help="the project-state folder (for the profile)")
        if name in ("browser", "vpn"):
            p.add_argument("--day", required=True)
    sub.choices["on"].add_argument("--machine", required=True, choices=["own", "client"])
    sub.choices["browser"].add_argument("--history", action="append")
    sub.choices["vpn"].add_argument("--log", action="append")
    a = ap.parse_args(argv)
    prof = tc.profile(Path(a.ps)) if getattr(a, "ps", None) else {}
    try:
        if a.cmd == "on":
            print(json.dumps(turn(a.project, a.lane, True, a.machine, prof))); return 0
        if a.cmd == "off":
            print(json.dumps(turn(a.project, a.lane, False))); return 0
        if a.cmd == "status":
            print(json.dumps(switches(a.project), indent=1)); return 0
        _require(a.project, a.cmd, prof)
        if a.cmd == "browser":
            b = prof.get("browser") or {}
            files = [Path(x) for x in a.history] if a.history else history_files()
            rows = browser(a.day, files, b.get("domains") or [], b.get("titles") or "ticket_keys")
        else:
            files = [Path(x) for x in a.log] if a.log else vpn_logs(a.day)
            rows = vpn(a.day, files, (prof.get("vpn") or {}).get("profiles") or [])
    except PermissionError as e:
        print(str(e), file=sys.stderr); return 2
    f = cp.save(a.project, a.day, a.cmd, rows)
    print(f"{len(rows)} row(s) → {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
