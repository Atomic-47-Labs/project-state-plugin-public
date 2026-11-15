"""The My day page: a view model built from the run, rendered in the Project State Console look.

Layout and copy follow the mock-up (docs/09 section 2): a one-sentence verdict, the five-step
flow with a count and status on every step, compact stat cards, today in time order, late
work, the next working days, housekeeping, drafts to review, the lesson, and one next step.
Every colour is a Console token; dark viewers get the Console's Midnight palette.
"""
from __future__ import annotations

import datetime as dt
import html
from typing import Optional

import details as D
from pa_lib import parse_date

WEEKDAY = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _working_days_after(today: dt.date, n: int) -> list[dt.date]:
    out, d = [], today
    while len(out) < n:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return out


def _day_label(d: dt.date, today: dt.date) -> str:
    if d == today:
        return "Today"
    if d == today + dt.timedelta(days=1):
        return "Tomorrow"
    return WEEKDAY[d.weekday()]


def build_view(*, today: dt.date, profile: dict, signals: list[dict], horizon: dict, proposals: list[dict],
               intake_report: list[dict], run_time: str, review: dict, patterns: dict,
               lesson: Optional[dict], routines: Optional[list] = None,
               routine_summaries: Optional[list] = None, open_decisions: Optional[list] = None,
               watch_hits: Optional[list] = None) -> dict:
    tz_first = ((profile.get("person") or {}).get("name") or "").split(" ")[0]
    cands, questions, info = horizon["candidates"], horizon["questions"], horizon["info"]
    day = lambda s: parse_date(s.get("date"))

    meetings_today = sorted([c for c in cands if c["kind"] == "meeting" and day(c) == today], key=lambda c: c.get("time") or "")
    due_today = [c for c in cands + questions if c["kind"] != "meeting" and day(c) == today]
    late_mine = sorted([c for c in cands if c["kind"] != "meeting" and c.get("ownership") == "mine"
                        and day(c) and day(c) < today], key=lambda c: (-c["score"], c["date"]))
    soon = [today] + _working_days_after(today, 4)
    week_end = today + dt.timedelta(days=(6 - today.weekday()))
    unowned_week = [q for q in questions if day(q) and day(q) <= week_end]
    own_projects = {p["id"] for p in (profile.get("scope") or {}).get("projects") or [] if p.get("stance") in ("owner", "sponsor")}
    queue = [s for s in signals if s["kind"] == "queue-item" and s.get("project") in own_projects]
    oldest_queue = max([s.get("waiting_days") or 0 for s in queue], default=0)
    no_prep = [c for c in cands if c["kind"] == "meeting" and c.get("external") and day(c) and (day(c) - today).days <= 1]

    # Next working days: meetings, things due, and how many of those have no owner.
    next_days = []
    for d in soon[1:]:
        m = sum(1 for c in cands if c["kind"] == "meeting" and day(c) == d)
        due = [x for x in cands + questions + info if x["kind"] != "meeting" and day(x) == d and not x.get("starts")]
        unowned = sum(1 for x in due if x.get("ownership") == "unowned")
        mine = [x for x in due if x.get("ownership") == "mine"]
        sev = "critical" if unowned >= 3 else "at-risk" if unowned else "watch" if len(due) > 3 or mine else "clear"
        label = {"critical": "Collision", "at-risk": "No owner", "watch": "Watch", "clear": "Clear"}[sev]
        sub = (f"{'All' if unowned == len(due) else unowned} {'of them' if unowned == len(due) else 'of ' + str(len(due))} "
               f"without an owner") if unowned else (f"Yours: {mine[0]['title'][:60]}" if mine else "")
        next_days.append({"when": f"{WEEKDAY[d.weekday()][:3]} {d.day}", "title": f"{m} meetings · {len(due)} due",
                          "sub": sub, "sev": sev, "label": label, "unowned": unowned, "due": len(due), "date": d})

    # Verdict: the one sentence that tells the person what matters.
    worst = max(next_days, key=lambda n: (n["unowned"], n["due"]), default=None)
    to_review = review.get("to_review") or []
    proposed = patterns.get("proposed") or []
    if worst and worst["unowned"] >= 3:
        dname = WEEKDAY[worst["date"].weekday()]
        if worst["unowned"] == worst["due"]:
            verdict = (f"{dname} has {worst['due']} things due and ", "none has an owner", ".")
        else:
            verdict = (f"{dname} has {worst['unowned']} of {worst['due']} things due ", "without an owner", ".")
    elif unowned_week:
        n = len(unowned_week)
        verdict = (f"{n} crucial item{'s' if n != 1 else ''} this week ", "has no owner" if n == 1 else "have no owner", ".")
    elif to_review:
        verdict = (f"{len(to_review)} drafts are ", "ready for you", " to check and send.")
    elif late_mine:
        verdict = ("Start with ", late_mine[0]["title"], ".")
    else:
        verdict = ("Nothing urgent. ", "A clear day", ".")
    lede = [f"You have {len(meetings_today)} meeting{'s' if len(meetings_today) != 1 else ''} today."]
    if late_mine:
        lede.append(f"Your most overdue work is {late_mine[0]['title']}.")

    # The five-step flow. The first step with work waiting is "current".
    missing = [lbl for src, lbl in (("gcal", "calendar"), ("ps-today", "Project State"), ("crm-tasks", "CRM"))
               if src not in {r["source"] for r in intake_report if not r.get("error")}]
    soonest_q = min([day(q) for q in questions if day(q)], default=None)
    steps = [
        {"n": "1 Collect", "b": run_time, "sev": "watch" if missing else "clear",
         "pill": f"{len(missing)} source missing" if missing else "Done", "s": "Calendar, projects, CRM", "href": "#today"},
        {"n": "2 Look ahead", "b": str(len(cands)), "sev": "clear", "pill": "Ranked", "s": f"Items over {profile.get('horizon_days', 10)} days", "href": "#today"},
        {"n": "3 Assign", "b": str(len(questions)), "sev": ("clear" if not questions else "critical" if soonest_q and (soonest_q - today).days <= 2 else "watch"),
         "pill": "Done" if not questions else "No owner", "s": f"{len(unowned_week)} due this week" if questions else "Everything has an owner", "href": "#assign"},
        {"n": "4 Review", "b": str(len(to_review)), "sev": "at-risk" if to_review else "clear",
         "pill": "Waiting for you" if to_review else "Nothing waiting", "s": "Drafts prepared overnight", "href": "#review"},
        {"n": "5 Improve", "b": str(len(proposed) + (1 if lesson else 0)), "sev": "watch" if proposed or lesson else "clear",
         "pill": "Decision" if proposed else "Lesson" if lesson else "Nothing new", "s": "Automation and today's lesson", "href": "#improve"},
    ]
    current = next((i for i in (2, 3, 4) if steps[i]["sev"] != "clear"), None)
    for i, st in enumerate(steps):
        st["cls"] = "current" if i == current else ("done" if st["sev"] == "clear" or i < (current or 9) else "")
    next_step = {
        2: ("Give this week's unowned items an owner.", "Assign owners", "#assign"),
        3: (f"{len(to_review)} drafts are ready to check and send.", "Review drafts", "#review"),
        4: ("A repeated task has earned a decision." if proposed else "Today's lesson takes two minutes.", "Open Improve", "#improve"),
    }.get(current, ("Your day is in order.", "Back to the top", "#top"))

    stats = [
        {"v": len(meetings_today), "l": "Meetings today", "s": f"{sum(1 for m in meetings_today if m.get('external'))} with outside guests", "cls": ""},
        {"v": len(late_mine), "l": "Yours and late", "s": (f"Oldest is {(today - day(min(late_mine, key=lambda c: c['date']))).days} days late" if late_mine else "None"), "cls": "crit" if late_mine else "good"},
        {"v": len(unowned_week), "l": "No owner, this week", "s": f"{sum(1 for q in unowned_week if str(q.get('audience') or '').startswith('customer'))} go to customers", "cls": "crit" if unowned_week else "good"},
        {"v": len(queue), "l": "Drafts waiting", "s": f"Oldest has waited {oldest_queue} days" if queue else "None on your projects", "cls": "warn" if queue else "good"},
        {"v": len(no_prep), "l": "Meetings without prep", "s": "Outside guests, today and tomorrow", "cls": "warn" if no_prep else ""},
    ]

    # A meeting a routine will follow up says so on its row, like a calendar's routine card.
    on_routines = [r for r in (routines or []) if r.get("enabled")]

    def routine_for(m: dict) -> Optional[str]:
        import routines as rts   # local import: page stays usable without the routines module loaded
        hit = next((r for r in on_routines if rts.matches_meeting(r, m)), None)
        return hit["title"].split(" after ")[0].split(" when ")[0].lower() if hit else None

    today_rows = []
    for m in meetings_today:
        ext = m.get("external_attendees") or 0
        follow = routine_for(m)
        today_rows.append({"when": m.get("time") or "All day", "title": m["title"],
                           "sub": f"{m.get('attendees', 0)} people" + (f" · {ext} outside" if ext else "")
                                  + (f" · routine: {follow} after" if follow else ""),
                           "sev": "watch" if ext else "clear", "pill": "No prep" if ext else "Ready"})
        today_rows[-1]["detail"] = D.meeting(m, today_rows[-1])

    routine_rows = []
    for r in routine_summaries or []:
        if not r["enabled"]:
            sev, pill = "clear", "Off"
        elif r["last_outcome"] == "failed":
            sev, pill = "critical", "Last run failed"
        elif r["mode"] == "apply":
            sev, pill = "clear", "Runs itself"
        else:
            sev, pill = "watch", "You approve"
        last = f"last ran {r['last_at'][5:16].replace('T', ' ')} UTC, {r['last_outcome']}" if r["last_at"] else "has not run yet"
        routine_rows.append({"title": r["title"], "sub": f"{r['when']} · {last}", "sev": sev, "pill": pill})
        routine_rows[-1]["detail"] = D.routine(r, routine_rows[-1])
    for d in due_today:
        cust = str(d.get("audience") or "").startswith("customer")
        today_rows.append({"when": "Due", "title": d["title"], "sub": " · ".join(x for x in [(d.get("project") or "").split("/")[-1], "goes to a customer" if cust else ""] if x),
                           "sev": "critical" if cust or d.get("ownership") == "unowned" else "at-risk",
                           "pill": "No owner" if d.get("ownership") == "unowned" else "Today"})
        today_rows[-1]["detail"] = D.due(d, today_rows[-1], today)

    late_rows = [{"when": f"{(today - day(c)).days} days", "title": c["title"], "sub": (c.get("project") or "").split("/")[-1] or "CRM",
                  "sev": "critical" if (today - day(c)).days > 7 else "at-risk",
                  "pill": "Critical" if (today - day(c)).days > 7 else "At risk"} for c in late_mine[:4]]
    for r, c in zip(late_rows, late_mine):
        r["detail"] = D.late(c, r, today)

    assign_rows = [{"when": _day_label(day(q), today) if day(q) and day(q) >= today else (f"{(today - day(q)).days} days" if day(q) else "Open"),
                    "title": q["title"], "sub": " · ".join(x for x in [(q.get("project") or "").split("/")[-1], q["kind"],
                                                                       "goes to a customer" if str(q.get("audience") or "").startswith("customer") else ""] if x),
                    "sev": "critical" if day(q) and (day(q) - today).days <= 1 else "at-risk", "pill": "No owner"} for q in questions[:6]]
    for r, q in zip(assign_rows, questions):
        r["detail"] = D.assign(q, r)

    house_rows = [{"title": p["title"], "sub": p["detail"], "action": p["action"],
                   "sev": "critical" if p["weight"] >= 80 else "at-risk" if p["weight"] >= 65 else "watch"} for p in proposals[:4]]
    for r, pr in zip(house_rows, proposals):
        r["detail"] = D.house(pr, r)

    review_rows = [{"title": w["title"], "sub": f"{w['lane']} · {w['kind']}" + (f" · {len(w.get('unknowns') or [])} to check" if w.get("unknowns") else ""),
                    "when": w.get("needed_by") or "", "id": w["id"], "detail": D.review(w)} for w in to_review[:5]]
    for n in next_days:
        n["detail"] = D.next_day(n)
    running_rows = running_view(review)
    decision_rows = decisions_view(open_decisions or [])

    lights = [{"label": f"Collected {run_time}", "cls": ""}]
    for lbl in missing:
        lights.append({"label": f"No {lbl} data", "cls": "amber"})
    lights.append({"label": "Mail not read yet", "cls": "amber"})
    lights.append({"label": "Read-only", "cls": ""})

    return {"first": tz_first, "date": today, "verdict": verdict, "lede": " ".join(lede), "steps": steps,
            "stats": stats, "today": today_rows, "late": late_rows, "next_days": next_days, "assign": assign_rows,
            "house": house_rows, "review": review_rows, "proposed": [dict(x, detail=D.proposed_pattern(x)) for x in
            ({"key": p["key"], "desc": p.get("description"), "why": (p.get("proposal") or {}).get("why", ""), "counts": p.get("counts")} for p in proposed[:2])],
            "ladder": [{"rung": r, "n": len(patterns.get(r) or [])} for r in ("noticed", "prepared", "proposed", "supervised", "scheduled", "automatic")],
            "lesson": lesson, "next": next_step, "lights": lights, "late_total": len(late_mine), "assign_total": len(questions),
            "routines": routine_rows, "running": running_rows, "decisions": decision_rows,
            "watch": watch_view(watch_hits or [])}


def decisions_view(open_decisions: list[dict], now: Optional[dt.datetime] = None) -> list[dict]:
    """Decisions: questions only the owner can answer, oldest first. The PA recommends; it does not answer."""
    import decisions as dec   # local import: page stays usable without the decisions module loaded
    rows = []
    for d in sorted(open_decisions, key=lambda x: (x.get("created") or "", x.get("id") or "")):
        age = dec.age_days(d, now)
        late = age > dec.WAITING_DAYS
        rec = d.get("recommended")
        row = {"when": "Today" if age == 0 else f"{age} day{'s' if age != 1 else ''}", "title": d["question"], "id": d["id"],
               "sub": " · ".join(x for x in [f"Recommended: {rec}" if rec else "No recommendation",
                                              (d.get("from") or {}).get("work_order") or "", d["id"]] if x),
               "sev": "critical" if late else "at-risk", "pill": "Waiting on you" if late else "Your decision",
               "options": list(d.get("options") or []), "recommended": rec}
        row["detail"] = D.decision(d, row)
        rows.append(row)
    return rows


def watch_view(hits: list[dict]) -> list[dict]:
    """Addressed to you: what the owner's watches caught and the owner has not cleared."""
    rows = []
    for h in hits[:12]:
        became = (h.get("became") or {})
        pill = {"draft-reply": "Reply drafted", "file-decision": "Decision filed"}.get(became.get("kind"), "Addressed to you")
        row = {"when": (h.get("at") or h.get("first_seen") or "")[5:16].replace("T", " "), "title": h["reason"], "id": h["id"],
               "sub": " · ".join(x for x in [h.get("title") or "", became.get("ref") or "", h.get("link") or ""] if x),
               "sev": "at-risk" if h.get("kind") in ("dm", "mention", "review-request", "failed-check") else "watch", "pill": pill}
        row["detail"] = D.watch_hit(h, row)
        rows.append(row)
    return rows


RUNNING_PILL = {"waiting": ("critical", "Needs you"), "reported": ("at-risk", "Back, to check"),
                "dispatched": ("watch", "Waiting to be picked up"), "running": ("clear", "Running")}
RUNNING_ORDER = ("waiting", "reported", "dispatched", "running")


def running_view(review: dict) -> list[dict]:
    """Running for you: work the PA set in motion somewhere else. What needs the owner comes first."""
    orders = list(review.get("back_or_waiting") or []) + list(review.get("running") or [])
    orders.sort(key=lambda w: (RUNNING_ORDER.index(w["state"]) if w.get("state") in RUNNING_ORDER else 9, w.get("id", "")))
    rows = []
    for w in orders:
        run, wl = w.get("run") or {}, w.get("workload") or {}
        sev, pill = RUNNING_PILL.get(w.get("state"), ("watch", str(w.get("state"))))
        if w.get("state") == "dispatched" and wl.get("flight") == "cleared":
            pill = "Cleared to run"
        where = {"helper": "a helper", "session": "its own session", "schedule": "on a schedule", "loop": "a loop",
                 "workload": f"Claude Code · {wl.get('repo') or 'repository'}"}.get(run.get("where"), "")
        tail = (f"waits on {w['waiting_on']}" if w.get("state") == "waiting" and w.get("waiting_on")
                else f"result: {run['result']}" if run.get("result")
                else f"until {run['stop_when']}" if run.get("stop_when") else "")
        row = {"when": (run.get("started") or "")[5:10], "title": w["title"], "id": w["id"], "state": w.get("state"),
               "sub": " · ".join(x for x in [where, tail, w["id"]] if x), "sev": sev, "pill": pill}
        row["detail"] = D.running(w, row)
        rows.append(row)
    return rows


CSS = """
/* Layout: the Console page — top bar, kicker, verdict, five-step flow, compact stats, two columns of sections, next step, status bar. Tokens are the Console's (Terracotta light, Midnight dark). */
:root{--paper:#efe9df;--paper-side:#e9e2d6;--raised:#fbf9f5;--raised-2:#f5f2ec;--chip:#f1ede6;--ink:#252c37;--ink-2:#4a4540;--mid:#6a635f;--mid-2:#68635d;
--rule:#dcd4c7;--rule-soft:#e6dfd3;--terra:#b4530a;--terra-deep:#92400e;--terra-soft:#e8c9a8;--terra-wash:#f3e4d2;--on-terra:#fff;
--green:#2da957;--green-deep:#1c7a40;--green-wash:#ecfaf0;--amber:#c8861a;--amber-deep:#8a5a09;--amber-wash:#fbf0d8;--rose:#c0563b;--rose-deep:#9c3d27;--rose-wash:#f6e3dd;
--f-head:"Montserrat","Helvetica Neue",Arial,sans-serif;--f-body:Calibri,"Carlito","Segoe UI",Roboto,Arial,sans-serif;--f-mono:ui-monospace,SFMono-Regular,Menlo,monospace}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--paper:#14161b;--paper-side:#181b22;--raised:#20242d;--raised-2:#262b35;--chip:#2a2f3a;--ink:#eceff4;--ink-2:#c7cdd8;--mid:#9aa3b2;--mid-2:#8d93a0;
--rule:#333a47;--rule-soft:#2a303b;--terra:#e2703a;--terra-deep:#f2a06a;--terra-soft:#5a3a28;--terra-wash:#2a2018;--on-terra:#14161b;
--green:#34d399;--green-deep:#34d399;--green-wash:#14271e;--amber:#e0a93b;--amber-deep:#f0c060;--amber-wash:#2a2310;--rose:#e07a5f;--rose-deep:#f09070;--rose-wash:#2a1a14;color-scheme:dark}}
:root[data-theme="dark"]{--paper:#14161b;--paper-side:#181b22;--raised:#20242d;--raised-2:#262b35;--chip:#2a2f3a;--ink:#eceff4;--ink-2:#c7cdd8;--mid:#9aa3b2;--mid-2:#8d93a0;
--rule:#333a47;--rule-soft:#2a303b;--terra:#e2703a;--terra-deep:#f2a06a;--terra-soft:#5a3a28;--terra-wash:#2a2018;--on-terra:#14161b;
--green:#34d399;--green-deep:#34d399;--green-wash:#14271e;--amber:#e0a93b;--amber-deep:#f0c060;--amber-wash:#2a2310;--rose:#e07a5f;--rose-deep:#f09070;--rose-wash:#2a1a14;color-scheme:dark}
*{box-sizing:border-box}
body{background:var(--paper);color:var(--ink);font:14px/1.45 var(--f-body)}
a{color:var(--terra-deep)}
h1,h2,h3{font-family:var(--f-head);margin:0;letter-spacing:-.01em;text-wrap:balance}
:focus-visible{outline:2px solid var(--terra);outline-offset:2px}
.topnav{position:sticky;top:env(safe-area-inset-top,0px);z-index:5;min-height:48px;background:var(--paper-side);border-bottom:1px solid var(--rule);display:flex;align-items:center;gap:6px;flex-wrap:wrap;
padding-left:max(12px,env(safe-area-inset-left,0px));padding-right:max(12px,env(safe-area-inset-right,0px))}
body::before{content:"";position:fixed;inset:0 0 auto;height:env(safe-area-inset-top,0px);z-index:10;background:var(--paper-side)}
.wordmark{display:flex;align-items:center;gap:9px;font:700 13px var(--f-head);letter-spacing:.04em}
.diamond{width:9px;height:9px;background:var(--terra);transform:rotate(45deg)}
.vdiv{width:1px;height:20px;background:var(--rule);margin:0 4px}
.ctx{font:700 12px var(--f-head);color:var(--terra-deep)}
.nitem{min-height:44px;padding:0 12px;font:600 13.5px var(--f-head);color:var(--ink-2);display:inline-flex;align-items:center;text-decoration:none}
.nitem[aria-current]{background:var(--terra);color:var(--on-terra)}
.page{max-width:1400px;margin:0 auto;padding-block:22px 28px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));display:grid;gap:18px}
.kicker{font:12px var(--f-mono);color:var(--mid-2)}
.eyebrow{font:700 11px var(--f-head);letter-spacing:.14em;text-transform:uppercase;color:var(--mid)}
h1{font-weight:500;font-size:clamp(24px,3.2vw,32px);line-height:1.12;letter-spacing:-.02em}
h1 em{font-style:normal;background:linear-gradient(var(--terra-soft),var(--terra-soft)) no-repeat 0 1.02em/100% .16em}
h2{font-size:14px;font-weight:700}
.lede{font-size:16px;color:var(--ink-2);max-width:70ch;margin:0}
.stepper{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
.step{display:grid;gap:4px;align-content:start;padding:10px 12px;border:1px solid var(--rule);border-top:3px solid var(--rule);border-radius:6px;background:var(--raised);color:var(--ink);text-decoration:none;min-height:44px}
.step.done{border-top-color:var(--green)}.step.current{border-top-color:var(--terra);background:var(--terra-wash)}
.step .n{font:700 11px var(--f-head);letter-spacing:.1em;text-transform:uppercase;color:var(--mid)}
.step b{font:700 20px/1.1 var(--f-head)}.step .s{font-size:12px;color:var(--ink-2)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:6px}
.stat{padding:6px 10px;display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-areas:"v l" "v s";column-gap:10px;row-gap:1px;align-items:center;background:var(--raised);border:1px solid var(--rule)}
.stat .l{grid-area:l;align-self:end;font:700 11px/1.2 var(--f-head);letter-spacing:.06em;text-transform:uppercase;color:var(--mid)}
.stat .v{grid-area:v;font:700 22px/1 var(--f-head);min-width:1.5em;text-align:center;font-variant-numeric:tabular-nums}
.stat .s{grid-area:s;align-self:start;font-size:11.5px;line-height:1.25;color:var(--mid)}
.stat.crit .v{color:var(--rose-deep)}.stat.warn .v{color:var(--amber-deep)}.stat.good .v{color:var(--green-deep)}
.grid-2{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:16px;align-items:start}
.col{display:grid;gap:16px;min-width:0}
.section{background:var(--raised);border:1px solid var(--rule);box-shadow:0 1px 2px rgba(0,0,0,.05);min-width:0;scroll-margin-top:60px}
.section-head{padding:11px 18px;border-bottom:1px solid var(--rule-soft);display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:baseline}
.sub{font-size:12px;color:var(--mid-2)}
.row{display:grid;grid-template-columns:72px minmax(0,1fr) auto;gap:4px 12px;align-items:center;padding:9px 18px;border-top:1px solid var(--rule-soft)}
.row.r2{grid-template-columns:minmax(0,1fr) auto}
.section-head + .row,.section-head + .rows .row:first-child{border-top:0}
.when{font:11.5px var(--f-mono);color:var(--mid)}
.t{overflow-wrap:anywhere}
.empty{padding:12px 18px;color:var(--mid-2);font-style:italic;font-size:13px}
.sev{display:inline-flex;align-items:center;gap:6px;font:600 11px var(--f-head);letter-spacing:.08em;text-transform:uppercase;padding:3px 9px;border-radius:999px;white-space:nowrap;justify-self:start}
.sev::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}
.sev.clear{background:var(--green-wash);color:var(--green-deep)}.sev.watch{background:var(--amber-wash);color:var(--amber-deep)}.sev.at-risk{background:var(--terra-wash);color:var(--terra-deep)}.sev.critical{background:var(--rose-wash);color:var(--rose-deep)}
.meter{height:6px;background:var(--rule);border-radius:3px;overflow:hidden}.meter span{display:block;height:100%;background:var(--terra)}
.ladder{list-style:none;margin:0;padding:12px 18px;display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:6px}
.ladder li{padding:7px 10px;border:1px solid var(--rule);border-top:3px solid var(--rule);border-radius:6px;display:grid;gap:2px}
.ladder li.on{border-top-color:var(--terra);background:var(--terra-wash)}.ladder li.auto{border-top-color:var(--green)}
.ladder b{font:700 18px var(--f-head)}.ladder span{font:700 10.5px var(--f-head);letter-spacing:.08em;text-transform:uppercase;color:var(--mid)}
.lesson{padding:14px 18px 16px;display:grid;gap:8px}
.lesson ol{margin:0;padding-left:20px;display:grid;gap:4px}
.callout{border-radius:9px;padding:12px 15px;background:var(--terra-wash);border:1px solid var(--terra-soft);color:var(--terra-deep);display:flex;flex-wrap:wrap;gap:12px;justify-content:space-between;align-items:center;font-size:14px}
.btn{font:600 12.5px var(--f-head);min-height:44px;padding:0 16px;border-radius:6px;background:var(--terra);color:var(--on-terra);border:0;display:inline-flex;align-items:center;text-decoration:none}
.statusbar{background:var(--raised);border-top:1px solid var(--rule);padding-block:7px;padding-left:max(14px,env(safe-area-inset-left,0px));padding-right:max(14px,env(safe-area-inset-right,0px));display:flex;flex-wrap:wrap;gap:6px 18px;font:600 11px var(--f-head);text-transform:uppercase;letter-spacing:.06em;color:var(--mid-2)}
.light{width:7px;height:7px;border-radius:50%;background:var(--green);display:inline-block;margin-right:6px}.light.amber{background:var(--amber)}
@media (max-width:560px){.row{grid-template-columns:1fr}.row .sev{justify-self:start}}
"""


def _e(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def _rows(rows: list[dict], empty: str, two: bool = False) -> str:
    if not rows:
        return f'<p class="empty">{_e(empty)}</p>'
    out = []
    for r in rows:
        sub = f'<br><span class="sub">{_e(r["sub"])}</span>' if r.get("sub") else ""
        pill = f'<span class="sev {r["sev"]}">{_e(r["pill"])}</span>' if r.get("pill") else ""
        if two:
            out.append(f'<div class="row r2"><span class="t">{_e(r["title"])}{sub}</span>{pill}</div>')
        else:
            out.append(f'<div class="row"><span class="when">{_e(r.get("when"))}</span><span class="t">{_e(r["title"])}{sub}</span>{pill}</div>')
    return "".join(out)


def to_html(v: dict, generated: str) -> str:
    d = v["date"]
    pre, em, post = v["verdict"]
    cur_attr = ' aria-current="step"'
    steps = "".join(
        f'<li><a class="step {s["cls"]}" href="{s["href"]}"{cur_attr if s["cls"] == "current" else ""}>'
        f'<span class="n">{_e(s["n"])}</span><b>{_e(s["b"])}</b><span class="sev {s["sev"]}">{_e(s["pill"])}</span>'
        f'<span class="s">{_e(s["s"])}</span></a></li>' for s in v["steps"])
    stats = "".join(f'<div class="stat {s["cls"]}"><span class="v">{_e(s["v"])}</span><span class="l">{_e(s["l"])}</span>'
                    f'<span class="s">{_e(s["s"])}</span></div>' for s in v["stats"])
    nd = [{"when": n["when"], "title": n["title"], "sub": n["sub"], "sev": n["sev"], "pill": n["label"]} for n in v["next_days"]]
    house = "".join(f'<div class="row r2"><span class="t">{_e(h["title"])}<br><span class="sub">{_e(h["sub"])} · Proposed: {_e(h["action"])}</span></span>'
                    f'<span class="sev {h["sev"]}">To do</span></div>' for h in v["house"])
    review = "".join(f'<div class="row"><span class="when">{_e(r["when"])}</span><span class="t">{_e(r["title"])}<br>'
                     f'<span class="sub">{_e(r["sub"])} · {_e(r["id"])}</span></span><span class="sev at-risk">To review</span></div>' for r in v["review"])
    ladder = "".join(f'<li class="{"on" if l["rung"] == "proposed" and l["n"] else "auto" if l["rung"] == "automatic" and l["n"] else ""}">'
                     f'<span>{_e(l["rung"])}</span><b>{l["n"]}</b></li>' for l in v["ladder"])
    proposed = "".join(f'<div class="row r2"><span class="t">{_e(p["desc"])}<br><span class="sub">{_e(p["why"])}</span></span>'
                       f'<span class="sev watch">Your decision</span></div>' for p in v["proposed"])
    lesson = ""
    if v["lesson"]:
        L = v["lesson"]
        steps_html = "".join(f"<li>{_e(s)}</li>" for s in L["steps"]) if L["steps"] else ""
        prog = L["progress"]
        lesson = (f'<section class="section" id="lesson"><div class="section-head"><h2>Today\'s lesson · {L["minutes"]} minutes</h2>'
                  f'<span class="sev watch">{_e(prog["track"].capitalize())} {prog["learned"]} of {prog["total"]}</span></div>'
                  f'<div class="lesson"><b style="font:600 16px var(--f-head)">{_e(L["title"])}</b><span>{_e(L["why_now"])}</span>'
                  + (f"<ol>{steps_html}</ol>" if steps_html else '<span class="sub">Ask Claude: "show me how" for the steps.</span>')
                  + ('<span class="sub">Shown three times without the step being done. Ask for a walk-through instead.</span>' if L["stuck"] else "")
                  + "</div></section>")
    themes_html = ""
    T = v.get("themes")
    if T and T.get("top"):
        when = "This week" if T.get("current") else f"Last week ({T.get('label') or T.get('week')})"
        rows = [{"title": t["name"], "sub": " · ".join(x for x in [t.get("so_what") or t.get("description") or "",
                 "also in your notebooks" if t.get("notebook") else ""] if x),
                 "sev": {"primary": "critical", "emerging": "watch"}.get(t["weight"], "clear"),
                 "pill": f'{t["weight"].capitalize()} · {t["trajectory"]}'} for t in T["top"]]
        themes_html = (f'<section class="section" id="themes"><div class="section-head"><h2>Your themes</h2>'
                       f'<span class="sub">{_e(when)} · only you see these</span></div>{_rows(rows, "", two=True)}</section>')
    lights = "".join(f'<span><span class="light {l["cls"]}"></span>{_e(l["label"])}</span>' for l in v["lights"] if l["label"])
    dec_rows = v.get("decisions") or []        # absent in a brief written before decisions existed
    decisions_html = (f'<section class="section" id="decisions"><div class="section-head"><h2>Decisions</h2>'
                      f'<span class="sub">{len(dec_rows)} waiting on you · your PA recommends, you decide</span></div>{_rows(dec_rows, "")}</section>') if dec_rows else ""
    watch_rows = v.get("watch") or []
    watch_html = (f'<section class="section" id="watch"><div class="section-head"><h2>Addressed to you</h2>'
                  f'<span class="sub">{len(watch_rows)} from your watches · checked every hour</span></div>{_rows(watch_rows, "")}</section>') if watch_rows else ""
    run_rows = v.get("running") or []          # absent in a brief written before the PA could hold running work
    needs = sum(1 for r in run_rows if r.get("state") in ("waiting", "reported"))
    running_html = (f'<section class="section" id="running"><div class="section-head"><h2>Running for you</h2>'
                    f'<span class="sub">{len(run_rows)} under way{f" · {needs} need you" if needs else ""}</span></div>{_rows(run_rows, "")}</section>') if run_rows else ""
    nxt_text, nxt_btn, nxt_href = v["next"]
    return f"""<title>{_e(v['first'])}'s Morning Brief</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Montserrat:wght@400;500;600;700&family=Carlito:wght@400;700&display=swap">
<style>{CSS}</style>
<nav class="topnav" aria-label="Console" id="top"><span class="wordmark"><span class="diamond"></span>PROJECT·STATE</span><span class="vdiv"></span>
<span class="ctx">{_e(v['first'])}'s PA · private</span><span class="vdiv"></span>
<a class="nitem" href="#top" aria-current="page">My day</a><a class="nitem" href="#review">Review</a><a class="nitem" href="#improve">Improve</a></nav>
<main class="page">
<div style="display:grid;gap:6px"><span class="kicker">{_e(v['first'])}'s PA / {_e(WEEKDAY[d.weekday()])} {d.day} {d.strftime('%B %Y')}</span>
<span class="eyebrow">My day</span><h1>{_e(pre)}<em>{_e(em)}</em>{_e(post)}</h1><p class="lede">{_e(v['lede'])}</p></div>
<ol class="stepper" aria-label="Today's flow">{steps}</ol>
<div class="stats">{stats}</div>
{decisions_html}
{running_html}
{watch_html}
<div class="grid-2">
<div class="col">
<section class="section" id="today"><div class="section-head"><h2>Your day</h2><span class="sub">In time order</span></div>{_rows(v['today'], 'No meetings and nothing due today.')}</section>
<section class="section" id="assign"><div class="section-head"><h2>Needs an owner</h2><span class="sub">{len(v['assign'])} of {v['assign_total']} shown</span></div>{_rows(v['assign'], 'Everything due has an owner.')}</section>
<section class="section"><div class="section-head"><h2>Tidying your PA suggests</h2><span class="sub">Nothing changes until you accept it</span></div>{house or '<p class="empty">Nothing to tidy.</p>'}</section>
</div>
<div class="col">
<section class="section"><div class="section-head"><h2>Late and yours</h2><span class="sub">{min(4, v['late_total'])} of {v['late_total']}</span></div>{_rows(v['late'], 'Nothing of yours is late.')}</section>
<section class="section"><div class="section-head"><h2>The next working days</h2><span class="sub">Meetings · due · no owner</span></div>{_rows(nd, 'Nothing dated.')}</section>
<section class="section" id="review"><div class="section-head"><h2>Prepared for you</h2><span class="sub">Nothing is sent until you send it</span></div>{review or '<p class="empty">No drafts yet. Drafting starts when your PA is on tier B.</p>'}</section>
{themes_html}
<section class="section" id="improve"><div class="section-head"><h2>Improve</h2><span class="sub">Where repeated tasks stand</span></div><ol class="ladder" aria-label="Automation ladder">{ladder}</ol>{proposed}</section>
<section class="section" id="routines"><div class="section-head"><h2>Routines</h2><span class="sub">Checked every hour, 08:00 to 18:00</span></div>{_rows(v['routines'], 'No routines yet. Ask Claude: "automate this".', two=True)}</section>
{lesson}
</div></div>
<div class="callout"><span><b style="font-family:var(--f-head)">Next:</b> {_e(nxt_text)}</span><a class="btn" href="{nxt_href}">{_e(nxt_btn)}</a></div>
</main>
<div class="statusbar">{lights}<span>Built {_e(generated)}</span></div>
"""
