"""The detail behind every line item on the PA's pages: what it is, why it is here, the facts, the source, a prompt to
copy into Claude, and the one action the PA can take on it.

Every row on My day, Weekly, Themes and Stats carries a `detail` built here, so the Console's detail panel never makes
anything up: it shows what the run knew. The shape:

    {"kind", "project", "title", "when", "sev", "pill", "what", "why",
     "facts": [{"k", "v"}], "evidence": [{"k", "v"}], "source", "prompt",
     "act": {"label", "lane", "kind", "note"} | None}

`act` is what "Do it" asks for. The Console never acts by itself: it files a request in the person's private project
(pa/requests/), and the PA does it at its next run or hourly tick, under the PA's own rules. Anything that would go
outside Atomic 47 is only ever drafted. Prompts always end with "Do not send anything" where something could be sent.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

NOSEND = " Do not send anything."
LANES = ("comms", "docs", "research", "solution", "hygiene", "write-back")


def act(label: str, lane: str, kind: str, note: str) -> dict:
    assert lane in LANES, lane
    return {"label": label, "lane": lane, "kind": kind, "note": note}


def _proj(c: dict) -> str:
    return (c.get("project") or "").split("/")[-1] or ("CRM" if str(c.get("source", "")).startswith("crm") else "Calendar")


def _reasons(c: dict) -> str:
    rs = c.get("reasons") or c.get("ps_reasons") or []
    return ", ".join(rs) if rs else "It is in the next working days."


def _source(c: dict) -> str:
    src = c.get("source") or ""
    if src == "gcal":
        return f"Google Calendar · {c.get('date')} {c.get('time') or ''}".strip()
    if src.startswith("crm"):
        return f"Atomic 47 CRM · {src.replace('crm-', '')} · {c.get('item') or c.get('id')}"
    return f"{c.get('project') or ''} · {c.get('ref') or c.get('id')}"


def detail(*, kind: str, project: str, title: str, when: str, sev: str, pill: str, what: str, why: str,
           facts: Optional[list] = None, evidence: Optional[list] = None, source: str = "", prompt: str = "",
           action: Optional[dict] = None) -> dict:
    return {"kind": kind, "project": project, "title": title, "when": when, "sev": sev, "pill": pill, "what": what, "why": why,
            "facts": [f for f in (facts or []) if f.get("v") not in (None, "")], "evidence": evidence or [],
            "source": source, "prompt": prompt, "act": action}


# ─── My day ───────────────────────────────────────────────────────────────────

def meeting(m: dict, row: dict) -> dict:
    ext = m.get("external_attendees") or 0
    title = m["title"]
    if ext:
        prompt = (f"Prepare a one-page prep note for my {m.get('time') or ''} meeting \"{title}\" on {m.get('date')}: who is coming, "
                  f"what we last discussed (check my mail and the CRM), and two things worth asking. Save it as a draft in my PA." + NOSEND)
        a = act("Prepare a prep note", "docs", "prep-note", "write a prep note for this meeting into your drafts. Nothing is sent.")
    else:
        prompt = f"What do I need for \"{title}\" at {m.get('time') or 'today'}? Check the last notes and anything due for the people in it."
        a = None
    return detail(kind="Meeting", project=_proj(m), title=title, when=f"{m.get('date')} {m.get('time') or ''}".strip(), sev=row["sev"], pill=row["pill"],
                  what=f"{title}: {m.get('attendees', 0)} people" + (f", {ext} from outside Atomic 47." if ext else ", all internal."),
                  why=("It has outside guests and nothing is prepared yet." if ext else "It is on your calendar today.") + f" Ranked because: {_reasons(m)}.",
                  facts=[{"k": "When", "v": f"{m.get('date')} {m.get('time') or 'all day'}"}, {"k": "People", "v": str(m.get("attendees", 0))},
                         {"k": "From outside", "v": str(ext) if ext else "None"}],
                  source=_source(m), prompt=prompt, action=a)


def due(c: dict, row: dict, today: dt.date) -> dict:
    cust = str(c.get("audience") or "").startswith("customer")
    unowned = c.get("ownership") == "unowned"
    title, proj = c["title"], _proj(c)
    if unowned:
        a = act("Propose an owner", "hygiene", "owner-proposal", f"propose an owner for \"{title}\" in Assign, for you to accept. Nobody is told.")
    elif c.get("kind") in ("report", "deliverable") or cust:
        a = act("Draft it", "comms" if cust else "docs", "status-report" if c.get("kind") == "report" else "draft",
                f"draft \"{title}\" into your drafts.{' You send it.' if cust else ''}")
    else:
        a = act("Make a work order", "hygiene", "work-order", f"add \"{title}\" to your work orders, prepared at the next run.")
    return detail(kind=(c.get("kind") or "item").capitalize(), project=proj, title=title, when=str(c.get("date") or ""), sev=row["sev"], pill=row["pill"],
                  what=f"{title} ({c.get('kind') or 'item'} in {proj}), due {c.get('date')}." + (f" Status: {c['status']}." if c.get("status") else ""),
                  why=("It goes to a customer. " if cust else "") + ("Nobody owns it, so nothing is prepared for it. " if unowned else "") + f"Ranked because: {_reasons(c)}.",
                  facts=[{"k": "Due", "v": str(c.get("date") or "")}, {"k": "Owner", "v": "Nobody" if unowned else (c.get("owner") or "You")},
                         {"k": "Audience", "v": c.get("audience")}, {"k": "Project", "v": c.get("project")}],
                  source=_source(c),
                  prompt=(f"Help me with \"{title}\" in {proj}, due {c.get('date')}: what is needed, what is done, who should own it, and draft the next step." + NOSEND),
                  action=a)


def late(c: dict, row: dict, today: dt.date) -> dict:
    d = row["when"]
    title, proj = c["title"], _proj(c)
    return detail(kind="Late item", project=proj, title=title, when=d + " late", sev=row["sev"], pill=row["pill"],
                  what=f"{title} ({c.get('kind') or 'item'} in {proj}) was due {c.get('date')}." + (f" {c['audience']}." if c.get("audience") and "%" in str(c.get("audience")) else ""),
                  why=f"It is yours and {d} late. Ranked because: {_reasons(c)}.",
                  facts=[{"k": "Due", "v": str(c.get("date"))}, {"k": "Late by", "v": d}, {"k": "Status", "v": c.get("status")}, {"k": "Project", "v": c.get("project")}],
                  source=_source(c),
                  prompt=f"Go through \"{title}\" in {proj}: what is actually done, what is not, and propose a realistic new date with the reason. Show me before changing anything.",
                  action=act("Propose a new date", "hygiene", "re-date", f"propose a new date for \"{title}\", for you to accept."))


def next_day(n: dict) -> dict:
    return detail(kind="Working day", project="All your projects", title=f"{n['when']}: {n['title']}", when=n["when"], sev=n["sev"], pill=n["label"],
                  what=f"{n['when']}: {n['title']}." + (f" {n['sub']}." if n.get("sub") else ""),
                  why="The next working days, so a crowded day shows before it arrives.",
                  facts=[{"k": "Due", "v": str(n["due"])}, {"k": "No owner", "v": str(n["unowned"])}],
                  source="pa/horizon/<date>.json", prompt=f"Plan {n['when']} for me: the meetings, what is due, who owns each, and what I should move or hand off.",
                  action=act("Propose owners", "hygiene", "owner-proposal", f"propose owners for {n['when']}'s unowned items in Assign.") if n.get("unowned") else None)


def assign(q: dict, row: dict) -> dict:
    title, proj = q["title"], _proj(q)
    cust = str(q.get("audience") or "").startswith("customer")
    return detail(kind=(q.get("kind") or "item").capitalize(), project=proj, title=title, when=row["when"], sev=row["sev"], pill="No owner",
                  what=f"{title} ({q.get('kind') or 'item'} in {proj}), due {q.get('date') or 'with no date'}.",
                  why="Nothing gets prepared for an item nobody owns." + (" It goes to a customer." if cust else "") + f" Ranked because: {_reasons(q)}.",
                  facts=[{"k": "Due", "v": str(q.get("date") or "")}, {"k": "Audience", "v": q.get("audience")}, {"k": "Project", "v": q.get("project")}],
                  source=_source(q),
                  prompt=f"Who should own \"{title}\" in {proj}? Look at who has worked on it and on that project, suggest an owner with a reason, and draft a one-line handover." + NOSEND,
                  action=act("Propose an owner", "hygiene", "owner-proposal", f"propose an owner for \"{title}\", for you to accept. Nobody is told."))


def house(p: dict, row: dict) -> dict:
    return detail(kind="Tidying", project="Your projects", title=p["title"], when="Today", sev=row["sev"], pill="Suggested",
                  what=f"{p['title']}: {p['detail']}.", why=f"Proposed: {p['action']}. Nothing changes until you accept it.",
                  facts=[{"k": "Where", "v": p.get("detail")}, {"k": "Items", "v": str(len(p.get("refs") or []))}],
                  source=f"pa/housekeeping/<date>.json · {p['id']}",
                  prompt=f"{p['title']} ({p['detail']}). For each one, suggest what to do: {p['action'].lower()}. Show me the list before changing anything.",
                  action=act(p["action"], "hygiene", p["id"], f"prepare a proposal for each item ({p['action'].lower()}), for you to accept one by one."))


def review(w: dict) -> dict:
    return detail(kind="Draft", project=w.get("project") or w.get("lane", ""), title=w["title"], when=w.get("needed_by") or "", sev="at-risk", pill="To review",
                  what=f"A {w.get('kind')} your PA prepared ({w.get('lane')} lane).", why="It waits for you: your PA never sends anything.",
                  facts=[{"k": "Work order", "v": w["id"]}, {"k": "Needed by", "v": w.get("needed_by")},
                         {"k": "To check", "v": ", ".join(w.get("unknowns") or [])}],
                  source=f"pa/work-orders/{w['id']}.yaml",
                  prompt=f"Open my PA draft {w['id']} (\"{w['title']}\"), check what it says it is unsure of, and tighten it. Keep it a draft." + NOSEND,
                  action=act("Mark it reviewed", "hygiene", "verdict", "record that you reviewed it. You still send it yourself."))


def watch_hit(h: dict, row: dict) -> dict:
    became = h.get("became") or {}
    return detail(kind="Addressed to you", project="Slack" if h.get("source") == "slack" else h.get("where") or "Repository",
                  title=h["reason"], when=row.get("when", ""), sev=row["sev"], pill=row["pill"], what=h["reason"] + ".",
                  why="One of your watches caught it. Your PA keeps where it is and who it is from, not what it says.",
                  facts=[{"k": "Where", "v": ("#" + h["where"]) if h.get("source") == "slack" and h.get("kind") != "dm" else h.get("where")},
                         {"k": "From", "v": h.get("author")}, {"k": "Title", "v": h.get("title")}, {"k": "Link", "v": h.get("link")},
                         {"k": "Watch", "v": h.get("watch")}, {"k": "Became", "v": became.get("ref")}],
                  source="pa/signals/watch.json",
                  prompt=f"Open this and tell me what it needs from me: {h.get('link') or h['reason']}. Do not reply to it." + NOSEND,
                  action=act("Draft a reply", "comms", "reply", f"draft a reply to \"{h['reason']}\", for you to send."))


def decision(d: dict, row: dict) -> dict:
    opts = d.get("options") or []
    rec = d.get("recommended")
    return detail(kind="Decision", project="Your PA", title=d["question"], when=row.get("when", ""), sev=row["sev"], pill=row["pill"],
                  what=d["question"], why=(f"Your PA recommends \"{rec}\": {d.get('why')}" if rec else "Your PA has no recommendation on this one."),
                  facts=[{"k": "Options", "v": " · ".join(opts)}, {"k": "Recommended", "v": rec},
                         {"k": "About", "v": (d.get("from") or {}).get("work_order")}, {"k": "Raised by", "v": (d.get("from") or {}).get("source")},
                         {"k": "Decision", "v": d["id"]}],
                  source=f"pa/decisions/{d['id']}.yaml",
                  prompt=f"About my PA decision {d['id']} (\"{d['question']}\"): show me what it is about and what each option would do. Do not answer it for me.")


WHERE = {"helper": "a helper, in the conversation that started it", "session": "its own session", "schedule": "a schedule",
         "loop": "a loop", "workload": "Claude Code, as a cc4ps workload"}


def running(w: dict, row: dict) -> dict:
    run, wl = w.get("run") or {}, w.get("workload") or {}
    state = w.get("state")
    why = {"dispatched": "It is handed over and waits to be picked up in Claude Code.",
           "running": "It is under way. Your PA brings it back when it reports.",
           "waiting": "It stopped on a decision only you can make.",
           "reported": "It came back. Look at the result before anything is done with it."}.get(state, "")
    ask = (f"Show me what my PA work order {w['id']} (\"{w['title']}\") brought back, and what is left for me to decide." if state == "reported"
           else f"What is my PA work order {w['id']} (\"{w['title']}\") waiting on, and what are my options?" if state == "waiting"
           else f"Where is my PA work order {w['id']} (\"{w['title']}\") up to?")
    return detail(kind="Running work", project=wl.get("project") or w.get("lane", ""), title=w["title"], when=row.get("when", ""),
                  sev=row["sev"], pill=row["pill"], what=f"{w.get('kind')} ({w.get('lane')} lane), running in {WHERE.get(run.get('where'), 'the conversation')}.",
                  why=why,
                  facts=[{"k": "Work order", "v": w["id"]}, {"k": "Started", "v": (run.get("started") or "")[:16].replace("T", " ")},
                         {"k": "Stops when", "v": run.get("stop_when")},
                         {"k": "Budget", "v": f"${run['budget_usd']:.2f}" if isinstance(run.get("budget_usd"), (int, float)) else None},
                         {"k": "Waiting on", "v": w.get("waiting_on")}, {"k": "Result", "v": run.get("result")},
                         {"k": "Repository", "v": wl.get("repo")}, {"k": "Workload", "v": wl.get("id")},
                         {"k": "Flight", "v": wl.get("flight") if wl.get("flight") not in (None, "none") else None}],
                  source=f"pa/work-orders/{w['id']}.yaml", prompt=ask)


def routine(r: dict, row: dict) -> dict:
    return detail(kind="Routine", project="Your PA", title=r["title"], when=r.get("when", ""), sev=row["sev"], pill=row["pill"],
                  what=f"{r['title']}: {r.get('when', '')}.", why=row["sub"], facts=[{"k": "Mode", "v": r.get("mode")}, {"k": "Last", "v": r.get("last_outcome")}],
                  source=f"pa/routines/{r.get('id', '')}.yaml", prompt=f"Show me the last runs of my routine \"{r['title']}\" and what each produced.",
                  action=act("Run it now", "hygiene", "routine-run", f"run \"{r['title']}\" at your PA's next tick."))


def proposed_pattern(p: dict) -> dict:
    c = p.get("counts") or {}
    return detail(kind="Automation", project="Your PA", title=p.get("desc") or p["key"], when="Now", sev="watch", pill="Your decision",
                  what=p.get("desc") or p["key"], why=p.get("why") or "It has earned the next step.",
                  facts=[{"k": k.replace("_", " ").capitalize(), "v": str(v)} for k, v in c.items()],
                  source=f"pa/patterns/{p['key']}.yaml", prompt=f"Show me every time my PA prepared \"{p.get('desc') or p['key']}\", what I changed, and what would change if it went up a step.",
                  action=act("Promote it", "hygiene", "promote", "move it up one step. You can step it back."))


# ─── Weekly and Themes ────────────────────────────────────────────────────────

def weekly_item(i: dict, lane: str, week: str) -> dict:
    title, thread = i.get("title") or "", i.get("thread") or ""
    sev = {"win": "clear", "challenge": "at-risk"}.get(lane, "critical" if i.get("sev") == "critical" else "watch")
    pill = {"win": "Done", "challenge": "Open"}.get(lane, "Carried" if i.get("carried") else (i.get("when") or "Open"))
    kind = {"win": "Win", "wip": "In progress", "challenge": "Challenge"}[lane]
    if lane == "win":
        prompt, a = f"Write two lines for the leadership meeting about \"{title}\" ({thread}): what happened and what it unblocks.", None
    elif lane == "challenge":
        prompt = f"Help me with the challenge \"{title}\" ({thread}): {i.get('detail') or ''} Lay out two options and the first step for each." + NOSEND
        a = act("Plan the first step", "docs", "plan", f"draft a first step for \"{title}\" into your drafts.")
    else:
        prompt = f"Help me finish \"{title}\" ({thread}): what is needed, who it is waiting on, and draft the next message or step." + NOSEND
        a = act("Make a work order", "hygiene", "work-order", f"add \"{title}\" to your work orders, prepared at the next run.")
    return detail(kind=kind, project=thread, title=title, when=i.get("when") or week, sev=sev, pill=pill, what=i.get("detail") or title,
                  why={"win": "Shipped, built or decided this week.", "challenge": "Still hard, and why.", "wip": "Owed, and not done yet."}[lane]
                      + (" Carried from last week." if i.get("carried") else ""),
                  facts=[{"k": "Workstream", "v": thread}, {"k": "When", "v": i.get("when")}, {"k": "Due", "v": i.get("due")}],
                  source=f"pa/weekly/{week}.json", prompt=prompt, action=a)


def runway(r: dict, week: str) -> dict:
    away = bool(r.get("away"))
    return detail(kind="Runway", project="All", title=f"{r.get('d')}: {r.get('t')}", when=r.get("d") or "", sev="critical" if away else "watch", pill=r.get("d") or "",
                  what=r.get("t") or "", why="What the next weeks hold, so nothing arrives as a surprise.", source=f"pa/weekly/{week}.json · runway",
                  prompt=f"Prepare me for {r.get('d')}: {r.get('t')}. What needs to be ready beforehand, by whom, and by when?",
                  action=act("Add prep to work orders", "hygiene", "work-order", f"add the prep for {r.get('d')} to your work orders."))


def theme(t: dict, cand: dict, units: dict, week: str) -> dict:
    ev = [{"k": f"{units[e]['type']} · {units[e].get('day') if units[e].get('day') is not None else ''}".strip(" ·"), "v": units[e]["title"]}
          for e in t.get("evidence") or [] if e in units]
    return detail(kind="Theme", project=", ".join((cand or {}).get("threads", [])[:3]), title=t.get("name") or "", when=week,
                  sev="critical" if t.get("weight") == "primary" else "watch" if t.get("weight") == "emerging" else "clear",
                  pill=f"{str(t.get('weight', '')).capitalize()} · {t.get('trajectory')}", what=t.get("description") or "",
                  why=f"Measured: {(cand or {}).get('units', len(ev))} pieces of evidence, {round(100 * (cand or {}).get('share', 0))}% of the week."
                      + (f" Also in your notebooks ({cand['notebook']})." if (cand or {}).get("notebook") else ""),
                  facts=[{"k": "Next week", "v": t.get("so_what")}, {"k": "Movement", "v": t.get("trajectory")}, {"k": "Hours in meetings", "v": str((cand or {}).get("hours") or "")}],
                  evidence=ev, source=f"pa/themes/{week}.json · {t.get('key')}",
                  prompt=f"My theme this week is \"{t.get('name')}\": {t.get('description')} Help me act on it: {t.get('so_what') or 'suggest the first step'}." + NOSEND,
                  action=act("Plan next week's step", "docs", "theme-step", f"turn \"{t.get('so_what') or t.get('name')}\" into a work order for Monday."))


def loop(l: dict, week: str) -> dict:
    return detail(kind="Carried item", project=l.get("thread") or "", title=l["title"], when=f"{l['weeks']} week{'s' if l['weeks'] != 1 else ''}",
                  sev="at-risk" if l["weeks"] >= 3 else "watch", pill=f"Carried {l['weeks']} week{'s' if l['weeks'] != 1 else ''}",
                  what=f"\"{l['title']}\" is still open at the end of the week.", why="Carried items roll into next week until done or dropped.",
                  facts=[{"k": "Workstream", "v": l.get("thread")}, {"k": "Weeks carried", "v": str(l["weeks"])}], source=f"pa/weekly/{week}.json · carried",
                  prompt=f"Help me finish \"{l['title']}\" ({l.get('thread')}). What is needed, who is it waiting on, and draft the next step." + NOSEND,
                  action=act("Make a work order", "hygiene", "work-order", f"add \"{l['title']}\" to your work orders, prepared at the next run."))


def workstream(name: str, t: dict, week: str) -> dict:
    line = f"{t['meetings']} meetings · {round(t['hours'], 1):g} h · {t['builds']} builds · {t['items']} items"
    return detail(kind="Workstream", project=name, title=name, when=week, sev="clear", pill=f"{round(t['hours'], 1):g} h",
                  what=f"{name} this week: {line}.", why="Where the week went, counted from the flight log.",
                  facts=[{"k": "Meetings", "v": str(t["meetings"])}, {"k": "Hours", "v": f"{round(t['hours'], 1):g}"}, {"k": "Builds", "v": str(t["builds"])}, {"k": "Items", "v": str(t["items"])}],
                  source=f"pa/themes/{week}.json · measured.time",
                  prompt=f"Show me everything from {week} for {name}: meetings, builds, wins, work in progress and challenges, and whether the time matched what moved.")


# ─── The chief-of-staff ledger (ledger_items.py) ──────────────────────────────

ITEM_KIND = {"owed-by-me": "Asked of you", "promise": "Your promise", "assignment": "PA assignment"}
ITEM_PILL = {"open": "Open", "asked": "Asked", "question": "Question for you", "proposed": "Proposed", "waiting-worker": "Queued", "working": "Working",
             "needs-session": "Needs a session", "reported": "To confirm"}
ITEM_WHY = {"open": "It is yours and nothing on file closes it.", "asked": "Your PA put it to you and no answer is on file.",
            "question": "Your PA cannot go on without your answer.", "proposed": "Your PA proposed work on it and waits for your go.",
            "waiting-worker": "It waits for your PA's worker to pick it up.", "working": "Your PA is working on it.",
            "needs-session": "It needs a Claude session your PA cannot start by itself.", "reported": "Your PA reported a result; it stays until you confirm or close it."}


def ledger_item(it: dict, age: str, days, source: str, record: Optional[dict] = None) -> dict:
    """One item of the ledger. Only its one-line title is shown: never its question, result or any message text."""
    st, title = it.get("status") or "", it.get("title") or it.get("id") or ""
    sev = "clear" if st in ("waiting-worker", "working") else "watch" if days is None or days < 1 else "at-risk" if days < 3 else "critical"
    where = str(it.get("where") or "")
    d = detail(kind=ITEM_KIND.get(it.get("kind"), "Ledger item"), project="Your PA", title=title, when=age, sev=sev, pill=ITEM_PILL.get(st, st.capitalize() or "Open"),
               what=title, why=ITEM_WHY.get(st, "It is on your PA's list."),
               facts=[{"k": "With", "v": it.get("owner")}, {"k": "On the list for", "v": age if age != "–" else None}, {"k": "Since", "v": str(it.get("date") or "")[:16].replace("T", " ")},
                      {"k": "Status", "v": st}, {"k": "Package", "v": it.get("wp")}, {"k": "Item", "v": it.get("id")},
                      {"k": "Link" if where.startswith("https://") else "Where", "v": where}],
               source=source, prompt=f"Show me the item {it.get('id')} on my PA's list (\"{title[:120]}\"): what it needs from me and what my options are." + NOSEND)
    d["tags"] = [{"t": d["pill"], "tone": "bad" if sev == "critical" else None}, {"t": str(it.get("kind") or "item").replace("-", " ")}] + ([{"t": age}] if age != "–" else [])
    if record:
        d["record"] = record
    return d
