#!/usr/bin/env python3
"""costjoin — the tokens and model cost of the agent runs inside an event (docs/TIMEKEEPING-SPEC.md §6; T-D3, T-D13;
W-320).

There is one cost store: the project's logs/costs.ndjson, which the Costing screen (view_costs) already reads. Session
usage becomes a source there (`source: session`); the time capability keeps no cost of its own.

    python3 costjoin.py rows --project ORG/P --person P --event FILE [--metered] [--prices FILE] [--have FILE]
        On the person's own machine, at attestation: their session usage inside the event, joined by session id (the
        event's `cc:` evidence, or for a PR event the sessions on its branch) and time (a turn's Stop inside the
        event's window). One cost line per session, in the cost ledger's shape. Lines whose id is already in --have
        (the current costs.ndjson) are left out, so a re-run appends nothing twice.
    python3 costjoin.py event <project-state> --id EVENT
        What an event's runs cost: tokens and, only where the key is metered, cost; read from logs/costs.ndjson.

A line carries the event id, the person, the model and token counts; never the session id (a hash of it), a prompt
or a folder. Cost is computed only when the key is metered for this person on this project (the profile's
`materials.metered`, or the person's own `metered_key: true`) and the model is priced. On a key not metered the line
says `metered: false` and the Costing screen counts it as unmetered; on a metered key with an unpriced model it carries
no cost and no `metered: false`, so the screen counts it as not recorded.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cp  # noqa: E402
import hook as hk  # noqa: E402
import timecore as tc  # noqa: E402
from prblock import cost as price  # noqa: E402

FIELDS = {"input_tokens": "input", "output_tokens": "output", "cache_creation_input_tokens": "cache_creation",
          "cache_read_input_tokens": "cache_read"}


def metered_for(prof: dict, person: str) -> bool:
    if (prof.get("materials") or {}).get("metered"):
        return True
    return any(p.get("person") == person and p.get("metered_key") for p in prof.get("people") or [])


def _window(ev: dict) -> tuple[dt.datetime, dt.datetime]:
    pr = ev.get("pr") or {}
    lo = pr.get("since") or ev["start"]
    lo = cp._t(lo if "T" in str(lo) else f"{lo}T00:00:00Z")
    return lo, cp._t(ev.get("end") or ev["start"])


def rows(project: str, person: str, ev: dict, metered: bool, prices: dict, have: set[str]) -> list[dict]:
    sessions = {str(p)[3:] for p in ev.get("evidence") or [] if str(p).startswith("cc:")}
    branch = (ev.get("pr") or {}).get("branch")
    lo, hi = _window(ev)
    per: dict[str, dict] = {}
    d = lo.date()
    while d <= hi.date():
        f = hk.log_dir(project) / f"{d.isoformat()}.ndjson"
        for raw in (f.read_text(encoding="utf-8").splitlines() if f.exists() else []):
            try:
                x = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if x.get("event") != "stop" or x.get("person") not in (None, person):
                continue
            if not (x.get("session") in sessions or (branch and x.get("branch") == branch)):
                continue
            if not lo <= cp._t(x["ts"]) <= hi:
                continue
            # one line per session and work package: a session that moved between tasks is split where it moved
            s = per.setdefault((x["session"], x.get("task")), {"usage": {}, "model": None, "ts": x["ts"], "cost": 0.0,
                                                                "priced": True})
            for k, v in (x.get("usage") or {}).items():
                s["usage"][k] = s["usage"].get(k, 0) + int(v or 0)
            s["model"] = x.get("model") or s["model"]
            s["ts"] = max(s["ts"], x["ts"])
            c = price(x.get("usage") or {}, x.get("model"), prices)
            if c is None:
                s["priced"] = False
            else:
                s["cost"] += c
        d += dt.timedelta(days=1)
    out = []
    for (sid, task), s in sorted(per.items(), key=lambda kv: (str(kv[0][0]), kv[0][1] or "")):
        if not any(s["usage"].values()):
            continue  # a session that used no tokens has nothing to record
        rid = f"time:{ev['id']}:{person}:{hashlib.sha256(str(sid).encode()).hexdigest()[:10]}" + (f":{task}" if task else "")
        if rid in have:
            continue
        line = {"id": rid, "ts": s["ts"], "source": "session", "generator": "time", "label": ev.get("title") or ev["id"],
                "model": s["model"] or "default", "status": "done", "event": ev["id"], "person": person,
                **({"work_package": task} if task else {}),
                **{FIELDS[k]: v for k, v in s["usage"].items() if k in FIELDS}}
        line["total_tokens"] = sum(s["usage"].get(k, 0) for k in FIELDS)
        if metered and s["priced"]:
            line["cost_usd"] = round(s["cost"], 6)
        elif not metered:
            line["metered"] = False
        # metered but the model has no price: no cost_usd and no `metered: false`, so the Costing screen counts the
        # run as not recorded, and the gap is seen instead of hidden as unmetered
        out.append(line)
    return out


def costs(ps: Path) -> list[dict]:
    f = ps / "logs" / "costs.ndjson"
    out = []
    for raw in (f.read_text(encoding="utf-8").splitlines() if f.exists() else []):
        try:
            out.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return out


def event(ps: Path, eid: str, lines: list[dict] | None = None) -> dict:
    """An event's agent runs from the one cost store: tokens always, cost only from metered lines."""
    seen, tokens, cost, metered = set(), 0, 0.0, False
    for x in lines if lines is not None else costs(ps):
        if x.get("source") != "session" or x.get("event") != eid or x.get("id") in seen:
            continue
        seen.add(x.get("id"))
        tokens += int(x.get("total_tokens") or 0)
        if x.get("cost_usd") is not None and x.get("metered") is not False:
            cost += float(x["cost_usd"]); metered = True
    return {"event": eid, "runs": len(seen), "tokens": tokens, "metered": metered,
            "cost": round(cost, 2) if metered else None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("rows")
    for k in ("project", "person", "event"):
        r.add_argument(f"--{k}", required=True)
    r.add_argument("--metered", action="store_true"); r.add_argument("--prices"); r.add_argument("--have")
    e = sub.add_parser("event"); e.add_argument("ps"); e.add_argument("--id", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "rows":
        ev = tc.yload(Path(a.event)) or {}
        prices = json.loads(Path(a.prices).read_text()) if a.prices else {}
        have = {json.loads(l).get("id") for l in Path(a.have).read_text(encoding="utf-8").splitlines() if l.strip()} if a.have else set()
        print(json.dumps(rows(a.project, a.person, ev, a.metered, prices, have), indent=1))
    else:
        print(json.dumps(event(Path(a.ps), a.id), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
