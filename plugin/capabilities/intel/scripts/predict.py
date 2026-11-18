#!/usr/bin/env python3
"""predict — the deterministic half of intel-predict (docs/INTEL-THEMES-SPEC.md §5).

    python3 predict.py <facility> plan [--json]                                   → what is due, what is waiting, where there is room
    python3 predict.py <facility> make <draft.json> [--id INT-F-NNN]              → one forecast record (YAML), on stdout
    python3 predict.py <facility> resolve INT-F-NNN held|failed|void [--claim INT-C-NNN] [--reason …] --by <who> [--propose]
                                                                                  → the patch to write, as JSON
    python3 predict.py <facility> score [--json]                                  → how the forecasts have held, per maker
    python3 predict.py <facility> check [--json]                                  → validator check 25

A prediction (intel/predictions/INT-F-NNN.yaml) is a dated, falsifiable forecast about a player, reasoned from
cited claims and given one of a few probabilities. It exists so that judgment can be scored, not just evidence.

plan     Open forecasts whose settling page is not on the watch list (nothing will notice when it changes);
         forecasts past their due date and still open; forecasts with a proposed outcome waiting for a person; for
         each open forecast, the claims logged about its subject since it was made (what might settle it); and per
         player how many forecasts are open against the cap.
make     Refuses a forecast that cannot be scored: no due date or one already past, no settling observation, a
         probability outside the declared bands, no claim behind it, a subject that is us or is not an entity. A run
         may hold only so many open forecasts about one player; a person's own forecast is not capped.
resolve  Two steps on purpose. `--propose` (a run): records the outcome it believes and the claim that settles it; the
         forecast stays open. Without it (a person): confirms an outcome — theirs, whatever was proposed. Held and
         failed cite a claim logged after the forecast was made; void says why the question stopped making sense.
         It refuses a ruler that is a skill, and a forecast already resolved.
score    Over CONFIRMED outcomes only, per maker (the run's forecasts and a person's are never averaged together):
         the Brier score, and for each probability band how many held of how many were made. Below min_sample it
         gives the count and no score.

Reads only; the skill writes through project-state.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from intel_lib import Facility, to_date  # noqa: E402
from themes import ThemeError, active, next_id, not_a_person  # noqa: E402

import yaml  # noqa: E402

OUTCOMES = ["open", "held", "failed", "void"]
MAKERS = ["intel-predict", "manual"]
REQUIRED = ["id", "statement", "subject", "basis", "probability", "due", "settles_on", "made_by", "outcome", "created"]


class PredictError(ThemeError):
    pass


def settings(f: Facility):
    s = f.comp.get("predictions") or {}
    return {"bands": [float(b) for b in (s.get("bands") or [0.2, 0.4, 0.6, 0.8])], "max_open": int(s.get("max_open_per_entity", 3)), "min_sample": int(s.get("min_sample", 8))}


def made(f: Facility):
    """The forecasts that exist as of the facility's date."""
    return [p for _, p in sorted(f.predictions.items()) if (to_date(p.get("created")) or f.as_of) <= f.as_of]


def confirmed(p) -> bool:
    return p.get("outcome") in ("held", "failed") and not not_a_person((p.get("resolved") or {}).get("confirmed_by"))


def brief(f: Facility, p):
    r = p.get("resolved") or {}
    return {"id": p["id"], "statement": " ".join(str(p.get("statement") or "").split()), "subject": p.get("subject"), "subject_name": f.name(p.get("subject")), "theme": p.get("theme"),
            "probability": p.get("probability"), "due": str(p.get("due") or "")[:10], "settles_on": p.get("settles_on"), "made_by": p.get("made_by"), "created": str(p.get("created") or "")[:10],
            "outcome": p.get("outcome"), "proposed": r.get("proposed"), "claim": r.get("claim"), "confirmed_by": r.get("confirmed_by")}


def plan(f: Facility):
    s = settings(f)
    ps = made(f)
    open_ = [p for p in ps if p.get("outcome") == "open"]
    waiting = [p for p in open_ if (p.get("resolved") or {}).get("proposed")]
    overdue = [p for p in open_ if (to_date(p.get("due")) or f.as_of) < f.as_of and p not in waiting]
    since = []
    for p in open_:
        if p in waiting:
            continue
        born = to_date(p.get("created"))
        cs = [c for c in f.current_claims(p.get("subject")) if born and (to_date(c.get("created")) or born) > born and (to_date(c.get("created")) or f.as_of) <= f.as_of]
        if cs:
            since.append({**brief(f, p), "claims_since": [{"id": c["id"], "category": c.get("category"), "status": c.get("epistemic_status"), "statement": " ".join(str(c.get("statement") or "").split())}
                                                           for c in sorted(cs, key=lambda c: c["id"])]})
    per = defaultdict(int)
    for p in open_:
        if p.get("made_by") == "intel-predict":
            per[p.get("subject")] += 1
    watched = {str(src.get("ref") or "").rstrip("/") for src in (f.watch.get("sources") or []) if isinstance(src, dict) and src.get("status", "active") != "retired"}
    unwatched = [p for p in open_ if p.get("watch") and str(p["watch"]).rstrip("/") not in watched]
    players = [e for e, d in sorted(f.entities.items()) if d.get("type") != "self" and (e in f.in_scope() or per.get(e))]
    return {"as_of": f.as_of.isoformat(), "bands": s["bands"], "counts": {"made": len(ps), "open": len(open_), "overdue": len(overdue), "awaiting_confirmation": len(waiting), "unwatched": len(unwatched)},
            "unwatched": [{**brief(f, p), "watch": p.get("watch")} for p in unwatched],
            "overdue": [brief(f, p) for p in overdue], "awaiting_confirmation": [brief(f, p) for p in waiting], "may_be_settled": since,
            "room": [{"entity": e, "name": f.name(e), "open": per.get(e, 0), "max": s["max_open"], "room": max(0, s["max_open"] - per.get(e, 0))} for e in players]}


def make(f: Facility, draft: dict, pid=None):
    s = settings(f)
    text = " ".join(str(draft.get("statement") or "").split())
    if not text:
        raise PredictError("a forecast states what will be observably true, of whom, by when")
    subj = draft.get("subject")
    if subj not in f.entities:
        raise PredictError(f"subject {subj!r} is not an entity")
    if subj == f.self_id or (f.entities[subj] or {}).get("type") == "self":
        raise PredictError("a forecast is about a player, not about us — what we will do is a milestone")
    theme = draft.get("theme")
    if theme and theme not in active(f):
        raise PredictError(f"theme {theme} is not an active theme")
    basis = list(dict.fromkeys(draft.get("basis") or []))
    if not basis:
        raise PredictError("a forecast is reasoned from claims — cite at least one")
    for i in basis:
        if i not in f.claims:
            raise PredictError(f"basis {i} is not a claim")
        if not f.current(f.claims[i], f.as_of):
            raise PredictError(f"basis {i} was superseded by {f.superseded_by.get(i)}; cite the current claim")
    prob = draft.get("probability")
    if isinstance(prob, bool) or not isinstance(prob, (int, float)) or float(prob) not in s["bands"]:
        raise PredictError(f"probability {prob!r} is not one of the bands {s['bands']} — coarse on purpose, so calibration can be read")
    due = to_date(draft.get("due"))
    if due is None:
        raise PredictError("a forecast with no due date can never be scored")
    if due <= f.as_of:
        raise PredictError(f"due {due} is not in the future — that is a claim to check, not a forecast")
    settle = " ".join(str(draft.get("settles_on") or "").split())
    if not settle:
        raise PredictError("a forecast says what observation settles it, in words someone else could check")
    maker = draft.get("made_by") or "intel-predict"
    if maker not in MAKERS:
        raise PredictError(f"made_by {maker!r} is not one of {', '.join(MAKERS)}")
    author = str(draft.get("author") or "").strip() or None
    if maker == "manual" and not_a_person(author):
        raise PredictError("a person's own forecast names them in author")
    open_ = [p for p in made(f) if p.get("outcome") == "open"]
    if any(" ".join(str(p.get("statement") or "").split()).lower() == text.lower() for p in open_):
        raise PredictError("the same forecast is already open")
    mine = [p for p in open_ if p.get("subject") == subj and p.get("made_by") == "intel-predict"]
    if maker == "intel-predict" and len(mine) >= s["max_open"]:
        raise PredictError(f"{len(mine)} forecasts about {f.name(subj)} are already open (max {s['max_open']}) — resolve one first; more forecasts is not better judgment")
    pid = pid or next_id(f.predictions, "INT-F", (f.state.get("counters") or {}).get("prediction"))[0]
    return {"id": pid, "statement": text, "subject": subj, "theme": theme or None, "basis": basis, "probability": float(prob), "due": due.isoformat(), "settles_on": settle,
            "watch": (str(draft.get("watch")).strip() if draft.get("watch") else None), "made_by": maker, "author": author if maker == "manual" else None,
            "created": f.as_of.isoformat(), "outcome": "open", "resolved": None}


def resolve(f: Facility, pid, outcome, by, claim=None, reason=None, propose=False, at=None):
    p = f.predictions.get(pid)
    if p is None:
        raise PredictError(f"{pid} is not a forecast")
    if p.get("outcome") != "open":
        raise PredictError(f"{pid} is already {p.get('outcome')}")
    if outcome not in ("held", "failed", "void"):
        raise PredictError("an outcome is held, failed or void")
    by = str(by or "").strip()
    if not propose and not_a_person(by):
        raise PredictError("only a person confirms an outcome — a run proposes one (--propose); an unconfirmed outcome is never scored")
    if not by:
        raise PredictError("say who (--by)")
    reason = " ".join(str(reason or "").split()) or None
    prior = p.get("resolved") or {}
    claim = claim or (prior.get("claim") if not propose and prior.get("proposed") == outcome else None)
    if outcome == "void":
        if not reason:
            raise PredictError("void says why the question stopped making sense")
        claim = None
    else:
        if not claim:
            raise PredictError(f"{outcome} cites the claim that shows it — for a forecast that did not come true, the claim recording that we looked and it was not there")
        c = f.claims.get(claim)
        if c is None:
            raise PredictError(f"{claim} is not a claim")
        born = to_date(p.get("created"))
        if born and (to_date(c.get("created")) or born) <= born:
            raise PredictError(f"{claim} was logged on or before the day the forecast was made — what settles a forecast comes after it")
        if outcome == "failed" and (to_date(p.get("due")) or f.as_of) >= f.as_of and not reason:
            raise PredictError(f"{pid} is not due until {p.get('due')} — to fail it early, say why it can no longer come true")
    at = at or f.as_of.isoformat()
    if propose:
        res = {"proposed": outcome, "claim": claim, "reason": reason, "proposed_by": by, "proposed_at": at, "confirmed_by": None, "confirmed_at": None}
        patch = {"resolved": res, "last_modified": at}
    else:
        res = {"proposed": prior.get("proposed"), "claim": claim, "reason": reason or prior.get("reason"), "proposed_by": prior.get("proposed_by"), "proposed_at": prior.get("proposed_at"),
               "confirmed_by": by, "confirmed_at": at}
        patch = {"outcome": outcome, "resolved": res, "last_modified": at}
    return {"path": f"intel/predictions/{pid}.yaml", "patch": patch,
            "event": {"event": "intel.prediction.resolved", "payload": {"id": pid, "stage": "proposed" if propose else "confirmed", "outcome": outcome, "claim": claim, "by": by}}}


def score(f: Facility):
    s = settings(f)
    ps = made(f)
    makers = {}
    for m in MAKERS:
        mine = [p for p in ps if p.get("made_by") == m]
        done = [p for p in mine if confirmed(p)]
        bands = []
        for b in s["bands"]:
            at = [p for p in done if float(p.get("probability") or 0) == b]
            bands.append({"band": b, "made": len(at), "held": sum(1 for p in at if p.get("outcome") == "held")})
        enough = len(done) >= s["min_sample"]
        brier = round(sum((float(p.get("probability") or 0) - (1.0 if p.get("outcome") == "held" else 0.0)) ** 2 for p in done) / len(done), 3) if done and enough else None
        lines = [f"of {b['made']} forecast(s) made at {b['band']}, {b['held']} held" for b in bands if b["made"]]
        makers[m] = {"made": len(mine), "confirmed": len(done), "held": sum(1 for p in done if p.get("outcome") == "held"), "open": sum(1 for p in mine if p.get("outcome") == "open"),
                     "void": sum(1 for p in mine if p.get("outcome") == "void"), "enough": enough, "brier": brier, "bands": bands,
                     "text": ("; ".join(lines) if enough else f"{len(done)} confirmed outcome(s) — fewer than {s['min_sample']}, so no score yet") if mine else "no forecast made"}
    return {"as_of": f.as_of.isoformat(), "min_sample": s["min_sample"], "makers": makers,
            "unconfirmed": sorted(p["id"] for p in ps if p.get("outcome") == "open" and (p.get("resolved") or {}).get("proposed"))}


def check(f: Facility):
    s = settings(f)
    problems = []
    for i, p in sorted(f.predictions.items()):
        rel = p.get("_path") or i
        for k in REQUIRED:
            if p.get(k) in (None, "", []):
                problems.append(f"{rel}: {k} is required")
        if p.get("subject") not in f.entities:
            problems.append(f"{rel}: subject {p.get('subject')!r} is not an entity")
        if p.get("theme") and p["theme"] not in f.themes:
            problems.append(f"{rel}: theme {p['theme']} is not a theme")
        for c in p.get("basis") or []:
            if c not in f.claims:
                problems.append(f"{rel}: basis {c} is not a claim")
        prob = p.get("probability")
        if isinstance(prob, bool) or not isinstance(prob, (int, float)) or float(prob) not in s["bands"]:
            problems.append(f"{rel}: probability {prob!r} is not one of the bands {s['bands']}")
        if to_date(p.get("due")) is None:
            problems.append(f"{rel}: no due date — it can never be scored")
        if p.get("made_by") not in MAKERS:
            problems.append(f"{rel}: made_by {p.get('made_by')!r} is not one of {', '.join(MAKERS)}")
        if p.get("made_by") == "manual" and not_a_person(p.get("author")):
            problems.append(f"{rel}: a manual forecast names its author")
        out, r = p.get("outcome"), p.get("resolved") or {}
        if out not in OUTCOMES:
            problems.append(f"{rel}: outcome {out!r} is not one of {', '.join(OUTCOMES)}")
        elif out != "open":
            if not_a_person(r.get("confirmed_by")):
                problems.append(f"{rel}: {out} with no person behind it — a run proposes an outcome, a person confirms it")
            if out in ("held", "failed") and r.get("claim") not in f.claims:
                problems.append(f"{rel}: {out} cites no claim on file")
            if out == "void" and not r.get("reason"):
                problems.append(f"{rel}: void with no reason")
        elif r.get("confirmed_by"):
            problems.append(f"{rel}: confirmed but still open")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("facility")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "score", "check"):
        p = sub.add_parser(name); p.add_argument("--json", action="store_true"); p.add_argument("--as-of")
    p = sub.add_parser("make"); p.add_argument("draft"); p.add_argument("--id"); p.add_argument("--as-of")
    p = sub.add_parser("resolve"); p.add_argument("id"); p.add_argument("outcome"); p.add_argument("--claim"); p.add_argument("--reason"); p.add_argument("--by", required=True)
    p.add_argument("--propose", action="store_true"); p.add_argument("--at"); p.add_argument("--as-of")
    a = ap.parse_args(argv)
    f = Facility(a.facility, getattr(a, "as_of", None))
    try:
        if a.cmd == "plan":
            out = plan(f)
            if a.json:
                print(json.dumps(out, indent=2, default=str))
            else:
                c = out["counts"]
                print(f"{c['made']} forecast(s) · {c['open']} open · {c['overdue']} past due · {c['awaiting_confirmation']} waiting for a person")
                for x in out["overdue"]:
                    print(f"  past due {x['due']} · {x['id']} · {x['subject_name']}: {x['statement'][:90]}")
                for x in out["awaiting_confirmation"]:
                    print(f"  proposed {x['proposed']} [{x['claim']}] · {x['id']} · {x['statement'][:80]}")
                for x in out["may_be_settled"]:
                    print(f"  {x['id']} · claims since: {', '.join(c['id'] for c in x['claims_since'])}")
            return 0
        if a.cmd == "make":
            sys.stdout.write(yaml.safe_dump(make(f, json.loads(Path(a.draft).read_text(encoding="utf-8")), a.id), sort_keys=False, allow_unicode=True, width=1000))
            return 0
        if a.cmd == "resolve":
            print(json.dumps(resolve(f, a.id, a.outcome, a.by, a.claim, a.reason, a.propose, a.at), indent=2, default=str, ensure_ascii=False))
            return 0
        if a.cmd == "score":
            out = score(f)
            if a.json:
                print(json.dumps(out, indent=2, default=str))
            else:
                for m, v in out["makers"].items():
                    print(f"{m}: {v['made']} made · {v['confirmed']} confirmed · {v['open']} open" + (f" · Brier {v['brier']}" if v["brier"] is not None else "") + f" — {v['text']}")
                if out["unconfirmed"]:
                    print(f"  not scored until a person confirms: {', '.join(out['unconfirmed'])}")
            return 0
    except ThemeError as e:
        print(f"predict: refused — {e}", file=sys.stderr)
        return 1
    problems = check(f)
    if a.json:
        print(json.dumps({"predictions": len(f.predictions), "problems": problems}, indent=2))
    else:
        print(f"{len(f.predictions)} forecast(s) checked, {len(problems)} problem(s)")
        for x in problems:
            print(f"  {x}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
