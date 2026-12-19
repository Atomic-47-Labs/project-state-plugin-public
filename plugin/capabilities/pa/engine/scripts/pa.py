#!/usr/bin/env python3
"""atomic-pa command line.

  Setup
    pa.py init --profile FILE [--force]       create the PA state folder and install a profile
    pa.py status                              what is there and what is waiting
    pa.py validate                            check profile, work orders, patterns, learner record

  The daily run (the session fetches into the intake folder first; see skills/pa-orchestrator)
    pa.py intake-dir [--date D]
    pa.py run [--date D] [--keep-raw]         intake → look ahead → housekeeping → lesson → brief

  Prepared work and your decisions
    pa.py wo add --lane L --kind K --title T --why JSON [--needed-by D] [--context C]
                 [--artifact JSON] [--unknown TEXT ...] [--source REF]
    pa.py wo list [--state S ...]
    pa.py wo attach WO-ID --artifact JSON [--unknown TEXT ...]   where the draft landed; now presented
    pa.py verdict WO-ID approved|edited|dismissed [--summary TEXT] [--seconds N] [--not-sent]

  The front door (skills/pa-ask)
    pa.py ask --title T --lane L --kind K [--words TEXT] [--needed-by D] [--project ORG/PROJECT --repo OWNER/NAME]
                                              a request made in conversation becomes a work order
    pa.py running                             decisions, what came back, what is under way, drafts to review

  Development work, through cc4ps (skills/pa-dev). The PA reads the workload's files; it never writes them.
    pa.py workloads repos                     the repositories in the profile, and where each keeps its workloads
    pa.py workloads brief WO-ID               before dispatch: the repository, and the flight length your profile sets
    pa.py workloads link WO-ID --workload-id W-NN-slug    after dispatch: tie the work order to its workload
    pa.py workloads flight WO-ID [--record asked|cleared|refused]   whether to ask cc4ps for a flight; what came of it
    pa.py workloads refresh                   read every open workload's spec, claim and report; the state follows
    pa.py wo move WO-ID --lane L --kind K     triage said it is not development work
    pa.py wo close WO-ID --reason TEXT        triage said it is too small to hand over

  Watching (what is addressed to you in Slack and in repositories; a watch is a routine with trigger type watch)
    pa.py watch sources                       which sources the tick must fetch, what kinds, since when, and where to save it
    pa.py watch list                          what your watches raised and you have not cleared
    pa.py watch seen ID ... | --all           you have dealt with it; it leaves My day

  Decisions (questions only you can answer; your PA recommends and never answers)
    pa.py decision file --question Q --option A --option B [--recommend A --why TEXT] [--work-order WO-ID]
                        --source reconcile|watch|routine|request|run      parks the work order it is about
    pa.py decision answer D-ID "OPTION" [--note TEXT]    what the owner said, word for word one of the options
    pa.py decision withdraw D-ID --reason TEXT
    pa.py decision list [--all]

  Work that runs somewhere else
    pa.py wo add --lane dev ... --project ORG/PROJECT --repo OWNER/NAME   development work, for cc4ps
    pa.py wo start WO-ID --where helper|session|schedule|loop [--stop-when TEXT] [--budget USD]
    pa.py wo wait WO-ID --on DECISION | --resume      park it on a decision the owner has to make
    pa.py wo report WO-ID --result REF [--failed]     it came back; REF is a branch, file or report path
    pa.py wo workload WO-ID [--status S] [--workload-id W] [--mailbox DIR] [--flight F] [--result REF] [--on DECISION]
                                              copy what the cc4ps workload's files say; the state follows

  Learning
    pa.py learn board
    pa.py learn promote KEY --to RUNG
    pa.py learn hold KEY [--never]
    pa.py learn import-workstate [--from DIR]

  Lessons
    pa.py lesson status
    pa.py lesson mute ID_OR_TRACK | unmute ID_OR_TRACK
    pa.py lesson set level|surface|pace VALUE

  Routines (the proactive part)
    pa.py routine templates                   routines you can switch on
    pa.py routine add --template ID | --file F
    pa.py routine list
    pa.py routine on|off ID
    pa.py routine done ID --item REF --outcome prepared|applied|nothing-to-do|skipped|failed [--wo WO-ID] [--note T] [--cost USD]
    pa.py tick [--now ISO]                    which routines are due now; claims and prints them

  Cloud (the person's private project in Project State)
    pa.py sync-plan [--all]                   the files changed since the last upload, with their cloud paths
    pa.py sync-mark PATH ...                  record that these were uploaded
    pa.py restore-plan [STATE_OR_LISTING.json]  is there a working copy, and which project files to fetch into it
    pa.py restore --from DIR                  write the working copy from fetched files laid out at their project paths

  Weekly flight log
    pa.py weekly check DATA.json
    pa.py weekly render DATA.json             writes weekly/<week>.html and latest.html
    pa.py weekly carry PREV.json [--done TITLE ...]   prints next week's starting data

  Requests from the Console ("Do it")
    pa.py requests FILE.json ...               turn each request into a work order, prepared at this run

  Pages (a new page each week beside the earlier ones; one index lists them all)
    pa.py pages add --kind weekly|themes|my-day|other --url URL --title T [--week 2026-W46] [--by pa|you]
    pa.py pages for-week --kind weekly --week 2026-W46   this week's page, if already published (rerun: update it)
    pa.py pages list
    pa.py pages render                         writes pages.html, the index

  Personal themes (private: never in the flight log)
    pa.py themes measure [--week 2026-W46]    the week's footprints, measured against last week (no model)
    pa.py themes check THEMES.json            grounding, and agreement with the measurement
    pa.py themes save THEMES.json             writes themes/<week>.json
    pa.py themes show                         the latest themes, as the pages show them
    pa.py themes render                       writes themes/<week>.html and latest.html (save does this too)

Set PA_STATE_DIR to use a folder other than ~/pa-state.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

import yaml  # noqa: E402

import brief  # noqa: E402
import decisions as dec  # noqa: E402
import ledger  # noqa: E402
import mirror  # noqa: E402
import page  # noqa: E402
import pages as pagereg  # noqa: E402
import routines as rts  # noqa: E402
import rank  # noqa: E402
import signals as sig  # noqa: E402
import ta  # noqa: E402
import themes  # noqa: E402
import watch  # noqa: E402
import weekly  # noqa: E402
import workloads as wls  # noqa: E402
import workorders as wos  # noqa: E402
from pa_lib import (Lock, atomic_write_json, atomic_write_text, load_profile, local_today, log_run,  # noqa: E402
                    now_iso, pa_state_dir, parse_date, read_json, require_facility, short_hash)

DIRS = mirror.DIRS
REQUIRED_PROFILE = [("person", "id"), ("person", "email"), ("person", "timezone")]


def fail(msg: str) -> None:
    sys.exit(msg)


# ─── Validation ───────────────────────────────────────────────────────────────

def validate_profile(p: dict) -> list[str]:
    errs = []
    for a, b in REQUIRED_PROFILE:
        v = (p.get(a) or {}).get(b)
        if not v or v == "REQUIRED":
            errs.append(f"profile is missing {a}.{b}")
    for proj in (p.get("scope") or {}).get("projects") or []:
        if "/" not in str(proj.get("id", "")):
            errs.append(f"project id must be org/project: {proj.get('id')!r}")
        if proj.get("stance") not in ("owner", "sponsor", "contributor", "watcher"):
            errs.append(f"unknown stance {proj.get('stance')!r} on {proj.get('id')}")
    if p.get("tier") not in ("A", "B", "C"):
        errs.append("tier must be A, B or C")
    errs.extend(wls.check_profile(p))
    return errs


def validate_all(root: Path) -> list[str]:
    errs = [f"profile: {e}" for e in validate_profile(load_profile(root))]
    for wo in wos.all_orders(root):
        wid = wo.get("id", "?")
        if wo.get("lane") not in wos.LANES:
            errs.append(f"{wid}: unknown lane {wo.get('lane')!r}")
        if wo.get("state") not in wos.STATES:
            errs.append(f"{wid}: unknown state {wo.get('state')!r}")
        if not wo.get("why"):
            errs.append(f"{wid}: no why link")
        if wo.get("verdict") and not wo.get("verdict_at"):
            errs.append(f"{wid}: verdict without verdict_at")
        if wo.get("state") == "shipped" and wo.get("verdict") not in ("approved", "edited"):
            errs.append(f"{wid}: shipped without approval")
        errs.extend(f"{wid}: {e}" for e in wos.check(wo))
        if wo.get("state") == "waiting" and wo.get("waiting_on") and not dec.names(root, wo["waiting_on"], wid):
            errs.append(f"{wid}: waiting on {wo['waiting_on']}, which is not an open decision about it")
    for d in dec.all_decisions(root):
        errs.extend(f"{d.get('id', '?')}: {e}" for e in dec.check(d))
    for pat in ledger.all_patterns(root):
        k = pat.get("key", "?")
        if pat.get("rung") not in ledger.RUNGS + ["retired"]:
            errs.append(f"{k}: unknown rung {pat.get('rung')!r}")
        if ledger.CLASS_CEILING.get(pat.get("class")) is None:
            errs.append(f"{k}: unknown class {pat.get('class')!r}")
        else:
            ceiling = ledger.ceiling_of(k, pat["class"])
            if pat.get("rung") in ledger.RUNGS and ledger.RUNGS.index(pat["rung"]) > ledger.RUNGS.index(ceiling):
                errs.append(f"{k}: {pat['class']} task is past {ceiling}")
        if pat.get("rung") in ("supervised", "scheduled", "automatic") and not (pat.get("promoted") or {}).get("by"):
            errs.append(f"{k}: at {pat['rung']} without a recorded yes")
    for r in rts.all_routines(root):
        for e in rts.check(r):
            errs.append(f"routine {r.get('id', '?')}: {e}")
    cat = ta.catalog()
    learner_p = root / "learner.yaml"
    if learner_p.exists():
        learner = yaml.safe_load(learner_p.read_text()) or {}
        for lid, rec in (learner.get("lessons") or {}).items():
            if lid not in cat:
                errs.append(f"learner: unknown lesson {lid}")
            if (rec or {}).get("state") not in ("new", "shown", "practised", "learned"):
                errs.append(f"learner: {lid} has unknown state")
    for f in list((root / "signals").glob("20*.json")):   # dated signals only, not the ledger header
        blob = f.read_text()
        for bad in ('"body"', '"description"', '"raw"', '"attendee_emails"'):
            if bad in blob:
                errs.append(f"{f.name}: stores {bad.strip(chr(34))}, which the PA must not keep")
    return errs


# ─── Commands ─────────────────────────────────────────────────────────────────

def run_date(args, profile: dict) -> dt.date:
    if getattr(args, "date", None):
        d = parse_date(args.date)
        if d is None:
            fail(f"bad --date {args.date!r}; use YYYY-MM-DD")
        return d
    return local_today((profile.get("person") or {}).get("timezone"))


def cmd_init(args) -> None:
    root = pa_state_dir()
    src = Path(args.profile)
    profile = yaml.safe_load(src.read_text()) or {}
    errs = validate_profile(profile)
    if errs:
        fail("profile not valid:\n  " + "\n  ".join(errs))
    target = root / "profile.yaml"
    if target.exists() and not args.force:
        fail(f"{target} exists; pass --force to replace it")
    for d in DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, src.read_text())
    if not (root / "state.json").exists():
        atomic_write_json(root / "state.json", {"schema_version": 1, "counters": {"work_order": 0}, "last_run": None, "last_weekly": None})
    print(f"pa-state ready at {root} for {profile['person']['id']}")


def cmd_status(args) -> None:
    root = require_facility()
    profile = load_profile(root)
    st = read_json(root / "state.json", {})
    s = wos.summary(root)
    b = ledger.board(root)
    print(json.dumps({
        "root": str(root), "person": profile["person"]["id"], "tier": profile.get("tier"),
        "projects": len((profile.get("scope") or {}).get("projects") or []),
        "last_run": st.get("last_run"), "last_weekly": st.get("last_weekly"),
        "work_orders": {k: len(v) for k, v in s.items()},
        "patterns": {k: len(v) for k, v in b.items() if v},
        "problems": validate_all(root),
    }, indent=2))


def cmd_validate(args) -> None:
    errs = validate_all(require_facility())
    print("valid" if not errs else "\n".join(errs))
    sys.exit(1 if errs else 0)


def cmd_intake_dir(args) -> None:
    root = require_facility()
    d = root / "intake" / run_date(args, load_profile(root)).isoformat()
    d.mkdir(parents=True, exist_ok=True)
    print(d)


def cmd_run(args) -> None:
    root = require_facility()
    profile = load_profile(root)
    errs = validate_profile(profile)
    if errs:
        fail("profile not valid:\n  " + "\n  ".join(errs))
    for d in DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    today = run_date(args, profile)
    day = today.isoformat()
    tz = profile["person"]["timezone"]
    domains = profile.get("org_domains") or [profile["person"]["email"].split("@", 1)[1]]
    intake = root / "intake" / day

    with Lock(root, "run", actor="pa.py run"):
        log_run(root, day, "run.start", person=profile["person"]["id"])
        if intake.exists() and any(intake.glob("*.json")):
            signals, report = sig.ingest_dir(intake, today, tz, domains)
            atomic_write_json(root / "signals" / f"{day}.json", {"date": day, "generated": now_iso(), "report": report, "signals": signals})
            log_run(root, day, "intake", files=len(report), signals=len(signals), errors=[r["file"] for r in report if r.get("error")])
            if not args.keep_raw:
                shutil.rmtree(intake)
        else:
            saved = root / "signals" / f"{day}.json"
            if not saved.exists():
                fail(f"nothing to work from: no intake files in {intake} and no saved signals for {day}")
            data = json.loads(saved.read_text())
            signals, report = data["signals"], data["report"]
            log_run(root, day, "intake.reused", signals=len(signals))

        expired = wos.expire_due(root, today)
        for wo in expired:
            ledger.record(root, wo["pattern"], "expired", cls=wo["class"], description=wo["title"])
        log_run(root, day, "work-orders.expired", n=len(expired))

        horizon = rank.lookahead(signals, profile, today)
        atomic_write_json(root / "horizon" / f"{day}.json", horizon)
        log_run(root, day, "lookahead", candidates=len(horizon["candidates"]), questions=len(horizon["questions"]), info=len(horizon["info"]))

        proposals = rank.hygiene(signals, profile, today)
        atomic_write_json(root / "housekeeping" / f"{day}.json", {"date": day, "proposals": proposals})
        log_run(root, day, "housekeeping", proposals=len(proposals))

        lesson, learner = ta.choose(root, profile, signals, horizon, today)
        ta.save_learner(root, learner)
        log_run(root, day, "lesson", lesson=(lesson or {}).get("id"))

        sections = brief.sections(horizon, proposals, profile, report)
        run_time = dt.datetime.now().strftime("%H:%M")
        view = page.build_view(today=today, profile=profile, signals=signals, horizon=horizon, proposals=proposals,
                               intake_report=report, run_time=run_time, review=wos.summary(root),
                               patterns=ledger.board(root), lesson=lesson,
                               routines=rts.all_routines(root), routine_summaries=rts.summary(root),
                               open_decisions=dec.open_decisions(root), watch_hits=watch.raised(root))
        view["themes"] = _week_themes(root, today)
        generated = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        html_page = page.to_html(view, generated)
        atomic_write_text(root / "briefs" / f"{day}.md", brief.to_markdown(sections, profile))
        atomic_write_text(root / "briefs" / f"{day}.html", html_page)
        atomic_write_text(root / "briefs" / "latest.html", html_page)
        atomic_write_json(root / "briefs" / "latest.json", json.loads(json.dumps(view, default=str)))
        st = read_json(root / "state.json", {}) or {}
        st["last_run"] = now_iso()
        atomic_write_json(root / "state.json", st)
        log_run(root, day, "brief", path=str(root / "briefs" / f"{day}.html"))
        log_run(root, day, "run.end")
        import stats as pastats
        pastats.write_run_summary(root)
    print(root / "briefs" / f"{day}.html")


def cmd_wo(args) -> None:
    root = require_facility()
    profile = load_profile(root)
    if args.wo_cmd == "list":
        for wo in wos.all_orders(root, args.state or None):
            print(f"{wo['id']}  {wo['state']:<10} {wo['lane']:<10} {wo['title']}")
        return
    if args.wo_cmd in ("start", "report", "wait", "workload", "move", "close"):
        event = None
        try:
            if args.wo_cmd == "move":
                wo = wos.move(root, args.id, args.lane, args.kind)
            elif args.wo_cmd == "close":
                wo = wos.close(root, args.id, args.reason)
            elif args.wo_cmd == "start":
                wo = wos.start(root, args.id, args.where, stop_when=args.stop_when, budget_usd=args.budget)
            elif args.wo_cmd == "report":
                wo = wos.report(root, args.id, args.result, failed=args.failed)
            elif args.wo_cmd == "wait":
                wo = wos.wait(root, args.id, None if args.resume else args.on)
            else:
                wo, event = wos.workload_update(root, args.id, status=args.status, workload_id=args.workload_id,
                                                mailbox=args.mailbox, flight=args.flight, result=args.result, waiting_on=args.on)
        except (KeyError, ValueError) as e:
            fail(str(e.args[0]) if e.args else str(e))
        out = {"id": wo["id"], "state": wo["state"], "run": wo.get("run"), "workload": wo.get("workload"),
               "waiting_on": wo.get("waiting_on")}
        _refresh_running(root)
        if event:   # the session appends it to the private project's activity log (schema/events.yaml)
            out["event"] = {"event": event, "work_order": wo["id"], "workload": wo["workload"].get("id"),
                            "project": wo["workload"].get("project")}
        print(json.dumps(out, indent=2))
        return
    if args.wo_cmd == "attach":
        try:
            wo = wos.attach(root, args.id, json.loads(args.artifact), args.unknown)
        except (KeyError, ValueError, json.JSONDecodeError) as e:
            fail(str(e))
        print(f"{wo['id']} presented")
        return
    try:
        why = json.loads(args.why)
        artifact = json.loads(args.artifact) if args.artifact else None
    except json.JSONDecodeError as e:
        fail(f"--why and --artifact take JSON: {e}")
    if isinstance(why, dict):
        why = [why]
    workload = {"project": args.project, "repo": args.repo} if (args.project or args.repo) else None
    try:
        wo = wos.create(root, lane=args.lane, kind=args.kind, title=args.title, why=why,
                        person=profile["person"]["id"], day=run_date(args, profile), needed_by=args.needed_by,
                        context=args.context, artifact=artifact, unknowns=args.unknown, source=args.source,
                        workload=workload)
    except ValueError as e:
        fail(str(e))
    print(wo["id"])


def _refresh_running(root: Path) -> None:
    """My day is built once a morning; what is running changes all day. Rewrite that one section of the
    latest brief so the Console and the published page show it without waiting for tomorrow's run."""
    src = root / "briefs" / "latest.json"
    v = read_json(src, None)
    if not isinstance(v, dict) or not v.get("date"):
        return
    v["running"] = json.loads(json.dumps(page.running_view(wos.summary(root)), default=str))
    v["decisions"] = json.loads(json.dumps(page.decisions_view(dec.open_decisions(root)), default=str))
    v["watch"] = json.loads(json.dumps(page.watch_view(watch.raised(root)), default=str))
    atomic_write_json(src, v)
    try:
        drawn = dict(v, date=dt.date.fromisoformat(str(v["date"])[:10]))
        atomic_write_text(root / "briefs" / "latest.html", page.to_html(drawn, dt.datetime.now().strftime("%Y-%m-%d %H:%M")))
    except (ValueError, KeyError, TypeError):
        pass                                   # an older brief the renderer cannot draw: the data is still current


def cmd_ask(args) -> None:
    """A request made in conversation takes the same path as "Do it" in the Console: it becomes a work order."""
    root = require_facility()
    profile = load_profile(root)
    why = [{"type": "request", "ref": "conversation", "note": args.words or "", "asked_at": now_iso()}]
    workload = {"project": args.project, "repo": args.repo} if (args.project or args.repo) else None
    try:
        wo = wos.create(root, lane=args.lane, kind=args.kind, title=args.title, why=why, person=profile["person"]["id"],
                        day=local_today((profile.get("person") or {}).get("timezone")), needed_by=args.needed_by,
                        context="conversation", source=f"ask:{short_hash(args.lane, args.kind, args.title)}", workload=workload)
    except ValueError as e:
        fail(str(e))
    print(json.dumps({"id": wo["id"], "lane": wo["lane"], "state": wo["state"], "workload": wo.get("workload"),
                      "event": {"event": "pa.request.filed", "work_order": wo["id"], "lane": wo["lane"], "from": "conversation"}}, indent=2))


def cmd_workloads(args) -> None:
    """Development work handed to cc4ps: read each workload's own files and bring its work order up to date."""
    root = require_facility()
    profile = load_profile(root)
    day = local_today((profile.get("person") or {}).get("timezone"))
    try:
        if args.workloads_cmd == "link":
            out = wls.link(root, profile, args.id, args.workload_id, day)
            out["flight_plan"] = wls.flight_plan(root, profile, args.id)
        elif args.workloads_cmd == "brief":
            out = wls.brief(root, profile, args.id)
        elif args.workloads_cmd == "flight":
            if args.record:
                wo = wls.record_flight(root, args.id, args.record)
                out = {"work_order": wo["id"], "state": wo["state"], "flight": wo["workload"]["flight"]}
            else:
                out = wls.flight_plan(root, profile, args.id)
        elif args.workloads_cmd == "repos":
            out = [{**r, "on_this_machine": Path(str(r["path"])).expanduser().is_dir(),
                    "mailbox": wls.mailbox_roots(Path(str(r["path"])).expanduser())[0] if Path(str(r["path"])).expanduser().is_dir() else None,
                    "autopilot": (profile.get("dev") or {}).get("autopilot", "on")} for r in wls.repos(profile)]
        else:
            out = wls.refresh(root, profile, day)
    except (KeyError, ValueError) as e:
        fail(str(e.args[0]) if e.args else str(e))
    _refresh_running(root)
    print(json.dumps(out, indent=2, ensure_ascii=False))


def cmd_watch(args) -> None:
    """Watches: which sources the tick must fetch, what was caught, and clearing what the owner has dealt with."""
    root = require_facility()
    if args.watch_cmd == "sources":
        since = (read_json(root / "state.json", {}) or {}).get("last_tick")
        out = {}
        for r in rts.all_routines(root):
            t = r.get("trigger") or {}
            if r.get("enabled") and t.get("type") == "watch":
                s = out.setdefault(t["source"], {"save_to": str(root / "tick" / f"{t['source']}.json"), "since": since, "kinds": [], "channels": [], "repos": []})
                s["kinds"] = sorted(set(s["kinds"]) | set(watch.MATCH[t["source"]][t["match"]]))
                s["channels"] = sorted(set(s["channels"]) | {str(c).lstrip("#") for c in t.get("channels") or []})
                s["repos"] = sorted(set(s["repos"]) | set(t.get("repos") or []))
        print(json.dumps(out, indent=2))
        return
    if args.watch_cmd == "list":
        hits = watch.raised(root)
        for h in hits:
            print(f"{h['id']}  {h['reason']}" + (f"  → {h['became']['ref']}" if (h.get("became") or {}).get("ref") else ""))
        if not hits:
            print("nothing raised")
        return
    if not args.ids and not args.all:
        fail("name the hits, or pass --all")
    try:
        n = watch.seen(root, None if args.all else args.ids)
    except KeyError as e:
        fail(str(e.args[0]))
    _refresh_running(root)
    print(f"cleared {n}")


def cmd_decision(args) -> None:
    """Questions only the owner can answer. The PA files and recommends; `answer` records what the owner said."""
    root = require_facility()
    profile = load_profile(root)
    event = None
    try:
        if args.decision_cmd == "list":
            rows = dec.all_decisions(root, None if args.all else ("open",))
            for d in rows:
                print(f"{d['id']}  {d['state']:<9} {d['question']}" + (f"  → {d['answer']}" if d.get("answer") else ""))
            if not rows:
                print("no open decisions" if not args.all else "no decisions")
            return
        if args.decision_cmd == "file":
            d = dec.file(root, question=args.question, options=args.option or [], source=args.source, recommended=args.recommend,
                         why=args.why, work_order=args.work_order, day=local_today((profile.get("person") or {}).get("timezone")))
            moved, event = None, {"event": "pa.decision.filed", "decision": d["id"], "work_order": args.work_order}
        elif args.decision_cmd == "answer":
            d, moved = dec.answer(root, args.id, args.choice, by=profile["person"]["id"], note=args.note)
            event = {"event": "pa.decision.answered", "decision": d["id"], "answer": d["answer"]}
        else:
            d, moved = dec.withdraw(root, args.id, args.reason)
    except (KeyError, ValueError) as e:
        fail(str(e.args[0]) if e.args else str(e))
    _refresh_running(root)
    out = {"id": d["id"], "state": d["state"], "answer": d.get("answer"), "work_order": (d.get("from") or {}).get("work_order")}
    if moved:
        out["resumed"] = moved["id"]
    if event:
        out["event"] = event
    print(json.dumps(out, indent=2, ensure_ascii=False))


def cmd_running(args) -> None:
    """What the PA has under way for its owner, what came back, and what waits on them."""
    root = require_facility()
    s = wos.summary(root)
    rows = page.running_view(s)
    _refresh_running(root)
    slim = lambda r: {k: r[k] for k in ("id", "title", "state", "pill", "sub")}
    stuck = [w for w in s["running"] if w.get("state") == "dispatched" and wos.days_at(w) > wos.STUCK_DAYS]
    print(json.dumps({"decisions": [{k: r[k] for k in ("id", "title", "options", "recommended", "when", "pill")} for r in page.decisions_view(dec.open_decisions(root))],
                      "checks": {"decisions_waiting": [d["id"] for d in dec.waiting_long(root)], "workloads_stuck": [w["id"] for w in stuck]},
                      "addressed_to_you": [{k: r[k] for k in ("id", "title", "pill", "sub")} for r in page.watch_view(watch.raised(root))],
                      "needs_you": [slim(r) for r in rows if r["state"] in ("waiting", "reported")],
                      "running": [slim(r) for r in rows if r["state"] in ("dispatched", "running")],
                      "drafts_to_review": [{"id": w["id"], "title": w["title"]} for w in s["to_review"]]}, indent=2, ensure_ascii=False))


def cmd_verdict(args) -> None:
    root = require_facility()
    try:
        wo = wos.set_verdict(root, args.id, args.verdict, edit_summary=args.summary, seconds=args.seconds, shipped=not args.not_sent)
    except (KeyError, ValueError) as e:
        fail(str(e))
    pat = ledger.record(root, wo["pattern"], args.verdict, cls=wo["class"], seconds=args.seconds, description=wo["title"])
    msg = f"{wo['id']} {args.verdict}. {pat['key']} is at {pat['rung']}"
    if pat.get("proposal"):
        msg += f"; proposed: {pat['proposal']['to']} ({pat['proposal']['why']})"
    print(msg)


def cmd_learn(args) -> None:
    root = require_facility()
    person = load_profile(root)["person"]["id"]
    try:
        if args.learn_cmd == "board":
            for rung, pats in ledger.board(root).items():
                print(f"{rung:<11} {len(pats)}")
                for p in pats[:5]:
                    c = p["counts"]
                    print(f"  {p['key']}  ({c['approved']} unchanged, {c['edited']} edited, {c['dismissed']} dropped, {c['expired']} expired)")
        elif args.learn_cmd == "promote":
            p = ledger.promote(root, args.key, args.to, by=person)
            print(f"{p['key']} is now {p['rung']}")
        elif args.learn_cmd == "hold":
            p = ledger.hold(root, args.key, by=person, never=args.never)
            print(f"{p['key']} is now {p['rung']}")
        elif args.learn_cmd == "import-workstate":
            n = ledger.import_workstate(root, Path(args.src).expanduser())
            print(f"imported {n} patterns as noticed")
    except (KeyError, ValueError) as e:
        fail(str(e))


def cmd_lesson(args) -> None:
    root = require_facility()
    profile = load_profile(root)
    learner = ta.load_learner(root, profile["person"]["id"])
    cat = ta.catalog()
    if args.lesson_cmd == "status":
        for track in learner.get("path") or []:
            p = ta.track_progress(learner, cat, track)
            print(f"{track:<10} {p['learned']}/{p['total']} learned")
        for lid, rec in (learner.get("lessons") or {}).items():
            print(f"  {lid:<34} {rec.get('state'):<10} shown {rec.get('shown', 0)}{'  stuck' if rec.get('stuck') else ''}")
        return
    if args.lesson_cmd in ("mute", "unmute"):
        muted = set(learner.get("muted") or [])
        (muted.add if args.lesson_cmd == "mute" else muted.discard)(args.target)
        learner["muted"] = sorted(muted)
    elif args.lesson_cmd == "set":
        allowed = {"level": ("newcomer", "practicing", "fluent"), "surface": ("email", "chat", "console", "claude-code"),
                   "pace": ("one-per-brief", "weekly", "on-request")}
        if args.value not in allowed[args.field]:
            fail(f"{args.field} must be one of {allowed[args.field]}")
        learner[args.field] = args.value
    ta.save_learner(root, learner)
    print("saved")


def cmd_weekly(args) -> None:
    data = json.loads(Path(args.data).read_text())
    if args.weekly_cmd == "check":
        errs = weekly.check(data)
        print("valid" if not errs else "\n".join(errs))
        sys.exit(1 if errs else 0)
    if args.weekly_cmd == "carry":
        print(json.dumps(weekly.carry(data, set(args.done or [])), indent=2, ensure_ascii=False))
        return
    root = require_facility()
    try:
        out = weekly.render(data)
    except ValueError as e:
        fail(str(e))
    (root / "weekly").mkdir(parents=True, exist_ok=True)
    atomic_write_text(root / "weekly" / f"{data['week']}.html", out)
    atomic_write_text(root / "weekly" / "latest.html", out)
    atomic_write_json(root / "weekly" / f"{data['week']}.json", data)
    st = read_json(root / "state.json", {}) or {}
    st["last_weekly"] = {"week": data["week"], "at": now_iso()}
    atomic_write_json(root / "state.json", st)
    print(root / "weekly" / f"{data['week']}.html")


def _week_themes(root: Path, today: dt.date):
    """This week's themes for My day, or last week's until this week's are written. None when there are none."""
    this = weekly.iso_week(today)
    last = weekly.iso_week(today - dt.timedelta(days=7))
    snap = next((s for s in reversed(themes.snapshots(root)) if s.get("week") in (this, last)), None)
    if not snap:
        return None
    return dict(themes.summary(snap), current=snap.get("week") == this)


def _themes_inputs(root: Path, week_id: str | None):
    weeks = sorted((root / "weekly").glob("20*-W*.json"))
    if week_id:
        weeks = [w for w in weeks if w.stem <= week_id]
    if not weeks:
        fail("No flight log yet: themes are measured from weekly/<week>.json. Build this week's log first.")
    data = [json.loads(w.read_text()) for w in weeks]
    profile = load_profile(root) or {}
    nd = profile.get("notella", "~/notella")
    return data[-1], data[:-1], themes.notebook_themes(Path(nd) if nd else None)


def _render_themes(root: Path, snap: dict) -> Path:
    person = ((load_profile(root) or {}).get("person") or {}).get("name", "")
    out = themes.to_html(snap, person=person, generated=dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    atomic_write_text(root / "themes" / f"{snap['week']}.html", out)
    atomic_write_text(root / "themes" / "latest.html", out)
    return root / "themes" / f"{snap['week']}.html"


def cmd_themes(args) -> None:
    root = require_facility()
    if args.themes_cmd == "render":
        snaps = themes.snapshots(root)
        if not snaps:
            fail("No themes saved yet.")
        print(_render_themes(root, snaps[-1]))
        return
    if args.themes_cmd == "show":
        snaps = themes.snapshots(root)
        print(json.dumps(themes.summary(snaps[-1]) if snaps else {"week": None}, indent=2, ensure_ascii=False))
        return
    week, prev_weeks, notebook = _themes_inputs(root, getattr(args, "week", None))
    measured = themes.measure(week, prev_weeks, themes.snapshots(root), notebook)
    if args.themes_cmd == "measure":
        print(json.dumps(measured, indent=2, ensure_ascii=False))
        return
    doc = json.loads(Path(args.data).read_text())
    week, prev_weeks, notebook = _themes_inputs(root, doc.get("week"))
    measured = themes.measure(week, prev_weeks, themes.snapshots(root), notebook)
    errs = themes.check(doc, measured)
    if errs:
        print("\n".join(errs))
        sys.exit(1)
    if args.themes_cmd == "check":
        print("valid")
        return
    f = themes.save(root, doc, measured)
    _render_themes(root, json.loads(f.read_text()))
    st = read_json(root / "state.json", {}) or {}
    st["last_themes"] = {"week": doc["week"], "at": now_iso()}
    atomic_write_json(root / "state.json", st)
    print(f)


def cmd_requests(args) -> None:
    """Turn requests filed from the Console ("Do it") into work orders. Each request is one JSON file:
    {"title", "lane", "kind", "prompt", "note", "item": {"kind", "project", "source"}, "asked_at", "by"}."""
    root = require_facility()
    profile = load_profile(root)
    made = []
    for f in args.files:
        try:
            r = json.loads(Path(f).read_text())
            lane, kind, title = r["lane"], r["kind"], r["title"]
        except (OSError, ValueError, KeyError) as e:
            print(f"skipped {f}: {e}")
            continue
        item = r.get("item") or {}
        why = [{"type": "request", "ref": item.get("source") or "console", "note": r.get("note") or "", "asked_at": r.get("asked_at"),
                "prompt": r.get("prompt") or ""}]
        try:
            wo = wos.create(root, lane=lane, kind=kind, title=title, why=why, person=profile["person"]["id"],
                            day=local_today((profile.get("person") or {}).get("timezone")), needed_by=None,
                            context="console", artifact=None, unknowns=None,
                            # one work order per request: the same button pressed twice files once, two requests file two
                            source=f"console:{short_hash(lane, kind, title, str(r.get('asked_at') or ''))}")
        except (ValueError, KeyError) as e:
            print(f"skipped {f}: {e}")
            continue
        made.append(wo["id"])
        print(f"{wo['id']}  {lane:<10} {title}")
    if not made:
        print("no requests")


def cmd_pages(args) -> None:
    root = require_facility()
    if args.pages_cmd == "add":
        try:
            pagereg.add(root, kind=args.kind, url=args.url, title=args.title, week=args.week, by=args.by)
        except ValueError as e:
            fail(str(e))
    if args.pages_cmd == "for-week":
        print(pagereg.for_week(root, args.kind, args.week, args.by) or "")
        return
    if args.pages_cmd == "list":
        for p in pagereg.load(root):
            print(f'{p.get("week") or "-":9} {p["kind"]:7} {p["by"]:4} {p["url"]}  {p["title"]}')
        return
    person = ((load_profile(root) or {}).get("person") or {}).get("name", "")
    out = pagereg.to_html(pagereg.load(root), person=person, today=local_today(((load_profile(root) or {}).get("person") or {}).get("timezone")),
                          generated=dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    atomic_write_text(root / "pages.html", out)
    print(root / "pages.html")


def cmd_routine(args) -> None:
    root = require_facility()
    person = load_profile(root)["person"]["id"]
    try:
        if args.routine_cmd == "templates":
            for t in rts.templates().values():
                print(f"{t['id']:<38} {rts.describe(t)} → {t['output']}")
        elif args.routine_cmd == "add":
            if bool(args.template) == bool(args.file):
                fail("give exactly one of --template or --file")
            r = rts.templates().get(args.template) if args.template else yaml.safe_load(Path(args.file).read_text())
            if r is None:
                fail(f"no template {args.template}; see 'pa.py routine templates'")
            r = rts.add(root, r, by=person)
            print(f"{r['id']} is on: {rts.describe(r)}. Each run waits for your decision.")
        elif args.routine_cmd == "list":
            for x in rts.summary(root):
                last = f"last {x['last_at'][:16]} {x['last_outcome']}" if x["last_at"] else "not run yet"
                print(f"{'on ' if x['enabled'] else 'off'} {x['id']:<38} {x['when']} · {x['mode']} · {last}")
        elif args.routine_cmd in ("on", "off"):
            r = rts.toggle(root, args.id, args.routine_cmd == "on")
            print(f"{r['id']} is {'on' if r['enabled'] else 'off'}")
        elif args.routine_cmd == "done":
            rts.finish(root, args.id, args.item, args.outcome, wo=args.wo, note=args.note, cost_usd=args.cost)
            print("recorded")
    except (KeyError, ValueError) as e:
        fail(str(e))


def cmd_tick(args) -> None:
    """Cheap by design: reads a fresh calendar fetch if one was saved to tick/gcal.json, otherwise
    today's meetings from the morning run; works out due routines; claims and prints them."""
    root = require_facility()
    profile = load_profile(root)
    tz = profile["person"]["timezone"]
    domains = profile.get("org_domains") or [profile["person"]["email"].split("@", 1)[1]]
    now = dt.datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    today = local_today(tz) if not args.now else rts._local(now, tz).date()
    fresh = root / "tick" / "gcal.json"
    meetings = []
    if fresh.exists():
        try:
            meetings = sig.from_gcal(json.loads(fresh.read_text()), today, tz, domains)
        except (OSError, json.JSONDecodeError):
            meetings = []
        fresh.unlink()
        source = "fresh calendar"
    else:
        saved = read_json(root / "signals" / f"{today.isoformat()}.json", {}) or {}
        meetings = [s for s in saved.get("signals") or [] if s.get("kind") == "meeting"]
        source = "morning run"
    saved = read_json(root / "signals" / f"{today.isoformat()}.json", {}) or {}
    own = {p["id"] for p in (profile.get("scope") or {}).get("projects") or [] if p.get("stance") in ("owner", "sponsor")}
    counts = {"inbox-over-10": sum(1 for s in saved.get("signals") or []
                                   if s.get("kind") == "inbox" and s.get("project") in own and int(s.get("status") or 0) > 10)}
    # Watching: take in what the session fetched for each watched source, then let each enabled watch claim its hits.
    fetched = 0
    for name, reader in (("slack", sig.from_slack), ("repo", sig.from_repo)):
        f = root / "tick" / f"{name}.json"
        if f.exists():
            try:
                fetched += watch.take_in(root, reader(json.loads(f.read_text())), now)
            except (OSError, json.JSONDecodeError):
                pass
            f.unlink()                     # the fetch may still hold message text; it is never kept
    jobs = rts.claim(root, rts.due(root, meetings, now, tz, counts) + watch.due(root, rts.all_routines(root), rts._local(now, tz)))
    for j in jobs:
        if "hit" not in j:
            continue
        became = watch.settle(root, j, person=profile["person"]["id"], day=today)
        h = j.pop("hit")
        j.update(settled=became, link=h.get("link"), source=h.get("source"),
                 event={"event": "pa.watch.hit", "watch": j["routine"], "kind": became["kind"], "ref": became["ref"]})
        if became["kind"] != "draft-reply":          # a line on My day or a decision is complete; a reply still needs drafting
            rts.finish(root, j["routine"], j["item"], "applied" if became["kind"] == "raise" else "prepared", note=became.get("ref"))
    st = read_json(root / "state.json", {}) or {}
    st["last_tick"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    atomic_write_json(root / "state.json", st)
    log_run(root, today.isoformat(), "tick", source=source, meetings=len(meetings), jobs=len(jobs), watch_new=fetched)
    import stats as pastats
    pastats.write_run_summary(root)   # the week map's hourly layer reads the synced summary, so each check reaches it
    if any("settled" in j for j in jobs):
        _refresh_running(root)
    if not jobs:
        print("nothing due")
        return
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    atomic_write_json(root / "tick" / f"jobs-{stamp}.json", {"at": now_iso(), "jobs": jobs})
    print(json.dumps(jobs, indent=2, ensure_ascii=False))


def cmd_sync_plan(args) -> None:
    print(json.dumps(mirror.changed(require_facility(), everything=args.all), indent=2))


def cmd_sync_mark(args) -> None:
    try:
        n = mirror.mark(require_facility(), args.paths)
    except KeyError as e:
        fail(str(e.args[0]))
    print(f"marked {n} uploaded")


def cmd_restore_plan(args) -> None:
    """Works with no working copy at all: that is the case it exists for."""
    listing = None
    if args.listing:
        listing = json.loads(Path(args.listing).read_text())
        if isinstance(listing, dict) and isinstance(listing.get("entities"), list):
            listing = listing["entities"]          # a list_entities reply, saved as it came
    try:
        print(json.dumps(mirror.plan_restore(pa_state_dir(), listing), indent=2))
    except ValueError as e:
        fail(str(e))


def cmd_restore(args) -> None:
    root = pa_state_dir()
    with Lock(root, "restore", actor="pa.restore"):
        try:
            out = mirror.apply_restore(root, Path(args.src))
        except ValueError as e:
            fail(str(e))
    out["problems"] = validate_all(root)
    print(json.dumps(out, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description="atomic-pa")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init"); p.add_argument("--profile", required=True); p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_init)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("validate").set_defaults(fn=cmd_validate)
    p = sub.add_parser("intake-dir"); p.add_argument("--date"); p.set_defaults(fn=cmd_intake_dir)
    p = sub.add_parser("run"); p.add_argument("--date"); p.add_argument("--keep-raw", action="store_true"); p.set_defaults(fn=cmd_run)

    p = sub.add_parser("wo"); ws = p.add_subparsers(dest="wo_cmd", required=True)
    a = ws.add_parser("add")
    a.add_argument("--lane", required=True, choices=wos.LANES); a.add_argument("--kind", required=True)
    a.add_argument("--title", required=True); a.add_argument("--why", required=True, help='JSON: {"type":..,"ref":..} or a list')
    a.add_argument("--needed-by"); a.add_argument("--context"); a.add_argument("--artifact", help='JSON: {"type":..,"ref":..,"summary":..}')
    a.add_argument("--unknown", action="append"); a.add_argument("--source"); a.add_argument("--date")
    a.add_argument("--project", help="dev lane: the Project State project"); a.add_argument("--repo", help="dev lane: the repository, owner/name")
    x = ws.add_parser("start"); x.add_argument("id"); x.add_argument("--where", required=True, choices=[w for w in wos.RUN_WHERE if w != "workload"])
    x.add_argument("--stop-when"); x.add_argument("--budget", type=float)
    x = ws.add_parser("report"); x.add_argument("id"); x.add_argument("--result", required=True); x.add_argument("--failed", action="store_true")
    x = ws.add_parser("wait"); x.add_argument("id"); x.add_argument("--on"); x.add_argument("--resume", action="store_true")
    x = ws.add_parser("move"); x.add_argument("id"); x.add_argument("--lane", required=True, choices=[l for l in wos.LANES if l != "dev"]); x.add_argument("--kind", required=True)
    x = ws.add_parser("close"); x.add_argument("id"); x.add_argument("--reason", required=True)
    x = ws.add_parser("workload"); x.add_argument("id"); x.add_argument("--status", choices=tuple(wos.WORKLOAD_STATE))
    x.add_argument("--workload-id"); x.add_argument("--mailbox"); x.add_argument("--flight", choices=wos.FLIGHTS)
    x.add_argument("--result"); x.add_argument("--on", help="needs_human: the decision it waits on")
    l = ws.add_parser("list"); l.add_argument("--state", action="append")
    at = ws.add_parser("attach"); at.add_argument("id"); at.add_argument("--artifact", required=True); at.add_argument("--unknown", action="append")
    p.set_defaults(fn=cmd_wo)

    p = sub.add_parser("ask"); p.add_argument("--title", required=True); p.add_argument("--lane", required=True, choices=wos.LANES)
    p.add_argument("--kind", required=True); p.add_argument("--words", help="what the owner asked for, in a sentence")
    p.add_argument("--needed-by"); p.add_argument("--project"); p.add_argument("--repo"); p.set_defaults(fn=cmd_ask)
    sub.add_parser("running").set_defaults(fn=cmd_running)
    p = sub.add_parser("watch"); wt = p.add_subparsers(dest="watch_cmd", required=True)
    wt.add_parser("sources"); wt.add_parser("list")
    x = wt.add_parser("seen"); x.add_argument("ids", nargs="*"); x.add_argument("--all", action="store_true")
    p.set_defaults(fn=cmd_watch)
    p = sub.add_parser("workloads"); wl = p.add_subparsers(dest="workloads_cmd", required=True)
    x = wl.add_parser("link"); x.add_argument("id"); x.add_argument("--workload-id", required=True)
    x = wl.add_parser("brief"); x.add_argument("id")
    x = wl.add_parser("flight"); x.add_argument("id"); x.add_argument("--record", choices=("asked", "cleared", "refused"))
    wl.add_parser("refresh"); wl.add_parser("repos")
    p.set_defaults(fn=cmd_workloads)
    p = sub.add_parser("decision"); dc = p.add_subparsers(dest="decision_cmd", required=True)
    x = dc.add_parser("file"); x.add_argument("--question", required=True); x.add_argument("--option", action="append")
    x.add_argument("--recommend"); x.add_argument("--why"); x.add_argument("--work-order"); x.add_argument("--source", required=True, choices=dec.SOURCES)
    x = dc.add_parser("answer"); x.add_argument("id"); x.add_argument("choice"); x.add_argument("--note")
    x = dc.add_parser("withdraw"); x.add_argument("id"); x.add_argument("--reason", required=True)
    x = dc.add_parser("list"); x.add_argument("--all", action="store_true")
    p.set_defaults(fn=cmd_decision)

    p = sub.add_parser("verdict"); p.add_argument("id"); p.add_argument("verdict", choices=("approved", "edited", "dismissed"))
    p.add_argument("--summary"); p.add_argument("--seconds", type=float); p.add_argument("--not-sent", action="store_true"); p.set_defaults(fn=cmd_verdict)

    p = sub.add_parser("learn"); ls_ = p.add_subparsers(dest="learn_cmd", required=True)
    ls_.add_parser("board")
    pr = ls_.add_parser("promote"); pr.add_argument("key"); pr.add_argument("--to", required=True)
    h = ls_.add_parser("hold"); h.add_argument("key"); h.add_argument("--never", action="store_true")
    im = ls_.add_parser("import-workstate"); im.add_argument("--from", dest="src", default="~/work-state")
    p.set_defaults(fn=cmd_learn)

    p = sub.add_parser("lesson"); le = p.add_subparsers(dest="lesson_cmd", required=True)
    le.add_parser("status")
    for c in ("mute", "unmute"):
        m = le.add_parser(c); m.add_argument("target")
    s = le.add_parser("set"); s.add_argument("field", choices=("level", "surface", "pace")); s.add_argument("value")
    p.set_defaults(fn=cmd_lesson)

    p = sub.add_parser("routine"); rt = p.add_subparsers(dest="routine_cmd", required=True)
    rt.add_parser("templates"); rt.add_parser("list")
    ra = rt.add_parser("add"); ra.add_argument("--template"); ra.add_argument("--file")
    for c in ("on", "off"):
        x = rt.add_parser(c); x.add_argument("id")
    rd = rt.add_parser("done"); rd.add_argument("id"); rd.add_argument("--item", required=True)
    rd.add_argument("--outcome", required=True); rd.add_argument("--wo"); rd.add_argument("--note"); rd.add_argument("--cost", type=float)
    p.set_defaults(fn=cmd_routine)
    p = sub.add_parser("tick"); p.add_argument("--now"); p.set_defaults(fn=cmd_tick)

    p = sub.add_parser("sync-plan"); p.add_argument("--all", action="store_true"); p.set_defaults(fn=cmd_sync_plan)
    p = sub.add_parser("sync-mark"); p.add_argument("paths", nargs="+"); p.set_defaults(fn=cmd_sync_mark)
    p = sub.add_parser("restore-plan"); p.add_argument("listing", nargs="?"); p.set_defaults(fn=cmd_restore_plan)
    p = sub.add_parser("restore"); p.add_argument("--from", dest="src", required=True); p.set_defaults(fn=cmd_restore)

    p = sub.add_parser("weekly"); wk = p.add_subparsers(dest="weekly_cmd", required=True)
    for c in ("check", "render"):
        x = wk.add_parser(c); x.add_argument("data")
    cy = wk.add_parser("carry"); cy.add_argument("data"); cy.add_argument("--done", action="append")
    p.set_defaults(fn=cmd_weekly)

    p = sub.add_parser("requests"); p.add_argument("files", nargs="+"); p.set_defaults(fn=cmd_requests)

    p = sub.add_parser("pages"); pg = p.add_subparsers(dest="pages_cmd", required=True)
    pa_ = pg.add_parser("add"); pa_.add_argument("--kind", required=True, choices=pagereg.KINDS); pa_.add_argument("--url", required=True)
    pa_.add_argument("--title", required=True); pa_.add_argument("--week"); pa_.add_argument("--by", choices=("pa", "you"), default="pa")
    fw = pg.add_parser("for-week"); fw.add_argument("--kind", required=True, choices=pagereg.KINDS); fw.add_argument("--week", required=True)
    fw.add_argument("--by", choices=("pa", "you"), default="pa")
    pg.add_parser("list"); pg.add_parser("render")
    p.set_defaults(fn=cmd_pages)

    p = sub.add_parser("themes"); tm = p.add_subparsers(dest="themes_cmd", required=True)
    me = tm.add_parser("measure"); me.add_argument("--week")
    for c in ("check", "save"):
        x = tm.add_parser(c); x.add_argument("data")
    tm.add_parser("show"); tm.add_parser("render")
    p.set_defaults(fn=cmd_themes)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
