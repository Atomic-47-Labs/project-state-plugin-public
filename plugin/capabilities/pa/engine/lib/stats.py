"""The PA's own stats: whether it runs, what it reads, how often its work is used, what it does on its own.

Computed only from what the PA recorded (runs/, signals/, work-orders/, patterns/, routines/, weekly/, themes/,
learner.yaml, state.json), so every number can be traced to a file. Nothing is estimated: a number the PA cannot
know yet shows as "–" with the reason.

When the project keeps the chief-of-staff ledger (ledger_items.py), the tiles, the day bars, the routine rows and the
verdict are computed from it instead: the items under signals/items/, the ledger header, and the pa.* lines of the
project's activity log. The older tiles described a morning run and an hourly check that no longer run.

Works on both layouts: the person's local PA folder (`layout="local"`, ~/pa-state) and a private project the PA
syncs to (`layout="cloud"`, where the same files live under pa/ and state.json is state/pa.json).
"""
from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from pathlib import Path
from typing import Optional

import yaml

import details as D

RUNGS = ("noticed", "prepared", "proposed", "supervised", "scheduled", "automatic")
RUNG_LABEL = {"noticed": "Noticed", "prepared": "Prepared each time", "proposed": "Proposed", "supervised": "Skill, you approve",
              "scheduled": "Scheduled, you approve", "automatic": "Runs itself"}
SOURCES = {"gcal": "Calendar", "ps-today": "Project State (today)", "ps-due": "Project State (due)", "crm-tasks": "CRM tasks", "crm-opps": "CRM opportunities"}


class Files:
    def __init__(self, base: Path, layout: str = "local"):
        self.base, self.cloud = Path(base), layout == "cloud"

    def p(self, name: str) -> Path:
        if not self.cloud:
            return self.base / name
        return self.base / ("state/pa.json" if name == "state.json" else f"pa/{name}")

    def json(self, name: str, default=None):
        try:
            return json.loads(self.p(name).read_text())
        except (OSError, ValueError):
            return default

    def yaml(self, name: str, default=None):
        try:
            return yaml.safe_load(self.p(name).read_text()) or default
        except (OSError, yaml.YAMLError):
            return default

    def glob(self, folder: str, pattern: str) -> list[Path]:
        d = self.p(folder)
        return sorted(d.glob(pattern)) if d.is_dir() else []


KEEP = ("run.start", "run.end", "lookahead", "intake", "intake.reused", "tick", "lesson")   # tick and lesson: the week map


def write_run_summary(root: Path) -> Path:
    """runs/summary.json: the run log's few lines the stats need, per day. The cloud stores .ndjson files as append-only
    logs, so this is what syncs to the private project (pa/runs/summary.json) instead of the raw log."""
    out = {}
    for p in sorted((root / "runs").glob("*.ndjson")):
        keep = []
        for ln in p.read_text().splitlines():
            try:
                x = json.loads(ln)
            except ValueError:
                continue
            if x.get("step") in KEEP:
                keep.append({k: v for k, v in x.items() if k in ("ts", "step", "candidates", "questions", "signals", "errors", "jobs", "lesson")})
        out[p.stem] = keep
    f = root / "runs" / "summary.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"schema": 1, "days": out}, indent=1))
    tmp.replace(f)
    return f


def _runs(f: Files) -> dict[str, list[dict]]:
    out = {}
    if not f.glob("runs", "*.ndjson"):
        return (f.json("runs/summary.json", {}) or {}).get("days", {})
    for p in f.glob("runs", "*.ndjson"):
        lines = []
        for ln in p.read_text().splitlines():
            try:
                lines.append(json.loads(ln))
            except ValueError:
                continue
        out[p.stem] = lines
    return out


def compute(base: Path, today: dt.date, layout: str = "local", now: Optional[dt.datetime] = None) -> dict:
    f = Files(base, layout)
    runs = _runs(f)
    started = min((dt.date.fromisoformat(d) for d in runs), default=None)

    # the last 14 days, oldest first
    days = []
    for i in range(13, -1, -1):
        d = today - dt.timedelta(days=i)
        lines = runs.get(d.isoformat(), [])
        ran = any(x.get("step") == "run.end" for x in lines)
        look = [x for x in lines if x.get("step") == "lookahead"]
        items = look[-1].get("candidates", 0) if look else 0
        weekend = d.weekday() >= 5
        state = ("ran" if ran else "weekend" if weekend else "before" if not started or d < started else "missed")
        first_end = next((x["ts"] for x in lines if x.get("step") == "run.end"), None)
        label = {"ran": f"{items} items", "weekend": "weekend, no run", "before": "before your PA started", "missed": "no run"}[state]
        days.append({"date": d.isoformat(), "short": d.strftime("%a")[:2], "state": state, "items": items,
                     "label": f"{d.strftime('%a %-d %b')}: {label}",
                     "detail": D.detail(kind="Morning run", project="Your PA", title=f"{d.strftime('%a %-d %b')}: {label}", when=d.isoformat(),
                                        sev={"ran": "clear", "missed": "critical"}.get(state, "watch"), pill={"ran": "Ran", "missed": "Missed", "weekend": "No run", "before": "Not started"}[state],
                                        what=(f"Collected and ranked {items} items; first run finished {first_end[11:16]} UTC." if ran and first_end else
                                              "No run on a working day: no My day that morning." if state == "missed" else
                                              "Your PA does not run on weekends." if state == "weekend" else "Your PA had not started yet."),
                                        why="One bar per day for the last 14 days.", facts=[{"k": "Runs that day", "v": str(sum(1 for x in lines if x.get('step') == 'run.end'))}],
                                        source=f"runs/{d.isoformat()}.ndjson",
                                        prompt=(f"Show me what my PA collected and decided on {d.isoformat()}." if ran else f"Why did my PA not run on {d.isoformat()}? Check its run log and the scheduled task."),
                                        action=D.act("Run it now", "hygiene", "run", "run the morning brief now and update My day.") if state == "missed" and d == today else None)})
    working = [x for x in days if x["state"] in ("ran", "missed")]
    ran_n = sum(1 for x in working if x["state"] == "ran")

    latest_look = next((x for d in sorted(runs, reverse=True) for x in reversed(runs[d]) if x.get("step") == "lookahead"), {})
    orders = [f.yaml(str(p.relative_to(f.p("work-orders").parent)), {}) for p in f.glob("work-orders", "*.yaml")]
    verdicts = Counter((o.get("verdict") or o.get("state")) for o in orders if isinstance(o, dict))
    decided = sum(verdicts[k] for k in ("approved", "edited", "dismissed", "expired"))
    patterns = [f.yaml(str(p.relative_to(f.p("patterns").parent)), {}) for p in f.glob("patterns", "*.yaml")]
    rungs = Counter(p.get("rung") for p in patterns if isinstance(p, dict))
    routines = [f.yaml(str(p.relative_to(f.p("routines").parent)), {}) for p in f.glob("routines", "*.yaml")]
    routines = [r for r in routines if isinstance(r, dict) and r.get("id")]

    tiles = [
        ("good" if working and ran_n == len(working) else "warn" if working else "", f"{ran_n} of {len(working)}" if working else "–", "Morning runs",
         f"Working days since {started.strftime('%-d %b')}" if started else "Not started", "Runs that finished, of the working days since your PA started.",
         "A missed run means no My day that morning.", "runs/*.ndjson", "How reliably has my PA run each morning? Show me any missed days and why."),
        ("", str(latest_look.get("candidates", "–")), "Items watched", "Ranked for the next 10 days", "Everything ranked at the latest run: meetings, due items, CRM tasks and opportunities.",
         "The pool My day is built from.", "runs/<date>.ndjson · lookahead", "Show me the items my PA ranked this morning, grouped by project, and why the top ones are on top."),
        ("crit" if latest_look.get("questions") else "good", str(latest_look.get("questions", "–")), "Without an owner", "At the latest run",
         "Crucial items nobody owns.", "Nothing gets prepared for an item nobody owns.", "runs/<date>.ndjson · lookahead.questions", "List the items with no owner and suggest an owner for each."),
        ("good" if decided else "", f"{round(100 * verdicts['approved'] / decided)}%" if decided else "–", "Drafts used as written",
         f"{verdicts['approved']} of {decided}" if decided else "No drafts decided yet", "Share of drafts you sent without changing them.",
         "The higher this is for a kind of task, the sooner your PA can do it on its own.", "work-orders/*.yaml · verdict",
         "Which kinds of drafts do I send unchanged, and which do I always edit?"),
        ("", str(rungs.get("automatic", 0)), "Runs on its own", "Spot-checked weekly", "Tasks your PA does without asking each time.",
         "Each one earned it: you used its work unchanged many times in a row.", "patterns/*.yaml · rung automatic", "Show me the tasks my PA does on its own and when each last ran."),
        ("", str(sum(1 for r in routines if r.get("enabled"))), "Routines on", f"{len(routines)} in all", "Routines that run on a trigger: after a meeting, on a schedule, or past a threshold.",
         "They are checked every hour, 08:00 to 18:00.", "routines/*.yaml", "Show me my PA routines and what each did last."),
    ]
    tile_rows = [{"cls": c, "v": v, "l": l, "s": s, "detail": D.detail(kind="PA stat", project="Your PA", title=f"{l}: {v}", when=today.isoformat(),
                  sev={"crit": "critical", "warn": "watch"}.get(c, "clear"), pill=s, what=what, why=why, facts=[{"k": "Now", "v": v}, {"k": "Detail", "v": s}],
                  source=src, prompt=pr)} for c, v, l, s, what, why, src, pr in tiles]

    mix = [("approved", "Sent as written", "clear"), ("edited", "Sent after edits", "watch"), ("dismissed", "Dropped", "watch"), ("expired", "Expired", "critical")]
    draft_rows = [{"key": k, "title": t, "n": verdicts.get(k, 0), "sev": sev, "pill": str(verdicts.get(k, 0)),
                   "sub": f"{round(100 * verdicts.get(k, 0) / decided)}% of {decided}" if decided else "None yet",
                   "detail": D.detail(kind="Drafts", project="Your PA", title=f"{t}: {verdicts.get(k, 0)}", when="All time", sev=sev, pill=str(verdicts.get(k, 0)),
                                      what=f"Drafts with the verdict \"{k}\".", why="Your verdicts teach the PA what to prepare and when.",
                                      source="work-orders/*.yaml", prompt=f"Show me my PA drafts marked {k} and what they have in common.")} for k, t, sev in mix]

    dated = f.glob("signals", "20*.json")   # dated files only: signals/ also holds ledger.json and items/, which are not signals
    sig = f.json(f"signals/{today.isoformat()}.json") or (f.json(f"signals/{dated[-1].name}") if dated else None) or {}
    by = {}
    for r in sig.get("report") or []:
        s = by.setdefault(r["source"], {"signals": 0, "files": 0, "errors": 0})
        s["signals"] += r.get("signals") or 0
        s["files"] += 1
        s["errors"] += 1 if r.get("error") else 0
    source_rows = []
    for key, name in SOURCES.items():
        s = by.get(key)
        sev, pill = ("clear", f"{s['signals']} read") if s and not s["errors"] else ("at-risk", f"{s['errors']} failed") if s else ("watch", "Not read")
        source_rows.append({"title": name, "sub": f"{s['files']} file{'s' if s['files'] != 1 else ''}" if s else "Not in the latest run", "sev": sev, "pill": pill,
                            "detail": D.detail(kind="Source", project="Your PA", title=name, when=sig.get("date") or "", sev=sev, pill=pill,
                                               what=f"{name}: {s['signals']} signals from {s['files']} files at the latest run." if s else f"{name} was not read at the latest run.",
                                               why="Your PA keeps titles, dates, ids and counts only; never message text.", source=f"signals/{sig.get('date')}.json · report",
                                               prompt=f"Check that my PA can read {name}, and show me what it read at the latest run.")})
    source_rows.append({"title": "Mail", "sub": "Not in the morning run yet", "sev": "watch", "pill": "Not read",
                        "detail": D.detail(kind="Source", project="Your PA", title="Mail", when="", sev="watch", pill="Not read",
                                           what="Your mail is not read by the morning run.", why="Owed replies come from the weekly log for now.", source="profile.yaml",
                                           prompt="Add my mail to my PA's morning run: replies I owe and promises I made. Subjects, senders and dates only.")})

    ladder = [{"rung": r, "title": RUNG_LABEL[r], "n": rungs.get(r, 0),
               "detail": D.detail(kind="Automation step", project="Your PA", title=f"{RUNG_LABEL[r]}: {rungs.get(r, 0)}", when="Now", sev="watch" if r == "proposed" and rungs.get(r) else "clear",
                                  pill=f"{rungs.get(r, 0)} tasks", what=f"Repeated tasks at the \"{RUNG_LABEL[r]}\" step.",
                                  why="Tasks move up when you use their work unchanged and step back when you edit it. Work that goes outside never runs on its own.",
                                  facts=[{"k": "Tasks", "v": ", ".join(p.get("key", "") for p in patterns if p.get("rung") == r)[:200]}], source="patterns/*.yaml",
                                  prompt=f"List the tasks at the \"{RUNG_LABEL[r]}\" step of my PA's ladder and what each needs to move up.")} for r in RUNGS]

    routine_rows = []
    for r in routines:
        last = (r.get("last_run") or {})
        on = bool(r.get("enabled"))
        routine_rows.append({"title": r.get("title", r["id"]), "sub": f"Fired {len(r.get('runs') or [])} times" + (f" · last {str(last.get('at'))[:16].replace('T', ' ')}" if last.get("at") else ""),
                             "sev": "clear" if on else "watch", "pill": "On" if on else "Off",
                             "detail": D.detail(kind="Routine", project="Your PA", title=r.get("title", r["id"]), when=str(last.get("at") or ""), sev="clear" if on else "watch",
                                                pill="On" if on else "Off", what=r.get("title", ""), why=f"Trigger: {(r.get('trigger') or {}).get('type', '')}.",
                                                facts=[{"k": "Fired", "v": str(len(r.get('runs') or []))}, {"k": "Last outcome", "v": last.get("outcome")}],
                                                source=f"routines/{r['id']}.yaml", prompt=f"Show me the last runs of my routine \"{r.get('title')}\" and what each produced.")})

    weeks = [p.stem for p in f.glob("weekly", "20*-W*.json")]
    snaps = [p.stem for p in f.glob("themes", "20*-W*.json")]
    learner = f.yaml("learner.yaml", {}) or {}
    lessons = learner.get("lessons") or {}
    learned = sum(1 for v in lessons.values() if isinstance(v, dict) and v.get("state") in ("learned", "done"))
    st = f.json("state.json", {}) or {}
    longer = [
        ("Weekly logs", f"{', '.join(w[-3:] for w in weeks[-4:])}" if weeks else "None yet", "clear" if weeks else "watch", f"{len(weeks)} week{'s' if len(weeks) != 1 else ''}",
         "Flight logs on file.", "weekly/", "Compare my recent weekly flight logs: what kept carrying over?"),
        ("Themes", f"First: {snaps[0][-3:]}" if snaps else "None yet", "clear" if len(snaps) > 1 else "watch", f"{len(snaps)} week{'s' if len(snaps) != 1 else ''}",
         "Theme snapshots on file. Movement shows from the second week.", "themes/", "Show my themes for this week."),
        ("Lessons", f"{learned} learned of {len(lessons)} shown", "watch", f"{learned} learned", "Project State lessons from your TA.", "learner.yaml",
         "What is my next Project State lesson, and why that one?"),
        ("Private project", f"{len((st.get('synced') or {}))} files synced", "clear" if st.get("synced") else "watch", "In sync" if st.get("synced") else "Not synced",
         "Your PA's files in your private project.", "state.json · synced", "Sync my PA to my private project now and tell me what changed."),
    ]
    longer_rows = [{"title": t, "sub": sub, "sev": sev, "pill": pill, "detail": D.detail(kind="PA record", project="Your PA", title=t, when="", sev=sev, pill=pill,
                    what=what, why=sub, source=src, prompt=pr)} for t, sub, sev, pill, what, src, pr in longer]

    verdict = (f"Your PA ran <em>{ran_n} of {len(working)}</em> working mornings." if working else "Your PA has <em>not run yet</em>.")
    out = {"as_of": today.isoformat(), "started": started.isoformat() if started else None, "verdict": verdict,
           "verdict_parts": ["Your PA ran ", f"{ran_n} of {len(working)} working mornings", "."] if working else ["Your PA has ", "not run yet", "."],
           "tiles": tile_rows, "days": days, "drafts": draft_rows, "decided": decided, "sources": source_rows, "ladder": ladder,
           "routines": routine_rows, "longer": longer_rows}
    import ledger_items as L   # here, not at the top: ledger_items is handed a Files and must not import this module back
    led = L.load(f)
    return _with_ledger(out, f, led, L, today, now) if L.exists(led) else out


def _with_ledger(out: dict, f: Files, led: dict, L, today: dt.date, now: Optional[dt.datetime]) -> dict:
    """The same page, with the parts that described the older morning run and hourly check computed from the ledger:
    the tiles, the 14 day bars, the routine rows, two source rows and the verdict. Drafts, the ladder and the longer
    view are unchanged. Every number names the file it came from; one that cannot be known is "–" with the reason."""
    items, header = led["items"], led["header"]
    tz = L.tz_of(f.yaml("profile.yaml", {}) or {})
    if now is None:
        here = dt.datetime.now(tz)
        now = here if here.date() == today else dt.datetime.combine(today, dt.time(23, 59), tz)
    lines = L.activity(f)
    recs = L.day_records(header, lines, tz)
    src = (lambda p_: f"pa/{p_}") if f.cloud else (lambda p_: p_)
    items_src, header_src, log_src = src("signals/items/"), src("signals/ledger.json"), "logs/activity.ndjson"
    plural = lambda n, w: f"{n} {w}{'s' if n != 1 else ''}"

    waiting, confirm, work = L.waiting_on_owner(items), L.to_confirm(items), L.pa_work(items)
    oldest = lambda group: next((L.age_label(it, now) for it in group if L.age_days(it, now) is not None), None)   # the list is oldest first
    by = L.counts(items)
    kinds = {"assignment": "assignment", "owed-by-me": "ask", "promise": "promise"}
    by_kind = " · ".join(plural(sum(v.values()), kinds.get(k, k)) for k, v in sorted(by.items()))
    week_start = dt.datetime.combine(today - dt.timedelta(days=today.weekday()), dt.time(0, 0), tz)
    wk = L.counted(lines, week_start, week_start + dt.timedelta(days=7))
    no_log = "No pa.* line is in the activity log yet." if not lines else None
    since = f"The log's first pa.* line is from {lines[0]['at'].astimezone(tz).strftime('%-d %b')}; anything earlier was not logged." if lines else no_log
    med = L.median_report_hours(lines)
    pairs = len(L.report_hours(lines))
    age_cls = lambda group: "" if not group else "crit" if (L.age_days(group[0], now) or 0) >= 3 else "warn"
    tiles = [
        (age_cls(waiting) or "good", str(len(waiting)), "Waiting on you", f"Oldest {oldest(waiting)}" if oldest(waiting) else "Nothing waiting",
         "Asks, promises and questions from your PA that are open on its list.", "Counted from the items: asks that are open or asked, open promises, and assignments at a question or a proposal.",
         items_src, "Show me everything on my PA's list that waits on me, oldest first.", [{"k": k, "v": ", ".join(f"{n} {st}" for st, n in sorted(v.items()))} for k, v in sorted(by.items())]),
        ("warn" if confirm else "good", str(len(confirm)), "Results to confirm", f"Oldest {oldest(confirm)}" if oldest(confirm) else "None waiting",
         "Assignments your PA reported that you have not confirmed or closed.", "A reported result stays on the list until you confirm or close it.",
         src("signals/items/assignment/"), "Show me the results my PA reported that I have not confirmed.", None),
        ("", str(len(items)), "Open items", by_kind or "The list is empty", "Everything on your PA's list now, by kind. Finished items are in the activity log, not here.",
         f"{plural(len(work), 'assignment')} queued or in progress with your PA.", items_src, "Show me my PA's list by kind and status.",
         [{"k": k, "v": ", ".join(f"{n} {st}" for st, n in sorted(v.items()))} for k, v in sorted(by.items())]),
        ("", "–" if no_log else f"{wk['received']} · {wk['reported']} · {wk['closed']}", "Received · reported · closed", no_log or "Assignments this week",
         "Assignments your PA received, reported on and closed since Monday, counted from the activity log.", since,
         log_src + " · pa.assignment.received, .reported, .closed", "Which assignments did my PA receive, report and close this week?", None),
        ("", "–" if no_log else str(wk["findings"]), "Findings posted", no_log or "This week", "Things your PA found and posted to you without being asked, since Monday.", since,
         log_src + " · pa.finding.posted", "What did my PA find and post to me this week?", None),
        ("", f"{med:g} h" if med is not None else "–", "Median time to report", f"Across {plural(pairs, 'assignment')}" if pairs else "No assignment has both lines yet",
         "The median time from an assignment's received line to its reported line.",
         "Only assignments with both lines in the activity log are counted; nothing is estimated." if pairs else (no_log or "No assignment in the activity log has both a received and a reported line yet."),
         log_src + " · pa.assignment.received → pa.assignment.reported", "How long does my PA take from receiving an assignment to reporting on it?", None),
    ]
    out["tiles"] = [{"cls": c, "v": v, "l": l, "s": s_, "detail": D.detail(kind="PA stat", project="Your PA", title=f"{l}: {v}", when=today.isoformat(),
                     sev={"crit": "critical", "warn": "watch"}.get(c, "clear"), pill=s_, what=what, why=why, facts=[{"k": "Now", "v": v}, {"k": "Detail", "v": s_}] + (facts or []),
                     source=source, prompt=pr)} for c, v, l, s_, what, why, source, pr, facts in tiles]

    # the 14 day bars: a day with any record on file ran; the older morning-run records still count for their days
    first = min(recs, default=None)
    began = min([d for d in (first, dt.date.fromisoformat(out["started"]) if out.get("started") else None) if d], default=None)
    for x in out["days"]:
        d = dt.date.fromisoformat(x["date"])
        rs = recs.get(d, [])
        if rs:
            text = L.summary(rs)
            x.update(state="ran", items=max(x.get("items") or 0, len([r for r in rs if r["kind"] != "packages"]) + sum(r["n"] for r in rs if r["kind"] == "packages")),
                     label=f"{d.strftime('%a %-d %b')}: {text}")
            x["detail"] = D.detail(kind="Routines", project="Your PA", title=x["label"], when=x["date"], sev="clear", pill="On record", what=f"On file for that day: {text.replace(' · ', ', ')}.",
                                   why="A run the ledger header holds, packages numbered that day, or a line in the activity log. Sweeps the header no longer holds are not counted.",
                                   facts=[{"k": "Records", "v": str(len(rs))}], source=f"{header_src} · {log_src}", prompt=f"What did my PA do on {x['date']}?")
        elif x["state"] == "missed" or (x["state"] == "before" and began and d >= began and d.weekday() < 5):
            x.update(state="missed", label=f"{d.strftime('%a %-d %b')}: no record")
            x["detail"] = D.detail(kind="Routines", project="Your PA", title=x["label"], when=x["date"], sev="watch", pill="No record", what="Nothing on file records a run that day.",
                                   why="This is not a claim that nothing ran: the ledger header keeps only its newest sweeps, and the routines began writing to the activity log on 2026-11-21.",
                                   source=f"{header_src} · {log_src}", prompt=f"Did my PA's routines run on {x['date']}? Check the routine history.")
    worked = [x for x in out["days"] if x["state"] in ("ran", "missed") and dt.date.fromisoformat(x["date"]).weekday() < 5]
    ran_n = sum(1 for x in worked if x["state"] == "ran")
    out["started"] = began.isoformat() if began else None

    # the routines: the last run of each, from the header
    last: dict = {}
    for r in L.runs(header):
        last.setdefault(r["kind"], []).append(r)
    rows = []
    for kind in ("sweep", "scout", "morning", "evening", "meeting-prep", "weekly"):
        got, name = last.get(kind) or [], L.RUN_LABEL[kind]
        at = str(got[-1]["at"])[:16].replace("T", " ") + ("" if not got or got[-1].get("local") else " UTC") if got else None
        sev, pill = ("clear", "On record") if got else ("watch", "No record")
        rows.append({"title": name, "sub": f"Last run {at}" + (f" · {len(got)} on file" if len(got) > 1 else "") if got else "–  · the ledger header holds no run", "sev": sev, "pill": pill,
                     "detail": D.detail(kind="Routine", project="Your PA", title=name, when=at or "", sev=sev, pill=pill, what=f"{name}: last run {at}." if got else f"{name}: no run in the ledger header.",
                                        why="Each routine writes its latest run to the ledger header when it finishes. The worker writes none, so it is not listed.",
                                        facts=[{"k": "Last run", "v": at}, {"k": "Runs the header holds", "v": str(len(got)) if got else None}, {"k": "Page", "v": got[-1].get("link") if got else None}],
                                        source=header_src, prompt=f"When did my PA's {name.lower()} last run, and what did it do?")})
    out["routines"] = rows + out["routines"]

    # sources: what the sweeps have read up to, in place of the older "Mail: not read" row
    cur = header.get("cursor") or {}

    def cursor_row(title, epoch):
        try:
            t = dt.datetime.fromtimestamp(float(epoch), dt.timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            t = None
        at = t.strftime("%Y-%m-%d %H:%M UTC") if t else None
        return {"title": title, "sub": f"Read up to {at}" if at else "–  · the ledger header holds no cursor", "sev": "clear" if at else "watch", "pill": "Read" if at else "No record",
                "detail": D.detail(kind="Source", project="Your PA", title=title, when=at or "", sev="clear" if at else "watch", pill="Read" if at else "No record",
                                   what=f"{title}: the sweeps have read up to {at}." if at else f"{title}: no cursor in the ledger header.",
                                   why="Your PA keeps titles, dates, ids and counts only; never message text.", source=header_src + " · cursor",
                                   prompt=f"Check that my PA can read {title.split(' ')[0]}, and show me how far it has read.")}

    older = []
    for r in out["sources"]:   # the older morning run's sources: kept only where a dated file exists, and dated when it is not today's
        day = r["detail"]["when"]
        if r["title"] == "Mail" or not day:
            continue
        older.append(dict(r, sub=r["sub"] if day == today.isoformat() else f"As read on {day}, by the older morning run"))
    out["sources"] = older + [cursor_row("Slack (sweeps)", cur.get("slack_ts")), cursor_row("Mail (sweeps)", cur.get("gmail_epoch"))]

    n = len(waiting)
    lead = f"{plural(n, 'item')} wait{'s' if n == 1 else ''} on you" if n else "Nothing waits on you"
    tail = f"; your PA left a record on {ran_n} of {len(worked)} working day{'s' if len(worked) != 1 else ''}." if worked else "; no working day is on record yet."
    out.update(source="ledger", verdict=f"<em>{lead}</em>{tail}", verdict_parts=["", lead, tail])
    return out
