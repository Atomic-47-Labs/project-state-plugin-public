"""The pattern ledger: which repeated tasks the PA may do with less asking.

Rules: docs/05-learning-ladder.md. Adapted from work-state v1.9.2 scripts/loop.py (patterns keep
the person's decisions across re-runs; ids are deterministic per subject).

Rungs, in order: noticed → prepared → proposed → supervised → scheduled → automatic.
The PA only ever PROPOSES a promotion; `promote` needs the person, and refuses anything the
pattern's class does not allow. Demotion is automatic.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Optional

import yaml

from pa_lib import Lock, atomic_write_text, now_iso, slug

RUNGS = ["noticed", "prepared", "proposed", "supervised", "scheduled", "automatic"]
CLASS_CEILING = {"internal-reversible": "automatic", "internal-consequential": "scheduled",
                 "external": "scheduled", "irreversible": "prepared"}
# A lane can stop lower than its class. Development work stops at "you approve each one": cc4ps asks
# for a fresh yes on every flight, so the ladder must not promise more (front door spec section 6.5).
LANE_CEILING = {"dev": "supervised"}


def ceiling_of(key: str, cls: str) -> str:
    """The highest rung a task may reach: the lower of its class's ceiling and its lane's."""
    top = CLASS_CEILING.get(cls, "prepared")
    lane_top = LANE_CEILING.get(str(key).split(".", 1)[0])
    if lane_top and RUNGS.index(lane_top) < RUNGS.index(top):
        return lane_top
    return top


RUBBER_STAMP_SECONDS = 10      # approvals faster than this do not count toward promotion
RECENT = 15                    # how many recent verdicts are kept


def _dir(root: Path) -> Path:
    return root / "patterns"


def _file(root: Path, key: str) -> Path:
    return _dir(root) / f"{slug(key)}.yaml"


def load(root: Path, key: str) -> Optional[dict]:
    p = _file(root, key)
    return (yaml.safe_load(p.read_text()) or {}) if p.exists() else None


def save(root: Path, pat: dict) -> None:
    atomic_write_text(_file(root, pat["key"]), yaml.safe_dump(pat, sort_keys=False, allow_unicode=True, width=100))


def all_patterns(root: Path) -> list[dict]:
    return [yaml.safe_load(p.read_text()) or {} for p in sorted(_dir(root).glob("*.yaml"))]


def _new(key: str, cls: str, description: str = "", source: str = "pa") -> dict:
    return {"key": key, "description": description or key, "rung": "noticed", "class": cls,
            "counts": {"seen": 0, "approved": 0, "edited": 0, "dismissed": 0, "expired": 0, "fast": 0},
            "recent": [], "first_seen": now_iso(), "last_seen": None, "promoted": None,
            "proposal": None, "history": [], "source": source, "skill": None, "schedule": None}


def _letter(verdict: str, seconds: Optional[float]) -> str:
    if verdict == "approved":
        return "a" if seconds is not None and seconds < RUBBER_STAMP_SECONDS else "A"
    return {"edited": "E", "dismissed": "D", "expired": "X"}[verdict]


def _down(pat: dict, to: str, reason: str) -> None:
    pat["history"].append({"at": now_iso(), "from": pat["rung"], "to": to, "by": "pa", "reason": reason})
    pat["rung"] = to
    pat["proposal"] = None


def record(root: Path, key: str, verdict: str, *, cls: str, seconds: Optional[float] = None,
           description: str = "") -> dict:
    """Count one verdict on a pattern, apply automatic demotion, and propose a promotion when earned."""
    with Lock(root, "patterns", actor="ledger.record"):
        pat = load(root, key) or _new(key, cls, description)
        if pat["rung"] == "noticed":
            pat["rung"] = "prepared"   # it has now been prepared at least once
        c = pat["counts"]
        c["seen"] += 1
        c[verdict] = c.get(verdict, 0) + 1
        letter = _letter(verdict, seconds)
        if letter == "a":
            c["fast"] += 1
        pat["recent"] = (pat.get("recent") or [])[-(RECENT - 1):] + [letter]
        pat["last_seen"] = now_iso()

        bad = letter in ("E", "D", "X")
        rung = pat["rung"]
        if bad and rung in ("scheduled", "automatic"):
            _down(pat, RUNGS[RUNGS.index(rung) - 1], f"{verdict} at {rung}")
        elif rung == "supervised" and sum(1 for x in pat["recent"][-5:] if x in "EDX") >= 2:
            _down(pat, "prepared", "two corrections while supervised")
        elif rung == "proposed" and bad:
            _down(pat, "prepared", f"{verdict} while proposed")

        prop = evaluate(pat)
        if prop and prop["to"] == "proposed":
            pat["history"].append({"at": now_iso(), "from": pat["rung"], "to": "proposed", "by": "pa",
                                   "reason": prop["why"]})
            pat["rung"] = "proposed"
            pat["proposal"] = {"to": "supervised", "why": prop["why"], "at": now_iso()}
        elif prop:
            pat["proposal"] = {"to": prop["to"], "why": prop["why"], "at": now_iso()}
        save(root, pat)
    return pat


def evaluate(pat: dict) -> Optional[dict]:
    """The next promotion this pattern has earned, if any. Approvals given in under ten seconds
    ('a') do not count (the rubber-stamp guard)."""
    recent = pat.get("recent") or []
    good = lambda xs: sum(1 for x in xs if x == "A")
    rung, cls = pat["rung"], pat["class"]
    ceiling = RUNGS.index(ceiling_of(pat.get("key", ""), cls))

    def allowed(to: str) -> bool:
        return RUNGS.index(to) <= ceiling

    if rung == "prepared" and len(recent) >= 5 and good(recent[-5:]) >= 4 and allowed("supervised"):
        return {"to": "proposed", "why": f"{good(recent[-5:])} of the last 5 used unchanged"}
    if rung == "supervised" and len(recent) >= 10 and good(recent[-10:]) >= 9 and allowed("scheduled"):
        return {"to": "scheduled", "why": f"{good(recent[-10:])} of the last 10 used unchanged"}
    if rung == "scheduled" and len(recent) >= 15 and good(recent[-15:]) == 15 and allowed("automatic"):
        return {"to": "automatic", "why": "15 in a row used unchanged"}
    return None


def promote(root: Path, key: str, to: str, by: str) -> dict:
    """The person's yes. Refuses a step the class does not allow, or a skipped step."""
    with Lock(root, "patterns", actor="ledger.promote"):
        pat = load(root, key)
        if pat is None:
            raise KeyError(f"no pattern {key}")
        if to not in RUNGS:
            raise ValueError(f"unknown rung {to!r}")
        cur = pat["rung"]
        target = RUNGS.index(to)
        top = ceiling_of(key, pat["class"])
        if target > RUNGS.index(top):
            what = "development work" if top != CLASS_CEILING.get(pat["class"]) else f"a {pat['class']} task"
            raise ValueError(f"{what} cannot go past {top}")
        if cur == "proposed" and to != "supervised":
            raise ValueError("a proposed task can only become a supervised skill")
        if cur != "proposed" and target != RUNGS.index(cur) + 1:
            raise ValueError(f"one step at a time: {cur} can only go to {RUNGS[RUNGS.index(cur) + 1]}")
        if cur != "proposed" and (pat.get("proposal") or {}).get("to") != to:
            raise ValueError(f"{key} has not earned {to} yet")
        pat["history"].append({"at": now_iso(), "from": cur, "to": to, "by": by, "reason": "approved by the person"})
        pat["rung"] = to
        pat["promoted"] = {"at": now_iso(), "by": by}
        pat["proposal"] = None
        save(root, pat)
    return pat


def ensure_supervised(root: Path, key: str, cls: str, *, by: str, description: str = "") -> dict:
    """A person asking for a routine is their yes: the task starts at 'supervised' (it runs on its
    own trigger, and every output still waits for their decision). Never lowers a higher rung,
    and never goes past what the class allows."""
    with Lock(root, "patterns", actor="ledger.ensure_supervised"):
        pat = load(root, key) or _new(key, cls, description, source="asked")
        target = "supervised" if RUNGS.index(ceiling_of(key, cls)) >= RUNGS.index("supervised") else "prepared"
        if pat["rung"] == "retired" or RUNGS.index(pat["rung"]) < RUNGS.index(target):
            pat["history"].append({"at": now_iso(), "from": pat["rung"], "to": target, "by": by,
                                   "reason": "asked for as a routine"})
            pat["rung"] = target
            pat["promoted"] = {"at": now_iso(), "by": by}
            pat["proposal"] = None
        save(root, pat)
    return pat


def hold(root: Path, key: str, by: str, never: bool = False) -> dict:
    """'Not yet' returns a proposed pattern to prepared; 'Never' retires it."""
    with Lock(root, "patterns", actor="ledger.hold"):
        pat = load(root, key)
        if pat is None:
            raise KeyError(f"no pattern {key}")
        to = "retired" if never else ("prepared" if pat["rung"] == "proposed" else pat["rung"])
        pat["history"].append({"at": now_iso(), "from": pat["rung"], "to": to, "by": by,
                               "reason": "never" if never else "not yet"})
        pat["rung"] = to
        pat["proposal"] = None
        save(root, pat)
    return pat


def import_workstate(root: Path, ws_dir: Path) -> int:
    """Bring work-state's detected patterns in once, as 'noticed', with no verdict history."""
    idx = ws_dir / "patterns"
    n = 0
    for p in sorted(idx.glob("pat-*.json")):
        try:
            src = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        key = f"workstate.{src.get('kind', 'pattern')}.{slug(src.get('subject') or p.stem)[:60]}"
        if load(root, key):
            continue
        pat = _new(key, "internal-consequential", src.get("title") or key, source="work-state")
        pat["evidence_count"] = src.get("evidence_count")
        pat["proposal_kind"] = src.get("proposal_kind")
        save(root, pat)
        n += 1
    return n


def board(root: Path) -> dict:
    pats = [p for p in all_patterns(root) if p.get("rung") != "retired"]
    return {r: [p for p in pats if p["rung"] == r] for r in RUNGS}
