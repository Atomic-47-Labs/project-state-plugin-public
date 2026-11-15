"""Development work, read from where cc4ps keeps it.

The PA hands development work to cc4ps and changes nothing in a repository. This module only reads
a workload's own files in the repository's mailbox and copies what they say onto the work order
(docs/PA-FRONT-DOOR-SPEC.md section 6). cc4ps writes three files per workload:

  spec.yaml    Cowork's: the work, and `status` (drafted, dispatched, reconciled)
  claim.yaml   the executor's: `status: active` while a Claude Code session holds the workload
  report.yaml  the executor's: `outcome` (completed, partial, failed, needs_human)

The executor never edits the spec, so "in progress" and "reported" are read from the claim and the
report. The strongest evidence wins: reconciled, then a report, then a live claim, then the spec.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import yaml

import decisions as dec
import workorders as wos

LEGACY_MAILBOX = "project-state/workloads"
MAX_FLIGHT_MINUTES = 480
OUTCOME_STATUS = {"completed": "reported", "partial": "reported", "failed": "failed", "needs_human": "needs_human"}


def repos(profile: dict) -> list[dict]:
    return [r for r in (profile.get("repos") or []) if isinstance(r, dict)]


def check_profile(profile: dict) -> list[str]:
    errs, seen = [], set()
    for i, r in enumerate(profile.get("repos") or []):
        if not isinstance(r, dict) or not all(r.get(k) for k in ("project", "repo", "path")):
            errs.append(f"repos[{i}] needs project, repo and path")
            continue
        if r["project"] in seen:
            errs.append(f"repos: {r['project']} is listed twice; one repository per project")
        seen.add(r["project"])
    dev = profile.get("dev") or {}
    if dev.get("autopilot") not in (None, "on", "off", True, False):
        errs.append("dev.autopilot is on or off")
    m = dev.get("flight_minutes")
    if m is not None and (isinstance(m, bool) or not isinstance(m, int) or not 1 <= m <= MAX_FLIGHT_MINUTES):
        errs.append(f"dev.flight_minutes is a whole number of minutes from 1 to {MAX_FLIGHT_MINUTES}")
    return errs


def autopilot(profile: dict) -> tuple[bool, Optional[int], str]:
    """Is autopilot on for this owner, for how long, and if not, why. On is the default (ruling 3), but a
    flight needs a length the owner chose: without dev.flight_minutes nothing is flown."""
    dev = profile.get("dev") or {}
    if dev.get("autopilot") in ("off", False):
        return False, None, "autopilot is off in your profile (dev.autopilot)"
    m = dev.get("flight_minutes")
    if isinstance(m, bool) or not isinstance(m, int) or not 1 <= m <= MAX_FLIGHT_MINUTES:
        return False, None, "your profile has no dev.flight_minutes, so no flight length has been chosen"
    return True, m, ""


def repo_for(profile: dict, project: Optional[str] = None, repo: Optional[str] = None) -> Optional[dict]:
    for r in repos(profile):
        if (project and r.get("project") == project) or (repo and r.get("repo") == repo):
            return r
    return None


def _yaml(p: Path) -> Optional[dict]:
    try:
        d = yaml.safe_load(p.read_text())
    except (OSError, yaml.YAMLError):
        return None
    return d if isinstance(d, dict) else None


def mailbox_roots(repo_path: Path) -> list[str]:
    """Where this repository keeps workloads, repository-relative: its declared root first, then the legacy one."""
    roots = []
    cfg = _yaml(repo_path / ".cc4ps" / "config.yaml")
    root = str((cfg or {}).get("mailbox_root") or "").strip().strip("/")
    if root and ".." not in root.split("/") and not os.path.isabs(root):
        roots.append(root)
    if LEGACY_MAILBOX not in roots:
        roots.append(LEGACY_MAILBOX)
    return roots


def find(repo_path: Path, workload_id: str) -> Optional[str]:
    """The workload's mailbox directory, repository-relative, or None if no spec is there."""
    if not workload_id or "/" in workload_id or workload_id.startswith("."):
        return None
    for root in mailbox_roots(repo_path):
        if (repo_path / root / workload_id / "spec.yaml").is_file():
            return f"{root}/{workload_id}"
    return None


def read(repo_path: Path, mailbox: str) -> Optional[dict]:
    """What the workload's files say. None when the spec cannot be read."""
    d = repo_path / mailbox
    spec = _yaml(d / "spec.yaml")
    if spec is None:
        return None
    claim = _yaml(d / "claim.yaml") or {}
    report = _yaml(d / "report.yaml")
    status = spec.get("status")
    if status != "reconciled":
        if report is not None:
            status = OUTCOME_STATUS.get(report.get("outcome"), "reported")
        elif claim.get("status") == "active":
            status = "in_progress"
    questions = [q for q in ((report or {}).get("open_questions") or [])]
    first = questions[0] if questions else None
    if isinstance(first, dict):
        first = first.get("question") or first.get("text") or first.get("summary")
    return {"workload_id": spec.get("workload_id") or Path(mailbox).name, "status": status, "spec_status": spec.get("status"),
            "title": spec.get("title"), "branch": (spec.get("repo") or {}).get("branch_name"),
            "repo_identity": (spec.get("repo") or {}).get("identity"), "has_flight": isinstance(spec.get("flight"), dict),
            "flight_minutes": (spec.get("flight") or {}).get("max_minutes") if isinstance(spec.get("flight"), dict) else None,
            "claimed": claim.get("status") == "active", "outcome": (report or {}).get("outcome"),
            "report": f"{mailbox}/report.yaml" if report is not None else None,
            "open_questions": len(questions), "first_question": str(first)[:240] if first else None}


def _apply(root: Path, wo: dict, seen: dict, mailbox: str, day) -> tuple[dict, Optional[str], Optional[dict]]:
    """Copy one reading onto its work order. A workload that stopped for its owner gets a decision."""
    status = seen["status"]
    decision = None
    waiting_on = None
    if status == "needs_human":
        why = seen.get("first_question") or "the executor stopped and wrote down why in its report"
        decision = dec.file(root, question=f"Workload {seen['workload_id']} stopped and needs you: {why}",
                            options=["Reconcile it now", "Drop it"], source="reconcile", work_order=wo["id"], day=day)
        waiting_on = decision["id"]
    result = seen.get("report") or (f"branch {seen['branch']}" if seen.get("branch") and status in ("reported", "reconciled") else None)
    will_run = bool(wo.get("run")) or wos.WORKLOAD_STATE[status] in wos.RUNNING_STATES
    wo, event = wos.workload_update(root, wo["id"], status=status, workload_id=seen["workload_id"], mailbox=mailbox,
                                    result=result if will_run else None, waiting_on=waiting_on)
    return wo, event, decision


def link(root: Path, profile: dict, wo_id: str, workload_id: str, day) -> dict:
    """After cc4ps dispatch: tie the work order to the workload it became, from the workload's own files."""
    wo = wos.load(root, wo_id)
    if wo.get("lane") != "dev":
        raise ValueError(f"{wo_id} is not a dev work order")
    wl = wo.get("workload") or {}
    entry = repo_for(profile, wl.get("project"), wl.get("repo"))
    if entry is None:
        raise ValueError(f"the profile's repos list has no entry for {wl.get('project')}; add project, repo and path")
    repo_path = Path(os.path.expanduser(str(entry["path"])))
    mailbox = find(repo_path, workload_id)
    if mailbox is None:
        raise ValueError(f"no spec for {workload_id} under {', '.join(mailbox_roots(repo_path))} in {repo_path}")
    seen = read(repo_path, mailbox)
    if seen is None or seen["status"] not in wos.WORKLOAD_STATE:
        raise ValueError(f"{mailbox}/spec.yaml has a status the PA does not know: {(seen or {}).get('status')!r}")
    wo, event, decision = _apply(root, wo, seen, mailbox, day)
    return {"work_order": wo["id"], "state": wo["state"], "workload": wo["workload"], "has_flight": seen["has_flight"],
            "event": event, "decision": (decision or {}).get("id")}


def brief(root: Path, profile: dict, wo_id: str) -> dict:
    """What the session tells cc4ps dispatch about this work order. cc4ps writes the spec; the PA only
    passes on where the repository is and, with autopilot on, the owner's standing decision on flight length."""
    wo = wos.load(root, wo_id)
    if wo.get("lane") != "dev":
        raise ValueError(f"{wo_id} is not a dev work order")
    wl = wo.get("workload") or {}
    entry = repo_for(profile, wl.get("project"), wl.get("repo"))
    if entry is None:
        raise ValueError(f"the profile's repos list has no entry for {wl.get('project')}; add project, repo and path")
    repo_path = Path(os.path.expanduser(str(entry["path"])))
    on, minutes, why_not = autopilot(profile)
    out = {"work_order": wo["id"], "title": wo["title"], "project": wl.get("project"), "repo": wl.get("repo"), "path": str(repo_path),
           "on_this_machine": repo_path.is_dir(), "mailbox_root": mailbox_roots(repo_path)[0] if repo_path.is_dir() else None,
           "words": next((w.get("note") for w in wo.get("why") or [] if w.get("note")), None),
           "flight": {"max_minutes": minutes} if on else None}
    out["flight_note"] = (f"Include `flight: {{max_minutes: {minutes}}}` in the spec. It is the owner's standing decision, written in "
                          f"their PA profile (dev.flight_minutes), not a choice made by the PA." if on
                          else f"Do not include a flight block: {why_not}.")
    return out


def flight_plan(root: Path, profile: dict, wo_id: str) -> dict:
    """Should the session ask cc4ps for a flight on this workload now? The PA never judges the envelope and
    never answers for the owner; this only says whether asking is in order, and why not when it is not."""
    wo = wos.load(root, wo_id)
    wl = wo.get("workload") or {}
    out = {"work_order": wo_id, "workload": wl.get("id"), "ask": False, "why": "", "max_minutes": None, "flight": wl.get("flight") or "none"}
    on, minutes, why_not = autopilot(profile)
    if wo.get("lane") != "dev" or not wl.get("id"):
        out["why"] = "it has not been dispatched as a workload"
    elif not on:
        out["why"] = why_not
    elif wo.get("state") != "dispatched":
        out["why"] = f"it is {wo.get('state')}, not waiting to be picked up"
    elif wl.get("flight") in ("asked", "cleared"):
        out["why"] = f"a flight was already {wl['flight']} for it"
    elif wl.get("flight") == "refused":
        out["why"] = "its flight was refused or declined; it waits to be picked up by hand, and a refusal is not retried"
    else:
        entry = repo_for(profile, wl.get("project"), wl.get("repo"))
        seen = read(Path(os.path.expanduser(str(entry["path"]))), wl["mailbox"]) if entry else None
        if seen is None:
            out["why"] = "the workload's spec cannot be read on this machine"
        elif not seen["has_flight"]:
            out["why"] = "its spec has no flight block, so it has not asked to be flown; the PA does not add one after dispatch"
        else:
            out.update(ask=True, max_minutes=seen.get("flight_minutes"))
    return out


def record_flight(root: Path, wo_id: str, flight: str) -> dict:
    """Write down what happened when cc4ps was asked: asked, then cleared (the owner said yes and it launched)
    or refused (the envelope refused, or the owner did not say yes). A refusal is final for this workload."""
    wo = wos.load(root, wo_id)
    now = (wo.get("workload") or {}).get("flight") or "none"
    allowed = {"none": ("asked",), "asked": ("cleared", "refused"), "cleared": (), "refused": ()}
    if flight not in allowed.get(now, ()):
        raise ValueError(f"{wo_id}: a flight goes none → asked → cleared or refused; it is {now}, so it cannot become {flight}")
    wo, _ = wos.workload_update(root, wo_id, flight=flight)
    return wo


def refresh(root: Path, profile: dict, day) -> dict:
    """Read every open development workload's files and bring its work order up to date."""
    changed, unreadable, same = [], [], 0
    for wo in wos.all_orders(root, ("preparing", "dispatched", "running", "reported", "waiting")):
        wl = wo.get("workload") or {}
        if wo.get("lane") != "dev" or not wl.get("id") or not wl.get("mailbox"):
            continue
        entry = repo_for(profile, wl.get("project"), wl.get("repo"))
        if entry is None:
            unreadable.append({"work_order": wo["id"], "why": f"no repos entry for {wl.get('project')} in the profile"})
            continue
        repo_path = Path(os.path.expanduser(str(entry["path"])))
        if not repo_path.is_dir():
            unreadable.append({"work_order": wo["id"], "why": f"{repo_path} is not on this machine"})
            continue
        seen = read(repo_path, wl["mailbox"])
        if seen is None:
            unreadable.append({"work_order": wo["id"], "why": f"{wl['mailbox']}/spec.yaml cannot be read"})
            continue
        if seen["status"] not in wos.WORKLOAD_STATE:
            unreadable.append({"work_order": wo["id"], "why": f"unknown status {seen['status']!r}"})
            continue
        if seen["status"] == wl.get("status"):
            same += 1
            continue
        before = wo["state"]
        wo, event, decision = _apply(root, wo, seen, wl["mailbox"], day)
        changed.append({"work_order": wo["id"], "workload": wl["id"], "from": before, "to": wo["state"],
                        "status": seen["status"], "report": seen.get("report"), "open_questions": seen["open_questions"],
                        "decision": (decision or {}).get("id"),
                        "event": {"event": event, "work_order": wo["id"], "workload": wl["id"], "project": wl.get("project")} if event else None})
    return {"changed": changed, "unchanged": same, "unreadable": unreadable}
