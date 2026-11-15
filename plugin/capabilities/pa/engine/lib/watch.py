"""Watching: what a hit on a watch becomes.

A watch is a routine whose trigger is `watch` (docs/PA-FRONT-DOOR-SPEC.md section 7). On each tick
the session saves a small, trimmed fetch per enabled source to tick/slack.json and tick/repo.json.
This module keeps the hits it has not dealt with yet (signals/watch.json: ids, links, names and
counts, never message text), decides which watch each one belongs to, and turns it into one of
three things: a line on My day, a comms work order to draft, or a decision.

Hits that arrive in a watch's quiet hours are kept and raised at the first tick after them.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Optional

import decisions as dec
import workorders as wos
from pa_lib import Lock, atomic_write_json, now_iso, parse_ts, read_json

SOURCES = ("slack", "repo")
WORK = ("raise", "draft-reply", "file-decision")
MATCH = {"slack": {"mentions-and-dms": ("mention", "dm"), "thread-replies": ("thread-reply",), "channels": ("channel",)},
         "repo": {"review-requests": ("review-request",), "assigned": ("assigned-pr", "assigned-issue"),
                  "failed-checks": ("failed-check",), "repos": ("repo",)}}
KEEP_DAYS = 14
KEEP = 300


def check_trigger(t: dict, work: dict) -> list[str]:
    errs = []
    src = t.get("source")
    if src not in SOURCES:
        errs.append(f"a watch needs a source: {' or '.join(SOURCES)}")
    elif t.get("match") not in MATCH[src]:
        errs.append(f"a {src} watch matches one of {', '.join(MATCH[src])}")
    elif t["match"] == "channels" and not t.get("channels"):
        errs.append("a channels watch names its channels")
    elif t["match"] == "repos" and not t.get("repos"):
        errs.append("a repos watch names its repositories")
    if work.get("kind") not in WORK:
        errs.append(f"a watch's work is one of {', '.join(WORK)}")
    q = t.get("quiet_hours")
    if q and _quiet_span(q) is None:
        errs.append("quiet_hours looks like 18:00-08:00")
    return errs


def _quiet_span(q: str) -> Optional[tuple[int, int]]:
    try:
        a, b = str(q).split("-")
        (ah, am), (bh, bm) = (int(x) for x in a.split(":")), (int(x) for x in b.split(":"))
    except ValueError:
        return None
    if not (0 <= ah < 24 and 0 <= bh < 24 and 0 <= am < 60 and 0 <= bm < 60):
        return None
    return ah * 60 + am, bh * 60 + bm


def quiet(t: dict, local_now: dt.datetime) -> bool:
    span = _quiet_span(t.get("quiet_hours") or "")
    if span is None:
        return False
    a, b = span
    m = local_now.hour * 60 + local_now.minute
    return (a <= m < b) if a < b else (m >= a or m < b)


def matches(t: dict, s: dict) -> bool:
    if s.get("source") != t.get("source") or s.get("kind") not in MATCH.get(t.get("source"), {}).get(t.get("match"), ()):
        return False
    if t.get("match") == "channels":
        return str(s.get("where") or "").lower() in {str(c).lstrip("#").lower() for c in t.get("channels") or []}
    if t.get("match") == "repos":
        return str(s.get("where") or "").lower() in {str(r).lower() for r in t.get("repos") or []}
    return True


# ─── The store: hits not yet settled ──────────────────────────────────────────

def _path(root: Path) -> Path:
    return root / "signals" / "watch.json"


def load(root: Path) -> dict:
    d = read_json(_path(root), None)
    return d if isinstance(d, dict) and isinstance(d.get("hits"), dict) else {"schema": 1, "hits": {}}


def take_in(root: Path, signals: list[dict], now: dt.datetime) -> int:
    """Add newly fetched hits to the store. A hit already there keeps its first-seen time and its state."""
    with Lock(root, "watch", actor="watch.take_in"):
        st = load(root)
        new = 0
        for s in signals:
            if s["id"] not in st["hits"]:
                st["hits"][s["id"]] = dict(s, first_seen=now.strftime("%Y-%m-%dT%H:%M:%SZ"), state="new", became=None, watch=None)
                new += 1
        cutoff = now - dt.timedelta(days=KEEP_DAYS)
        st["hits"] = {k: v for k, v in st["hits"].items() if (parse_ts(v.get("first_seen")) or now) >= cutoff}
        if len(st["hits"]) > KEEP:
            for k in sorted(st["hits"], key=lambda k: st["hits"][k].get("first_seen") or "")[: len(st["hits"]) - KEEP]:
                st["hits"].pop(k)
        atomic_write_json(_path(root), st)
    return new


def due(root: Path, routines: list[dict], local_now: dt.datetime) -> list[dict]:
    """New hits that an enabled watch claims now. The first watch that matches a hit takes it."""
    jobs = []
    watches = [r for r in routines if r.get("enabled") and (r.get("trigger") or {}).get("type") == "watch"]
    for hid, h in sorted(load(root)["hits"].items(), key=lambda kv: kv[1].get("first_seen") or ""):
        if h.get("state") != "new":
            continue
        for r in watches:
            if matches(r["trigger"], h) and not quiet(r["trigger"], local_now) and hid not in (r.get("handled") or {}):
                jobs.append({"routine": r["id"], "item": hid, "title": h["reason"], "work": r["work"], "mode": "present", "hit": h})
                break
    return jobs


def settle(root: Path, job: dict, *, person: str, day: dt.date) -> dict:
    """Turn one claimed hit into what its watch asks for. Nothing is sent and nothing is answered."""
    h, kind = job["hit"], job["work"]["kind"]
    became = {"kind": kind, "ref": None}
    if kind == "draft-reply":
        wo = wos.create(root, lane="comms", kind="reply", title=f"Reply: {h['reason']}", person=person, day=day,
                        why=[{"type": "watch", "ref": h.get("link") or h["id"], "watch": job["routine"]}],
                        context=f"watch-{h['source']}", source=h["id"])
        became["ref"] = wo["id"]
    elif kind == "file-decision":
        d = dec.file(root, question=f"{h['reason']}. What do you want done?", source="watch", day=day,
                     options=["Draft a reply", "I will handle it", "Nothing needed"])
        became["ref"] = d["id"]
    with Lock(root, "watch", actor="watch.settle"):
        st = load(root)
        if h["id"] in st["hits"]:
            st["hits"][h["id"]].update(state="raised", became=became, watch=job["routine"], raised_at=now_iso())
            atomic_write_json(_path(root), st)
    return became


def raised(root: Path) -> list[dict]:
    """Hits the owner has been shown and has not cleared, newest first: the lines on My day."""
    hits = [h for h in load(root)["hits"].values() if h.get("state") == "raised"]
    return sorted(hits, key=lambda h: h.get("raised_at") or h.get("first_seen") or "", reverse=True)


def seen(root: Path, ids: Optional[list[str]] = None) -> int:
    """The owner has dealt with these (or, with no ids, with all of them). They leave My day."""
    with Lock(root, "watch", actor="watch.seen"):
        st = load(root)
        n = 0
        for hid, h in st["hits"].items():
            if h.get("state") == "raised" and (ids is None or hid in ids):
                h["state"] = "seen"
                h["seen_at"] = now_iso()
                n += 1
        if ids is not None and n != len(set(ids)):
            raise KeyError("some of those are not raised hits; see `pa.py watch list`")
        atomic_write_json(_path(root), st)
    return n
