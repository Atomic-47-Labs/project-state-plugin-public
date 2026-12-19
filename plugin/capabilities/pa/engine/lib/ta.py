"""The teaching assistant: at most one lesson per brief, tied to a real item that needs it.

Design: docs/06-teaching-assistant.md. Content: capability/packs/pa-default (formerly ta-operating).

A lesson's trigger is evaluated against today's signals. When a lesson is shown it remembers
the items that triggered it. On a later run:
  * a shown item that has cleared            → the lesson is `practised`
  * an item that cleared without the lesson  → a `practised` lesson becomes `learned` (it fades)
  * shown three times with nothing cleared   → flagged `stuck`, so the approach changes
Only triggers that phase-1 data can evaluate are implemented; the rest are skipped, not faked.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Callable, Optional

import yaml

from pa_lib import atomic_write_text, parse_date

PACK = Path(__file__).resolve().parents[2] / "packs" / "pa-default"  # was ta-operating (decision 2026-12-11, ruling 4)
REPEAT_GAP_DAYS = 3
STUCK_AFTER = 3


def catalog() -> dict[str, dict]:
    data = yaml.safe_load((PACK / "catalog.yaml").read_text()) or {}
    out = {}
    for track_id, track in (data.get("tracks") or {}).items():
        for l in track.get("lessons") or []:
            out[l["id"]] = dict(l, track=track_id)
    return out


def load_learner(root: Path, person: str) -> dict:
    p = root / "learner.yaml"
    if p.exists():
        return yaml.safe_load(p.read_text()) or {}
    base = yaml.safe_load((PACK / "profiles" / "learner.yaml").read_text()) or {}
    base["person"] = person
    base["lessons"] = {}
    return base


def save_learner(root: Path, learner: dict) -> None:
    atomic_write_text(root / "learner.yaml", yaml.safe_dump(learner, sort_keys=False, allow_unicode=True, width=100))


# ─── Triggers: each returns the list of (ref, why_now) items that need the lesson today ─────

def _owner_projects(profile: dict) -> set[str]:
    return {p["id"] for p in (profile.get("scope") or {}).get("projects") or [] if p.get("stance") in ("owner", "sponsor")}


def _t_approve_draft(sigs, profile, horizon, today):
    own = _owner_projects(profile)
    return [(s["ref"], f"\"{s['title']}\" has waited {s['waiting_days']} days in {s['project'].split('/')[-1]}.")
            for s in sigs if s["kind"] == "queue-item" and s.get("project") in own and (s.get("waiting_days") or 0) > 2]


def _t_take_ownership(sigs, profile, horizon, today):
    return [(q.get("ref") or q["id"], f"\"{q['title']}\" has no owner and is due {q.get('date') or 'soon'}.")
            for q in horizon.get("questions") or []]


def _t_update_milestone(sigs, profile, horizon, today):
    out = []
    for c in horizon.get("candidates") or []:
        d = parse_date(c.get("date"))
        if c["kind"] == "milestone" and c.get("ownership") == "mine" and d and d < today and not c.get("starts"):
            out.append((c.get("ref") or c["id"], f"\"{c['title']}\" ended {c['date']} and is still open."))
    return out


def _t_date_duty(sigs, profile, horizon, today):
    own = _owner_projects(profile)
    return [(s["id"], f"\"{s['title']}\" in {s['project'].split('/')[-1]} has no date, so nobody is warned.")
            for s in sigs if s["kind"] == "undated-duty" and s.get("project") in own]


def _t_settle_inbox(sigs, profile, horizon, today):
    own = _owner_projects(profile)
    return [(s["id"], f"{s['project'].split('/')[-1]} has {s['status']} unsettled inbox documents.")
            for s in sigs if s["kind"] == "inbox" and s.get("project") in own and int(s.get("status") or 0) > 10]


def _t_clear_tasks(sigs, profile, horizon, today):
    me = str((profile.get("person") or {}).get("crm_member_id") or "").lower()
    late = [s for s in sigs if s["kind"] == "crm-task" and str(s.get("owner") or "").lower() == me
            and parse_date(s.get("date")) and parse_date(s["date"]) < today]
    return [("crm-tasks-overdue", f"You have {len(late)} overdue CRM tasks.")] if len(late) > 10 else []


def _t_move_opportunity(sigs, profile, horizon, today):
    out = []
    for s in sigs:
        u = parse_date(s.get("updated"))
        if s["kind"] == "opportunity" and u and (today - u).days >= 30:
            out.append((s["ref"], f"\"{s['title']}\" has not changed in {(today - u).days} days."))
    return out


TRIGGERS: dict[str, Callable] = {
    "basics.approve-a-draft": _t_approve_draft,
    "basics.take-ownership": _t_take_ownership,
    "planning.update-a-milestone": _t_update_milestone,
    "planning.date-a-reporting-duty": _t_date_duty,
    "feeding.settle-the-inbox": _t_settle_inbox,
    "crm.clear-overdue-tasks": _t_clear_tasks,
    "crm.move-an-opportunity": _t_move_opportunity,
}


# ─── Lesson text ──────────────────────────────────────────────────────────────

def steps_for(lesson_id: str, surface: str) -> list[str]:
    """Steps for the learner's surface, from the lesson file when it exists."""
    meta = catalog().get(lesson_id) or {}
    f = meta.get("file")
    if not f or not (PACK / f).exists():
        return []
    text = (PACK / f).read_text()
    heads = {"email": "By email", "chat": "In chat", "console": "In the Console", "claude-code": "In chat"}
    m = re.search(rf"### {re.escape(heads.get(surface, 'In the Console'))}\n(.*?)(?:\n### |\n## |\Z)", text, re.S)
    if not m:
        return []
    steps = []
    for line in m.group(1).splitlines():
        s = re.sub(r"^\d+\.\s*", "", line.strip())
        if s and not s.startswith("<!--"):
            steps.append(re.sub(r"\*\*|`\{[a-z_]+\}`", lambda x: "" if x.group(0) == "**" else "this item", s))
    return steps


# ─── Choose and record ────────────────────────────────────────────────────────

def choose(root: Path, profile: dict, signals: list[dict], horizon: dict, today: dt.date) -> tuple[Optional[dict], dict]:
    """Update the learner record from today's data and pick at most one lesson.
    Returns (lesson or None, learner)."""
    person = (profile.get("person") or {}).get("id")
    learner = load_learner(root, person)
    lessons = learner.setdefault("lessons", {})
    muted = set(learner.get("muted") or [])
    cat = catalog()
    path = learner.get("path") or ["basics"]

    today_refs: dict[str, list] = {}
    for lid, fn in TRIGGERS.items():
        if lid in cat:
            today_refs[lid] = fn(signals, profile, horizon, today)

    # Did yesterday's items clear?
    for lid, items in today_refs.items():
        rec = lessons.get(lid)
        if not rec:
            continue
        now = {ref for ref, _ in items}
        before = set(rec.get("_open_refs") or [])
        cleared = before - now
        shown_refs = set(rec.get("_shown_refs") or [])
        if cleared & shown_refs and rec.get("state") in ("shown",):
            rec["state"] = "practised"
            rec["practised_at"] = today.isoformat()
        elif cleared - shown_refs and rec.get("state") == "practised":
            rec["state"] = "learned"
            rec["learned_at"] = today.isoformat()
        rec["_open_refs"] = sorted(now)

    def eligible(lid: str) -> bool:
        meta = cat[lid]
        if lid in muted or meta["track"] in muted:
            return False
        rec = lessons.get(lid) or {}
        if rec.get("state") == "learned":
            return False
        last = parse_date(rec.get("last_shown"))
        if last and (today - last).days < REPEAT_GAP_DAYS:
            return False
        for pre in meta.get("prerequisites") or []:
            if (lessons.get(pre) or {}).get("state") not in ("practised", "learned"):
                return False
        return bool(today_refs.get(lid))

    order = sorted((lid for lid in today_refs if eligible(lid)),
                   key=lambda lid: (path.index(cat[lid]["track"]) if cat[lid]["track"] in path else 99, lid))
    if not order:
        return None, learner
    lid = order[0]
    ref, why_now = today_refs[lid][0]
    rec = lessons.setdefault(lid, {"state": "new", "shown": 0})
    rec["shown"] = int(rec.get("shown") or 0) + 1
    rec["state"] = "shown" if rec["state"] in ("new", "shown") else rec["state"]
    rec["last_shown"] = today.isoformat()
    rec.setdefault("first_shown", today.isoformat())
    rec["_shown_refs"] = sorted(set(rec.get("_shown_refs") or []) | {ref})
    rec["_open_refs"] = sorted({r for r, _ in today_refs[lid]})
    rec["stuck"] = rec["shown"] >= STUCK_AFTER and rec["state"] == "shown"

    meta = cat[lid]
    lesson = {"id": lid, "title": meta["title"], "minutes": meta.get("minutes", 2), "track": meta["track"],
              "why_now": why_now, "steps": steps_for(lid, learner.get("surface", "console")),
              "status": meta.get("status", "draft"), "stuck": rec["stuck"],
              "progress": track_progress(learner, cat, meta["track"])}
    return lesson, learner


def track_progress(learner: dict, cat: dict, track: str) -> dict:
    ids = [lid for lid, m in cat.items() if m["track"] == track]
    learned = sum(1 for lid in ids if (learner.get("lessons", {}).get(lid) or {}).get("state") == "learned")
    return {"track": track, "learned": learned, "total": len(ids)}
