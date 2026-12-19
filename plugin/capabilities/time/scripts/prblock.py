#!/usr/bin/env python3
"""prblock — the PR time block (docs/TIMEKEEPING-SPEC.md §5, ruling T-D4; W-319).

Plain text at the end of a PR or merge request description, so it works from any tool, on GitHub or GitLab:

    <!-- time -->
    work_package: W-14
    refs: jira:ABC-12, req:4.2.1
    | person | role    | stage  | attended | agent | tokens | model cost |
    |--------|---------|--------|----------|-------|--------|------------|
    | jordan | develop | before | 0:45     | 0:00  | 120k   | 1.80       |
    <!-- /time -->

Commands:

    python3 prblock.py write --project ORG/P --person P --branch B [--work-package W-NN] [--refs a,b] [--role develop]
                             [--picked-up T] [--first-commit T] [--opened T] [--until T] [--extra STAGE=H:MM ...]
                             [--body FILE] [--prices FILE]
        The caller's own rows, from their own session evidence on this branch (the session hook's log, W-318).
        With --body, the block in that description is updated: the caller's rows are replaced, everyone else's kept
        (a reviewer adds their own row on approval with --role review). Prints the new description, or the block.

    python3 prblock.py parse --body FILE                    the block as JSON, or null
    python3 prblock.py build <project-state> --pr FILE --today D
        On merge: a PR's JSON ({repo, number, title, url, body, created_at, merged_at}) becomes the plan for one
        build event. Without a block the event is drafted from the record and flagged for the lead.
    python3 prblock.py check --project ORG/P --person P --event FILE
        On the person's own machine, at attestation: their row on a PR's build event against their own session
        evidence; a difference over 15 minutes is shown, never corrected silently.

Stages: before = picked up → first commit; during = first commit → opened for review; after = review, fixes, merge.
Attended is the union of the person's prompt-to-stop intervals on the branch (gaps of 10 minutes or less kept), plus
stated time outside a session (--extra). Agent is run time past 10 minutes with no prompt. Tokens and model cost are
summed from the sessions on the branch; cost only where the profile says the key is metered and prices the model.

Plans and prints; never writes to the project and never edits a PR. The skill shows the block and the person pastes
or updates it; the tick applies the build plan through the memory layer.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cp  # noqa: E402
import hook as hk  # noqa: E402
import timecore as tc  # noqa: E402

OPEN, CLOSE = "<!-- time -->", "<!-- /time -->"
STAGES = ("before", "during", "after")
ROLES = ("develop", "review", "approve", "pair")
STAMPS = {"_path", "last_modified", "last_modified_by", "created", "created_by"}  # the memory layer's, not ours
DIFF = 900  # a difference over 15 minutes from session evidence is shown at attestation
COLS = ["person", "role", "stage", "attended", "agent", "tokens", "model cost"]
USAGE = hk.USAGE


# ── numbers ─────────────────────────────────────────────────────────────────────────────────────────
def hm(s: int) -> str:
    return f"{s // 3600}:{s % 3600 // 60:02d}"


def secs(t: str) -> int:
    t = str(t).strip()
    if not t:
        return 0
    h, _, m = t.partition(":")
    return int(h or 0) * 3600 + int(m or 0) * 60


def ktok(n: int) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1_000_000 else f"{round(n / 1000)}k" if n >= 1000 else str(n)


def untok(t: str) -> int:
    t = str(t).strip().lower()
    mult = 1_000_000 if t.endswith("m") else 1000 if t.endswith("k") else 1
    try:
        return int(round(float(t.rstrip("mk") or 0) * mult))
    except ValueError:
        return 0


def cost(usage: dict, model: str | None, prices: dict) -> float | None:
    """Model cost from a turn's usage, at the profile's per-million-token prices; None when the model is not priced."""
    p = prices.get(model or "") if model else None
    if not p:
        return None
    return sum(usage.get(k, 0) * float(p.get(k.replace("_tokens", "").replace("_input", ""), 0)) for k in USAGE) / 1e6


# ── the block ───────────────────────────────────────────────────────────────────────────────────────
def parse(body: str) -> dict | None:
    m = re.search(re.escape(OPEN) + r"(.*?)" + re.escape(CLOSE), body or "", re.S)
    if not m:
        return None
    out = {"work_package": None, "refs": [], "since": None, "rows": []}
    for line in m.group(1).splitlines():
        line = line.strip()
        if line.startswith("work_package:"):
            out["work_package"] = line.split(":", 1)[1].strip() or None
        elif line.startswith("since:"):
            out["since"] = line.split(":", 1)[1].strip()[:10] or None
        elif line.startswith("refs:"):
            out["refs"] = [r.strip() for r in line.split(":", 1)[1].split(",") if r.strip()]
        elif line.startswith("|") and not set(line) <= set("|-: "):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) < 7 or cells[0] == "person":
                continue
            try:
                mc = float(cells[6]) if cells[6] not in ("", "-") else None
            except ValueError:
                mc = None
            out["rows"].append({"person": cells[0], "role": cells[1], "stage": cells[2], "attended": secs(cells[3]),
                                "agent": secs(cells[4]), "tokens": untok(cells[5]), "cost": mc})
    return out


def render(block: dict) -> str:
    rows = sorted(block["rows"], key=lambda r: (STAGES.index(r["stage"]) if r["stage"] in STAGES else 9, r["person"]))
    w = [max(len(c), *(len(_cell(r, i)) for r in rows)) if rows else len(c) for i, c in enumerate(COLS)]
    line = lambda cells: "| " + " | ".join(c.ljust(w[i]) for i, c in enumerate(cells)) + " |"  # noqa: E731
    out = [OPEN, f"work_package: {block.get('work_package') or ''}".rstrip(), f"refs: {', '.join(block.get('refs') or [])}".rstrip(),
           *([f"since: {block['since']}"] if block.get("since") else []),
           line(COLS), "|" + "|".join("-" * (x + 2) for x in w) + "|"]
    out += [line([_cell(r, i) for i in range(len(COLS))]) for r in rows]
    return "\n".join(out + [CLOSE])


def _cell(r: dict, i: int) -> str:
    return [r["person"], r["role"], r["stage"], hm(r["attended"]), hm(r["agent"]), ktok(r["tokens"]),
            "" if r.get("cost") is None else f"{r['cost']:.2f}"][i]


def put(body: str, block: dict) -> str:
    text = render(block)
    if OPEN in (body or ""):
        return re.sub(re.escape(OPEN) + r".*?" + re.escape(CLOSE), lambda _: text, body, count=1, flags=re.S)
    return (body or "").rstrip() + "\n\n" + text + "\n"


# ── one person's rows, from their own evidence ───────────────────────────────────────────────────────
def _days(frm: dt.datetime, to: dt.datetime):
    d = frm.date()
    while d <= to.date():
        yield d.isoformat()
        d += dt.timedelta(days=1)


def _clip(a, b, lo, hi):
    s, e = max(a, lo), min(b, hi)
    return (s, e) if e > s else None


def mine(project: str, branch: str, since: dt.datetime, until: dt.datetime, bounds: dict, prices: dict) -> dict:
    """{stage: {attended, agent, tokens, cost}} for the caller's sessions on this branch, from the hook log."""
    rows = [r for d in _days(since, until) for r in hk.rows(project, d) if r.get("branch") == branch]
    out = {"_first": min((r["start"][:10] for r in rows), default=None)}
    for st in STAGES:
        lo, hi = bounds[st]
        att = [c for r in rows if r["mode"] == "attended" for c in [_clip(cp._t(r["start"]), cp._t(r["end"]), lo, hi)] if c]
        ag = [c for r in rows if r["mode"] == "agent" for c in [_clip(cp._t(r["start"]), cp._t(r["end"]), lo, hi)] if c]
        out[st] = {"attended": tc.attended_seconds([(cp._iso(a), cp._iso(b)) for a, b in att]),
                   "agent": tc.attended_seconds([(cp._iso(a), cp._iso(b)) for a, b in ag], 0), "tokens": 0, "cost": None}
    # tokens and cost come from the Stop lines, each counted in the stage its turn's Stop fell in
    for d in _days(since, until):
        f = hk.log_dir(project) / f"{d}.ndjson"
        for raw in (f.read_text(encoding="utf-8").splitlines() if f.exists() else []):
            try:
                x = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if x.get("event") != "stop" or x.get("branch") != branch:
                continue
            t = cp._t(x["ts"])
            st = next((s for s in STAGES if bounds[s][0] <= t < bounds[s][1]), None)
            if not st:
                continue
            out[st]["tokens"] += int(x.get("tokens") or 0)
            c = cost(x.get("usage") or {}, x.get("model"), prices)
            if c is not None:
                out[st]["cost"] = (out[st]["cost"] or 0) + c
    return out


def write(project, person, branch, wp, refs, role, picked_up, first_commit, opened, until, extra, body, prices):
    far_past = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
    until = until or hk._now()
    t1 = first_commit or opened or until
    t2 = opened or until
    bounds = {"before": (picked_up or far_past, t1), "during": (t1, t2), "after": (t2, until)}
    since = picked_up or (until - dt.timedelta(days=60))
    got = mine(project, branch, since, until, bounds, prices)
    for st, s in extra.items():
        got[st]["attended"] += s
    block = parse(body) if body else None
    block = block or {"work_package": wp, "refs": refs or [], "rows": []}
    block["work_package"] = wp or block.get("work_package")
    block["refs"] = sorted(set(block.get("refs") or []) | set(refs or []))
    first = [d for d in (block.get("since"), got.pop("_first")) if d]
    block["since"] = min(first) if first else None  # the earliest session on the branch: the block's window
    stages = ("after",) if role in ("review", "approve") else STAGES
    block["rows"] = [r for r in block["rows"] if not (r["person"] == person and r["role"] == role)]
    for st in stages:
        g = got[st]
        if g["attended"] or g["agent"] or g["tokens"]:
            block["rows"].append({"person": person, "role": role, "stage": st, "attended": g["attended"],
                                  "agent": g["agent"], "tokens": g["tokens"],
                                  "cost": None if g["cost"] is None else round(g["cost"], 2)})
    return block


# ── on merge: the build event ───────────────────────────────────────────────────────────────────────
def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:30]


def build(ps: Path, pr: dict, today: str) -> dict:
    from draft import Allocator, _roles  # noqa: PLC0415 — the drafter's allocation rules, unchanged
    prof = tc.profile(ps)
    block = parse(pr.get("body") or "")
    merged = str(pr.get("merged_at") or "")
    if not merged:
        return {"write": [], "withdraw": [], "flags": [], "log": [], "why": "not merged"}
    day = merged[:10]
    eid = f"{day}-pr-{_slug(pr['repo'])}-{pr['number']}"
    pointer = f"gh:{pr['repo']}#{pr['number']}"
    alloc = Allocator(ps)
    wp = (block or {}).get("work_package")
    texts = [f"[{wp}]" if wp else "", pr.get("head") or "", pr.get("title") or ""]
    allocation, basis = alloc(texts, {"title": pr.get("title") or ""})
    refs = sorted(set((block or {}).get("refs") or []))
    for a in allocation:
        a["refs"] = sorted(set(a.get("refs") or []) | set(refs))
    roles = _roles(ps)
    parts, flags, log = [], [], []
    tokens, mcost, priced = 0, 0.0, False
    if block and block["rows"]:
        by: dict[str, dict] = {}
        for r in block["rows"]:
            p = by.setdefault(r["person"], {"attended": 0, "agent": 0, "stages": {}, "role": r["role"]})
            p["attended"] += r["attended"]
            p["agent"] += r["agent"]
            p["stages"][r["stage"]] = p["stages"].get(r["stage"], 0) + r["attended"]
            tokens += r["tokens"]
            if r.get("cost") is not None:
                mcost += r["cost"]; priced = True
        # the people's day drafts for this work package in the block's window carry the same session time: the block
        # carries it now. Unattested, their rows come off those drafts; already attested, the block's row is left out.
        since = block.get("since") or str(pr.get("created_at") or merged)[:10]
        overlap = _day_drafts(ps, wp, since, day, set(by), eid) if wp else {"strip": {}, "attested": {}}
        for person, ids in sorted(overlap["attested"].items()):
            by.pop(person, None)
            flags.append({"kind": "time_already_attested", "person": person, "pr": pointer, "events": ids,
                          "text": f"{person}'s time on {wp} in this PR is already attested from their day drafts "
                                  f"({', '.join(ids)}); the PR block's row is left out so it is not counted twice."})
        for person, p in sorted(by.items()):
            parts.append({"person": person, "role": roles.get(person) or p["role"], "seconds": p["attended"],
                          "mode": "attended", "attested": False, "pr_role": p["role"], "stages": p["stages"],
                          "drafted_on": today})
            if p["agent"]:
                parts.append({"person": person, "role": roles.get(person) or p["role"], "seconds": p["agent"],
                              "mode": "agent", "attested": False, "drafted_on": today})
        confidence = "evidenced" if basis == "evidenced" else "inferred"
    else:
        # no block: drafted from the record (the author, no hours: they come from the author's own evidence) and
        # flagged for the lead
        author = _person(ps, prof, pr.get("author"))
        if author:
            parts.append({"person": author, "role": roles.get(author), "seconds": 0, "needs_hours": True,
                          "mode": "attended", "attested": False, "drafted_on": today})
        confidence = "inferred"
        flags.append({"kind": "no_time_block", "pr": pointer, "text": f"{pr['repo']}#{pr['number']} was merged without "
                      f"a time block; its build event is drafted from the record for {author or 'nobody mapped'} to attest."})
        log.append({"event": "time.pr.no_block", "fields": {"pr": pointer}})
    data = {"id": eid, "title": f"PR {pr['repo']}#{pr['number']}: {pr.get('title') or ''}"[:160], "type": "build",
            "start": pr.get("created_at") or merged, "end": merged, "participants": parts, "allocation": allocation,
            "outputs": [pr.get("url") or pointer], "evidence": [pointer], "source": "harvested",
            "confidence": confidence, "status": "draft", "drafted_on": today, "pr": {"pointer": pointer, "block": bool(block), "branch": pr.get("head"),
                   "since": (block or {}).get("since") or str(pr.get("created_at") or merged)[:10]}}
    # tokens and cost are not kept on the event: each person's attestation posts their session usage to the one cost
    # store (costjoin.py, W-320), which the report and the Costing screen read
    old = tc.events(ps).get(eid)
    if old and (old.get("status") != "draft" or any(p.get("attested") for p in old.get("participants") or [])):
        return {"write": [], "withdraw": [], "flags": flags, "log": [], "kept": old["_path"]}
    if old:  # the 7-day clock keeps the day each item was first drafted (W-317)
        since = {(p.get("person"), p.get("mode")): p.get("drafted_on") for p in old.get("participants") or []}
        for p in data["participants"]:
            p["drafted_on"] = since.get((p["person"], p["mode"])) or today
        data["drafted_on"] = old.get("drafted_on") or today
        if {k: v for k, v in old.items() if k not in STAMPS} == data:
            return {"write": [], "withdraw": [], "flags": flags, "log": []}
    log.append({"event": "time.pr.merged", "fields": {"pr": pointer, "event": eid, "block": bool(block)}})
    writes, withdraw = [{"path": tc.event_path(eid), "data": data}], []
    for ev_id, who in sorted((overlap["strip"] if block and block["rows"] and wp else {}).items()):
        ev = tc.events(ps)[ev_id]
        left = [p for p in ev["participants"] if p.get("person") not in who]
        if any(not p.get("external") for p in left):
            writes.append({"path": ev["_path"], "data": {k: v for k, v in ev.items() if k != "_path"} | {"participants": left}})
        else:
            withdraw.append(ev["_path"])
    return {"write": writes, "withdraw": withdraw, "flags": flags, "log": log}


def _day_drafts(ps: Path, wp: str, since: str, until: str, people: set, own: str) -> dict:
    """Drafted day events for this work package in [since, until]: people whose rows are unattested (to strip) and
    people who already attested one (whose block row is left out)."""
    strip, attested = {}, {}
    for ev_id, ev in tc.events(ps).items():
        dr = ev.get("drafted") or {}
        keys = dr.get("keys") or [dr.get("key")]
        if ev_id == own or not any(str(k or "").startswith(f"wp:{wp}:") for k in keys):
            continue
        if not since <= str(ev.get("start", ""))[:10] <= until:
            continue
        for p in ev.get("participants") or []:
            if p.get("person") not in people:
                continue
            if p.get("attested"):
                attested.setdefault(p["person"], []).append(ev_id)
            elif not p.get("expired"):
                strip.setdefault(ev_id, set()).add(p["person"])
    for ev_id in list(strip):  # a person who attested anywhere in the window keeps every day draft as it is
        strip[ev_id] -= set(attested)
        if not strip[ev_id]:
            del strip[ev_id]
    return {"strip": strip, "attested": {k: sorted(set(v)) for k, v in attested.items()}}


def _person(ps: Path, prof: dict, login: str | None) -> str | None:
    """A PR author's login or email → the person: the time profile's people rows (person, github, email, emails), then
    people/<id>.yaml (github, email, emails, handles)."""
    if not login:
        return None
    want = str(login).casefold()
    def hit(rec):
        keys = [rec.get("person"), rec.get("id"), rec.get("github"), rec.get("email"), *(rec.get("emails") or [])]
        keys += [v for v in (rec.get("handles") or {}).values()] if isinstance(rec.get("handles"), dict) else []
        return any(str(k).casefold() == want for k in keys if k)
    for p in prof.get("people") or []:
        if hit(p):
            return p.get("person")
    for f in sorted((ps / "people").glob("*.yaml")):
        rec = tc.yload(f) or {}
        if hit(rec | {"id": rec.get("id") or f.stem}):
            pid = rec.get("id") or f.stem
            return pid if any(p.get("person") == pid for p in prof.get("people") or []) else None
    return None


def check(project: str, person: str, ev: dict, branch: str | None = None) -> list[dict]:
    """The person's rows on a PR build event against their own session evidence on the branch."""
    branch = branch or ev.get("branch") or (ev.get("pr") or {}).get("branch")
    if not branch:
        return [{"person": person, "text": "the event names no branch, so it cannot be checked against sessions"}]
    s, e = cp._t(ev["start"]), cp._t(ev.get("end") or ev["start"])
    rows = [r for d in _days(s - dt.timedelta(days=60), e) for r in hk.rows(project, d)
            if r.get("branch") == branch and r["mode"] == "attended" and cp._t(r["start"]) <= e]
    have = tc.attended_seconds([(r["start"], r["end"]) for r in rows])
    out = []
    for p in ev.get("participants") or []:
        if p.get("person") == person and p.get("mode") == "attended" and p.get("seconds") is not None:
            d = int(p["seconds"]) - have
            if abs(d) > DIFF:
                out.append({"person": person, "block": p["seconds"], "evidence": have, "difference": d,
                            "text": f"The PR block says {hm(int(p['seconds']))}; your sessions on {branch} show "
                                    f"{hm(have)} ({'+' if d > 0 else '-'}{hm(abs(d))}). Keep the block, use the "
                                    f"sessions, or set your own figure."})
    return out


def _when(s):
    return cp._t(s) if s else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    for k in ("project", "person", "branch"):
        w.add_argument(f"--{k}", required=True)
    w.add_argument("--work-package"); w.add_argument("--refs", default="")
    w.add_argument("--role", default="develop", choices=ROLES)
    for k in ("picked-up", "first-commit", "opened", "until"):
        w.add_argument(f"--{k}")
    w.add_argument("--extra", action="append", default=[], help="STAGE=H:MM of time outside a session")
    w.add_argument("--body"); w.add_argument("--prices", help="JSON {model: {input, output, cache_creation, cache_read}} per Mtok")
    p = sub.add_parser("parse"); p.add_argument("--body", required=True)
    b = sub.add_parser("build"); b.add_argument("ps"); b.add_argument("--pr", required=True); b.add_argument("--today")
    c = sub.add_parser("check"); c.add_argument("--project", required=True); c.add_argument("--person", required=True)
    c.add_argument("--event", required=True); c.add_argument("--branch")
    a = ap.parse_args(argv)
    if a.cmd == "write":
        extra = {}
        for x in a.extra:
            st, _, t = x.partition("=")
            if st not in STAGES:
                ap.error(f"--extra stage must be one of {', '.join(STAGES)}")
            extra[st] = extra.get(st, 0) + secs(t)
        body = Path(a.body).read_text(encoding="utf-8") if a.body else None
        prices = json.loads(Path(a.prices).read_text()) if a.prices else {}
        blk = write(a.project, a.person, a.branch, a.work_package, [r.strip() for r in a.refs.split(",") if r.strip()],
                    a.role, _when(a.picked_up), _when(a.first_commit), _when(a.opened), _when(a.until), extra, body, prices)
        print(put(body, blk) if body is not None else render(blk))
    elif a.cmd == "parse":
        print(json.dumps(parse(Path(a.body).read_text(encoding="utf-8")), indent=1))
    elif a.cmd == "build":
        pr = json.loads(Path(a.pr).read_text(encoding="utf-8"))
        print(json.dumps(build(Path(a.ps), pr, a.today or dt.date.today().isoformat()), indent=1, default=str))
    else:
        ev = tc.yload(Path(a.event)) or {}
        print(json.dumps(check(a.project, a.person, ev, a.branch), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
