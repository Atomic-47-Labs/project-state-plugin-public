"""Routines: a trigger, a piece of work, where its output goes, and how much the PA may do alone.

A routine is a promoted task with a clock attached (docs/05, docs/09). Each routine points at a
pattern in the learning ledger; the ledger's rung decides whether a run is presented for the
person's decision ("supervised", "scheduled") or applied and reported ("automatic").

Triggers:
  after-meeting  a calendar meeting that ended between `grace_minutes` and `lookback_hours` ago,
                 optionally only with outside guests, only recurring, one series, or a title match
  schedule       given weekdays at a local time, once per day
  threshold      a signal count over a limit (e.g. a project inbox with more than 10 documents)

The tick is cheap by design: it reads a small calendar fetch and the routine files, works out
which jobs are due, claims them so a second tick cannot repeat them, and prints them. When nothing
is due it prints nothing and the session ends.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Optional

import yaml

import ledger
from pa_lib import Lock, atomic_write_text, now_iso, parse_ts, slug

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "routines"
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
KEEP_HANDLED = 300
KEEP_RUNS = 30


def _dir(root: Path) -> Path:
    return root / "routines"


def load(root: Path, rid: str) -> dict:
    p = _dir(root) / f"{rid}.yaml"
    if not p.exists():
        raise KeyError(f"no routine {rid}")
    return yaml.safe_load(p.read_text()) or {}


def save(root: Path, r: dict) -> None:
    atomic_write_text(_dir(root) / f"{r['id']}.yaml", yaml.safe_dump(r, sort_keys=False, allow_unicode=True, width=100))


def all_routines(root: Path) -> list[dict]:
    out = []
    for p in sorted(_dir(root).glob("*.yaml")):
        r = yaml.safe_load(p.read_text()) or {}
        if r.get("trigger"):           # skip records that are not routines of this shape
            out.append(r)
    return out


def templates() -> dict[str, dict]:
    out = {}
    for p in sorted(TEMPLATES.glob("*.yaml")):
        t = yaml.safe_load(p.read_text()) or {}
        if t.get("trigger"):
            out[t["id"]] = t
    return out


def check(r: dict) -> list[str]:
    errs = []
    for k in ("id", "title", "trigger", "work", "class"):
        if not r.get(k):
            errs.append(f"missing {k}")
    t = r.get("trigger") or {}
    if t.get("type") not in ("after-meeting", "schedule", "threshold", "watch"):
        errs.append(f"unknown trigger type {t.get('type')!r}")
    if t.get("type") == "watch":
        import watch   # local import: watch imports work orders and decisions, which routines does not need
        errs.extend(watch.check_trigger(t, r.get("work") or {}))
        if r.get("class") not in ledger.CLASS_CEILING:
            errs.append(f"unknown class {r.get('class')!r}")
        return errs
    if t.get("type") == "schedule":
        if not t.get("days") or any(d not in DAYS for d in t["days"]):
            errs.append("a schedule needs days from mon..sun")
        if not t.get("at"):
            errs.append("a schedule needs a local time 'at'")
    if r.get("class") not in ledger.CLASS_CEILING:
        errs.append(f"unknown class {r.get('class')!r}")
    w = r.get("work") or {}
    for k in ("lane", "kind"):
        if not w.get(k):
            errs.append(f"work needs {k}")
    return errs


def pattern_of(r: dict) -> str:
    w = r["work"]
    if (r.get("trigger") or {}).get("type") == "watch":
        return f"watch.{w['kind']}.{r['trigger'].get('source')}"
    return f"{w['lane']}.{w['kind']}.{w.get('context') or 'general'}"


def add(root: Path, r: dict, *, by: str, origin: str = "asked") -> dict:
    """Turn a routine on. Asking for it counts as the person's yes, so its task starts at
    'supervised': it runs on its trigger and every output still waits for a decision."""
    errs = check(r)
    if errs:
        raise ValueError("routine not valid:\n  " + "\n  ".join(errs))
    r = dict(r)
    r.setdefault("enabled", True)
    r["created"] = r.get("created") or now_iso()
    r["created_by"] = by
    r["origin"] = origin
    r.setdefault("handled", {})
    r.setdefault("runs", [])
    r.setdefault("last_run", None)
    with Lock(root, "routines", actor="routines.add"):
        if (_dir(root) / f"{r['id']}.yaml").exists():
            raise ValueError(f"routine {r['id']} already exists; use 'routine on/off'")
        save(root, r)
    pat = ledger.ensure_supervised(root, pattern_of(r), r["class"], by=by, description=r["title"])
    r["pattern"] = pat["key"]
    save(root, r)
    return r


def toggle(root: Path, rid: str, on: bool) -> dict:
    with Lock(root, "routines", actor="routines.toggle"):
        r = load(root, rid)
        r["enabled"] = on
        save(root, r)
    return r


def mode(root: Path, r: dict) -> str:
    """'apply' only when the ledger has the task at 'automatic'; otherwise 'present'."""
    pat = ledger.load(root, r.get("pattern") or pattern_of(r))
    return "apply" if pat and pat.get("rung") == "automatic" else "present"


# ─── Matching and due jobs ────────────────────────────────────────────────────

def matches_meeting(r: dict, m: dict) -> bool:
    t = r.get("trigger") or {}
    if t.get("type") != "after-meeting":
        return False
    if t.get("external") and not m.get("external"):
        return False
    if t.get("recurring_only") and not m.get("recurring"):
        return False
    if t.get("series") and m.get("series") != t["series"]:
        return False
    if t.get("title_contains") and str(t["title_contains"]).lower() not in str(m.get("title") or "").lower():
        return False
    return bool(m.get("end_at"))


def _local(now: dt.datetime, tz: Optional[str]) -> dt.datetime:
    if tz and ZoneInfo is not None:
        try:
            return now.astimezone(ZoneInfo(tz))
        except Exception:
            pass
    return now


def due(root: Path, meetings: list[dict], now: dt.datetime, tz: Optional[str],
        counts: Optional[dict] = None) -> list[dict]:
    """Jobs due at `now` (aware). Does not claim them; see `claim`."""
    jobs = []
    local_now = _local(now, tz)
    for r in all_routines(root):
        if not r.get("enabled"):
            continue
        t = r["trigger"]
        handled = r.get("handled") or {}
        if t["type"] == "after-meeting":
            grace = dt.timedelta(minutes=int(t.get("grace_minutes", 15)))
            back = dt.timedelta(hours=float(t.get("lookback_hours", 6)))
            for m in meetings:
                if not matches_meeting(r, m):
                    continue
                end = parse_ts(m["end_at"])
                key = m.get("event_id") or m["id"]
                if end and now - back <= end <= now - grace and key not in handled:
                    jobs.append({"routine": r["id"], "item": key, "title": m["title"], "ended": m["end_at"],
                                 "external": m.get("external_attendees", 0), "notes_ref": m.get("notes_ref"),
                                 "work": r["work"], "mode": mode(root, r)})
        elif t["type"] == "schedule":
            day = DAYS[local_now.weekday()]
            key = local_now.date().isoformat()
            hh, mm = (int(x) for x in str(t["at"]).split(":"))
            if day in t["days"] and (local_now.hour, local_now.minute) >= (hh, mm) and key not in handled:
                jobs.append({"routine": r["id"], "item": key, "title": r["title"], "work": r["work"], "mode": mode(root, r)})
        elif t["type"] == "threshold":
            n = int((counts or {}).get(t.get("signal"), 0))
            key = f"{local_now.date().isoformat()}:{t.get('signal')}"
            if n > int(t.get("gt", 0)) and key not in handled:
                jobs.append({"routine": r["id"], "item": key, "title": f"{r['title']} ({n})", "work": r["work"], "mode": mode(root, r)})
    return jobs


def claim(root: Path, jobs: list[dict]) -> list[dict]:
    """Mark jobs as handled before they run, so an overlapping tick cannot run them twice.
    Returns the jobs this call actually claimed."""
    claimed = []
    with Lock(root, "routines", actor="routines.claim"):
        for j in jobs:
            r = load(root, j["routine"])
            h = r.setdefault("handled", {})
            if j["item"] in h:
                continue
            h[j["item"]] = now_iso()
            if len(h) > KEEP_HANDLED:
                for k in sorted(h, key=h.get)[: len(h) - KEEP_HANDLED]:
                    h.pop(k)
            save(root, r)
            claimed.append(j)
    return claimed


def finish(root: Path, rid: str, item: str, outcome: str, wo: Optional[str] = None, note: Optional[str] = None,
           cost_usd: Optional[float] = None) -> dict:
    if outcome not in ("prepared", "applied", "nothing-to-do", "skipped", "failed"):
        raise ValueError("outcome must be prepared, applied, nothing-to-do, skipped or failed")
    with Lock(root, "routines", actor="routines.finish"):
        r = load(root, rid)
        run = {"at": now_iso(), "item": item, "outcome": outcome, "wo": wo, "note": note, "cost_usd": cost_usd}
        r["runs"] = (r.get("runs") or [])[-(KEEP_RUNS - 1):] + [run]
        r["last_run"] = run
        save(root, r)
    return r


def describe(r: dict) -> str:
    """The trigger in plain words, for the page."""
    t = r["trigger"]
    if t.get("label"):
        return t["label"]
    if t["type"] == "after-meeting":
        bits = ["After"]
        bits.append("each recurring" if t.get("recurring_only") else "each")
        bits.append("meeting")
        if t.get("title_contains"):
            bits.append(f"titled \"{t['title_contains']}\"")
        if t.get("external"):
            bits.append("with outside guests")
        return " ".join(bits)
    if t["type"] == "schedule":
        days = ", ".join(d.capitalize() for d in t["days"])
        return f"{days} at {t['at']}"
    if t["type"] == "watch":
        what = {"mentions-and-dms": "Slack mentions and direct messages", "thread-replies": "replies in your Slack threads",
                "channels": "Slack channels " + ", ".join(f"#{str(c).lstrip('#')}" for c in t.get("channels") or []),
                "review-requests": "review requests", "assigned": "pull requests and issues assigned to you",
                "failed-checks": "failed checks on your branches", "repos": "repositories " + ", ".join(t.get("repos") or [])}.get(t.get("match"), "a source")
        then = {"raise": "shown on My day", "draft-reply": "a reply drafted", "file-decision": "a decision filed"}.get((r.get("work") or {}).get("kind"), "")
        return f"Watching {what}: {then}" + (f", quiet {t['quiet_hours']}" if t.get("quiet_hours") else "")
    return f"When {t.get('signal')} is over {t.get('gt')}"


def summary(root: Path) -> list[dict]:
    out = []
    for r in all_routines(root):
        last = r.get("last_run") or {}
        out.append({"id": r["id"], "title": r["title"], "when": describe(r), "enabled": bool(r.get("enabled")),
                    "mode": mode(root, r), "last_at": last.get("at"), "last_outcome": last.get("outcome"),
                    "runs": len(r.get("runs") or [])})
    return out
