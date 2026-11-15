"""Decisions: a judgment call that running work brings back to the PA's owner.

Review covers drafts: send, change or drop. Running work produces something else, a question only
the owner can answer. Each is one YAML file under decisions/ (docs/PA-FRONT-DOOR-SPEC.md section 8).

The PA recommends; it does not answer. Nothing here answers a decision on its own: `answer` records
what the owner said, and it must be one of the options the decision offered.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Iterable, Optional

import yaml

import workorders as wos
from pa_lib import Lock, atomic_write_text, now_iso, parse_ts

SOURCES = ("reconcile", "watch", "routine", "request", "run")
STATES = ("open", "answered", "withdrawn")
D_ID = re.compile(r"^D-\d{8}-(\d+)$")
WAITING_DAYS = 2       # an open decision older than this is raised in the morning digest (routine.yaml)


def _dir(root: Path) -> Path:
    return root / "decisions"


def load(root: Path, d_id: str) -> dict:
    p = _dir(root) / f"{d_id}.yaml"
    if not p.exists():
        raise KeyError(f"no decision {d_id}")
    return yaml.safe_load(p.read_text()) or {}


def save(root: Path, d: dict) -> None:
    atomic_write_text(_dir(root) / f"{d['id']}.yaml", yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=100))


def all_decisions(root: Path, states: Optional[Iterable[str]] = None) -> list[dict]:
    want = set(states) if states else None
    out = []
    for p in sorted(_dir(root).glob("D-*.yaml")):
        d = yaml.safe_load(p.read_text()) or {}
        if want is None or d.get("state") in want:
            out.append(d)
    return out


def open_decisions(root: Path) -> list[dict]:
    return all_decisions(root, ("open",))


def check(d: dict) -> list[str]:
    errs = []
    if not str(d.get("question") or "").strip():
        errs.append("a decision needs a question")
    opts = d.get("options") or []
    if len(opts) < 2 or len(set(opts)) != len(opts):
        errs.append("a decision needs at least two different options")
    if d.get("recommended") and d["recommended"] not in opts:
        errs.append("recommended must be one of the options")
    if d.get("recommended") and not str(d.get("why") or "").strip():
        errs.append("a recommendation needs a why")
    if d.get("state") not in STATES:
        errs.append(f"unknown state {d.get('state')!r}")
    if (d.get("from") or {}).get("source") not in SOURCES:
        errs.append(f"from.source must be one of {SOURCES}")
    if d.get("state") == "answered":
        if d.get("answer") not in opts:
            errs.append("the answer must be one of the options")
        if not d.get("answered_at") or not d.get("answered_by"):
            errs.append("an answered decision records when and by whom")
    elif d.get("answer") is not None:
        errs.append("only an answered decision carries an answer")
    return errs


def names(root: Path, d_id: str, wo_id: str) -> bool:
    """Is this an open decision about that work order? `waiting` means exactly this."""
    try:
        d = load(root, d_id)
    except KeyError:
        return False
    return d.get("state") == "open" and (d.get("from") or {}).get("work_order") == wo_id


def file(root: Path, *, question: str, options: list[str], source: str, day: dt.date,
         recommended: Optional[str] = None, why: Optional[str] = None, work_order: Optional[str] = None) -> dict:
    """File a question for the owner. If it is about running work the PA started itself, that work is
    parked on it. Development work is not parked here: its state follows its workload."""
    with Lock(root, "decisions", actor="decisions.file"):
        if work_order:
            wo = wos.load(root, work_order)          # KeyError if there is no such work order
            for d in open_decisions(root):           # the same question about the same work is the same decision
                if (d.get("from") or {}).get("work_order") == work_order and d.get("question") == question:
                    return d
        top = 0
        for p in _dir(root).glob("D-*.yaml"):
            m = D_ID.match(p.stem)
            if m:
                top = max(top, int(m.group(1)))
        d = {"id": f"D-{day.strftime('%Y%m%d')}-{top + 1:03d}", "created": now_iso(), "question": str(question or "").strip(),
             "from": {"work_order": work_order, "source": source}, "options": list(options or []),
             "recommended": recommended, "why": why, "state": "open",
             "answer": None, "note": None, "answered_at": None, "answered_by": None}
        errs = check(d)
        if errs:
            raise ValueError(errs[0])
        save(root, d)
    if work_order and wo.get("lane") != "dev" and wo.get("state") in ("running", "waiting"):
        wos.wait(root, work_order, d["id"])
    return d


def _settle(root: Path, d: dict) -> Optional[dict]:
    """Once a decision is closed, work the PA parked on it goes on. Returns the work order if it moved."""
    wo_id = (d.get("from") or {}).get("work_order")
    if not wo_id:
        return None
    try:
        wo = wos.load(root, wo_id)
    except KeyError:
        return None
    if wo.get("lane") != "dev" and wo.get("state") == "waiting" and wo.get("waiting_on") == d["id"]:
        return wos.wait(root, wo_id, None)
    return None


def answer(root: Path, d_id: str, choice: str, *, by: str, note: Optional[str] = None) -> tuple[dict, Optional[dict]]:
    """Record what the owner decided. `choice` is one of the decision's own options, word for word."""
    with Lock(root, "decisions", actor="decisions.answer"):
        d = load(root, d_id)
        if d.get("state") != "open":
            raise ValueError(f"{d_id} is already {d.get('state')}")
        if choice not in (d.get("options") or []):
            raise ValueError(f"{choice!r} is not one of the options: {', '.join(d.get('options') or [])}")
        if not by:
            raise ValueError("an answer records who gave it")
        d.update(state="answered", answer=choice, note=note or None, answered_at=now_iso(), answered_by=by)
        save(root, d)
    return d, _settle(root, d)


def withdraw(root: Path, d_id: str, reason: str) -> tuple[dict, Optional[dict]]:
    """The question no longer needs an answer (the work was dropped, or events answered it)."""
    if not str(reason or "").strip():
        raise ValueError("withdrawing a decision needs a reason")
    with Lock(root, "decisions", actor="decisions.withdraw"):
        d = load(root, d_id)
        if d.get("state") != "open":
            raise ValueError(f"{d_id} is already {d.get('state')}")
        d.update(state="withdrawn", note=reason.strip(), answered_at=now_iso())
        save(root, d)
    return d, _settle(root, d)


def age_days(d: dict, now: Optional[dt.datetime] = None) -> int:
    made = parse_ts(d.get("created"))
    if made is None:
        return 0
    return max(0, ((now or dt.datetime.now(dt.timezone.utc)) - made).days)


def waiting_long(root: Path, now: Optional[dt.datetime] = None) -> list[dict]:
    """Open decisions older than two days: the digest's pa.decisions-waiting check."""
    return [d for d in open_decisions(root) if age_days(d, now) > WAITING_DAYS]
