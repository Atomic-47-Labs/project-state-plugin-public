"""Work orders: one prepared piece of work for the PA's owner, and what they did with it.

Schema: docs/03-spec.md section 3. Lifecycle: docs/02-flows.md flow 3. Each work order is one
YAML file under work-orders/. The PA prepares and presents; only the owner ships.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Iterable, Optional

import yaml

from pa_lib import Lock, atomic_write_json, atomic_write_text, now_iso, parse_date, parse_ts, read_json

LANES = ("comms", "docs", "research", "solution", "hygiene", "write-back", "dev")
STATES = ("proposed", "preparing", "prepared", "presented", "approved", "edited", "dismissed",
          "expired", "skipped", "failed", "shipped", "closed",
          "dispatched", "running", "reported", "waiting")
VERDICTS = ("approved", "edited", "dismissed", "expired")
OPEN_STATES = ("proposed", "preparing", "prepared", "presented")
# Work that is under way somewhere else (docs/PA-FRONT-DOOR-SPEC.md section 5). It does not expire:
# a run ends when it reports, fails or is stopped, not when a date passes.
RUNNING_STATES = ("dispatched", "running", "reported", "waiting")
RUN_WHERE = ("helper", "session", "schedule", "loop", "workload")
FLIGHTS = ("asked", "cleared", "refused", "none")
# cc4ps spec status → work order state (front door spec section 6.2). The PA copies the status from
# the workload's own files and derives the state; it never writes a spec's status.
WORKLOAD_STATE = {"drafted": "preparing", "dispatched": "dispatched", "in_progress": "running",
                  "reported": "reported", "needs_human": "waiting", "failed": "failed", "reconciled": "closed"}

# How long a prepared item stays useful before it expires unanswered (docs/02 flow 3).
EXPIRY_DAYS = {"comms": 3, "docs": 5, "research": 7, "solution": 14, "hygiene": 3, "write-back": 3, "dev": 14}

# The class of a lane decides how far its patterns may climb (docs/05 section 4).
LANE_CLASS = {"comms": "external", "docs": "internal-reversible", "research": "internal-reversible",
              "solution": "internal-reversible", "hygiene": "internal-consequential",
              "write-back": "internal-reversible", "dev": "internal-consequential"}


def check(wo: dict) -> list[str]:
    """What is wrong with one work order's running-work fields. Empty when nothing is."""
    errs = []
    run, wl = wo.get("run"), wo.get("workload")
    state = wo.get("state")
    if wo.get("lane") == "dev":
        if not isinstance(wl, dict) or not wl.get("project") or not wl.get("repo"):
            errs.append("a dev work order needs workload.project and workload.repo")
    elif wl:
        errs.append("only a dev work order carries a workload")
    if isinstance(wl, dict):
        if wl.get("status") is not None and wl["status"] not in WORKLOAD_STATE:
            errs.append(f"unknown workload.status {wl['status']!r}")
        if wl.get("flight") is not None and wl["flight"] not in FLIGHTS:
            errs.append(f"unknown workload.flight {wl['flight']!r}")
        if state in RUNNING_STATES and not (wl.get("id") and wl.get("mailbox")):
            errs.append(f"{state} needs workload.id and workload.mailbox")
    if run is not None:
        if not isinstance(run, dict) or run.get("where") not in RUN_WHERE:
            errs.append(f"run.where must be one of {RUN_WHERE}")
        else:
            if run["where"] == "loop" and (not run.get("stop_when") or run.get("budget_usd") is None):
                errs.append("a loop needs run.stop_when and run.budget_usd")
            if (run["where"] == "workload") != (wo.get("lane") == "dev"):
                errs.append("run.where is workload for dev work orders, and only for them")
    if state in RUNNING_STATES and not isinstance(run, dict):
        errs.append(f"{state} needs a run block saying where the work runs")
    if state == "waiting" and not wo.get("waiting_on"):
        errs.append("waiting needs waiting_on: the decision the owner has to make")
    return errs


def _dir(root: Path) -> Path:
    return root / "work-orders"


def _state(root: Path) -> dict:
    return read_json(root / "state.json", {"schema_version": 1, "counters": {"work_order": 0}})


def load(root: Path, wo_id: str) -> dict:
    p = _dir(root) / f"{wo_id}.yaml"
    if not p.exists():
        raise KeyError(f"no work order {wo_id}")
    return yaml.safe_load(p.read_text()) or {}


def save(root: Path, wo: dict) -> None:
    atomic_write_text(_dir(root) / f"{wo['id']}.yaml", yaml.safe_dump(wo, sort_keys=False, allow_unicode=True, width=100))


def all_orders(root: Path, states: Optional[Iterable[str]] = None) -> list[dict]:
    want = set(states) if states else None
    out = []
    for p in sorted(_dir(root).glob("WO-*.yaml")):
        wo = yaml.safe_load(p.read_text()) or {}
        if want is None or wo.get("state") in want:
            out.append(wo)
    return out


def pattern_key(lane: str, kind: str, context: Optional[str]) -> str:
    return f"{lane}.{kind}.{context or 'general'}"


def create(root: Path, *, lane: str, kind: str, title: str, why: list[dict], person: str,
           day: dt.date, needed_by: Optional[str] = None, context: Optional[str] = None,
           artifact: Optional[dict] = None, unknowns: Optional[list[str]] = None,
           confidence: str = "medium", score: Optional[int] = None, source: Optional[str] = None,
           workload: Optional[dict] = None) -> dict:
    """File a new work order. `why` must link it to at least one real item. A `dev` work order names
    the project and repository it is for; the workload's id and mailbox arrive at dispatch."""
    if lane not in LANES:
        raise ValueError(f"unknown lane {lane!r}")
    if not why:
        raise ValueError("a work order needs at least one why link")
    if workload is not None:
        workload = {"project": workload.get("project"), "repo": workload.get("repo"), "id": workload.get("id"),
                    "mailbox": workload.get("mailbox"), "status": None, "flight": "none"}
    probe = check({"lane": lane, "workload": workload, "state": "proposed"})
    if probe:
        raise ValueError(probe[0])
    with Lock(root, "work-orders", actor="workorders.create"):
        st = _state(root)
        # Idempotent: the same source item on the same day is the same work order. The day is the
        # owner's local day, which the id carries; `created` is UTC and is already tomorrow in the
        # evening west of Greenwich, so comparing it filed a duplicate on every evening run.
        if source:
            day_tag = f"WO-{day.strftime('%Y%m%d')}-"
            for wo in all_orders(root):
                if wo.get("source") == source and str(wo.get("id", "")).startswith(day_tag):
                    return wo
        n = int(st.setdefault("counters", {}).get("work_order", 0)) + 1
        st["counters"]["work_order"] = n
        wo_id = f"WO-{day.strftime('%Y%m%d')}-{n:03d}"
        expires = (day + dt.timedelta(days=EXPIRY_DAYS.get(lane, 3))).isoformat()
        if needed_by and parse_date(needed_by) and parse_date(needed_by) < parse_date(expires):
            expires = needed_by
        wo = {
            "id": wo_id, "person": person, "created": now_iso(), "lane": lane, "kind": kind,
            "title": title, "why": why, "needed_by": needed_by, "score": score,
            "pattern": pattern_key(lane, kind, context), "class": LANE_CLASS.get(lane, "internal-consequential"),
            "artifact": artifact, "confidence": confidence, "unknowns": unknowns or [],
            "state": "presented" if artifact else "proposed", "expires": expires,
            "verdict": None, "verdict_at": None, "edit_summary": None, "seconds_to_verdict": None,
            "outcome": None, "handoff": None, "source": source,
        }
        if workload is not None:
            wo["workload"] = workload
        save(root, wo)
        atomic_write_json(root / "state.json", st)
    return wo


def attach(root: Path, wo_id: str, artifact: dict, unknowns: Optional[list[str]] = None) -> dict:
    """Record where a prepared draft landed; the work order is now presented to the person."""
    if not artifact or not artifact.get("type") or not artifact.get("ref"):
        raise ValueError("an artifact needs a type and a ref")
    with Lock(root, "work-orders", actor="workorders.attach"):
        wo = load(root, wo_id)
        if wo.get("verdict"):
            raise ValueError(f"{wo_id} already has a verdict")
        wo["artifact"] = artifact
        wo["unknowns"] = list(unknowns or wo.get("unknowns") or [])
        wo["state"] = "presented"
        save(root, wo)
    return wo


def set_verdict(root: Path, wo_id: str, verdict: str, *, edit_summary: Optional[str] = None,
                seconds: Optional[float] = None, shipped: bool = True) -> dict:
    """Record what the owner did. Sending the draft is the approval (docs/02 flow 4)."""
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    if verdict == "edited" and not edit_summary:
        raise ValueError("an edited verdict needs a one-line summary of the kind of change")
    with Lock(root, "work-orders", actor="workorders.verdict"):
        wo = load(root, wo_id)
        if wo.get("verdict"):
            raise ValueError(f"{wo_id} already has a verdict: {wo['verdict']}")
        if wo.get("lane") == "dev" and verdict in ("approved", "edited") and wo.get("state") != "closed":
            raise ValueError(f"{wo_id} is {wo.get('state')}; development work is approved once it is reconciled")
        wo["verdict"] = verdict
        wo["verdict_at"] = now_iso()
        wo["edit_summary"] = edit_summary
        wo["seconds_to_verdict"] = seconds
        if wo.get("lane") == "dev" and verdict in ("approved", "edited"):
            pass                                  # reconciled and closed; the verdict is what the ledger learns from
        elif verdict in ("approved", "edited"):
            wo["state"] = "shipped" if shipped else verdict
        else:
            wo["state"] = verdict
        save(root, wo)
    return wo


def move(root: Path, wo_id: str, lane: str, kind: str) -> dict:
    """Triage said this is not development work after all: the same request, in the lane that does it."""
    if lane not in LANES or lane == "dev":
        raise ValueError("move a work order to one of the PA's own lanes")
    with Lock(root, "work-orders", actor="workorders.move"):
        wo = load(root, wo_id)
        if wo.get("state") != "proposed":
            raise ValueError(f"{wo_id} is {wo.get('state')}; only a work order nothing has started can change lane")
        context = str(wo.get("pattern") or "").split(".", 2)[-1] or None
        wo.update(lane=lane, kind=kind, pattern=pattern_key(lane, kind, context),
                  **{"class": LANE_CLASS.get(lane, "internal-consequential")})
        wo.pop("workload", None)
        _checked_save(root, wo)
    return wo


def close(root: Path, wo_id: str, reason: str) -> dict:
    """Close without doing the work and without counting it for or against the task (triage: too small)."""
    if not str(reason or "").strip():
        raise ValueError("closing a work order needs the reason")
    with Lock(root, "work-orders", actor="workorders.close"):
        wo = load(root, wo_id)
        if wo.get("verdict") or wo.get("state") in ("closed", "skipped"):
            raise ValueError(f"{wo_id} is already {wo.get('state')}")
        if wo.get("state") in RUNNING_STATES:
            raise ValueError(f"{wo_id} is {wo['state']}; stop the work where it runs first")
        wo["state"] = "skipped"
        wo["outcome"] = reason.strip()
        save(root, wo)
    return wo


def _checked_save(root: Path, wo: dict) -> None:
    errs = check(wo)
    if errs:
        raise ValueError(f"{wo['id']}: {errs[0]}")
    save(root, wo)


def start(root: Path, wo_id: str, where: str, *, stop_when: Optional[str] = None,
          budget_usd: Optional[float] = None, started: Optional[str] = None) -> dict:
    """Record that the work is now running somewhere other than this conversation. Development work
    is not started this way: it becomes running when its workload says so (`workload_update`)."""
    if where not in RUN_WHERE:
        raise ValueError(f"where must be one of {RUN_WHERE}")
    if where == "workload":
        raise ValueError("development work starts when its workload is dispatched; use `wo workload`")
    with Lock(root, "work-orders", actor="workorders.start"):
        wo = load(root, wo_id)
        if wo.get("verdict"):
            raise ValueError(f"{wo_id} already has a verdict")
        if wo.get("state") in RUNNING_STATES:
            raise ValueError(f"{wo_id} is already {wo['state']}")
        wo["run"] = {"where": where, "started": started or now_iso(), "stop_when": stop_when,
                     "budget_usd": budget_usd, "result": None}
        wo["state"] = "running"
        _checked_save(root, wo)
    return wo


def report(root: Path, wo_id: str, result: str, *, failed: bool = False) -> dict:
    """The run came back. `result` is where to look: a branch, a file or a report path, never its text."""
    if not result:
        raise ValueError("a report needs a result: a branch, file or report path")
    with Lock(root, "work-orders", actor="workorders.report"):
        wo = load(root, wo_id)
        if wo.get("lane") == "dev":
            raise ValueError("a dev work order reports through its workload; use `wo workload`")
        if wo.get("state") not in ("running", "waiting"):
            raise ValueError(f"{wo_id} is {wo.get('state')}, not running")
        wo["run"]["result"] = result
        wo["run"]["ended"] = now_iso()
        wo["state"] = "failed" if failed else "reported"
        wo["waiting_on"] = None
        _checked_save(root, wo)
    return wo


def _open_decision(root: Path, ref: str, wo_id: str) -> bool:
    """Is `ref` an open decision about this work order? Read here, not through decisions.py, which imports this module."""
    p = root / "decisions" / f"{ref}.yaml"
    if not p.exists():
        return False
    d = yaml.safe_load(p.read_text()) or {}
    return d.get("state") == "open" and (d.get("from") or {}).get("work_order") == wo_id


def wait(root: Path, wo_id: str, waiting_on: Optional[str]) -> dict:
    """Park running work on a decision the owner has to make, or (with None) let it go on.
    The decision must be open and must name this work order (`pa.py decision file --work-order`)."""
    if waiting_on and not _open_decision(root, waiting_on, wo_id):
        raise ValueError(f"{waiting_on} is not an open decision about {wo_id}; file the decision first")
    with Lock(root, "work-orders", actor="workorders.wait"):
        wo = load(root, wo_id)
        if wo.get("lane") == "dev":
            raise ValueError("a dev work order waits when its workload says needs_human; use `wo workload`")
        if wo.get("state") not in ("running", "waiting"):
            raise ValueError(f"{wo_id} is {wo.get('state')}, not running")
        wo["waiting_on"] = waiting_on or None
        wo["state"] = "waiting" if waiting_on else "running"
        _checked_save(root, wo)
    return wo


def workload_update(root: Path, wo_id: str, *, status: Optional[str] = None, workload_id: Optional[str] = None,
                    mailbox: Optional[str] = None, flight: Optional[str] = None, result: Optional[str] = None,
                    waiting_on: Optional[str] = None) -> tuple[dict, Optional[str]]:
    """Copy what the cc4ps workload's own files say onto its work order, and derive the state.

    Returns the work order and the event the change amounts to (or None). `status` is whatever the
    spec or report says; the PA has no say in it."""
    with Lock(root, "work-orders", actor="workorders.workload"):
        wo = load(root, wo_id)
        if wo.get("lane") != "dev" or not isinstance(wo.get("workload"), dict):
            raise ValueError(f"{wo_id} is not a dev work order")
        wl = wo["workload"]
        before = wl.get("status")
        if workload_id:
            if wl.get("id") and wl["id"] != workload_id:
                raise ValueError(f"{wo_id} is already workload {wl['id']}")
            wl["id"] = workload_id
        if mailbox:
            wl["mailbox"] = mailbox
        if flight:
            wl["flight"] = flight
        if status:
            if status not in WORKLOAD_STATE:
                raise ValueError(f"unknown workload status {status!r}; cc4ps uses {tuple(WORKLOAD_STATE)}")
            wl["status"] = status
            wo["state"] = WORKLOAD_STATE[status]
            if wo["state"] in RUNNING_STATES and not wo.get("run"):
                wo["run"] = {"where": "workload", "started": now_iso(), "stop_when": None, "budget_usd": None, "result": None}
            wo["waiting_on"] = (waiting_on or wo.get("waiting_on")) if status == "needs_human" else None
            if status == "needs_human" and wo["waiting_on"] and not _open_decision(root, wo["waiting_on"], wo_id):
                raise ValueError(f"{wo['waiting_on']} is not an open decision about {wo_id}; file the decision first")
        if result:
            if not wo.get("run"):
                raise ValueError("a result needs a dispatched workload")
            wo["run"]["result"] = result
        _checked_save(root, wo)
    event = None
    if status and status != before:
        event = {"dispatched": "pa.workload.dispatched", "reported": "pa.workload.reported",
                 "reconciled": "pa.workload.reconciled"}.get(status)
    return wo, event


STUCK_DAYS = 3         # a workload still at `dispatched` after this is raised in the morning digest (routine.yaml)


def days_at(wo: dict, now: Optional[dt.datetime] = None) -> int:
    """Whole days since the work order's run started."""
    started = parse_ts((wo.get("run") or {}).get("started"))
    if started is None:
        return 0
    return max(0, ((now or dt.datetime.now(dt.timezone.utc)) - started).days)


def expire_due(root: Path, today: dt.date) -> list[dict]:
    """Presented items past their expiry date become `expired` (counts against the pattern)."""
    expired = []
    with Lock(root, "work-orders", actor="workorders.expire"):
        for wo in all_orders(root, OPEN_STATES):
            exp = parse_date(wo.get("expires"))
            if exp is not None and exp < today:
                wo["state"] = "expired"
                wo["verdict"] = "expired"
                wo["verdict_at"] = now_iso()
                save(root, wo)
                expired.append(wo)
    return expired


def summary(root: Path) -> dict:
    orders = all_orders(root)
    by = lambda *s: [w for w in orders if w.get("state") in s]
    return {
        "to_review": by("prepared", "presented"),
        "sent_as_written": by("approved", "shipped"),
        "sent_after_edits": by("edited"),
        "dropped": by("dismissed", "expired", "skipped", "failed"),
        "running": by("dispatched", "running"),
        "back_or_waiting": by("reported", "waiting"),
    }
