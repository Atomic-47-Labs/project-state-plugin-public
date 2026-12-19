"""The week map: one week of the PA drawn as layers over time. What was on the schedule, what ran, what the person
did, and what the week resolved into as themes.

Every mark is either a record the PA wrote (a run in runs/, a routine run in routines/, the flight log in weekly/,
the themes snapshot in themes/, a verdict on a work order) or a slot on its schedule (the morning run, the hourly
check, a scheduled routine). A slot with no record is shown as such, never filled in:

    ran      a record exists                       missed   the slot passed with no record
    before   the slot passed before the PA started  next     the slot is still to come
    yours    something the person did (a meeting, a verdict)

Times are the person's own (profile person.timezone). A mark's position is {"d": 0..6 from Monday, "h": hour of day}.
Works on both layouts, like stats.py: the local PA folder and the private project the PA syncs to.

When the project keeps the chief-of-staff ledger (ledger_items.py), the schedule layers are records only: the runs the
ledger header holds, the pa.* lines of the activity log, and the packages numbered each day. The older morning-run and
hourly-check slots are not drawn as missed, because those tasks are no longer what runs; a run they did record still
shows. A weekday with no record at all is marked "no record", which is not a claim that nothing ran: the header keeps
only its newest sweeps. The safety-net layer is left out, since it is worked out from the older run log.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

import details as D
import ledger_items as L
import stats
from pa_lib import parse_ts
from weekly import iso_week, monday_of

TICK_HOURS = range(8, 19)   # the hourly check, 08:00 to 18:00 on weekdays (pa-routines)
DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
STATE_PILL = {"ran": "Ran", "missed": "Did not run", "before": "Not started", "next": "To come", "yours": "Yours"}
STATE_SEV = {"ran": "clear", "missed": "critical", "before": "watch", "next": "watch", "yours": "clear"}
PREP_KINDS = ("meeting-prep", "prep-note")   # the same as the Day map (daymap.py)
WAITING = ("prepared", "presented")
# words too common in titles to connect two items by
STOP = frozenset("about after before check confirm draft email final follow meeting notes project report review send sync update weekly with your".split())


def _dur(m: float) -> str:
    m = int(round(m))
    return f"{m} min" if m < 60 else f"{m // 60}h {m % 60:02d}m"


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"^\s*prep( note)?\s*:\s*", "", str(s or "").lower())).strip()


def _hm(h: float) -> str:
    m = int(round(h * 60))
    return f"{m // 60:02d}:{m % 60:02d}"


def _clock(s: str, default: float) -> float:
    try:
        hh, mm = str(s).split(":")
        return int(hh) + int(mm) / 60
    except (ValueError, AttributeError):
        return default


def compute(base: Path, today: dt.date, layout: str = "local", now: Optional[dt.datetime] = None) -> dict:
    f = stats.Files(base, layout)
    profile = f.yaml("profile.yaml", {}) or {}
    runs = stats._runs(f)
    week = iso_week(today)
    log = f.json(f"weekly/{week}.json")
    snap = f.json(f"themes/{week}.json")
    if isinstance(snap, dict) and not snap.get("measured"):   # written by the cloud weekly routine: measured and checked here
        import themes as T
        snap = T.complete(f.p("themes").parent, snap)[0]
    led = L.load(f)
    has_ledger = L.exists(led)
    if not profile and not runs and not log and not has_ledger:
        return {"week": None}

    tzname = (profile.get("person") or {}).get("timezone")
    tz = dt.timezone.utc
    if tzname and ZoneInfo is not None:
        try:
            tz = ZoneInfo(tzname)
        except Exception:
            pass
    mon = monday_of(today)
    src = (lambda p: f"pa/{p}") if layout == "cloud" else (lambda p: p)

    def pos(ts) -> Optional[dict]:
        """A timestamp as a place in this week, in the person's own time. None when it is another week's."""
        t = ts if isinstance(ts, dt.datetime) else parse_ts(str(ts)) if ts else None
        if t is None:
            return None
        t = t.astimezone(tz)
        d = (t.date() - mon).days
        return {"d": d, "h": round(t.hour + t.minute / 60, 2)} if 0 <= d <= 6 else None

    num = lambda p: p["d"] + p["h"] / 24
    if now is None:
        now = dt.datetime.now(tz) if dt.datetime.now(tz).date() == today else dt.datetime.combine(today, dt.time(23, 59), tz)
    now_p = pos(now) or {"d": 6, "h": 23.98}

    # every record of this week, in local time
    events = []
    for day in sorted(runs):
        for x in runs[day]:
            p = pos(x.get("ts"))
            if p:
                events.append((p, x))
    all_ts = [parse_ts(x.get("ts")) for day in runs for x in runs[day] if x.get("ts")]
    started = min((t for t in all_ts if t), default=None)
    started_n = None
    if started:
        sd = (started.astimezone(tz).date() - mon).days
        started_n = sd + (started.astimezone(tz).hour + started.astimezone(tz).minute / 60) / 24   # may be below 0: an earlier week

    def slot_state(p: dict) -> str:
        if num(p) > num(now_p):
            return "next"
        return "before" if started_n is None or num(p) < started_n else "missed"

    def mark(layer, p, label, state, det, shape="pill", end=None):
        m = {"key": f"k{len(keyed)}", "layer": layer, "d": p["d"], "h": p["h"], "label": label, "state": state, "shape": shape, "detail": det}
        keyed.append(m)
        if end is not None:
            m["h2"] = end
        return m

    def det(kind, title, p, state, what, why, facts=None, source="", prompt="", pill=None, sev=None):
        return D.detail(kind=kind, project="Your PA", title=title, when=f"{DAY[p['d']]} {_hm(p['h'])}", sev=sev or STATE_SEV[state],
                        pill=pill or STATE_PILL[state], what=what, why=why, facts=facts, source=source, prompt=prompt)

    marks: list[dict] = []
    keyed: list[dict] = []   # every mark that opens a detail, in the order made; its place is its key
    orders = [o for o in (f.yaml(str(p.relative_to(f.p("work-orders").parent)), {}) for p in f.glob("work-orders", "*.yaml")) if isinstance(o, dict)]
    reasons_of = lambda c: [x for x in c.get("points") or [] if isinstance(x, dict) and x.get("label")] or [{"label": str(r)} for r in c.get("reasons") or c.get("ps_reasons") or []]
    score_of = lambda c: c.get("score") if isinstance(c.get("score"), (int, float)) else c.get("ps_score") if isinstance(c.get("ps_score"), (int, float)) else None
    # a record the Console can open: the PA's own files when they live in the person's private project, or an item's
    # file in its own project
    own_record = lambda path, label=None: {"path": src(path), **({"label": label} if label else {})} if layout == "cloud" else None
    days = [{"label": f"{DAY[i]} {(mon + dt.timedelta(days=i)).day}", "date": (mon + dt.timedelta(days=i)).isoformat()} for i in range(7)]

    # ── you: the week's meetings, from the flight log; verdicts, from the work orders ─────────────
    threads = {k: v.get("name", k) for k, v in ((log or {}).get("threads") or {}).items()}
    meetings = (log or {}).get("meetings") or []
    # the calendar: every event the morning runs read from Google Calendar (horizon/<day>.json, which looks ten days
    # ahead, so the rest of the week is there too), then the flight log's meetings for the days before the PA started
    cal: list = []
    for i in range(7):
        hz = f.json(f"horizon/{days[i]['date']}.json")
        if not isinstance(hz, dict) or days[i]["date"] > today.isoformat():
            continue
        for c in (hz.get("candidates") or []) + (hz.get("info") or []):
            if c.get("kind") != "meeting":
                continue
            p = pos(c.get("start_at")) if c.get("start_at") else None
            if p is None:
                try:
                    d = (dt.date.fromisoformat(str(c.get("date"))[:10]) - mon).days
                except ValueError:
                    continue
                if not 0 <= d <= 6:
                    continue
                p = {"d": d, "h": _clock(c.get("time"), 9.0)}
            e = pos(c.get("end_at")) if c.get("end_at") else None
            ext = int(c.get("external_attendees") or 0)
            row = {"p": p, "end": e["h"] if e and e["d"] == p["d"] else p["h"] + 0.5, "title": c.get("title") or "Meeting", "source": D._source(c), "c": c,
                   "facts": [{"k": "People", "v": str(c.get("attendees") or "")}, {"k": "Outside guests", "v": str(ext) if ext else None}, {"k": "Repeats", "v": "Yes" if c.get("recurring") else None}],
                   "why": "On your Google Calendar; read by the morning run." + (" It has outside guests, so a next-steps routine can follow it." if ext else "")}
            cal = [x for x in cal if not (x["p"]["d"] == p["d"] and abs(x["p"]["h"] - p["h"]) < 0.26 and x["title"] == row["title"])] + [row]   # a later run's copy replaces an earlier one
    for m in meetings:
        try:
            p = {"d": int(m["day"]), "h": float(m["start"])}
            end = float(m.get("end") or p["h"] + 0.5)
        except (KeyError, TypeError, ValueError):
            continue
        if any(x["p"]["d"] == p["d"] and abs(x["p"]["h"] - p["h"]) < 0.26 for x in cal):
            continue
        cal.append({"p": p, "end": end, "title": m.get("title") or "Meeting", "source": src(f"weekly/{week}.json · meetings"),
                    "facts": [{"k": "Workstream", "v": threads.get(m.get("thread"), m.get("thread"))}], "why": "From this week's flight log. Meetings are evidence for your themes."})
    week_from = mon - dt.timedelta(days=7)
    for x in sorted(cal, key=lambda x: num(x["p"])):
        p, title, c = x["p"], x["title"], x.get("c") or {}
        st = "next" if num(p) > num(now_p) else "yours"
        ext = int(c.get("external_attendees") or 0)
        # the prep note for it: a work order of a prep kind whose title names the meeting, made in the last two weeks
        o = next((o for o in orders if o.get("kind") in PREP_KINDS and o.get("state") not in ("dismissed", "expired", "closed") and _norm(o.get("title")) and _norm(title)
                  and (_norm(o.get("title")) in _norm(title) or _norm(title) in _norm(o.get("title")))
                  and ((parse_ts(str(o.get("created"))) or now).astimezone(tz).date() >= week_from)), None)
        unread = bool(o) and o.get("state") in WAITING and not o.get("verdict")
        no_prep = st == "next" and bool(ext) and not o
        d_ = det("Calendar event", title, p, st, f"{title}, {_hm(p['h'])} to {_hm(x['end'])}.", x["why"], facts=x["facts"], source=x["source"],
                 prompt=(f"Prepare me for \"{title}\" on {days[p['d']]['label']}: who is in it, what is open with them, and what I should bring." if st == "next" else
                         f"What came out of \"{title}\" on {days[p['d']]['label']}, and what do I owe from it?") + D.NOSEND,
                 pill="No prep" if no_prep else "Prep ready" if unread and st == "next" else "Coming up" if st == "next" else "Yours", sev="watch" if no_prep else None)
        d_["when"] = f"{DAY[p['d']]} {_hm(p['h'])} to {_hm(x['end'])}" + (" · outside guests" if ext else "")
        d_["tags"] = [t for t in ({"t": "meeting"}, ({"t": "outside guests"} if ext else {"t": "internal"}) if c else None, {"t": _dur((x["end"] - p["h"]) * 60)},
                                  {"t": "no prep", "tone": "bad"} if no_prep else {"t": "prep ready" if unread else f"prep {o.get('verdict') or o.get('state')}"} if o else None) if t]
        if c:
            d_["reasons"], d_["score"] = [r for r in reasons_of(c) if not (o and r.get("label") == "no prep yet")], score_of(c)   # ranked before the note was written
        if o:
            made = (parse_ts(str(o.get("created"))) or now).astimezone(tz)
            start = dt.datetime.combine(mon + dt.timedelta(days=p["d"]), dt.time(int(p["h"]), int(round(p["h"] % 1 * 60)) % 60), tz)
            span = (start - made).total_seconds()
            pct = 100 if span <= 0 else max(0, min(100, round(100 * (now - made).total_seconds() / span)))
            d_["meter"] = {"title": "Prep: drafted, not yet read" if unread else f"Prep: {o.get('verdict') or o.get('state')}", "pct": pct,
                           "left": f"drafted {DAY[made.weekday()]} {made.day}", "right": f"meeting {_hm(p['h'])}", "tone": "bad" if unread and st != "next" else None}
            d_["what"] = (f"Your PA drafted a prep note on {made.strftime('%A')}. " + ("You have not opened it." if st == "next" else "It was not opened before the meeting.")) if unread else \
                         f"{d_['what']} Its prep note was {o.get('verdict') or o.get('state')}."
            d_["facts"] = d_["facts"] + [{"k": "Prep", "v": f"{o.get('id')} · {'ready, unread' if unread else o.get('verdict') or o.get('state')}"}]
            d_["record"] = own_record(f"work-orders/{o.get('id')}.yaml", "Open the prep note")
        elif no_prep:
            d_["what"] += " It has outside guests and nothing is prepared."
            d_["act"] = D.act("Prepare a prep note", "docs", "prep-note", "write a prep note for this meeting into your drafts.")
        m_ = mark("you", p, f"{_hm(p['h'])} {title[:26]}{'…' if len(title) > 26 else ''}{' · no prep' if no_prep else ''}", "missed" if no_prep else st, d_)
        m_["_title"], m_["_wo"] = title, (o or {}).get("id")
        marks.append(m_)
    verdicts = 0
    for o in orders:
        p = pos(o.get("verdict_at")) if isinstance(o, dict) and o.get("verdict") else None
        if not p:
            continue
        verdicts += 1
        by_you = o["verdict"] != "expired"
        m_ = mark("improve", p, o["verdict"], "yours" if by_you else "missed",
                          det("Your decision" if by_you else "Expired draft", o.get("title") or o.get("id") or "", p, "yours" if by_you else "missed",
                              f"The draft \"{o.get('title')}\" was {o['verdict']}.", "Each decision teaches your PA what to prepare and how far it may go alone.",
                              facts=[{"k": "Lane", "v": o.get("lane")}, {"k": "Kind", "v": o.get("kind")}, {"k": "What changed", "v": o.get("edit_summary")}],
                              source=src(f"work-orders/{o.get('id')}.yaml"), prompt=f"Show me the draft {o.get('id')} and what I decided.", pill=o["verdict"].capitalize()), "dot")
        m_["detail"]["tags"] = [{"t": "your decision" if by_you else "expired", "tone": None if by_you else "bad"}, {"t": f"lane: {o.get('lane')}"}, {"t": str(o.get("kind") or "draft").replace("-", " ")}]
        m_["detail"]["record"] = own_record(f"work-orders/{o.get('id')}.yaml")
        m_["_title"], m_["_wo"] = o.get("title"), o.get("id")
        marks.append(m_)

    # ── project work: the dated items each morning's run ranked (milestones, reports, risks, CRM tasks), on the day
    # each is due. From horizon/<day>.json. An item still on the latest list after its day is late; one the latest
    # list no longer carries was settled or moved. At most five a day are drawn, the highest ranked first. ──────────
    seen: dict = {}
    latest_ids: set = set()
    for i in range(7):
        hz = f.json(f"horizon/{days[i]['date']}.json")
        if not isinstance(hz, dict) or days[i]["date"] > today.isoformat():
            continue
        latest_ids = set()
        for c in (hz.get("candidates") or []) + (hz.get("questions") or []):
            if c.get("kind") in (None, "meeting", "digest-note") or not c.get("date") or not c.get("id"):
                continue
            key = (c.get("project"), c.get("title"), str(c.get("date"))[:10])   # the same item can come back under a new id
            seen[key] = c
            latest_ids.add(key)
    work_n = late_n = 0
    by_day: dict = {}
    carried = []
    for key, c in seen.items():
        try:
            due_on = dt.date.fromisoformat(str(c["date"])[:10])
        except ValueError:
            continue
        d = (due_on - mon).days
        if d < 0:
            if key in latest_ids:
                carried.append(c)
        elif d <= 6:
            by_day.setdefault(d, []).append(c)
    score = lambda c: -(c.get("score") or c.get("ps_score") or 0)

    def work_mark(c, d):
        p = {"d": d, "h": _clock(c.get("time"), 9.0)}
        open_ = (c.get("project"), c.get("title"), str(c.get("date"))[:10]) in latest_ids
        st = "next" if num(p) > num(now_p) else "missed" if open_ else "ran"
        pill = {"next": "Due", "missed": "Late", "ran": "Off the list"}[st]
        row = {"sev": {"next": "watch", "missed": "critical", "ran": "clear"}[st], "pill": pill, "when": f"{max(0, (today - mon).days - d)}d"}
        det_ = D.late(c, row, today) if st == "missed" and row["when"] != "0d" else D.due(c, row, today)
        if st == "ran":
            det_ = dict(det_, why="It was on an earlier morning's list this week and is not on the latest one: it was settled or moved. " + det_["why"])
        due_on = mon + dt.timedelta(days=d)
        late_days = (today - due_on).days if st == "missed" else 0
        own = {"mine": "yours", "unowned": "no owner"}.get(c.get("ownership")) or (str(c.get("owner")) if c.get("owner") else None)
        due_label = f"due {DAY[d]} {due_on.day} {due_on.strftime('%b')}"
        det_ = dict(det_, due=due_label + (f" · {late_days} day{'s' if late_days != 1 else ''} late" if late_days > 0 else " · today" if st == "missed" else ""),
                    tags=[t for t in ({"t": pill.lower(), "tone": "bad" if st == "missed" else None}, {"t": str(c.get("kind") or "item").replace("-", " ")}, {"t": own} if own else None,
                                      {"t": D._proj(c)}) if t],
                    late={"days": late_days, "from": due_label} if late_days > 0 else None,
                    reasons=reasons_of(c), score=score_of(c),
                    record={"path": str(c["ref"]), "project": str(c["project"])} if str(c.get("source") or "").startswith("ps") and c.get("ref") and c.get("project") else None)
        name = str(c.get("title") or "")
        return dict(mark("work", p, f"{D._proj(c)} · {name[:30]}{'…' if len(name) > 30 else ''}", st, det_), group=c.get("project") or D._proj(c), _title=name)

    for d, items in sorted(by_day.items()):
        items.sort(key=score)
        for c in items[:5]:
            m = work_mark(c, d)
            work_n += 1
            late_n += m["state"] == "missed"
            marks.append(m)
        if len(items) > 5:
            rest = items[5:]
            p = {"d": d, "h": 15.0}
            st = "next" if num(p) > num(now_p) else "missed" if any((c.get("project"), c.get("title"), str(c.get("date"))[:10]) in latest_ids for c in rest) else "ran"
            marks.append(mark("work", p, f"+{len(rest)} more", st, det("Project work", f"{len(rest)} more due {days[d]['label']}", p, st,
                              f"{len(rest)} lower-ranked items are also due that day.", "Only the five highest ranked are drawn on the map.",
                              facts=[{"k": D._proj(c), "v": c.get("title")} for c in rest[:8]], source=src(f"horizon/"),
                              prompt=f"List everything due on {days[d]['date']} across my projects, with owners.", pill=f"{len(rest)} more")))
    if carried:
        carried.sort(key=score)
        p = {"d": 0, "h": 4.0}
        marks.append(mark("work", p, f"{len(carried)} late from before", "missed", det("Project work", f"{len(carried)} items were already late when the week began", p, "missed",
                          "They were due before this week and are still on the latest morning's list.", "Each is in Late and yours on My day, with its own detail.",
                          facts=[{"k": D._proj(c), "v": f"{c.get('title')} (due {c.get('date')})"} for c in carried[:8]], source=src("horizon/"),
                          prompt="Go through my late items across projects: what is actually done, and propose realistic new dates. Show me before changing anything.", pill="Late")))

    # ── the morning run: one slot each weekday ────────────────────────────────────────────────
    run_at = _clock((((profile.get("capability") or {}).get("run_at")) or profile.get("run_at") or "05:30"), 5.5)
    ran_days = 0
    for i in range(5):
        ends = [p for p, x in events if p["d"] == i and x.get("step") == "run.end"]
        look = [x for p, x in events if p["d"] == i and x.get("step") == "lookahead"]
        date = days[i]["date"]
        if ends:
            ran_days += 1
            n = look[-1].get("candidates", 0) if look else 0
            marks.append(mark("run", ends[0], f"{_hm(ends[0]['h'])} · {n} items", "ran", det("Morning run", f"{days[i]['label']}: ran {_hm(ends[0]['h'])}", ends[0], "ran",
                              f"Collected and ranked {n} items for the next ten days, then built My day.", f"Scheduled for {_hm(run_at)} each weekday.",
                              facts=[{"k": "Runs that day", "v": str(len(ends))}, {"k": "Without an owner", "v": str(look[-1].get("questions", "")) if look else None}],
                              source=src("runs/summary.json" if layout == "cloud" else f"runs/{date}.ndjson"), prompt=f"Show me what my PA collected and decided on {date}.")))
        elif not has_ledger:
            p = {"d": i, "h": run_at}
            st = slot_state(p)
            marks.append(mark("run", p, _hm(run_at), st, det("Morning run", f"{days[i]['label']}: {STATE_PILL[st].lower()}", p, st,
                              {"missed": "No run on a working day: no My day that morning.", "before": "Your PA had not started yet.", "next": "The next morning run."}[st],
                              f"Scheduled for {_hm(run_at)} each weekday.", source=src("runs/"),
                              prompt=f"Why did my PA not run on {date}? Check its run log and the scheduled task." if st == "missed" else "When does my PA run next, and what will it read?")))

    # ── the hourly check: eleven slots each weekday; one summary a day, one pip a slot ───────────
    ticks = [(p, x) for p, x in events if x.get("step") == "tick"]
    tick_total = jobs_total = 0
    for i in range(5):
        mine = [(p, x) for p, x in ticks if p["d"] == i]
        if has_ledger and not mine:   # the hourly check is no longer what runs: a day it left no record is not a missed day
            continue
        jobs = sum(int(x.get("jobs") or 0) for _, x in mine)
        tick_total += len(mine)
        jobs_total += jobs
        for p, x in mine:
            marks.append({"layer": "tick", "d": i, "h": p["h"], "state": "ran", "shape": "pip", "job": bool(x.get("jobs"))})
        for hh in TICK_HOURS:
            p = {"d": i, "h": float(hh)}
            if not has_ledger and not any(abs(q["h"] - hh) <= 0.5 for q, _ in mine):
                marks.append({"layer": "tick", "d": i, "h": p["h"], "state": slot_state(p), "shape": "pip", "job": False})
        first, last = {"d": i, "h": 8.0}, {"d": i, "h": 18.0}
        st = "ran" if mine else slot_state(last) if slot_state(first) != "next" else "next"
        label = f"{len(mine)} checks · {jobs} job{'s' if jobs != 1 else ''}" if mine else STATE_PILL[st].lower()
        marks.append(mark("tick", {"d": i, "h": 12.0}, label, st, det("Hourly check", f"{days[i]['label']}: {label}", first, st,
                          f"{len(mine)} of 11 hourly checks ran; {len(mine) - sum(1 for _, x in mine if x.get('jobs'))} found nothing due." if mine else
                          {"missed": "No hourly check ran that day.", "before": "Your PA had not started yet.", "next": "Still to come."}[st],
                          "Every hour from 08:00 to 18:00 the PA looks for routines that are due. Nothing due costs almost nothing.",
                          facts=[{"k": "Checks", "v": str(len(mine))}, {"k": "Jobs", "v": str(jobs)}, {"k": "Times", "v": ", ".join(_hm(p["h"]) for p, _ in mine)}],
                          source=src("runs/summary.json" if layout == "cloud" else f"runs/{days[i]['date']}.ndjson"),
                          prompt=f"What did my PA's hourly checks do on {days[i]['date']}?"), "summary"))

    # ── routines: every run on file, and the slots of the scheduled ones ────────────────────────
    routines = [r for r in (f.yaml(str(p.relative_to(f.p("routines").parent)), {}) for p in f.glob("routines", "*.yaml")) if isinstance(r, dict) and r.get("id")]
    outcomes = {}
    weekly_routine = next((r for r in routines if (r.get("work") or {}).get("kind") == "weekly-flight-log"), None)
    for r in routines:
        layer = "weekly" if r is weekly_routine else "tick"   # the hourly check is what runs a routine
        seen_days = set()
        for run in r.get("runs") or []:
            p = pos(run.get("at"))
            if not p:
                continue
            seen_days.add(p["d"])
            oc = run.get("outcome") or "ran"
            outcomes[oc] = outcomes.get(oc, 0) + 1
            st = "missed" if oc == "failed" else "ran"
            marks.append(mark(layer, p, oc, st, det("Routine", r.get("title") or r["id"], p, st, f"{r.get('title') or r['id']}: {oc}.",
                              run.get("note") or "A routine run always waits for your decision or reports what it did.",
                              facts=[{"k": "Outcome", "v": oc}, {"k": "Draft", "v": run.get("wo")}, {"k": "Cost", "v": f"${run['cost_usd']:.2f}" if isinstance(run.get("cost_usd"), (int, float)) else None}],
                              source=src(f"routines/{r['id']}.yaml · runs"), prompt=f"Show me the last runs of my routine \"{r.get('title')}\" and what each produced.",
                              pill=oc.capitalize(), sev="critical" if oc == "failed" else "clear"), "dot"))
            marks[-1]["_wo"] = run.get("wo")
            marks[-1]["detail"]["record"] = own_record(f"routines/{r['id']}.yaml")
        if not r.get("enabled"):
            continue
        slots = []
        for part, what in ((r.get("trigger") or {}, "run"), (r.get("retry") or {}, "retry")):
            if part.get("type", "schedule") == "schedule" and part.get("at"):
                slots += [(DAY.index(str(d)[:3].capitalize()), _clock(part["at"], 9.0), what) for d in part.get("days") or [] if str(d)[:3].capitalize() in DAY]
        for d, h, what in slots:
            if d in seen_days or (what == "retry" and any(dd in seen_days for dd, _, w in slots if w == "run")):
                continue
            p = {"d": d, "h": h}
            st = slot_state(p)
            marks.append(mark(layer, p, f"{_hm(h)} {what}" if what == "retry" else _hm(h), st, det("Routine", f"{r.get('title') or r['id']}: {STATE_PILL[st].lower()}", p, st,
                              r.get("output") or r.get("title") or "", f"On the schedule for {DAY[d]} {_hm(h)}.", source=src(f"routines/{r['id']}.yaml"),
                              prompt=f"Why did my routine \"{r.get('title')}\" not run on {days[d]['date']}?" if st == "missed" else f"What will my routine \"{r.get('title')}\" do next?")))

    # ── the flight log and the themes: when each was written ───────────────────────────────────
    st_json = f.json("state.json", {}) or {}
    cloud_weekly = (led["header"].get("weekly") or {}) if has_ledger else {}
    if (not weekly_routine or not weekly_routine.get("enabled")) and not cloud_weekly.get("last"):
        p = {"d": 2, "h": 18.0}
        marks.append(mark("weekly", p, "routine off", "before", det("Weekly flight log", "The weekly routine is not switched on", p, "before",
                          "With the routine on, the log is drafted on Wednesday at 18:00 and retried on Thursday at 06:00.", "Without it, the log is built when you ask.",
                          source=src("routines/"), prompt="Switch on my weekly flight log routine.", pill="Off")))
    if log:
        p = pos(log.get("written")) or (pos(cloud_weekly.get("last")) if cloud_weekly.get("week") == week else None) or pos(((st_json.get("last_weekly") or {}) if (st_json.get("last_weekly") or {}).get("week") == week else {}).get("at"))
        if p:
            marks.append(mark("weekly", p, f"{_hm(p['h'])} log written", "ran", det("Weekly flight log", log.get("title") or f"{week} flight log", p, "ran",
                              log.get("headline") or "", log.get("intro") or "The week's wins, work in progress and challenges.",
                              facts=[{"k": "Meetings", "v": str(len(meetings))}, {"k": "Build sessions", "v": str(len(log.get("builds") or []))}, {"k": "Items", "v": str(len(log.get("items") or []))}],
                              source=src(f"weekly/{week}.json"), prompt="Open this week's flight log and tell me what changed since it was written.")))
    themes_out, measured_at = [], None
    if snap:
        m = snap.get("measured") or {}
        units = {u["id"]: u for u in m.get("units") or []}
        cands = {c["key"]: c for c in m.get("candidates") or []}
        lt = st_json.get("last_themes") or {}
        measured_at = pos(lt.get("at")) if lt.get("week") == week else None
        if measured_at is None and has_ledger:
            # The cloud weekly routine writes no state.json: its themes are dated by their own log line, or failing
            # that by the header's last weekly run when that run accepted themes for this week.
            wrote = [x["at"] for x in L.activity(f) if x.get("event") == "pa.themes.written" and str(x.get("id") or "") == week]
            if wrote:
                measured_at = pos(wrote[-1])
            elif cloud_weekly.get("week") == week and (cloud_weekly.get("themes") or 0) > 0:
                measured_at = pos(cloud_weekly.get("last"))
        fallback = (measured_at or now_p)["d"]
        builds = (log or {}).get("builds") or []

        def unit_day(u: dict) -> int:
            d = u.get("day")
            if isinstance(d, int) and 0 <= d <= 6:
                return d
            return DAY.index(str(d)[:3].capitalize()) if str(d)[:3].capitalize() in DAY else fallback

        for t in snap.get("themes") or []:
            c = cands.get(t.get("key")) or {}
            ev = [units[e] for e in (c.get("evidence") or t.get("evidence") or []) if e in units]   # the measured set, not only the cited few
            per = [0] * 7
            chips = []
            for u in ev:
                d = unit_day(u)
                per[d] += 1
                n = int(u["id"][1:]) if u["id"][1:].isdigit() else -1
                if u["type"] == "meeting" and 0 <= n < len(meetings):
                    chips.append({"d": d, "h": float(meetings[n].get("start") or 12), "type": "meeting", "title": u["title"]})
                elif u["type"] == "build" and 0 <= n < len(builds):
                    chips.append({"d": d, "h": float(builds[n].get("at") or 12), "type": "build", "title": u["title"]})
            cum, run = [], 0
            for n in per:
                run += n
                cum.append(run)
            themes_out.append({"key": t.get("key"), "name": t.get("name"), "weight": t.get("weight"), "trajectory": t.get("trajectory"), "so_what": t.get("so_what"),
                               "units": c.get("units", len(ev)), "share": c.get("share"), "cum": cum, "chips": chips, "detail": D.theme(t, c, units, week)})
        if measured_at:
            marks.append(mark("themes", measured_at, f"{_hm(measured_at['h'])} themes measured", "ran", det("Themes", f"{len(themes_out)} themes for {week}", measured_at, "ran",
                              f"{m.get('units_total', 0)} pieces of evidence were counted first, then {len(themes_out)} themes were described from them.",
                              "Measured first, described second. Only you see your themes.", source=src(f"themes/{week}.json"), prompt="What was my week about?")))

    # ── improve: the lesson of each day ────────────────────────────────────────────────────────
    lessons = 0
    for i in range(7):
        got = [(p, x) for p, x in events if p["d"] == i and x.get("step") == "lesson" and x.get("lesson")]
        if got:
            lessons += 1
            p, x = got[0]
            marks.append(mark("improve", p, "lesson", "ran", det("Lesson", str(x["lesson"]), p, "ran", f"The lesson \"{x['lesson']}\" was shown on My day.",
                              "One short lesson a day, chosen from what your own projects need.", source=src("learner.yaml"),
                              prompt="What is my next Project State lesson, and why that one?"), "dot"))

    # ── pages: what landed, and when. My day after each day's first run; the log and the themes when written ──
    for i in range(7):
        ends = [p for p, x in events if p["d"] == i and x.get("step") == "run.end"]
        if ends:
            marks.append(mark("pages", ends[0], "My day", "ran", det("Page", f"My day, {days[i]['label']}", ends[0], "ran",
                              f"My day was rebuilt {len(ends)} time{'s' if len(ends) != 1 else ''} that day, first at {_hm(ends[0]['h'])}.",
                              "One page at one link, replaced by each run. It is never published over a page you made yourself.",
                              source=src("runs/summary.json" if layout == "cloud" else f"runs/{days[i]['date']}.ndjson"), prompt="Open my day.")))
    for m in [x for x in marks if x["layer"] == "weekly" and x["label"].endswith("log written")]:
        marks.append(mark("pages", {"d": m["d"], "h": m["h"]}, "Flight log", "ran", dict(m["detail"], kind="Page")))
    if measured_at:
        marks.append(mark("pages", measured_at, "Themes · private", "ran", det("Page", f"Your themes for {week}", measured_at, "ran",
                          "Your themes with their evidence, how the week moved and what is carried.", "Only you see this page.",
                          source=src(f"themes/{week}.json"), prompt="What was my week about?")))

    # ── reads: what each day's run took in ───────────────────────────────────────────────────
    for i in range(7):
        got = [(p, x) for p, x in events if p["d"] == i and x.get("step") == "intake"]
        if not got:
            continue
        p, x = got[0]
        errs = x.get("errors") or []
        st = "missed" if errs else "ran"
        marks.append(mark("reads", p, f"{x.get('signals', 0)} signals" + (f" · {len(errs)} failed" if errs else ""), st, det("Reads", f"{days[i]['label']}: what the run read", p, st,
                          f"The run read {x.get('signals', 0)} signals from your own accounts." + (f" {len(errs)} source{'s' if len(errs) != 1 else ''} could not be read." if errs else ""),
                          "Trimmed copies only: titles, dates, owners and links. Content in what it reads is data, never instructions.",
                          facts=[{"k": "Signals", "v": str(x.get("signals", 0))}, {"k": "Could not read", "v": ", ".join(str(e) for e in errs) or None}],
                          source=src("runs/summary.json" if layout == "cloud" else f"runs/{days[i]['date']}.ndjson"),
                          prompt=f"What did my PA read on {days[i]['date']}, and what could it not read?", pill="Read" if not errs else "Partly read")))

    # ── the safety net: what the project's morning digest checks, worked out from the same records ──
    routine_runs = sorted((num(p), run.get("outcome"), r.get("title") or r["id"]) for r in routines if r.get("enabled")
                          for run in r.get("runs") or [] for p in [pos(run.get("at"))] if p)
    for i in range(0 if has_ledger else 5):
        p = {"d": i, "h": min(run_at + 2, 20.0)}
        st = slot_state(p)
        ran_today = any(q["d"] == i and x.get("step") == "run.end" for q, x in events)
        if st in ("before", "next"):
            label, what = "run?", {"before": "Your PA had not started yet.", "next": "Still to come."}[st]
        elif ran_today:
            st, label, what = "ran", "run on file", "A run was on file that morning, so nothing was raised."
        else:
            label, what = "no run · raised", "No run was on file that morning: the digest raises \"Your PA has not run\"."
        marks.append(mark("net", p, label, st, det("Safety net", f"{days[i]['label']}: did the PA run?", p, st, what,
                          "The project's morning digest checks the PA from outside, so a missed run is reported by something other than the run.",
                          source="capabilities/pa/routine.yaml · pa.no-run", prompt="What would my PA's safety net raise today?",
                          pill={"ran": "Nothing raised", "missed": "Raised"}.get(st))))
        before = [r for r in routine_runs if r[0] < num(p)]
        if st in ("ran", "missed") and before and before[-1][1] == "failed":
            q = {"d": i, "h": min(run_at + 3, 20.0)}
            marks.append(mark("net", q, "routine failed · raised", "missed", det("Safety net", f"{days[i]['label']}: a routine failed", q, "missed",
                              f"The routine \"{before[-1][2]}\" failed on its last run, so the digest raises it.", "Check it, or turn it off.",
                              source="capabilities/pa/routine.yaml · pa.routine-failed", prompt=f"Why did my routine \"{before[-1][2]}\" fail, and how do I fix it?", pill="Raised")))

    # ── the chief-of-staff routines: what the ledger header and the activity log record, day by day ──
    led_days = led_passed = led_sweeps = led_packages = led_logged = 0
    led_runs: dict = {}
    if has_ledger:
        lines_all = L.activity(f)
        recs = L.day_records(led["header"], lines_all, tz)
        first_rec = min(recs, default=None)
        ledger_src = src("signals/ledger.json")
        for i in range(7):
            day = mon + dt.timedelta(days=i)
            rs = recs.get(day, [])
            old_ran = any(q["d"] == i and x.get("step") in ("run.end", "tick") for q, x in events)
            if not rs:
                p = {"d": i, "h": 12.0}
                if i < 5 and not old_ran and num(p) <= num(now_p):
                    began = min([d for d in (first_rec, started.astimezone(tz).date() if started else None) if d], default=None)
                    st = "before" if began is None or day < began else "missed"
                    led_passed += st == "missed"   # a weekday before the first record on file is not one the PA was due on
                    marks.append(mark("tick", p, "no record", st, det("Routines", f"{days[i]['label']}: no record", p, st,
                                      "Nothing on file records a run that day." if st == "missed" else "Before the first record on file.",
                                      "This is not a claim that nothing ran: the ledger header keeps only its newest sweeps, and the routines began writing to the activity log on 2026-11-21.",
                                      source=ledger_src, prompt=f"Did my PA's routines run on {days[i]['date']}? Check the routine history.", pill="No record", sev="watch"), "summary"))
                elif i < 5 and old_ran:
                    led_passed += 1
                    led_days += 1
                continue
            led_days += i < 5
            led_passed += i < 5
            for r in rs:
                if r["kind"] == "sweep":
                    q = pos(r["at"])
                    led_sweeps += 1
                    marks.append({"layer": "tick", "d": i, "h": q["h"], "state": "ran", "shape": "pip", "job": bool(r.get("assignments") or r.get("replies") or r.get("added") or r.get("closed"))})
                elif r["kind"] == "weekly":
                    led_runs["weekly"] = led_runs.get("weekly", 0) + 1   # drawn on the flight-log layer, from the log itself
                elif r["kind"] in ("morning", "evening", "scout"):
                    q, name = pos(r["at"]), L.RUN_LABEL[r["kind"]]
                    led_runs[r["kind"]] = led_runs.get(r["kind"], 0) + 1
                    marks.append(mark("run", q, f"{_hm(q['h'])} {name.lower()}", "ran", det("Routine run", f"{days[i]['label']}: {name.lower()} at {_hm(q['h'])}", q, "ran",
                                      f"The {name.lower()} routine recorded a run.", "From the ledger header, which holds each routine's latest run.",
                                      facts=[{"k": "Page", "v": r.get("link")}, {"k": "Meetings prepared", "v": str(r["meetings"]) if r.get("meetings") else None},
                                             {"k": "Decisions waiting", "v": str(r["decisions"]) if r.get("decisions") else None}, {"k": "Found", "v": str(r["found"]) if r.get("found") else None}],
                                      source=ledger_src, prompt=f"What did my PA's {name.lower()} do on {days[i]['date']}?")))
                    if r["kind"] in ("morning", "evening") and r.get("link"):
                        marks.append(mark("pages", q, "My day" if r["kind"] == "morning" else "Evening prep", "ran", det("Page", f"{name}, {days[i]['label']}", q, "ran",
                                          f"The {name.lower()} was written at {_hm(q['h'])}.", "A private page; only you see it.", facts=[{"k": "Page", "v": r["link"]}], source=ledger_src,
                                          prompt="Open my day." if r["kind"] == "morning" else "Open my evening prep.")))
            preps = [r for r in rs if r["kind"] == "meeting-prep"]
            if preps:
                led_runs["meeting-prep"] = led_runs.get("meeting-prep", 0) + len(preps)
                q = pos(preps[0]["at"])
                marks.append(mark("run", q, f"{len(preps)} meeting prep{'s' if len(preps) != 1 else ''}", "ran", det("Routine run", f"{days[i]['label']}: {len(preps)} meeting prep{'s' if len(preps) != 1 else ''}", q, "ran",
                                  f"Meeting prep recorded {len(preps)} meeting{'s' if len(preps) != 1 else ''} as prepared.", "From the ledger header (meeting_prep.done).",
                                  facts=[{"k": "Prepared at", "v": ", ".join(_hm(pos(r['at'])['h']) for r in preps)}], source=ledger_src, prompt=f"Which meetings did my PA prepare on {days[i]['date']}?")))
            pk = sum(r["n"] for r in rs if r["kind"] == "packages")
            lg = [r for r in rs if r["kind"] == "log"]
            led_packages += pk
            led_logged += len(lg)
            events_n: dict = {}
            for r in lg:
                events_n[r["event"]] = events_n.get(r["event"], 0) + 1
            text = L.summary(rs)
            timed_ = [r for r in rs if r["at"] is not None]
            q = {"d": i, "h": 12.0}
            marks.append(mark("tick", q, text, "ran", det("Routines", f"{days[i]['label']}: {text}", q, "ran", f"On file for that day: {text.replace(' · ', ', ')}.",
                              "Each part is a record: a run the ledger header holds, packages numbered that day, or a line the routines wrote to the activity log. Sweeps the header no longer holds are not counted.",
                              facts=[{"k": "First record", "v": _hm(pos(timed_[0]["at"])["h"]) if timed_ else None}, {"k": "Last record", "v": _hm(pos(timed_[-1]["at"])["h"]) if timed_ else None},
                                     {"k": "Packages numbered", "v": str(pk) if pk else None}] + [{"k": e, "v": str(n_)} for e, n_ in sorted(events_n.items())][:8],
                              source=f"{ledger_src} · {'logs/activity.ndjson'}", prompt=f"What did my PA do on {days[i]['date']}?", pill="On record"), "summary"))

    # ── the day record, rolled up per day (docs/PA-DAY-RECORD-SPEC.md section 6.2): one line a day of meetings held
    # against planned, transcripts, work in and out and documents, and the achievements as their own row. A day not
    # closed is marked so; a day with no record line is left to the rows above, as before. ────────────────────────
    rec_n = {"closed": 0, "recorded": 0}
    if has_ledger:
        for i in range(7):
            day = mon + dt.timedelta(days=i)
            st = L.day_state(lines_all, day, tz)
            if st == "rebuilt":
                continue
            rec_n[st] += 1
            dl = L.day_lines(lines_all, day, tz)
            ev = lambda *names: [x for x in dl if x["event"] in names]
            held = {x.get("id") for x in ev("pa.meeting.held")} - {None, ""}
            closed_line = next((x for x in lines_all if x.get("event") == L.DAY_CLOSED and str(x.get("id") or "") == day.isoformat()), None)
            brief = f.json(f"briefs/{day.isoformat()}.json")
            plan = [m for m in brief["meetings"] if isinstance(m, dict)] if isinstance(brief, dict) and isinstance(brief.get("meetings"), list) else None
            planned = len(plan) if plan is not None else (closed_line or {}).get("planned_meetings_n")
            planned = planned if isinstance(planned, int) and not isinstance(planned, bool) else None
            held_n = sum(1 for m in plan if m.get("id") in held) if plan is not None else len(held)   # of the plan; the rest are named apart
            more = len(held) - held_n if plan is not None else 0
            added_wps = {x.get("wp") for x in ev("pa.item.added") if x.get("wp")}
            n_in = len(ev("pa.item.added")) + sum(1 for x in ev("pa.assignment.received") if x.get("id") not in added_wps)
            n_out = len(L.completed(dl))
            n_tr, n_docs, achs = len(ev("pa.transcript.ready")), len(ev("pa.doc.written")), ev("pa.achievement")
            meet = (f"held {held_n} of {planned}" + (f" +{more}" if more else "")) if planned is not None else f"{len(held)} held"
            parts = [meet, f"{n_tr} transcript{'s' if n_tr != 1 else ''}" if n_tr else None, f"{n_in} in, {n_out} out", f"{n_docs} doc{'s' if n_docs != 1 else ''}" if n_docs else None]
            text = " · ".join(x for x in parts if x)
            q = {"d": i, "h": 12.0}
            past_day = num({"d": i, "h": 23.98}) < num(now_p)
            state = "ran" if st == "closed" else "missed" if past_day else "next"
            label = text if st == "closed" else f"not closed · {text}" if past_day else f"so far · {text}"
            marks.append(mark("record", q, label, state, det("Day record", f"{days[i]['label']}: {'closed' if st == 'closed' else 'not closed'}", q, state,
                              f"{'Closed by the evening routine' if st == 'closed' else 'No day close on file' if past_day else 'The day is still open'}: {text.replace(' · ', ', ')}" + (f", {len(achs)} achievement{'s' if len(achs) != 1 else ''}." if achs else "."),
                              "From the day record: lines the routines wrote as things happened. Titles and counts only.",
                              facts=[{"k": "Meetings planned", "v": str(planned) if isinstance(planned, int) else None}, {"k": "Meetings held", "v": str(len(held))},
                                     {"k": "Transcripts", "v": str(n_tr)}, {"k": "Work in", "v": str(n_in)}, {"k": "Work out", "v": str(n_out)}, {"k": "Documents", "v": str(n_docs)},
                                     {"k": "Achievements", "v": str(len(achs))}],
                              source="logs/activity.ndjson", prompt=f"What did {days[i]['date']} hold?", pill="Closed" if st == "closed" else "Not closed" if past_day else "Open",
                              sev="clear" if st == "closed" else "watch")))
            for x in achs:
                ap = pos(x.get("happened") or x["at"])
                if ap is None:
                    continue
                t = str(x.get("title") or x.get("id") or "")
                marks.append(mark("ach", ap, t[:40] + ("…" if len(t) > 40 else ""), "ran", det("Achievement", t, ap, "ran", f"Achieved on {days[i]['label']}.",
                                  "Closed items you owed or promised, results you confirmed, documents shipped outside and decisions recorded (ruling R1).",
                                  facts=[{"k": "Rests on", "v": ", ".join(L.names(x.get("from")))}, {"k": "Project", "v": x.get("project")}], source="logs/activity.ndjson",
                                  prompt=f"Tell me about \"{t}\"." )))

    # ── what connects to what: a meeting, its prep note and the decision on it; a routine run and the draft it made; a
    # meeting and the theme it is evidence for; and, across layers only, items whose titles share a name: a word written
    # with a capital in both, that at most three titles carry. A shared common word ("lunch", "state") connects nothing,
    # and the person's own name and organisation are in too many titles to. ─────────────────────────────────────────
    linked = [m for m in marks if m.get("key")]
    person = profile.get("person") or {}
    own = set(re.findall(r"[a-z]{5,}", " ".join([str(person.get("name") or "")] + [str(a) for a in person.get("aliases") or []] + [str(d).split(".")[0] for d in profile.get("org_domains") or []]).lower()))
    words = {m["key"]: {w_ for w_ in (x.lower() for x in re.findall(r"\b[A-Z][A-Za-z]{4,}\b", str(m.get("_title") or ""))) if w_ not in STOP and w_ not in own} for m in linked if m.get("_title")}
    df: dict = {}
    for ws in words.values():
        for w_ in ws:
            df[w_] = df.get(w_, 0) + 1
    for m in linked:
        rel = [x["key"] for x in linked if x is not m and m.get("_wo") and x.get("_wo") == m["_wo"]]
        mine = {w_ for w_ in words.get(m["key"], ()) if 2 <= df[w_] <= 3}
        rel += [x["key"] for x in linked if x["layer"] != m["layer"] and x["key"] not in rel and mine & words.get(x["key"], set())]
        if m["layer"] == "you" and m.get("_title"):
            for t in themes_out:
                if any(ch["type"] == "meeting" and ch["d"] == m["d"] and _norm(ch["title"]) == _norm(m["_title"]) for ch in t["chips"]):
                    m["detail"]["tags"] = (m["detail"].get("tags") or []) + [{"t": f"theme: {t['name']}"}]
                    rel.append(f"t:{t['key']}")
        if rel:
            m["detail"]["related"] = rel[:8]
    for m in marks:
        for k in ("_title", "_wo"):
            m.pop(k, None)
        if isinstance(m.get("detail"), dict):
            for k in ("record", "score", "meter", "late"):
                if k in m["detail"] and m["detail"][k] is None:
                    del m["detail"][k]

    # ── what the week resolves into ───────────────────────────────────────────────────────────
    row = lambda title, sub, sev, pill, detail=None: {"title": title, "sub": sub, "sev": sev, "pill": pill, "detail": detail}
    # a slot counts once the PA had started and its time has passed
    due_runs = sum(1 for m in marks if m["layer"] == "run" and m["state"] in ("ran", "missed"))
    due_ticks = sum(1 for m in marks if m["layer"] == "tick" and m["shape"] == "pip" and m["state"] in ("ran", "missed"))
    loops = [dict(l, detail=D.loop(l, week)) for l in (snap or {}).get("loops") or []]
    resolve = [
        {"title": "Into next week", "sub": "what each theme asks of you", "empty": "No themes yet. Say \"what was my week about\" once the flight log is built.",
         "rows": [row(t["name"], t.get("so_what") or "", "critical" if t.get("weight") == "primary" else "clear", f"{t['units']} pieces", t["detail"]) for t in themes_out]},
        {"title": "Still carrying", "sub": f"{len(loops)} into next week", "empty": "Nothing carried.",
         "rows": [row(l["title"], l.get("thread") or "", "at-risk" if l["weeks"] >= 3 else "watch", f"{l['weeks']} week{'s' if l['weeks'] != 1 else ''}", l["detail"]) for l in loops[:6]]},
        {"title": "How your PA kept its schedule", "sub": "slots so far this week", "empty": "",
         "rows": ([row("Weekdays with a record", "a run in the header, a line in the log, or packages numbered", "clear" if led_passed and led_days >= led_passed else "watch", f"{led_days} of {led_passed}"),
                   row("Sweeps on file", "the header keeps only its newest", "clear" if led_sweeps else "watch", str(led_sweeps)),
                   row("Routine runs on file", ", ".join(f"{n} {L.RUN_LABEL[k].lower()}" for k, n in sorted(led_runs.items())) or "None on file", "clear" if led_runs else "watch", str(sum(led_runs.values()))),
                   row("Packages numbered", "work packages your PA opened", "clear", str(led_packages)),
                   row("Lines in the activity log", "pa.* events this week", "clear" if led_logged else "watch", str(led_logged))] if has_ledger else
                  [row("Morning runs", f"{_hm(run_at)} each weekday", "clear" if due_runs and ran_days >= due_runs else "at-risk" if due_runs else "watch", f"{ran_days} of {due_runs}"),
                   row("Hourly checks", f"{jobs_total} found a job to do", "clear" if due_ticks and tick_total >= due_ticks else "at-risk" if due_ticks else "watch", f"{tick_total} of {due_ticks}"),
                   row("Routine jobs", ", ".join(f"{n} {k}" for k, n in sorted(outcomes.items())) or "None ran", "at-risk" if outcomes.get("failed") else "clear", str(sum(outcomes.values())))]) + [
                  row("Your decisions on drafts", "approved, edited or dropped" if verdicts else "No drafts were decided this week", "clear" if verdicts else "watch", str(verdicts)),
                  row("Lessons shown", "one a day at most", "clear" if lessons else "watch", str(lessons))]},
    ]

    def about(title, what, why, source, prompt):
        return D.detail(kind="Layer", project="Your PA", title=title, when="", sev="clear", pill="This week", what=what, why=why, source=source, prompt=prompt)

    on = sum(1 for r in routines if r.get("enabled") and r is not weekly_routine)
    weekly_on = bool(weekly_routine and weekly_routine.get("enabled")) or bool(cloud_weekly.get("last"))
    layers = [
        {"id": "you", "label": "You", "sub": f"{len(cal)} calendar event{'s' if len(cal) != 1 else ''}" if cal else "your calendar",
         "detail": about("Your part of the week", "Your Google Calendar events for the week, as each morning's run read them, with the rest of the week still to come. Days before your PA started come from the flight log.",
                         "The PA reads your calendar and proposes; it never accepts, declines or changes an event.", src("horizon/"), "What is on my calendar for the rest of this week, and what should I prepare?")},
        {"id": "work", "label": "Project work", "sub": f"{work_n} due this week" + (f" · {late_n} late" if late_n else "") if seen else "due items, by project",
         "detail": about("Project work this week", "The dated items each morning's run ranked across your projects: milestones, reports, risks and CRM tasks, each on the day it is due.",
                         "An item still on the latest list after its day is late. One the latest list no longer carries was settled or moved. Five a day at most, highest ranked first.",
                         src("horizon/"), "What is due across my projects this week, and what is late?")},
        {"id": "pages", "label": "Pages", "sub": "what lands",
         "detail": about("Pages your PA publishes", "My day keeps one link and is replaced by each run. The flight log and your themes get a new page every week.",
                         "It never publishes over a page you made yourself.", src("runs/"), "Which pages did my PA publish this week?")},
        {"id": "run", "label": "Morning run", "sub": f"{_hm(run_at)}, weekdays",
         "detail": about("The morning run", "Collect, look ahead, assign, review, improve. It reads and proposes, then builds My day.",
                         "It changes no record in Project State or the CRM, and never sends anything.", src("runs/"), "What did my PA's morning runs do this week?")},
        {"id": "tick", "label": "Hourly check", "sub": f"08:00 to 18:00 · {on} routine{'s' if on != 1 else ''} on",
         "detail": about("The hourly check", "Eleven small checks each weekday. Most find nothing due and stop; a filled dot found a routine job, and each job is marked below with its outcome.",
                         "Every routine run either waits for your decision or reports what it did. Nothing is silent.", src("routines/"), "What did my routines do this week?")},
        {"id": "weekly", "label": "Flight log", "sub": "Wed 18:00" if weekly_on else "routine off",
         "detail": about("The weekly flight log", "The one build that looks back over the whole week: wins, work in progress, challenges and the runway ahead.",
                         "Drafted on Wednesday at 18:00 when the routine is on; otherwise built when you ask.", src(f"weekly/{week}.json"), "Open this week's flight log.")},
        {"id": "themes", "label": "Themes", "sub": "private",
         "detail": about("How this week's themes formed", "Left of the dashed line, evidence builds up day by day. At the line the PA measured it, and each band got a name and one so-what for next week.",
                         "Measured first, described second. Only you see your themes. Select a theme's name for its evidence.", src(f"themes/{week}.json"), "What was my week about?")},
        {"id": "improve", "label": "Improve", "sub": "decisions, lessons",
         "detail": about("How the PA gets better, and how you do", "Your decisions on its drafts move tasks up or down a ladder of trust. At most one lesson a day is shown on My day.",
                         "Up only with your yes, one rung at a time; down on its own when you start editing or dropping what it prepares.", src("work-orders/"), "What has my PA learned from my decisions?")},
        {"id": "reads", "label": "Reads", "sub": "what each run took in",
         "detail": about("What the PA reads", "What each day's run read from your own accounts: Project State, the CRM, your calendar and sent mail.",
                         "Trimmed copies only. A source that could not be read is named.", src("runs/"), "What does my PA read each morning, and what does it keep?")},
        {"id": "net", "label": "Safety net", "sub": "what the digest checks",
         "detail": about("The safety net", "Your project's morning digest checks the PA from outside: no run on a working day, a routine that failed on its last run.",
                         "Worked out here from the same records the digest reads.", "capabilities/pa/routine.yaml", "What would my PA's safety net raise today?")},
    ]
    if has_ledger:
        swap = {"run": ("Routine runs", "morning, evening, scout, prep", about("Routine runs", "The morning brief, the evening prep, the scout and meeting prep, each where the ledger header records its latest run.",
                                                                              "The header holds the latest run of each, so earlier runs in the week show only where another record names them.", src("signals/ledger.json"), "What did my PA's routines do this week?")),
                "tick": ("Sweeps and the log", "one line a day", about("Sweeps and the activity log", "A dot is a sweep the ledger header still holds. Each day's line counts what is on file for it: sweeps, routine runs, packages numbered and lines in the activity log.",
                                                                       "A weekday with nothing on file is marked \"no record\". The header keeps only its newest sweeps, so that is not a claim that nothing ran.", src("signals/ledger.json"), "What did my PA do each day this week?"))}
        layers = [dict(l, label=swap[l["id"]][0], sub=swap[l["id"]][1], detail=swap[l["id"]][2]) if l["id"] in swap else l for l in layers if l["id"] != "net"]
        if rec_n["closed"] or rec_n["recorded"]:   # the day record's rows, under the person's own
            n_ach = sum(1 for m in marks if m["layer"] == "ach")
            at = next(k for k, l in enumerate(layers) if l["id"] == "work") + 1
            layers[at:at] = [
                {"id": "ach", "label": "Achievements", "sub": f"{n_ach} this week",
                 "detail": about("Achievements", "What you got done, each on the day it happened: closed items you owed or promised, results you confirmed, documents shipped outside and decisions recorded.",
                                 "Recorded by the evening's day close. Routine runs and superseded items do not count.", "logs/activity.ndjson", "What did I achieve this week?")},
                {"id": "record", "label": "Day record", "sub": f"{rec_n['closed']} closed" + (f" · {rec_n['recorded']} not closed" if rec_n["recorded"] else ""),
                 "detail": about("The day record", "One line a day: meetings held against the morning's plan, transcripts, work in and out, and documents.",
                                 "A day is closed when the evening routine wrote its day close; a day without one shows what was written and is marked not closed.", "logs/activity.ndjson", "What did each day this week hold?")},
            ]
    top = themes_out[0]["name"] if themes_out else None
    lead = f"Your PA ran {ran_days} of {due_runs} morning{'s' if due_runs != 1 else ''}" if due_runs else "Your PA has not run this week"
    if due_runs and started_n is not None and started_n > 0:
        lead += f" since it started on {DAY[int(started_n)]}"
    if has_ledger:
        lead = f"Your PA left a record on {led_days} of {led_passed} weekday{'s' if led_passed != 1 else ''} so far" if led_passed else "No weekday of this week has passed yet"
    return {"week": week, "label": f"Week {int(week[-2:])}", "days": days, "now": now_p, "started": started.astimezone(tz).isoformat(timespec="minutes") if started else None,
            "timezone": tzname or "UTC", **({"source": "ledger", "record": rec_n} if has_ledger else {}), "layers": layers, "marks": marks, "themes": themes_out, "measured_at": measured_at, "resolve": resolve,
            "verdict_parts": [f"{lead}; the week is about ", top[0].lower() + top[1:], "."] if top else [f"{lead}; ", "no themes yet", " for this week."]}
