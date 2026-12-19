"""The day map: one day of the PA drawn as layers over time. What is on the calendar, where the open time is and what
could go in it, what is due and late, what waits on the person, and what the PA itself did.

The week map is a record; the day map is a plan. Left of now it shows what happened; right of now it shows what is
fixed (meetings, deadlines, the PA's schedule) and what is only suggested. Every mark is one of:

    a record the PA wrote       a meeting it read, a run, an hourly check, a routine run, a draft, a decision, a hit
    a slot on its schedule      the morning run, the hourly check, a scheduled routine: ran, missed or next
    a suggestion                work that is yours, placed in the open time before it stops being useful (state "sug")

A suggestion is never on the calendar. Its length is an estimate: the person's own profile (estimates: {kind: minutes})
first, then how long they took to decide past drafts in that lane, then a small table by kind. The map says so.

    yours    on the person's calendar, or a decision they made      next     still to come
    ran      a record exists                                         missed   needs the person, or a slot with no record
    sug      suggested by the PA, not on the calendar                open     open time between meetings

Times are the person's own (profile person.timezone), as hours of the day. Works on both layouts, like weekmap.py.

When the project keeps the chief-of-staff ledger (ledger_items.py) the day is drawn from it instead: what waits on the
person, what the PA is working on and what it reported come from the items; meetings and what is due come from the
morning brief (briefs/latest.json) when it is today's; what ran comes from the ledger header and the activity log.
The brief gives a meeting's start and not its length, so open time is not worked out there and shows as "–".
"""
from __future__ import annotations

import datetime as dt
import re
import statistics
from pathlib import Path
from typing import Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

import details as D
import ledger_items as L
import stats
from pa_lib import parse_date, parse_ts

AXIS = (7.0, 19.0)                 # the hours the map draws
WORK = (8.0, 18.0)                 # the working day, the same window as the hourly check (pa-routines)
TICK_HOURS = range(8, 19)
MIN_GAP = 10                       # minutes: a shorter gap is not open time
EST = {"report": 45, "deliverable": 45, "milestone": 30, "objective": 20, "risk": 15, "crm-task": 15, "decision": 10, "item": 20}
REVIEW = {"comms": 2, "docs": 5, "research": 10, "solution": 15, "hygiene": 2, "write-back": 2, "dev": 10}
PREP_READ = 20                     # minutes to read a prep note the PA has still to write
PREP_KINDS = ("meeting-prep", "prep-note")
WAITING = ("prepared", "presented")
MAX_SUGGESTIONS = 8
DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
SEV = {"ran": "clear", "yours": "clear", "next": "watch", "missed": "critical", "sug": "watch", "open": "clear"}
PILL = {"ran": "Ran", "yours": "Yours", "next": "To come", "missed": "Needs you", "sug": "Suggested", "open": "Open"}


def _hm(h: float) -> str:
    m = int(round(h * 60))
    return f"{m // 60:02d}:{m % 60:02d}"


def _dur(m: float) -> str:
    m = int(round(m))
    return f"{m} min" if m < 60 else f"{m // 60}h {m % 60:02d}m"


def _clock(s, default: float) -> float:
    try:
        hh, mm = str(s).split(":")
        return int(hh) + int(mm) / 60
    except (ValueError, AttributeError):
        return default


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"^\s*prep( note)?\s*:\s*", "", str(s or "").lower())).strip()


def compute(base: Path, today: dt.date, layout: str = "local", now: Optional[dt.datetime] = None) -> dict:
    f = stats.Files(base, layout)
    profile = f.yaml("profile.yaml", {}) or {}
    runs = stats._runs(f)
    sig_file = f.json(f"signals/{today.isoformat()}.json") or {}
    horizon = f.json(f"horizon/{today.isoformat()}.json")
    hz_day = today
    if not isinstance(horizon, dict):   # no run yet today: the latest earlier morning's list still says what is late
        for p in reversed(f.glob("horizon", "*.json")):
            if p.stem <= today.isoformat():
                horizon, hz_day = f.json(f"horizon/{p.name}") or {}, parse_date(p.stem) or today
                break
    horizon = horizon if isinstance(horizon, dict) else {}
    led = L.load(f)
    if not profile and not runs and not sig_file and not horizon and not L.exists(led):
        return {"date": None}

    tzname = (profile.get("person") or {}).get("timezone")
    tz = dt.timezone.utc
    if tzname and ZoneInfo is not None:
        try:
            tz = ZoneInfo(tzname)
        except Exception:
            pass
    # a day before the person's own today (by the clock, or by the time passed in) is drawn as it stood at its end
    past = (now.astimezone(tz).date() if now is not None else dt.datetime.now(tz).date()) > today
    if now is None:
        here = dt.datetime.now(tz)
        now = here if here.date() == today else dt.datetime.combine(today, dt.time(23, 59) if here.date() > today else dt.time(0, 0), tz)
    now_h = max(0.0, min(24.0, (now.astimezone(tz) - dt.datetime.combine(today, dt.time(0, 0), tz)).total_seconds() / 3600))
    src = (lambda p: f"pa/{p}") if layout == "cloud" else (lambda p: p)
    date = today.isoformat()
    label = f"{DAY[today.weekday()]} {today.day} {today.strftime('%b')}"
    if L.exists(led):   # the chief-of-staff routines keep a ledger; the older daily files are no longer written
        return _ledger_day(f, led, profile, today, tz, tzname, now, now_h, src, label, past)

    def hour(ts) -> Optional[float]:
        """A timestamp as an hour of this day, in the person's own time. None when it is another day's."""
        t = parse_ts(str(ts)) if ts else None
        if t is None:
            return None
        t = t.astimezone(tz)
        return round(t.hour + t.minute / 60, 3) if t.date() == today else None

    marks: list[dict] = []

    def mark(key, layer, h, label_, state, det, shape="pill", h2=None, **flags):
        m = {"key": key, "layer": layer, "h": round(h, 3), "label": label_, "state": state, "shape": shape, "detail": det}
        if h2 is not None:
            m["h2"] = round(h2, 3)
        m.update({k: v for k, v in flags.items() if v})
        marks.append(m)
        return m

    def det(kind, title, when, state, what, why, facts=None, source="", prompt="", action=None, pill=None, sev=None, project="Your PA", **extra):
        d = D.detail(kind=kind, project=project, title=title, when=when, sev=sev or SEV[state], pill=pill or PILL[state], what=what, why=why,
                     facts=facts, source=source, prompt=prompt, action=action)
        d.update({k: v for k, v in extra.items() if v})
        return d

    tag = lambda t, tone=None: {"t": t, "tone": tone} if tone else {"t": t}
    reasons = lambda c: [x for x in c.get("points") or [] if isinstance(x, dict) and x.get("label")] or [{"label": str(r)} for r in c.get("reasons") or c.get("ps_reasons") or []]

    # ── work orders: drafts waiting, and decisions made today ──────────────────────────────────
    orders = [o for o in (f.yaml(str(p.relative_to(f.p("work-orders").parent)), {}) for p in f.glob("work-orders", "*.yaml")) if isinstance(o, dict) and o.get("id")]
    waiting = [o for o in orders if o.get("state") in WAITING and not o.get("verdict")]
    took: dict = {}
    for o in orders:
        if o.get("verdict") in ("approved", "edited") and isinstance(o.get("seconds_to_verdict"), (int, float)):
            took.setdefault(o.get("lane"), []).append(o["seconds_to_verdict"] / 60)
    own_est = profile.get("estimates") if isinstance(profile.get("estimates"), dict) else {}

    def review_min(o) -> tuple[int, str]:
        if isinstance(own_est.get(o.get("kind")), (int, float)):
            return int(own_est[o["kind"]]), "your profile"
        t = took.get(o.get("lane")) or []
        if len(t) >= 3:
            return max(2, int(round(statistics.median(t)))), f"your last {len(t)} decisions in this lane"
        return REVIEW.get(o.get("lane"), 5), "a starting estimate for this lane"

    def work_min(c) -> tuple[int, str]:
        if isinstance(own_est.get(c.get("kind")), (int, float)):
            return int(own_est[c["kind"]]), "your profile"
        return EST.get(c.get("kind"), EST["item"]), "a starting estimate for this kind of work"

    # ── you: today's meetings, from the calendar the morning run read ──────────────────────────
    meetings: list[dict] = []
    seen = set()
    for c in (sig_file.get("signals") or []) + (horizon.get("candidates") or []) + (horizon.get("info") or []):
        if not isinstance(c, dict) or c.get("kind") != "meeting" or str(c.get("date"))[:10] != date or c.get("status") == "all-day":
            continue
        a = hour(c.get("start_at")) if c.get("start_at") else _clock(c.get("time"), None)
        if a is None:
            continue
        b = hour(c.get("end_at")) if c.get("end_at") else None
        b = b if b is not None and b > a else a + 0.5
        k = c.get("event_id") or (c.get("title"), round(a, 2))
        if k in seen:
            continue
        seen.add(k)
        meetings.append({"key": f"m{len(meetings)}", "a": a, "b": b, "c": c, "title": c.get("title") or "Meeting", "ext": int(c.get("external_attendees") or 0)})
    meetings.sort(key=lambda m: m["a"])
    for i, m in enumerate(meetings):
        m["key"] = f"m{i}"
        m["prep"] = next((o for o in orders if o.get("kind") in PREP_KINDS and o.get("state") not in ("dismissed", "expired", "closed")
                          and _norm(o.get("title")) and (_norm(o.get("title")) in _norm(m["title"]) or _norm(m["title"]) in _norm(o.get("title")))), None)

    # runs of meetings with no break of MIN_GAP between them, 90 minutes or longer
    blocks, cur = [], []
    for m in meetings:
        if cur and (m["a"] - cur[-1]["b"]) * 60 < MIN_GAP:
            cur.append(m)
        else:
            if len(cur) > 1:
                blocks.append(cur)
            cur = [m]
    if len(cur) > 1:
        blocks.append(cur)
    blocks = [b for b in blocks if (b[-1]["b"] - b[0]["a"]) * 60 >= 90]
    in_block = {m["key"]: b for b in blocks for m in b}

    # ── open time: the working day minus the meetings ─────────────────────────────────────────
    hrs = profile.get("hours") if isinstance(profile.get("hours"), dict) else {}
    w0, w1 = _clock(hrs.get("start"), WORK[0]), _clock(hrs.get("end"), WORK[1])
    gaps, t = [], w0
    for m in meetings:
        if m["a"] > t and (min(m["a"], w1) - t) * 60 >= MIN_GAP:
            gaps.append([t, min(m["a"], w1)])
        t = max(t, m["b"])
    if w1 > t and (w1 - t) * 60 >= MIN_GAP:
        gaps.append([t, w1])
    free = [[max(a, now_h), b] for a, b in gaps if b - max(a, now_h) >= MIN_GAP / 60]   # what is left of each gap, from now

    # ── what is yours: late, due today, drafts to read, prep to ask for ───────────────────────
    cands = [c for c in (horizon.get("candidates") or []) if isinstance(c, dict) and c.get("kind") not in (None, "meeting", "digest-note") and c.get("date")]
    late = sorted([c for c in cands if (parse_date(c.get("date")) or today) < today], key=lambda c: -(c.get("score") or c.get("ps_score") or 0))[:4]
    due = sorted([c for c in cands if parse_date(c.get("date")) == today], key=lambda c: -(c.get("score") or c.get("ps_score") or 0))[:5]

    # each thing to place: (deadline hour, order, minutes, ...). Work that stops being useful first goes first.
    todo: list[dict] = []
    for m in meetings:
        if m["b"] <= now_h:
            continue
        o = m["prep"]
        if o and o.get("state") in WAITING and not o.get("verdict"):
            n, why = review_min(o)
            todo.append({"key": f"s-{o['id']}", "title": f"Read: {o.get('title')}", "min": n, "est": why, "deadline": m["a"], "rank": 0, "tone": None, "wo": o, "meeting": m,
                         "why": f"It is for \"{m['title']}\" at {_hm(m['a'])} and is worth nothing once that starts."})
        elif not o and m["ext"]:
            todo.append({"key": f"s-prep-{m['key']}", "title": f"Read the prep for {m['title']}", "min": PREP_READ, "est": "a starting estimate for a prep note", "deadline": m["a"], "rank": 1,
                         "tone": "bad", "meeting": m, "ask": True, "why": f"\"{m['title']}\" at {_hm(m['a'])} has outside guests and nothing is prepared. Your PA writes the note when you ask."})
    placed_wo = {x["wo"]["id"] for x in todo if x.get("wo")}
    for o in waiting:
        if o["id"] in placed_wo:
            continue
        exp = parse_date(o.get("expires"))
        last = exp is not None and exp <= today
        n, why = review_min(o)
        todo.append({"key": f"s-{o['id']}", "title": f"Decide: {o.get('title')}", "min": n, "est": why, "deadline": w1 if last else 99, "rank": 2 if last else 5, "tone": "bad" if last else None, "wo": o,
                     "last": last, "why": "This is its last day: it expires at tomorrow's morning run." if last else "It waits for your decision; your PA never sends anything."})
    for c in due:
        n, why = work_min(c)
        todo.append({"key": f"s-due-{len(todo)}", "title": c.get("title") or "Due today", "min": n, "est": why, "deadline": _clock(c.get("time"), w1), "rank": 3, "tone": None, "c": c,
                     "why": f"Due today{' at ' + c['time'] if c.get('time') else ''}."})
    for c in late:
        n, why = work_min(c)
        days = (today - (parse_date(c.get("date")) or today)).days
        todo.append({"key": f"s-late-{len(todo)}", "title": c.get("title") or "Late", "min": n, "est": why, "deadline": 99, "rank": 4, "tone": "bad", "c": c, "days": days,
                     "why": f"Yours, and {days} day{'s' if days != 1 else ''} late."})
    todo.sort(key=lambda x: (x["deadline"], x["rank"], -((x.get("c") or {}).get("score") or 0)))
    todo = todo[:MAX_SUGGESTIONS]

    room = [list(g) for g in free]
    for x in todo:   # the first gap, from now, with room before the deadline
        need = x["min"] / 60
        for g in room:
            end = min(g[1], x["deadline"])
            if end - g[0] >= need - 1e-9:
                x["at"], x["end"], x["gap"] = g[0], g[0] + need, next(gg for gg in free if gg[1] == g[1])
                g[0] += need
                break
    placed = sorted([x for x in todo if "at" in x], key=lambda x: x["at"])
    unplaced = [x for x in todo if "at" not in x]

    open_min = sum((b - a) * 60 for a, b in free)
    work = sum(x["min"] for x in todo)
    spare = open_min - work
    longest = max(free, key=lambda g: g[1] - g[0], default=None)

    # ── the marks ─────────────────────────────────────────────────────────────────────────────
    for m in meetings:
        c, o, blk = m["c"], m["prep"], in_block.get(m["key"])
        past = m["b"] <= now_h
        no_prep = bool(m["ext"]) and not o and not past
        st = "missed" if no_prep else "yours" if past or m["a"] <= now_h else "next"
        base = D.meeting(c, {"sev": "watch" if no_prep else "clear", "pill": "No prep" if no_prep else "Prep ready" if o else "Yours" if past else "Coming up"})
        prev = max((x for x in meetings if x["b"] <= m["a"] + 1e-6), key=lambda x: x["b"], default=None)
        tags = [tag("meeting"), tag("outside guests") if m["ext"] else tag("internal"), tag(_dur((m["b"] - m["a"]) * 60)),
                tag("no prep", "bad") if no_prep else tag("prep ready") if o and not past else None, tag("back to back", "bad") if blk and not past else None]
        d = dict(base, when=f"{_hm(m['a'])} to {_hm(m['b'])}", tags=[x for x in tags if x], reasons=reasons(c),
                 related=[x["key"] for x in todo if x.get("meeting") is m] + ([x["key"] for x in blk if x is not m] if blk else []))
        d["facts"] = d["facts"] + [f for f in ({"k": "Before it", "v": f"{prev['title']}, ends {_hm(prev['b'])}" if prev else None},
                                               {"k": "Prep", "v": f"{o['id']} · {o.get('state')}" if o else ("None yet" if m["ext"] else None)}) if f["v"]]
        if blk:
            d["why"] += f" It is one of {len(blk)} meetings from {_hm(blk[0]['a'])} to {_hm(blk[-1]['b'])} with no break."
        mark(m["key"], "you", m["a"], "", st, d, "block", m["b"], out=bool(m["ext"]))
        mark(m["key"], "you", m["a"], f"{_hm(m['a'])} {m['title'][:30]}{'…' if len(m['title']) > 30 else ''}{' · no prep' if no_prep else ''}", st, d, out=bool(m["ext"]))
    for i, blk in enumerate(blocks):
        marks.append({"key": f"nb{i}", "layer": "you", "h": blk[0]["a"], "h2": blk[-1]["b"], "label": "", "state": "missed", "shape": "line"})
    decided = sorted(((hour(o.get("verdict_at")), o) for o in orders if o.get("verdict") and hour(o.get("verdict_at")) is not None), key=lambda x: x[0])
    if len(decided) > 4:   # a morning of decisions is one mark, with each decision in its facts
        h = decided[0][0]
        mark("v-all", "you", h, f"{_hm(h)} {len(decided)} drafts decided", "yours", det("Your decisions", f"{len(decided)} drafts decided", f"from {_hm(h)}", "yours",
             f"You decided {len(decided)} drafts today.", "Each decision teaches your PA what to prepare and how far it may go alone.",
             facts=[{"k": o["verdict"].capitalize(), "v": o.get("title") or o["id"]} for _, o in decided[:10]], source=src("work-orders/"),
             prompt="Show me the drafts I decided today and what I changed.", pill=f"{len(decided)} decided", tags=[tag("your decisions"), tag(f"{len(decided)} drafts")]))
        decided = []
    for h, o in decided:
        by_you = o["verdict"] != "expired"
        mark(f"v-{o['id']}", "you" if by_you else "wait", h, f"{_hm(h)} {o['verdict']} · {str(o.get('title') or '')[:24]}", "yours" if by_you else "missed",
             det("Your decision" if by_you else "Expired draft", o.get("title") or o["id"], _hm(h), "yours" if by_you else "missed",
                 f"The draft \"{o.get('title')}\" was {o['verdict']}.", "Each decision teaches your PA what to prepare and how far it may go alone.",
                 facts=[{"k": "Lane", "v": o.get("lane")}, {"k": "Kind", "v": o.get("kind")}, {"k": "What changed", "v": o.get("edit_summary")},
                        {"k": "Time to decide", "v": _dur(o["seconds_to_verdict"] / 60) if isinstance(o.get("seconds_to_verdict"), (int, float)) and o["seconds_to_verdict"] >= 60 else None}],
                 source=src(f"work-orders/{o['id']}.yaml"), prompt=f"Show me the draft {o['id']} and what I decided.", pill=o["verdict"].capitalize(),
                 tags=[tag("your decision" if by_you else "expired", None if by_you else "bad"), tag(f"lane: {o.get('lane')}")]))

    for a, b in gaps:
        left = max(0.0, b - max(a, now_h)) * 60
        fits = [x for x in placed if x["gap"][1] == b]
        used = sum(x["min"] for x in fits)
        st = "open"
        mark(f"g{_hm(a)}", "fit", a, f"{_dur((b - a) * 60)} open", st, det("Open time", f"{_hm(a)} to {_hm(b)}", f"{_hm(a)} to {_hm(b)}", st,
             f"{_dur((b - a) * 60)} between meetings, inside your working day." + (f" {_dur(left)} of it is still ahead." if 0 < left < (b - a) * 60 - 1 else " It has passed." if left <= 0 else ""),
             "Open time is where the work that is yours can go. Nothing here is on your calendar.",
             facts=[{"k": "Suggested here", "v": ", ".join(x["title"] for x in fits) or ("Nothing" if left > 0 else None)}], source=src(f"signals/{date}.json · calendar"),
             prompt=f"What should I do between {_hm(max(a, now_h))} and {_hm(b)} today? Look at what is due, late and waiting on me." + D.NOSEND,
             tags=[tag("open time"), tag(_dur((b - a) * 60)), tag("passed") if left <= 0 else None],
             meter={"title": f"{_dur(used)} suggested of {_dur(left)} open", "pct": round(100 * used / left) if left else 0, "left": _hm(max(a, now_h)), "right": _hm(b)} if left > 0 else None,
             related=[x["key"] for x in fits]), "bar", b)

    for x in todo:
        o, c, m = x.get("wo"), x.get("c"), x.get("meeting")
        is_placed = "at" in x
        when = f"suggested {_hm(x['at'])} · {_dur(x['min'])}" if is_placed else f"does not fit today · {_dur(x['min'])}"
        if x.get("ask"):
            base = D.meeting(m["c"], {"sev": "watch", "pill": "Needs asking"})
            base = dict(base, kind="Suggested", title=x["title"], what=f"No prep exists for \"{m['title']}\". Asked now, your PA writes it into your drafts.")
        elif o:
            base = dict(D.review(o), kind="Suggested", title=x["title"], pill="Last day" if x.get("last") else "To read", sev="critical" if x.get("last") else "at-risk")
        else:
            row = {"sev": "critical" if x.get("days") else "at-risk", "pill": f"{x['days']} days late" if x.get("days") else "Due today", "when": f"{x.get('days', 0)} days"}
            base = dict(D.late(c, row, today) if x.get("days") else D.due(c, row, today), kind="Suggested")
        gap = x.get("gap")
        fill = sum(y["min"] for y in placed if y.get("gap") is gap) if gap else 0
        tags = [tag("suggested" if is_placed else "does not fit", None if is_placed else "bad"), tag(_dur(x["min"])), tag("last day", "bad") if x.get("last") else None,
                tag(f"{x['days']} days late", "bad") if x.get("days") else None, tag("needs asking", "bad") if x.get("ask") else None, tag(D._proj(c)) if c else None]
        d = dict(base, when=when, why=x["why"] + (f" It fits the open time from {_hm(gap[0])} to {_hm(gap[1])}." if gap else " There is not enough open time before it stops being useful.")
                 + f" The {_dur(x['min'])} is {x['est']}.",
                 tags=[t_ for t_ in tags if t_], reasons=None,   # the drawer shows the points or the why, and here the why is where it fits
                 late={"days": x["days"], "from": f"due {c.get('date')}"} if x.get("days") else None,
                 meter={"title": f"With the rest, fills {_dur(fill)} of the {_dur((gap[1] - gap[0]) * 60)} open from {_hm(gap[0])}", "pct": round(100 * fill / ((gap[1] - gap[0]) * 60)),
                        "left": _hm(gap[0]), "right": _hm(gap[1])} if gap else None,
                 related=[k for k in ([m["key"]] if m else []) + ([f"w-{o['id']}"] if o else []) + ([f"l{late.index(c)}"] if c in late else []) + ([f"d{due.index(c)}"] if c in due else []) if k])
        if not x.get("ask") and is_placed and not o:
            d["act"] = D.act("Hold this time", "hygiene", "calendar-hold", f"propose a calendar hold from {_hm(x['at'])} to {_hm(x['end'])} for \"{x['title']}\". You accept it in your calendar; nothing is placed until you do.")
        x["detail"] = d
        if is_placed:
            mark(x["key"], "fit", x["at"], f"{x['title'][:28]}{'…' if len(x['title']) > 28 else ''} · {x['min']}m", "sug", d, tone=x["tone"])

    for i, c in enumerate(late):
        days = (today - (parse_date(c.get("date")) or today)).days
        row = {"sev": "critical" if days > 7 else "at-risk", "pill": "Late", "when": f"{days} days"}
        s = next((x for x in todo if x.get("c") is c), None)
        mark(f"l{i}", "due", AXIS[0], f"{days} day{'s' if days != 1 else ''} late · {str(c.get('title'))[:34]}", "missed",
             dict(D.late(c, row, today), tags=[tag("late", "bad"), tag(str(c.get("kind") or "item").replace("-", " ")), tag("yours"), tag(D._proj(c))],
                  reasons=reasons(c), late={"days": days, "from": f"due {c.get('date')}"}, related=[s["key"]] if s else None))
    for i, c in enumerate(due):
        h = _clock(c.get("time"), w1)
        row = {"sev": "at-risk", "pill": "Due today", "when": "Today"}
        s = next((x for x in todo if x.get("c") is c), None)
        mark(f"d{i}", "due", h, f"{str(c.get('title'))[:30]} · due {_hm(h) if c.get('time') else 'today'}", "next" if h > now_h else "missed",
             dict(D.due(c, row, today), tags=[tag("due today"), tag(str(c.get("kind") or "item").replace("-", " ")), tag(D._proj(c))], reasons=reasons(c), related=[s["key"]] if s else None), end=True)

    for o in waiting:
        m = next((mm for mm in meetings if mm["prep"] is o), None)
        made = hour(o.get("created"))
        a = max(AXIS[0], made if made is not None else AXIS[0])
        b = m["a"] if m else AXIS[1]
        exp = parse_date(o.get("expires"))
        last = exp is not None and exp <= today
        gone = bool(m) and m["a"] <= now_h
        age = (today - (parse_ts(o.get("created")) or dt.datetime.combine(today, dt.time(), tz)).astimezone(tz).date()).days
        life = max(1, age + ((exp - today).days if exp else 0) + 1)
        s = next((x for x in todo if x.get("wo") is o), None)
        mark(f"w-{o['id']}", "wait", a, f"{o.get('kind')} · {str(o.get('title'))[:44]}" + (f" · until {_hm(b)}" if m else " · last day" if last else ""), "missed" if last or gone else "ran",
             dict(D.review(o), when=f"waiting {age} day{'s' if age != 1 else ''}" if age else "prepared today", pill="Last day" if last else "Past its meeting" if gone else "To review",
                  sev="critical" if last else "at-risk",
                  tags=[tag("draft"), tag(f"lane: {o.get('lane')}"), tag(str(o.get("kind") or "").replace("-", " ")), tag("last day", "bad") if last else None][: 4 if last else 3],
                  meter={"title": f"Day {min(life, age + 1)} of {life} before it expires", "pct": round(100 * min(life, age + 1) / life), "left": f"prepared {str(o.get('created'))[:10]}",
                         "right": f"expires after {o.get('expires')}", "tone": "bad" if last else None} if exp else None,
                  related=[k for k in ([s["key"]] if s else []) + ([m["key"]] if m else []) if k]), "bar", max(b, a + 0.25))
    hits = (f.json("signals/watch.json") or {}).get("hits") or {}
    for i, h_ in enumerate(sorted((x for x in hits.values() if isinstance(x, dict) and x.get("state") != "cleared"), key=lambda x: x.get("first_seen") or "")):
        h = hour(h_.get("at") or h_.get("first_seen"))
        if h is None or not h_.get("reason"):
            continue
        row = {"when": _hm(h), "sev": "at-risk" if h_.get("kind") in ("dm", "mention", "review-request", "failed-check") else "watch", "pill": "Addressed to you"}
        mark(f"h{i}", "wait", h, f"{_hm(h)} {str(h_['reason'])[:36]}", "ran",
             dict(D.watch_hit(h_, row), tags=[tag(str(h_.get("kind") or "hit").replace("-", " ")), tag(str(h_.get("source") or "")), tag(f"from {h_['author']}") if h_.get("author") else None][:3]))
    for m in marks:   # tag lists are built with optional entries
        if isinstance(m.get("detail"), dict) and m["detail"].get("tags"):
            m["detail"]["tags"] = [t_ for t_ in m["detail"]["tags"] if t_ and t_.get("t")]

    # ── your PA: the morning run, the hourly check, routines ─────────────────────────────────
    events = sorted(((hour(x.get("ts")), x) for x in runs.get(date, []) if hour(x.get("ts")) is not None), key=lambda e: e[0])
    all_ts = [parse_ts(x.get("ts")) for day in runs for x in runs[day] if x.get("ts")]
    started = min((t_ for t_ in all_ts if t_), default=None)
    before = started is None or started.astimezone(tz).date() > today
    slot = lambda h: "next" if h > now_h else "before" if before or (started.astimezone(tz).date() == today and h < hour(started.isoformat())) else "missed"
    run_at = _clock((((profile.get("capability") or {}).get("run_at")) or profile.get("run_at") or "05:30"), 5.5)
    log_src = src("runs/summary.json" if layout == "cloud" else f"runs/{date}.ndjson")
    ends = [h for h, x in events if x.get("step") == "run.end"]
    look = [x for _, x in events if x.get("step") == "lookahead"]
    intake = [x for _, x in events if x.get("step") == "intake"]
    workday = today.weekday() < 5
    if ends:
        n = look[-1].get("candidates", 0) if look else 0
        errs = (intake[-1].get("errors") or []) if intake else []
        mark("run", "run", max(AXIS[0], ends[0]), f"{_hm(ends[0])} run · {n} items", "ran", det("Morning run", f"Morning run at {_hm(ends[0])}", _hm(ends[0]), "ran",
             f"Collected and ranked {n} items for the next ten days, then built My day.", f"Scheduled for {_hm(run_at)} each weekday.",
             facts=[{"k": "Runs today", "v": str(len(ends))}, {"k": "Signals read", "v": str(intake[-1].get("signals")) if intake else None},
                    {"k": "Could not read", "v": ", ".join(str(e) for e in errs) or None}, {"k": "Without an owner", "v": str(look[-1].get("questions", "")) if look else None}],
             source=log_src, prompt=f"Show me what my PA collected and decided on {date}.",
             tags=[tag("ran"), tag(_hm(ends[0])), tag(f"{n} items ranked"), tag(f"{len(errs)} not read", "bad") if errs else None]))
    elif workday:
        st = slot(run_at)
        mark("run", "run", max(AXIS[0], run_at), f"{_hm(run_at)} run", st if st != "before" else "next", det("Morning run", {"missed": "Did not run", "before": "Not started", "next": "To come"}[st], _hm(run_at), "missed" if st == "missed" else "next",
             {"missed": "No run today: My day was not rebuilt this morning.", "before": "Your PA had not started yet.", "next": "The next morning run."}[st],
             f"Scheduled for {_hm(run_at)} each weekday.", source=src("runs/"),
             prompt=f"Why did my PA not run on {date}? Check its run log and the scheduled task." if st == "missed" else "When does my PA run next, and what will it read?"))
    ticks = [(h, x) for h, x in events if x.get("step") == "tick"]
    jobs = sum(int(x.get("jobs") or 0) for _, x in ticks)
    due_ticks = 0
    if workday:
        for hh in TICK_HOURS:
            got = next(((h, x) for h, x in ticks if abs(h - hh) <= 0.5), None)
            st = "ran" if got else slot(float(hh))
            due_ticks += st in ("ran", "missed")
            marks.append({"key": f"t{hh}", "layer": "tick", "h": got[0] if got else float(hh), "state": "next" if st == "before" else st, "shape": "pip", "job": bool(got and got[1].get("jobs"))})
        tick_det = det("Hourly check", f"{len(ticks)} of {due_ticks} checks so far" if due_ticks else "Still to come", "08:00 to 18:00", "ran" if ticks else "next",
                       f"{len(ticks)} hourly check{'s' if len(ticks) != 1 else ''} ran; {jobs} found a routine job." if ticks else "No hourly check has run yet today.",
                       "Every hour from 08:00 to 18:00 the PA looks for routines that are due. Nothing due costs almost nothing.",
                       facts=[{"k": "Times", "v": ", ".join(_hm(h) for h, _ in ticks)}, {"k": "Jobs", "v": str(jobs)}], source=log_src, prompt=f"What did my PA's hourly checks do on {date}?",
                       tags=[tag(f"{len(ticks)} of {len(TICK_HOURS)}"), tag(f"{jobs} job{'s' if jobs != 1 else ''}")],
                       meter={"title": f"{len(ticks)} of {len(TICK_HOURS)} checks so far", "pct": round(100 * len(ticks) / len(TICK_HOURS)), "left": "08:00", "right": "18:00"})
    else:
        tick_det = det("Hourly check", "Not on a weekend", "weekdays", "next", "The hourly check runs on weekdays.", "Every hour from 08:00 to 18:00 on a working day.", source=log_src)
    routines = [r for r in (f.yaml(str(p.relative_to(f.p("routines").parent)), {}) for p in f.glob("routines", "*.yaml")) if isinstance(r, dict) and r.get("id")]
    outcomes: dict = {}
    for r in routines:
        ran_today = False
        for i, rr in enumerate(r.get("runs") or []):
            h = hour(rr.get("at"))
            if h is None:
                continue
            ran_today = True
            oc = rr.get("outcome") or "ran"
            outcomes[oc] = outcomes.get(oc, 0) + 1
            st = "missed" if oc == "failed" else "ran"
            mark(f"r-{r['id']}-{i}", "tick", h, f"{_hm(h)} {str(r.get('title') or r['id'])[:26]} · {oc}", st, det("Routine", r.get("title") or r["id"], _hm(h), st, f"{r.get('title') or r['id']}: {oc}.",
                 rr.get("note") or "A routine run always waits for your decision or reports what it did.",
                 facts=[{"k": "Outcome", "v": oc}, {"k": "Draft", "v": rr.get("wo")}, {"k": "Cost", "v": f"${rr['cost_usd']:.2f}" if isinstance(rr.get("cost_usd"), (int, float)) else None}],
                 source=src(f"routines/{r['id']}.yaml · runs"), prompt=f"Show me the last runs of my routine \"{r.get('title')}\" and what each produced.",
                 pill=oc.capitalize(), sev="critical" if oc == "failed" else "clear", tags=[tag("routine"), tag(oc, "bad" if oc == "failed" else None)],
                 related=[f"w-{rr['wo']}"] if rr.get("wo") else None))
        trig = r.get("trigger") or {}
        if r.get("enabled") and not ran_today and trig.get("type", "schedule") == "schedule" and trig.get("at") and DAY[today.weekday()] in [str(x)[:3].capitalize() for x in trig.get("days") or []]:
            h = _clock(trig["at"], 9.0)
            st = slot(h)
            st = "next" if st == "before" else st
            mark(f"r-{r['id']}", "tick", h, f"{_hm(h)} {str(r.get('title') or r['id'])[:26]}", st, det("Routine", r.get("title") or r["id"], _hm(h), st, r.get("output") or r.get("title") or "",
                 f"On the schedule for today at {_hm(h)}.", source=src(f"routines/{r['id']}.yaml"),
                 prompt=f"Why did my routine \"{r.get('title')}\" not run today?" if st == "missed" else f"What will my routine \"{r.get('title')}\" do next?", tags=[tag("routine"), tag("to come" if st == "next" else "did not run", None if st == "next" else "bad")]))

    # ── the next move, and whether the rest of the day fits ───────────────────────────────────
    in_m = next((m for m in meetings if m["a"] <= now_h < m["b"]), None)
    next_m = next((m for m in meetings if m["a"] > now_h), None)
    headline = f"in {in_m['title']} until {_hm(in_m['b'])}" if in_m else f"{_dur((next_m['a'] - now_h) * 60)} before {next_m['title']}" if next_m else "no more meetings today"
    first = next((x for x in placed if x["end"] > now_h), None)
    nxt = {"headline": headline, "title": first["title"], "sub": f"{_hm(first['at'])} · {_dur(first['min'])}. {first['why']}", "key": first["key"], "detail": first["detail"]} if first else \
          {"headline": headline, "title": "Nothing to place right now", "sub": "Nothing of yours is due, late or waiting, or the working day is over.", "key": None, "detail": None}
    fit = {"open_min": round(open_min), "work_min": work, "spare_min": round(spare), "open": _dur(open_min), "work": _dur(work), "spare": _dur(abs(spare)), "fits": spare >= 0,
           "longest": f"{_hm(longest[0])} to {_hm(longest[1])}" if longest else None,
           "segs": [{"min": x["min"], "tone": x["tone"], "title": x["title"]} for x in placed + unplaced]}

    # ── what the day resolves into ───────────────────────────────────────────────────────────
    row = lambda title, sub, sev, pill, detail=None, when="": {"when": when, "title": title, "sub": sub, "sev": sev, "pill": pill, "detail": detail}
    order = [row(x["title"], f"{_dur(x['min'])} · {x['why']}", "critical" if x["tone"] else "watch", "Needs asking" if x.get("ask") else "Last day" if x.get("last") else "Late" if x.get("days") else "Fits",
                 x["detail"], _hm(x["at"])) for x in placed if x["end"] > now_h]
    tight = [row(f"{_dur((b[-1]['b'] - b[0]['a']) * 60)} without a break", f"{len(b)} meetings, {_hm(b[0]['a'])} to {_hm(b[-1]['b'])}", "at-risk", "No break",
                 next(m_["detail"] for m_ in marks if m_["key"] == min(b, key=lambda x: (x["ext"], x["b"] - x["a"]))["key"]), _hm(b[0]["a"])) for b in blocks if b[-1]["b"] > now_h]
    tight += [row(f"Outside guests, no prep: {m['title']}", "Ask your PA before it starts", "critical", "No prep", next(m_["detail"] for m_ in marks if m_["key"] == m["key"]), _hm(m["a"]))
              for m in meetings if m["ext"] and not m["prep"] and m["b"] > now_h]
    tight += [row(x["title"], "Expires at tomorrow's morning run", "critical", "Last day", x["detail"]) for x in todo if x.get("last")]
    tight += [row(x["title"], f"{_dur(x['min'])} · no open time before it stops being useful", "critical", "Does not fit", x["detail"]) for x in unplaced]
    long_left = [g for g in free if (g[1] - g[0]) * 60 >= 60]
    if len(long_left) == 1 and len(free) > 1 and any(x["min"] >= 30 for x in todo):   # only worth saying when the day is cut up and something needs the block
        tight.append(row("One block over an hour is left", f"{_hm(long_left[0][0])} to {_hm(long_left[0][1])}", "watch", "Protect", when=_hm(long_left[0][0])))
    since = [row(m_["detail"]["title"], m_["detail"].get("what") or "", m_["detail"]["sev"], m_["detail"]["pill"], m_["detail"], _hm(m_["h"]))
             for m_ in sorted((x for x in marks if x.get("detail") and x["shape"] == "pill" and x["key"].startswith(("v-", "h", "r-")) and x["h"] <= now_h and x["state"] != "next"), key=lambda x: x["h"])][-8:]
    if workday and due_ticks:
        since.append(row("Hourly checks", f"{jobs} found a routine job", "clear" if len(ticks) >= due_ticks else "at-risk", f"{len(ticks)} of {due_ticks}", tick_det))
    resolve = [
        {"title": "The day in order", "sub": "from the open time", "empty": "Nothing to place: nothing of yours is due, late or waiting.", "rows": order},
        {"title": "Tight spots", "sub": "from your calendar and drafts", "empty": "No tight spots today.", "rows": tight},
        {"title": "Since the morning run", "sub": "from the run records", "empty": "Nothing since the morning run." if ends else "Your PA has not run today.", "rows": since},
    ]

    layer = lambda id_, label_, sub, what, why, prompt, source="": {"id": id_, "label": label_, "sub": sub, "detail": det("Layer", label_, label, "ran", what, why, source=src(source) if source else "", prompt=prompt, pill="Layer")}
    ext_n = sum(1 for m in meetings if m["ext"])
    layers = [
        layer("you", "You", "meetings, decisions", f"{len(meetings)} meeting{'s' if len(meetings) != 1 else ''} today, {ext_n} with outside guests. The ribbon shows each at its true length; a red line marks a run with no break.",
              "Your PA reads your calendar. It never accepts, moves or declines a meeting for you.", "What is my day about, and which meeting matters most?" + D.NOSEND, f"signals/{date}.json"),
        layer("fit", "Open time", "where work could go", f"{_dur(open_min)} is open before {_hm(w1)}. Dashed marks are where your PA suggests the work that is yours could go.",
              "Work that stops being useful first goes first. A suggestion is not on your calendar, and its length is an estimate.", "Plan the rest of my day around my meetings. Do not place anything on my calendar.", f"horizon/{hz_day.isoformat()}.json"),
        layer("due", "Due and late", "yours, today", f"{len(due)} due today and {len(late)} late.", "Late work is carried in at the left edge every day until it is done, moved or handed over.",
              "What of mine is late, and what could be handed over?", f"horizon/{hz_day.isoformat()}.json"),
        layer("wait", "Waiting on you", "drafts, mentions", f"{len(waiting)} draft{'s' if len(waiting) != 1 else ''} waiting for your decision.",
              "Each draft is a bar that runs until it stops being useful. Your PA never sends; sending a draft yourself counts as approving it.", "Show me everything waiting on my decision, oldest first.", "work-orders/"),
        layer("run", "Morning run", f"{_hm(run_at)}, weekdays", "Collect, look ahead, assign, review, improve.", "It reads and proposes, and changes no record in Project State or the CRM.",
              f"Show me what my PA collected and decided on {date}.", "runs/"),
        {"id": "tick", "label": "Hourly check", "sub": "08:00 to 18:00", "detail": tick_det},
    ]

    if not todo:
        vp = [f"Nothing of yours is due, late or waiting today; ", f"{_dur(open_min)} is open" if open_min else "the working day is over", "."]
    elif spare < 0:
        vp = ["Today does not fit: ", f"{_dur(-spare)} more work than open time", "."]
    elif tight:
        b = next((b for b in blocks if b[-1]["b"] > now_h), None)
        vp = ["Today fits; the tight spot is ", f"{_hm(b[0]['a'])} to {_hm(b[-1]['b'])}" if b else tight[0]["title"][0].lower() + tight[0]["title"][1:], f": {len(b)} meetings with no break." if b else "."]
    else:
        vp = ["Today fits: ", f"{_dur(work)} of work into {_dur(open_min)} of open time", "."]
    return {"date": date, "label": label, "timezone": tzname or "UTC", "axis": {"from": AXIS[0], "to": AXIS[1]}, "work": {"from": w0, "to": w1}, "now": round(now_h, 3),
            "ran": bool(ends), "layers": layers, "marks": marks, "next": nxt, "fit": fit, "resolve": resolve, "verdict_parts": vp}


# ── the same day, from the chief-of-staff ledger ─────────────────────────────────────────────────

def _ledger_day(f, led, profile, today, tz, tzname, now, now_h, src, label, past=False) -> dict:
    date = today.isoformat()
    items, header = led["items"], led["header"]
    lines = L.activity(f)
    limits: list[str] = []
    if past:   # the list as it stood at the end of that day, not as it stands now
        now = min(now, dt.datetime.combine(today, dt.time(23, 59), tz))
        items, limits = L.as_of(items, lines, now)
    # the day record (docs/PA-DAY-RECORD-SPEC.md section 6): what was written that day, as it happened. A day without
    # any of it keeps the older drawing, rebuilt from the items' own dates (section 6.3).
    rec_state = L.day_state(lines, today, tz)
    dl = L.day_lines(lines, today, tz) if rec_state != "rebuilt" else []
    changed_ids = {x.get("id") for x in dl if x["event"] == "pa.item.status"}
    day = "that day" if past else "today"
    morning = "that morning's" if past else "this morning's"
    hrs = profile.get("hours") if isinstance(profile.get("hours"), dict) else {}
    w0, w1 = _clock(hrs.get("start"), WORK[0]), _clock(hrs.get("end"), WORK[1])
    marks: list[dict] = []
    tag = lambda t, tone=None: {"t": t, "tone": tone} if tone else {"t": t}

    def hour(t: Optional[dt.datetime]) -> Optional[float]:
        if t is None:
            return None
        t = t.astimezone(tz)
        return round(t.hour + t.minute / 60, 3) if t.date() == today else None

    def mark(key, layer, h, label_, state, det, shape="pill", **flags):
        m = {"key": key, "layer": layer, "h": round(max(AXIS[0], min(AXIS[1], h)), 3), "label": label_, "state": state, "shape": shape, "detail": det}
        m.update({k: v for k, v in flags.items() if v})
        marks.append(m)
        return m

    def det(kind, title, when, state, what, why, facts=None, source="", prompt="", pill=None, sev=None, tags=None):
        d = D.detail(kind=kind, project="Your PA", title=title, when=when, sev=sev or SEV[state], pill=pill or PILL[state], what=what, why=why, facts=facts, source=source, prompt=prompt)
        if tags:
            d["tags"] = [t for t in tags if t and t.get("t")]
        return d

    short = lambda s, n: f"{str(s)[:n]}{'…' if len(str(s)) > n else ''}"

    # ── the items: waiting on you, the PA's work, results to confirm ─────────────────────────
    def item_marks(group, layer, state, prefix):
        out = []
        for it in group:
            days = L.age_days(it, now)
            age = L.age_label(it, now)
            d = D.ledger_item(it, age, days, src(it["path"]), {"path": src(it["path"]), "label": "Open the item"} if f.cloud else None)
            h = hour(L.when(it.get("date")))
            m = mark(f"{prefix}-{it['id']}", layer, h if h is not None else AXIS[0], f"{age} · {short(it.get('title') or it['id'], 40)}" if age != "–" else short(it.get("title") or it["id"], 44),
                     state, d, tone="bad" if d["sev"] == "critical" else None, changed=it.get("id") in changed_ids)
            out.append((it, m, age))
        return out

    waiting = item_marks(L.waiting_on_owner(items), "wait", "missed", "w")
    working = item_marks(L.pa_work(items), "run", "next", "p")
    confirm = item_marks(L.to_confirm(items), "fit", "ran", "c")

    # ── the morning brief: meetings and what is due, when it is today's ──────────────────────
    brief_name = f"briefs/{date}.json"   # the morning's dated copy (spec section 3.2); before it existed, latest.json
    brief = f.json(brief_name)
    if not isinstance(brief, dict):
        brief_name = "briefs/latest.json"
        brief = f.json(brief_name)
    brief = brief if isinstance(brief, dict) else None
    brief_day = str((brief or {}).get("date") or "")[:10] or None
    fresh = brief_day == date
    brief_src = src(brief_name)
    planned_raw = (brief or {}).get("meetings") if fresh else None
    planned = [m for m in planned_raw if isinstance(m, dict)] if isinstance(planned_raw, list) else []
    held = {x["id"]: x for x in dl if x["event"] == "pa.meeting.held" and x.get("id")}
    # the plan draws the meetings: with it, the brief's start-time rows are not drawn again; without it, only a row
    # that a held line names (same title) gives way to the held bar
    held_titles = {_norm(str(x.get("title") or "")) for x in held.values()} - {""}
    skip_row = (lambda r: True) if planned else (lambda r: _norm(str(r.get("title") or "")) in held_titles)
    meetings, due_rows, late_rows = [], [], []

    def brief_det(r, kind, state, pill=None, sev=None):
        bd = r.get("detail") if isinstance(r.get("detail"), dict) else {}
        d = det(kind, str(bd.get("title") or r.get("title") or ""), str(r.get("when") or ""), state, str(bd.get("what") or r.get("title") or ""),
                str(bd.get("why") or r.get("sub") or f"From {morning} brief."), facts=[{"k": "Note", "v": r.get("sub")}, {"k": "Project", "v": bd.get("project")}],
                source=brief_src, prompt=str(bd.get("prompt") or f"What do I need for \"{r.get('title')}\" today?") + D.NOSEND,
                pill=pill or r.get("pill"), sev=sev or (r.get("sev") if r.get("sev") in ("clear", "watch", "at-risk", "critical") else None))
        if isinstance(bd.get("record"), dict) and bd["record"].get("path"):
            d["record"] = bd["record"]
        return d

    if fresh:
        for i, r in enumerate(x for x in brief.get("today") or [] if isinstance(x, dict)):
            a = _clock(r.get("when"), None)
            if a is not None and skip_row(r):
                continue
            if a is not None:   # a start time; the brief does not carry how long it runs
                st = "yours" if a <= now_h else "next"
                meetings.append((a, r, mark(f"m{i}", "you", a, f"{_hm(a)} {short(r.get('title') or 'Meeting', 30)}", st, brief_det(r, "Meeting", st))))
            else:
                st = "next" if w1 > now_h else "missed"
                due_rows.append((r, mark(f"d{i}", "due", w1, f"{short(r.get('title') or 'Due today', 34)} · due today", st, brief_det(r, "Due today", st), end=True)))
        for i, r in enumerate(x for x in brief.get("decisions") or [] if isinstance(x, dict)):
            due_rows.append((r, mark(f"q{i}", "due", AXIS[0], f"{r.get('when') or ''} · {short(r.get('title') or 'Decision', 34)}".strip(" ·"), "missed", brief_det(r, "Decision", "missed"))))
        for i, r in enumerate(x for x in brief.get("late") or [] if isinstance(x, dict)):
            late_rows.append((r, mark(f"l{i}", "due", AXIS[0], f"{r.get('when') or ''} late · {short(r.get('title') or 'Late', 34)}".strip(" ·"), "missed", brief_det(r, "Late item", "missed"))))
        meetings.sort(key=lambda m: m[0])
    late_total = (brief or {}).get("late_total") if fresh else None

    # ── the day record: meetings held against the plan, work in and out, documents, conversations, achievements ──
    log_src = "logs/activity.ndjson"
    rec_why = "From the day record: a line your PA wrote when it happened. Titles, names and counts only; no message or transcript text is kept."
    happened = lambda x: x.get("happened") or x["at"]
    rtitle = lambda x: str(x.get("title") or x.get("id") or "")   # a line's summary is the routine's own prose: never shown
    transcripts = {}
    for x in dl:
        if x["event"] == "pa.transcript.ready":
            transcripts.setdefault(str(x.get("meeting") or f"tr:{x.get('id')}"), x)

    def meeting_mark(key, title, start, end, line, plan):
        a, b = _clock(start, None), _clock(end, None)
        if a is None and line:   # the plan gave no usable time: the held line's own
            a, b = _clock(line.get("start"), None), _clock(line.get("end"), None)
        if a is None:
            return None
        tr = transcripts.get(str((line or plan or {}).get("id") or ""))
        facts = [{"k": "Planned", "v": f"{start}–{end}" if plan and end else start if plan else "not in the morning's plan"},
                 {"k": "Held", "v": f"{line.get('start')}–{line.get('end')}" if line else None}, {"k": "Guests", "v": str(line["guests_n"]) if line and line.get("guests_n") is not None else None},
                 {"k": "Outside guests", "v": "yes" if (line or plan or {}).get("outside") else None}, {"k": "Project", "v": (line or {}).get("project")},
                 {"k": "Transcript", "v": (f"{_hm(hour(happened(tr)))} · {tr.get('action_items_n')} action items" if tr.get("action_items_n") is not None else _hm(hour(happened(tr)))) if tr else None}]
        if line:   # held: a solid bar from its start to its end
            a2, b2 = _clock(line.get("start"), a), _clock(line.get("end"), b)
            st = "ran"
            d = det("Meeting", title, f"{line.get('start')}–{line.get('end')}", st, f"Held {line.get('start')}–{line.get('end')}" + (", with a transcript." if tr else "."), rec_why,
                    facts=facts, source=log_src, prompt=f"What came out of \"{title}\"?" + D.NOSEND)
            m = mark(key, "you", a2, f"{_hm(a2)} {short(title, 30)}", st, d, shape="bar" if b2 is not None and b2 > a2 else "pill", out=bool((line or plan or {}).get("outside")))
            if b2 is not None and b2 > a2:
                m["h2"] = round(min(AXIS[1], b2), 3)
            if tr and hour(happened(tr)) is not None:
                marks.append({"key": f"{key}-tr", "layer": "you", "h": round(max(AXIS[0], min(AXIS[1], hour(happened(tr)))), 3), "state": "ran", "shape": "pip"})
        else:     # planned, not held (or not yet): dashed at its start
            gone = past or (b if b is not None else a) <= now_h
            st = "next"
            d = det("Meeting", title, start, st, "In the morning's plan; no record that it was held." if gone else "In the morning's plan, still to come.",
                    "The morning brief lists the day's meetings; meeting prep and the evening record the ones held." , facts=facts, source=brief_src,
                    prompt=f"What do I need for \"{title}\"?" + D.NOSEND, pill="Not held" if gone else "To come")
            m = mark(key, "you", a, f"{_hm(a)} {short(title, 26)}" + (" · not held" if gone else ""), st, d, out=bool(plan.get("outside")))
        return a, {"title": title}, m

    for i, pm in enumerate(planned):
        got = meeting_mark(f"mp{i}", str(pm.get("title") or "Meeting"), pm.get("start"), pm.get("end"), held.get(pm.get("id")), pm)
        if got:
            meetings.append(got)
    planned_ids = {pm.get("id") for pm in planned}
    for i, (hid, x) in enumerate(held.items()):
        if hid not in planned_ids:
            got = meeting_mark(f"mh{i}", rtitle(x), x.get("start"), x.get("end"), x, None)
            if got:
                meetings.append(got)
    meetings.sort(key=lambda m: m[0])

    def line_marks(layer, events, prefix, kind, label_of=None, facts_of=None, skip=None, pool=None):
        out = []
        for i, x in enumerate(x for x in (dl if pool is None else pool) if x["event"] in events and not (skip and skip(x))):
            h = hour(happened(x))
            if h is None:
                continue
            t = rtitle(x)
            out.append(mark(f"{prefix}{i}", layer, h, short(label_of(x) if label_of else t, 40), "ran",
                            det(kind, t, _hm(h), "ran", f"{kind} at {_hm(h)}" + (" (backfilled)" if x.get("backfill") else "") + ".", rec_why,
                                facts=(facts_of(x) if facts_of else []) + [{"k": "Record", "v": x["event"]}, {"k": "Id", "v": x.get("id")}, {"k": "Link", "v": x.get("link")}],
                                source=log_src, prompt=f"Tell me about \"{t}\"." + D.NOSEND)))
        return out

    added_wps = {x.get("wp") for x in dl if x["event"] == "pa.item.added" and x.get("wp")}
    rec_in = line_marks("in", ("pa.item.added", "pa.assignment.received"), "in", "New work", skip=lambda x: x["event"] == "pa.assignment.received" and x.get("id") in added_wps,
                        facts_of=lambda x: [{"k": "Kind", "v": x.get("kind")}, {"k": "From", "v": x.get("source")}, {"k": "Package", "v": x.get("wp")}])
    rec_out = line_marks("out", ("pa.assignment.reported", "pa.item.archived", "pa.assignment.closed"), "out", "Work completed", pool=L.completed(dl),
                         facts_of=lambda x: [{"k": "How", "v": x.get("how") or {"pa.assignment.reported": "reported", "pa.assignment.closed": "confirmed"}.get(x["event"])}])
    rec_docs = line_marks("docs", ("pa.doc.written",), "doc", "Document", label_of=lambda x: f"{rtitle(x)}" + (" · yours" if x.get("by") == "owner" else ""),
                          facts_of=lambda x: [{"k": "By", "v": "you" if x.get("by") == "owner" else "your PA" if x.get("by") == "pa" else None}, {"k": "Verb", "v": x.get("verb")}, {"k": "Project", "v": x.get("project")}])
    rec_conv = line_marks("conv", ("pa.conversation",), "cv", "Conversation",
                          label_of=lambda x: f"{', '.join(L.names(x.get('with'))) or rtitle(x)} · {x.get('channel') or ''} · {x.get('threads_n') or 0} thread{'s' if str(x.get('threads_n')) != '1' else ''}",
                          facts_of=lambda x: [{"k": "With", "v": ", ".join(L.names(x.get("with")))}, {"k": "Channel", "v": x.get("channel")}, {"k": "Threads", "v": str(x.get("threads_n")) if x.get("threads_n") is not None else None},
                                              {"k": "New items", "v": str(x.get("items_n")) if x.get("items_n") else None}])
    rec_ach = line_marks("ach", ("pa.achievement",), "ach", "Achievement", facts_of=lambda x: [{"k": "Rests on", "v": ", ".join(L.names(x.get("from")))}, {"k": "Project", "v": x.get("project")}])

    tr_n = len(transcripts)
    held_planned = sum(1 for pm in planned if pm.get("id") in held)
    unplanned = len(held) - held_planned
    meet_part = (f"Planned {len(planned)} meeting{'s' if len(planned) != 1 else ''}, held {held_planned}" + (f", {unplanned} more held" if unplanned else "") if planned
                 else f"{len(held)} meeting{'s' if len(held) != 1 else ''} held")
    rec_summary = " · ".join(p for p in (meet_part, f"{tr_n} transcript{'s' if tr_n != 1 else ''}", f"{len(rec_in)} item{'s' if len(rec_in) != 1 else ''} in, {len(rec_out)} done",
                                         f"{len(rec_docs)} document{'s' if len(rec_docs) != 1 else ''}", f"{len(rec_conv)} conversation{'s' if len(rec_conv) != 1 else ''}",
                                         f"{len(rec_ach)} achievement{'s' if len(rec_ach) != 1 else ''}") if p) if dl else None
    if past and rec_state == "recorded":
        limits.append("Not closed: the evening's day close is not on file for this day, so it shows only the lines written as things happened.")
    elif past and rec_state == "rebuilt":
        limits.append("Rebuilt, not recorded: this day has no day-record lines, so it is drawn from the items' own dates.")
    record = {"state": rec_state, "label": {"closed": "Closed", "recorded": "Not closed" if past else "Recorded so far", "rebuilt": "Rebuilt, not recorded" if past else "Not recorded"}[rec_state],
              "summary": rec_summary}

    # ── what ran today: the header's runs and the log's pa.* lines ───────────────────────────
    recs = L.day_records(header, lines, tz).get(today, [])
    ran = [r for r in recs if r["kind"] != "packages" and r["src"] == "header"]
    logged = [r for r in recs if r["kind"] == "log"]
    ledger_src = src("signals/ledger.json")
    sweeps = [r for r in ran if r["kind"] == "sweep"]
    for i, r in enumerate(sweeps):
        busy = bool(r.get("assignments") or r.get("replies") or r.get("added") or r.get("closed"))
        marks.append({"key": f"t{i}", "layer": "tick", "h": round(max(AXIS[0], min(AXIS[1], hour(r["at"]))), 3), "state": "ran", "shape": "pip", "job": busy})
    for i, r in enumerate(r for r in ran if r["kind"] != "sweep"):
        h = hour(r["at"])
        name = L.RUN_LABEL[r["kind"]]
        mark(f"r{i}", "tick", h, f"{_hm(h)} {name.lower()}", "ran", det("Routine run", f"{name} at {_hm(h)}", _hm(h), "ran", f"The {name.lower()} routine recorded a run at {_hm(h)}.",
             "From the ledger header, which each routine updates when it finishes.",
             facts=[{"k": "Page", "v": r.get("link")}, {"k": "Meetings prepared", "v": str(r["meetings"]) if r.get("meetings") else None}, {"k": "Decisions waiting", "v": str(r["decisions"]) if r.get("decisions") else None},
                    {"k": "Drafts", "v": str(r["drafts"]) if r.get("drafts") else None}, {"k": "Found", "v": str(r["found"]) if r.get("found") else None}],
             source=ledger_src, prompt=f"What did my PA's {name.lower()} do on {date}?", tags=[tag("ran"), tag(name.lower())]))
    acted = sum(1 for r in sweeps if r.get("assignments") or r.get("replies") or r.get("added") or r.get("closed"))
    sweep_det = det("Sweeps", f"{len(sweeps)} sweep{'s' if len(sweeps) != 1 else ''} on file {day}" if sweeps else f"No sweep on file {day}", "today", "ran" if sweeps else "next",
                    f"{len(sweeps)} sweep{'s' if len(sweeps) != 1 else ''} recorded {day}; {acted} added, closed or took something." if sweeps else f"The ledger header holds no sweep for {day}.",
                    f"The header keeps only its newest sweep lines, so an earlier sweep {day} may no longer be listed.",
                    facts=[{"k": "Times", "v": ", ".join(_hm(hour(r["at"])) for r in sweeps)}, {"k": "Added", "v": str(sum(r.get("added") or 0 for r in sweeps))},
                           {"k": "Closed", "v": str(sum(r.get("closed") or 0 for r in sweeps))}, {"k": "Assignments taken", "v": str(sum(r.get("assignments") or 0 for r in sweeps))},
                           {"k": "Lines in the activity log", "v": str(len(logged)) if logged else None}],
                    source=ledger_src, prompt=f"What did my PA's sweeps do on {date}?", pill=f"{len(sweeps)} {day}")

    # ── the next move ────────────────────────────────────────────────────────────────────────
    in_or_next = next(((a, r) for a, r, _ in meetings if a > now_h), None)
    headline = (f"{_dur((in_or_next[0] - now_h) * 60)} before {in_or_next[1].get('title')}" if in_or_next else f"no more meetings {day}" if fresh and meetings else
                f"no meetings in {'that day' if past else 'today'}'s brief" if fresh else "the list at the end of the day" if past else f"no brief for today (the one on file is for {brief_day})" if brief_day else "no morning brief on file")
    first = waiting[0] if waiting else confirm[0] if confirm else None
    if first:
        it, m, age = first
        nxt = {"headline": headline, "title": it.get("title") or it["id"], "sub": f"{'Waiting on you' if waiting else 'A result to confirm'} for {age}" + (f" · {it['owner']}" if it.get("owner") else "") + ". The oldest on the list.",
               "key": m["key"], "detail": m["detail"]}
    else:
        nxt = {"headline": headline, "title": "Nothing waits on you", "sub": "No item on your PA's list is waiting for you.", "key": None, "detail": None}
    why_not = "The morning brief gives each meeting's start and not its length, so open time is not worked out." if fresh else "Only today's morning brief is kept, so a past day's calendar is not known here." if past else "There is no morning brief for today, so the calendar is not known here."
    fit = {"open_min": 0, "work_min": 0, "spare_min": 0, "open": "–", "work": "–", "spare": "–", "fits": True, "longest": "–", "segs": [], "unknown": why_not}

    # ── what the day resolves into ───────────────────────────────────────────────────────────
    row = lambda title, sub, sev, pill, detail=None, when="": {"when": when, "title": title, "sub": sub, "sev": sev, "pill": pill, "detail": detail}
    irow = lambda it, m, age: row(it.get("title") or it["id"], " · ".join(x for x in (it.get("owner"), it.get("wp")) if x), m["detail"]["sev"], m["detail"]["pill"], m["detail"], age)
    since = [row(m["detail"]["title"], m["detail"]["what"], "clear", "Ran", m["detail"], _hm(m["h"])) for m in marks if m["layer"] == "tick" and m["shape"] == "pill"]
    if sweeps:
        since.append(row("Sweeps", f"{acted} added, closed or took something", "clear", str(len(sweeps)), sweep_det, _hm(hour(sweeps[-1]["at"]))))
    resolve = [
        {"title": "Waiting on you", "sub": "from your PA's list, oldest first", "empty": "Nothing on the list waits on you.", "rows": [irow(*x) for x in waiting]},
        {"title": "Your PA's work", "sub": "results to confirm, then what it is working on", "empty": "No result to confirm and nothing in progress.", "rows": [irow(*x) for x in confirm + working]},
        {"title": f"What ran {day}", "sub": "from the ledger header", "empty": f"No routine has recorded a run {day}.", "rows": since},
    ]

    brief_what = (f"{len(meetings)} meeting{'s' if len(meetings) != 1 else ''} in {morning} brief, each at its start time." if fresh else
                  f"The morning brief on file is for {brief_day}, not today, so no meetings are drawn. This is not an empty day: it is a day without a brief." if brief_day else
                  "No morning brief is on file, so no meetings are drawn. This is not an empty day: it is a day without a brief.")
    stale = "" if fresh else f"brief is for {brief_day}" if brief_day else "no brief on file"
    layer = lambda id_, label_, sub, what, why, prompt, source: {"id": id_, "label": label_, "sub": sub, "detail": det("Layer", label_, label, "ran", what, why, source=source, prompt=prompt, pill="Layer")}
    layers = [
        layer("you", "You", "meetings, from the brief" if fresh else stale, brief_what, "Your PA reads your calendar. It never accepts, moves or declines a meeting for you.",
              "What is my day about, and which meeting matters most?" + D.NOSEND, brief_src),
        layer("due", "Due and late", "from the brief" if fresh else stale,
              (f"{len(due_rows)} due or to decide today and {len(late_rows)} late shown" + (f" of {late_total} late across your projects." if isinstance(late_total, int) else ".")) if fresh else brief_what.replace("meetings are", "due items are"),
              "Decisions and late work sit at the left edge; what is due today sits at the end of the working day.", "What of mine is due or late today?", brief_src),
        layer("wait", "Waiting on you", f"{len(waiting)} on the list", f"{len(waiting)} item{'s' if len(waiting) != 1 else ''} wait on you: asks, promises and questions from your PA.",
              "An item sits at the time it began if that was today, and at the left edge if it is older. Its label starts with how long it has waited.",
              "Show me everything waiting on me, oldest first." + D.NOSEND, src("signals/items/")),
        layer("fit", "To confirm", f"{len(confirm)} result{'s' if len(confirm) != 1 else ''}", f"{len(confirm)} result{'s' if len(confirm) != 1 else ''} your PA reported and you have not confirmed or closed.",
              "A reported result stays on the list until you confirm it or close it.", "Show me the results my PA reported that I have not confirmed.", src("signals/items/assignment/")),
        layer("run", "PA at work", f"{len(working)} in hand", f"{len(working)} assignment{'s' if len(working) != 1 else ''} your PA has queued or is working on.",
              "Your PA never sends anything; each assignment ends in a report to you.", "What is my PA working on right now?", src("signals/items/assignment/")),
        {"id": "tick", "label": "Routines", "sub": f"{len(ran)} run{'s' if len(ran) != 1 else ''} on file {day}", "detail": sweep_det},
    ]
    if dl:   # the day record's own layers (spec section 6.1), above the routines
        rec_layer = lambda id_, label_, n, unit, what, prompt: layer(id_, label_, f"{n} {unit}{'s' if n != 1 else ''}", what, rec_why, prompt, log_src)
        layers[-1:-1] = [
            rec_layer("in", "Work assigned", len(rec_in), "item", "Each new item and assignment, at the time it came in.", f"What new work came in on {date}?"),
            rec_layer("out", "Work completed", len(rec_out), "result", "Each reported assignment and closed item, at the time it finished.", f"What did my PA finish on {date}?"),
            rec_layer("docs", "Documents", len(rec_docs), "document", "Each document created or edited, your PA's and yours.", f"Which documents were written on {date}?"),
            rec_layer("conv", "Conversations", len(rec_conv), "counterpart", "One mark per person or channel you wrote to: names, channel and how many threads. Never message text.", f"Who did I talk to on {date}?"),
            rec_layer("ach", "Achievements", len(rec_ach), "achievement", "Closed items you owed or promised, results you confirmed, documents shipped outside and decisions recorded.", f"What did I achieve on {date}?"),
        ]
        layers[0]["sub"] = meet_part.lower() if (planned or held) else layers[0]["sub"]

    n = len(waiting)
    oldest = waiting[0][2] if waiting else None
    lead = [f"{n} item{'s' if n != 1 else ''} wait{'s' if n == 1 else ''} on you" if n else "Nothing waits on you", f", the oldest for {oldest}" if oldest and oldest != "–" else ""]
    if fresh:
        if past:
            lead = [f"{n} item{'s' if n != 1 else ''} waited on you" if n else "Nothing waited on you", f", the oldest for {oldest}" if oldest and oldest != "–" else ""]
        vp = ["".join(lead) + "; ", f"{len(meetings)} meeting{'s' if len(meetings) != 1 else ''} and {len(due_rows)} due or to decide", f" in {morning} brief."]
    elif past:
        lead = [f"{n} item{'s' if n != 1 else ''} waited on you" if n else "Nothing waited on you", f", the oldest for {oldest}" if oldest and oldest != "–" else ""]
        vp = ["".join(lead) + " at the end of the day; ", f"{len(ran)} routine run{'s' if len(ran) != 1 else ''} on file", ". Meetings and due items are not kept for past days."]
    else:
        vp = ["".join(lead) + "; ", "no morning brief for today", f", so meetings and due items are not shown (the one on file is for {brief_day})." if brief_day else ", so meetings and due items are not shown."]
    return {"date": date, "label": label, "timezone": tzname or "UTC", "axis": {"from": AXIS[0], "to": AXIS[1]}, "work": {"from": w0, "to": w1}, "now": round(now_h, 3),
            "ran": bool(ran), "source": "ledger", "brief": {"date": brief_day, "today": fresh}, "past": past, "record": record, "limits": limits, "layers": layers, "marks": marks, "next": nxt, "fit": fit, "resolve": resolve, "verdict_parts": vp}
