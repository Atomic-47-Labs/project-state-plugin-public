"""Look-ahead and housekeeping: signals → a ranked horizon and a short list of proposals.

Scoring follows docs/03-spec.md section 5. Ownership follows docs/02-flows.md flow 2:
  * mine            → scored candidate
  * nobody owns it  → ownership question (only on projects where this person is owner or sponsor)
  * someone else    → dropped, or kept as information on projects this person watches

The three look-ahead checks lifted from work-state's detect.py (det_prep,
det_followup, det_inbound) need mail evidence for "nothing went out"; phase 1
has calendar but no mail, so only the prep check runs, and it treats every
meeting with no prepared work order as unprepared, which in phase 1 is true.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Optional

from pa_lib import parse_date

OWNER_STANCES = {"owner", "sponsor"}
WORK_STANCES = {"owner", "sponsor", "contributor"}
FUNDING_TYPES = {"INVESTOR", "FUNDER"}
LIVE_STAGES = {"MEETING", "PROPOSAL"}


# ─── Identity and scope ───────────────────────────────────────────────────────

def my_ids(profile: dict) -> set[str]:
    """Every id this person goes by. People ids differ between projects (e.g. david-olsson-worksona)."""
    p = profile.get("person") or {}
    ids = [p.get("id"), p.get("email"), p.get("crm_member_id"), *(p.get("aliases") or [])]
    return {str(v).lower() for v in ids if v}


def stances(profile: dict) -> dict[str, str]:
    return {p["id"]: p.get("stance", "watcher") for p in (profile.get("scope") or {}).get("projects") or [] if p.get("id")}


def ownership(sig: dict, mine: set[str]) -> str:
    """'mine' | 'unowned' | 'other' | 'unknown'."""
    if not sig.get("owner_known"):
        return "unknown"
    owner = sig.get("owner")
    if owner is None or owner == "":
        return "unowned"
    return "mine" if str(owner).lower() in mine else "other"


# ─── Merge duplicates across sources ──────────────────────────────────────────

MERGEABLE = {"report", "milestone", "decision", "risk", "objective", "item"}


def merge(signals: list[dict]) -> list[dict]:
    """One Project State item can arrive up to three times: as a crucial item (owner, score),
    an open decision (owner, needed-by) and a due item (date). A weekly report also arrives once
    per occurrence. Keep one signal per (project, item): the crucial or decision record, carrying
    the earliest date. Later occurrences of a recurring report are dropped as noise."""
    rank_src = lambda s: (0 if s.get("crucial") else 1 if s["source"] == "ps-today" else 2)
    groups: dict[tuple, list[dict]] = {}
    out: list[dict] = []
    for s in signals:
        if s.get("project") and s.get("item") and s["kind"] in MERGEABLE:
            groups.setdefault((s["project"], s["item"]), []).append(s)
        else:
            out.append(s)
    for members in groups.values():
        members.sort(key=rank_src)
        base = dict(members[0])
        dated = [m for m in members if m.get("date") and not m.get("starts")]
        starts = [m for m in members if m.get("date") and m.get("starts")]
        if dated:
            base["date"] = min(m["date"] for m in dated)
            base["starts"] = False
        elif starts and not base.get("date"):
            base["date"] = min(m["date"] for m in starts)
            base["starts"] = True
        if not base.get("owner_known"):
            known = next((m for m in members if m.get("owner_known")), None)
            if known:
                base["owner"], base["owner_known"] = known["owner"], True
        base["audience"] = base.get("audience") or next((m["audience"] for m in members if m.get("audience")), None)
        base["status"] = base.get("status") or next((m["status"] for m in members if m.get("status")), None)
        out.append(base)
    return out


# ─── Scoring ──────────────────────────────────────────────────────────────────

def score(sig: dict, today: dt.date, weights: Optional[dict] = None) -> tuple[int, list[str]]:
    w = {"due_today": 25, "due_3d": 15, "external": 15, "blocks": 15, "live_deal": 10,
         "funding": 10, "meeting_no_prep": 10, "stale": 5, **(weights or {})}
    reasons: list[str] = []
    from_ps = sig.get("ps_score") is not None
    s = int(sig["ps_score"]) if from_ps else 40
    # the points behind each reason, kept on the item (sig["points"]) so a detail panel can show why it ranks where it does
    pts: list[dict] = [{"label": "Ranked in its own project" + (": " + ", ".join(str(r) for r in sig.get("ps_reasons") or []) if sig.get("ps_reasons") else ""), "pts": s}
                       if from_ps else {"label": "On your list", "pts": s}]
    if from_ps:
        reasons += [str(r) for r in sig.get("ps_reasons") or []]

    d = parse_date(sig.get("date"))
    # Project State's own score already counts the due date; don't count it twice.
    # A planned start date is not a deadline.
    if d is not None and not from_ps and not sig.get("starts"):
        days = (d - today).days
        meeting = sig["kind"] == "meeting"
        if days <= 0:
            s += w["due_today"]
            reasons.append("today" if meeting and days == 0 else ("overdue" if days < 0 else "due today"))
            pts.append({"label": reasons[-1], "pts": w["due_today"]})
        elif days <= 3:
            s += w["due_3d"]
            reasons.append(("tomorrow" if days == 1 else f"in {days}d") if meeting else f"due in {days}d")
            pts.append({"label": reasons[-1], "pts": w["due_3d"]})

    if sig.get("external"):
        s += w["external"]
        reasons.append(f"{sig.get('external_attendees')} external")
        pts.append({"label": reasons[-1], "pts": w["external"]})
    elif str(sig.get("audience") or "").lower().startswith("customer"):
        s += w["external"]
        reasons.append("goes to a customer")
        pts.append({"label": reasons[-1], "pts": w["external"]})
    if sig["kind"] == "decision":
        s += w["blocks"]
        reasons.append("decision others wait on")
        pts.append({"label": reasons[-1], "pts": w["blocks"]})
    if sig.get("stage") in LIVE_STAGES:
        s += w["live_deal"]
        reasons.append(f"deal at {sig['stage'].lower()}")
        pts.append({"label": reasons[-1], "pts": w["live_deal"]})
    aud = str(sig.get("audience") or "").lower()
    if FUNDING_TYPES & set(sig.get("op_types") or []) or "sponsor" in aud or "funder" in aud or "ised" in str(sig.get("id")).lower():
        s += w["funding"]
        reasons.append("funding obligation")
        pts.append({"label": reasons[-1], "pts": w["funding"]})
    # From work-state's det_prep: an upcoming meeting with outsiders and nothing prepared.
    if sig["kind"] == "meeting" and sig.get("external") and d is not None and 0 <= (d - today).days <= 2:
        s += w["meeting_no_prep"]
        reasons.append("no prep yet")
        pts.append({"label": reasons[-1], "pts": w["meeting_no_prep"]})
    upd = parse_date(sig.get("updated"))
    if upd is not None and (today - upd).days >= 30:
        s += w["stale"]
        reasons.append(f"untouched {(today - upd).days}d")
        pts.append({"label": reasons[-1], "pts": w["stale"]})
    sig["points"] = pts
    return min(s, 100), reasons


# ─── Look-ahead ───────────────────────────────────────────────────────────────

def lookahead(signals: list[dict], profile: dict, today: dt.date) -> dict:
    mine = my_ids(profile)
    st = stances(profile)
    horizon = int(profile.get("horizon_days") or 10)
    end = today + dt.timedelta(days=horizon)
    weights = profile.get("ranking_weights") or {}

    candidates, questions, info, context = [], [], [], []
    for sig in merge([dict(s) for s in signals]):
        kind = sig["kind"]
        if kind in ("digest-note",):
            if st.get(sig.get("project") or "") in WORK_STANCES:
                context.append(sig)
            continue
        if kind in ("inbox", "undated-duty", "queue-item"):
            continue  # housekeeping, not look-ahead
        if kind == "opportunity":
            continue  # pipeline health is housekeeping; a live deal shows through its meetings and tasks

        d = parse_date(sig.get("date"))
        if d is not None and d > end:
            continue
        if sig.get("starts") and d is not None and d < today:
            continue  # it was due to start already; nothing to look ahead to
        stance = st.get(sig.get("project") or "", None)
        who = ownership(sig, mine)

        if kind == "meeting":
            who = "mine"  # it is on my calendar
        elif kind == "crm-task":
            if who != "mine":
                continue
        elif sig.get("project") and stance is None:
            continue  # a project outside this person's scope

        sig["score"], sig["reasons"] = score(sig, today, weights)
        sig["ownership"] = who

        if who == "unowned":
            if stance in OWNER_STANCES:
                questions.append(sig)
            elif stance in WORK_STANCES:
                info.append(sig)
            continue
        if who == "other":
            if stance in OWNER_STANCES and d is not None and d < today:
                info.append(sig)  # someone else's, overdue, on my project
            continue
        if who == "unknown":
            if stance in WORK_STANCES:
                candidates.append(sig)
            elif stance == "watcher" and d is not None and d < today:
                info.append(sig)
            continue
        candidates.append(sig)

    order = lambda s: (-s["score"], s.get("date") or "9999", s["title"])
    for lst in (candidates, questions, info):
        lst.sort(key=order)
    return {"today": today.isoformat(), "horizon_end": end.isoformat(),
            "candidates": candidates, "questions": questions, "info": info, "context": context}


# ─── Housekeeping ─────────────────────────────────────────────────────────────

def hygiene(signals: list[dict], profile: dict, today: dt.date) -> list[dict]:
    """At most `lanes.hygiene.nightly_cap` proposals, most useful first. Proposals only; nothing is written."""
    mine = my_ids(profile)
    st = stances(profile)
    cap = int(((profile.get("lanes") or {}).get("hygiene") or {}).get("nightly_cap") or 5)
    in_scope = lambda s: st.get(s.get("project") or "") in OWNER_STANCES
    props: list[dict] = []

    def add(weight: int, key: str, title: str, detail: str, action: str, refs: list[str], project: Optional[str] = None):
        props.append({"id": key, "weight": weight, "title": title, "detail": detail,
                      "action": action, "project": project, "refs": refs[:10]})

    by_project: dict[str, list[dict]] = {}
    for s in signals:
        by_project.setdefault(s.get("project") or "", []).append(s)

    for project, sigs in by_project.items():
        if not project or not in_scope({"project": project}):
            continue
        name = project.split("/")[-1]
        unowned = [s for s in merge(sigs) if (s.get("crucial") or s["kind"] == "decision") and ownership(s, mine) == "unowned"]
        if unowned:
            add(90, f"owner-missing:{project}", f"{name}: {len(unowned)} crucial item{'s' if len(unowned) > 1 else ''} with no owner",
                "; ".join(s["title"] for s in unowned[:3]), "Name an owner for each", [s["ref"] or s["id"] for s in unowned], project)
        waiting = [s for s in sigs if s["kind"] == "queue-item" and (s.get("waiting_days") or 0) > 3]
        if waiting:
            oldest = max(s["waiting_days"] for s in waiting)
            add(80, f"queue-stale:{project}", f"{name}: {len(waiting)} draft{'s' if len(waiting) > 1 else ''} waiting more than 3 days",
                f"Oldest has waited {oldest} days. None can be learned from until someone approves, edits or dismisses it.",
                "Approve, edit or dismiss each", [s["ref"] for s in waiting], project)
        late = [s for s in sigs if s["kind"] == "milestone" and s.get("status") == "planned" and not s.get("starts")
                and parse_date(s.get("date")) and parse_date(s.get("date")) < today]
        if late:
            add(75, f"milestone-late:{project}", f"{name}: {len(late)} milestone{'s' if len(late) > 1 else ''} past the end date, still marked planned",
                "; ".join(f"{s['title'][:50]} (ended {s['date']})" for s in late[:3]),
                "Update each one's status or dates, or cut it", [s["ref"] for s in late], project)
        undated = [s for s in sigs if s["kind"] == "undated-duty"]
        external_undated = [s for s in undated if any(k in str(s.get("ref")).lower() for k in ("ised", "claim", "report", "funder"))]
        if external_undated:
            add(70, f"duty-undated:{project}", f"{name}: {len(external_undated)} funder reporting dut{'ies' if len(external_undated) > 1 else 'y'} with no date",
                "; ".join(s["title"][:60] for s in external_undated[:3]), "Enter the next due date for each so it can be warned about",
                [s["ref"] for s in external_undated], project)
        inbox = [s for s in sigs if s["kind"] == "inbox" and int(s.get("status") or 0) > 10]
        for s in inbox:
            add(50, f"inbox:{project}", f"{name}: {s['title']}", "Unsettled documents are invisible to every skill that reads the project.",
                "Triage the inbox", [project], project)

    tasks = [s for s in signals if s["kind"] == "crm-task" and ownership(s, mine) == "mine"]
    old = [s for s in tasks if parse_date(s.get("date")) and (today - parse_date(s["date"])).days > 14]
    if old:
        add(65, "crm-tasks-overdue", f"CRM: {len(old)} of your tasks more than two weeks overdue",
            f"{len(tasks)} open in all. Oldest: {min(old, key=lambda s: s['date'])['title'][:70]}",
            "Mark each done, re-date it or drop it", [s["ref"] for s in old])

    opps = [s for s in signals if s["kind"] == "opportunity" and ownership(s, mine) in ("mine", "unknown")]
    stale = [s for s in opps if parse_date(s.get("updated")) and (today - parse_date(s["updated"])).days >= 30
             and s.get("stage") in ("NEW", "SCREENING", "MEETING")]
    if stale:
        add(55, "crm-opps-stale", f"CRM: {len(stale)} of your opportunities untouched for 30+ days",
            "At an early stage with no change in a month.", "Close, park or set a next step on each", [s["ref"] for s in stale])

    return _combine(props)[:cap]


def _combine(props: list[dict]) -> list[dict]:
    """One line per kind of fix, across projects: '10 crucial items with no owner in 3 projects'
    reads better than three near-identical lines, and leaves room for other kinds."""
    nouns = {"owner-missing": ("crucial item with no owner", "crucial items with no owner"),
             "queue-stale": ("draft waiting more than 3 days", "drafts waiting more than 3 days"),
             "milestone-late": ("milestone past its end, still planned", "milestones past their end, still planned"),
             "duty-undated": ("funder reporting duty with no date", "funder reporting duties with no date"),
             "inbox": ("unsettled inbox", "unsettled inboxes")}
    groups: dict[str, list[dict]] = {}
    for p in props:
        groups.setdefault(p["id"].split(":")[0], []).append(p)
    out = []
    for kind, ps in groups.items():
        if len(ps) == 1 or kind not in nouns:
            out += ps
            continue
        count = lambda p: int(re.match(r"^\S+: (\d+)", p["title"]).group(1)) if re.match(r"^\S+: (\d+)", p["title"]) else 1
        total = sum(count(p) for p in ps)
        one, many = nouns[kind]
        out.append({
            "id": kind, "weight": max(p["weight"] for p in ps),
            "title": f"{total} {one if total == 1 else many}, in {len(ps)} projects",
            "detail": ", ".join(f"{p['project'].split('/')[-1]} {count(p)}" for p in sorted(ps, key=lambda p: -count(p))),
            "action": ps[0]["action"], "project": None,
            "refs": [f"{p['project']}:{r}" for p in ps for r in p["refs"]][:20],
        })
    out.sort(key=lambda p: -p["weight"])
    return out
