"""check_findings — the portfolio's computed findings (PORTFOLIO-CAPABILITY-SPEC Addendum A.5).

Seven rules read the cross-member index the collector just compiled and write what they find to the same
append-only ledger the reviewer's syntheses use (portfolio/findings/PF-F-NNN.yaml), so a portfolio nobody has
asked a question of still has something to say. A rule never decides anything: every finding ends in a question
for a person, and the only way one reaches a member is the reviewer's human-gated `promote`.

A computed finding has a stable `key` (rule + subject). On a later collect the same key is the same finding:
only the lifecycle fields move (last_seen, last_observation, status). When its condition clears it is resolved;
a finding a person dismissed stays dismissed while the condition lasts; one that was resolved and comes back is
a new finding. `summary` names the condition and never carries numbers that drift — those live in
`last_observation`.

Config: capabilities.portfolio.findings in the portfolio's manifest (every key optional):
  computed: true            # false turns the rules off
  load_min: 6               # dated commitments ahead, across two or more members, before a person is "loaded"
  collision_window_days: 5  # deadlines this close together …
  collision_min: 5          # … this many, from two or more members, are a collision
  stale_review_days: 90     # a score >= 6 risk not reviewed in this long
  unowned_within_days: 14   # a deadline this close with no owner
  lapse_within_days: 180    # declared funding that lapses this soon
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

LIVE = {"active", "paused", "closing"}
DONE = {"complete", "completed", "done", "cancelled", "canceled", "withdrawn"}
CLOSED_RISK = {"closed", "retired", "resolved"}
OPEN_FINDING = {"open", "acknowledged", "promoted"}
DEFAULTS = dict(computed=True, load_min=6, collision_window_days=5, collision_min=5, stale_review_days=90,
                unowned_within_days=14, lapse_within_days=180)


def _date(v):
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")[:60]


def compute(today: dt.date, members: list[dict], idx: dict, cfg: dict | None = None, window_days: int = 90) -> list[dict]:
    """Pure: the findings this collect's index supports. No ids, no dates of record — run_rules adds those."""
    c = {**DEFAULTS, **(cfg or {})}
    name = {m["id"]: m.get("name") or m["id"] for m in members}
    live = {m["id"] for m in members if m.get("status") in LIVE}
    out = []
    ms = [x for x in idx.get("milestones") or [] if x["member"] in live and str(x.get("status") or "planned") not in DONE and _date(x.get("planned_end"))]
    for x in ms:
        x["_d"] = _date(x["planned_end"])
    by_member = defaultdict(list)
    for x in ms:
        by_member[x["member"]].append(x)
    ev = lambda x, note: dict(member=x["member"], path=x.get("path"), ref=x["id"], note=note)
    pct = lambda x: f", {x['percent_complete']}%" if x.get("percent_complete") is not None else ""

    # 1 · overdue — open milestones past their date, per member
    for mid, rows in sorted(by_member.items()):
        late = sorted((x for x in rows if x["_d"] < today), key=lambda x: (x["_d"], x["id"]))
        if not late:
            continue
        oldest = (today - late[0]["_d"]).days
        out.append(dict(key=f"overdue:{mid}", rule="overdue", severity="urgent" if oldest > 30 or len(late) >= 5 else "soon", members=[mid], basis="declared",
                        question=f"Which of {name[mid]}'s overdue milestones are closed, which get a new date, and which are absorbed into later work?",
                        summary=f"{name[mid]} has milestones past their planned end that are not marked done.",
                        observation=f"{len(late)} overdue; the oldest by {oldest} days ({late[0]['id']}).",
                        evidence=[ev(x, f"due {x['_d']}{pct(x)}") for x in late[:8]],
                        suggested=["Which of these are closed, which get a new date, and which are absorbed into later work?"]))

    # 2 · unowned deadline — due soon, nobody's name on it
    for mid, rows in sorted(by_member.items()):
        near = sorted((x for x in rows if today <= x["_d"] <= today + dt.timedelta(days=c["unowned_within_days"]) and not x.get("owners")), key=lambda x: (x["_d"], x["id"]))
        if not near:
            continue
        first = (near[0]["_d"] - today).days
        out.append(dict(key=f"unowned:{mid}", rule="unowned-deadline", severity="urgent" if first <= 7 else "soon", members=[mid], basis="declared",
                        question=f"Who owns {name[mid]}'s next deadlines?",
                        summary=f"{name[mid]} has a deadline inside {c['unowned_within_days']} days with no owner recorded.",
                        observation=f"{len(near)} without an owner; the first in {first} days ({near[0]['id']}).",
                        evidence=[ev(x, f"due {x['_d']}, no owner") for x in near[:8]],
                        suggested=[f"Who takes {near[0]['id']}, or does its date move?"]))

    # 3 · load — one person, many dated commitments, more than one member
    horizon = today + dt.timedelta(days=window_days)
    for p in idx.get("people") or []:
        if not p.get("person"):
            continue
        ahead = [x for x in p.get("commitments") or [] if x["member"] in live and not x.get("overdue") and (_date(x["date"]) or horizon) <= horizon]
        mem = sorted({x["member"] for x in ahead})
        if len(ahead) < c["load_min"] or len(mem) < 2:
            continue
        who = p.get("name") or p["person"]
        late = sum(1 for x in p.get("commitments") or [] if x.get("overdue"))
        out.append(dict(key=f"load:{p['person']}", rule="load", severity="soon", members=mem, basis="inferred-from-owners",
                        question=f"Is {who} carrying more dated work across projects than one person can land?",
                        summary=f"{who} owns dated commitments in {len(mem)} members at once.",
                        observation=f"{len(ahead)} ahead in the next {window_days} days across {', '.join(name.get(m, m) for m in mem)}" + (f"; {late} more already overdue." if late else "."),
                        evidence=[dict(member=x["member"], path=x.get("path"), ref=x["ref"], note=f"due {x['date']}") for x in ahead[:10]],
                        suggested=[f"Which of these can move to someone else or to a later date?"]))

    # 4 · collision — many deadlines, several members, a few days
    up = sorted((x for x in ms if today <= x["_d"] <= today + dt.timedelta(days=60)), key=lambda x: (x["_d"], x["member"], x["id"]))
    i = 0
    while i < len(up):
        end = up[i]["_d"] + dt.timedelta(days=c["collision_window_days"] - 1)
        grp = [x for x in up[i:] if x["_d"] <= end]
        mem = sorted({x["member"] for x in grp})
        if len(grp) >= c["collision_min"] and len(mem) >= 2:
            y, w, _ = grp[0]["_d"].isocalendar()
            out.append(dict(key=f"collision:{y}-W{w:02d}", rule="collision", severity="soon" if (grp[0]["_d"] - today).days <= 21 else "ondeck", members=mem, basis="declared",
                            question="Which of these deadlines has to hold, and which can move?",
                            summary=f"Deadlines from {len(mem)} members land within {c['collision_window_days']} days of each other, starting the week of {grp[0]['_d'] - dt.timedelta(days=grp[0]['_d'].weekday())}.",
                            observation=f"{len(grp)} deadlines from {grp[0]['_d']} to {grp[-1]['_d']}.",
                            evidence=[ev(x, f"due {x['_d']}" + (f", {', '.join(x['owners'])}" if x.get("owners") else ", no owner")) for x in grp[:12]],
                            suggested=["Which of these has to hold?"]))
            i += len(grp)
        else:
            i += 1

    # 5 · stale risk review — a high risk nobody has looked at
    risks = [r for r in idx.get("risks") or [] if r["member"] in live and str(r.get("status") or "open") not in CLOSED_RISK and (r.get("score") or 0) >= 6]
    by_m = defaultdict(list)
    for r in risks:
        d = _date(r.get("last_reviewed"))
        if d and (today - d).days > c["stale_review_days"]:
            by_m[r["member"]].append((d, r))
    for mid, rows in sorted(by_m.items()):
        rows.sort(key=lambda t: (t[0], t[1]["id"]))
        out.append(dict(key=f"stale-review:{mid}", rule="stale-risk-review", severity="soon", members=[mid], basis="declared",
                        question=f"Are {name[mid]}'s highest risks still scored right?",
                        summary=f"{name[mid]} has risks scoring 6 or more that have not been reviewed in over {c['stale_review_days']} days.",
                        observation=f"{len(rows)} not reviewed; the oldest {(today - rows[0][0]).days} days ago ({rows[0][1]['id']}).",
                        evidence=[dict(member=mid, path=r.get("path"), ref=r["id"], note=f"score {r['score']}, reviewed {d}") for d, r in rows[:8]],
                        suggested=["Are these still the right scores, and who reviews them this month?"]))

    # 6 · funding lapse — declared on the member row (the portfolio's one hand-entered exception)
    for m in members:
        if m["id"] not in live or not isinstance(m.get("declared"), dict):
            continue
        for f in m["declared"].get("funding") or []:
            d = _date((f or {}).get("lapses"))
            if not d or not (today <= d <= today + dt.timedelta(days=c["lapse_within_days"])):
                continue
            left = (d - today).days
            label = f.get("label") or "funding"
            amount = f"{f.get('currency') or ''} {f['amount']:,}".strip() if isinstance(f.get("amount"), (int, float)) else str(f.get("amount") or "an amount not recorded")
            out.append(dict(key=f"lapse:{m['id']}:{_slug(label)}", rule="funding-lapse", severity="urgent" if left <= 60 else "soon", members=[m["id"]], basis="declared",
                            question=f"What is the plan to use {name[m['id']]}'s {label} before it lapses?",
                            summary=f"{name[m['id']]}: {label} ({amount}) lapses on {d}.",
                            observation=f"{left} days left.",
                            evidence=[dict(member=m["id"], path=None, ref=f"portfolio/members/{m['id']}.yaml#declared.funding", note=f"{label}, lapses {d}")],
                            suggested=["What is the spend plan by month, and who confirms it with the funder?"]))

    # 7 · shared risk tag — the same theme among the top risks of two or more members
    by_tag = defaultdict(list)
    for r in risks:
        for t in r.get("tags") or []:
            by_tag[str(t).lower()].append(r)
    for t, rows in sorted(by_tag.items()):
        mem = sorted({r["member"] for r in rows})
        if len(mem) < 2:
            continue
        out.append(dict(key=f"shared-risk:{_slug(t)}", rule="shared-risk-tag", severity="ondeck", members=mem, basis="declared",
                        question=f"Is '{t}' one portfolio-level risk with one owner?",
                        summary=f"Risks tagged '{t}' score 6 or more in {len(mem)} members and nobody owns them as one.",
                        observation=f"{len(rows)} risks across {', '.join(name.get(m, m) for m in mem)}.",
                        evidence=[dict(member=r["member"], path=r.get("path"), ref=r["id"], note=f"score {r['score']}") for r in sorted(rows, key=lambda r: (r["member"], r["id"]))[:10]],
                        suggested=[f"Should '{t}' be handled once, at the portfolio, instead of in each project?"]))
    for x in ms:
        x.pop("_d", None)
    return out


def run_rules(run, members: list[dict], latest: dict, idx: dict, ydump, yload) -> dict:
    """Reconcile compute() with the ledger. Returns counts for the collect summary."""
    cfg = run.cap.get("findings") if isinstance(run.cap.get("findings"), dict) else {}
    if cfg.get("computed") is False:
        return {}
    found = compute(run.today, members, idx, cfg, run.deadline_window)
    d = run.ps / "portfolio" / "findings"
    existing, top = {}, int((run.state.get("counters") or {}).get("finding") or 0)
    for f in sorted(d.glob("PF-F-*.yaml")) if d.exists() else []:
        doc = yload(f) or {}
        m = re.match(r"PF-F-(\d+)", f.stem)
        top = max(top, int(m.group(1)) if m else 0)
        if doc.get("key") and doc.get("logged_by") == "portfolio-check":
            # the newest file wins a key: a resolved finding that came back has a later id
            existing[doc["key"]] = (f, doc)
    stamp, day = run.now.strftime("%Y-%m-%dT%H:%M:%SZ"), str(run.today)
    counts = dict(new=0, seen=0, resolved=0)
    keys = set()
    for c in found:
        keys.add(c["key"])
        prior = existing.get(c["key"])
        if prior and prior[1].get("status") in OPEN_FINDING:
            f, doc = prior
            if doc.get("last_seen") != day or doc.get("last_observation") != c["observation"]:
                doc["last_seen"], doc["last_observation"] = day, c["observation"]
                run.write(f"portfolio/findings/{f.name}", ydump(doc))
            counts["seen"] += 1
            continue
        if prior and prior[1].get("status") == "dismissed":
            continue   # a person said no; it stays said while the condition lasts
        top += 1
        fid = f"PF-F-{top:03d}"
        doc = dict(id=fid, kind="portfolio-finding", type="computed", rule=c["rule"], key=c["key"], question=c["question"],
                   severity=c["severity"], members=c["members"], summary=c["summary"], basis=c["basis"], evidence=c["evidence"],
                   suggested=c["suggested"], first_seen=day, last_seen=day, last_observation=c["observation"], status="open",
                   became=[], dismissed_reason=None, logged_by="portfolio-check", created=stamp, created_by=run.args.actor)
        run.write(f"portfolio/findings/{fid}.yaml", ydump(doc))
        run.log("portfolio.finding.logged", f"{fid} {c['rule']}: {c['summary']}", dict(finding=fid, rule=c["rule"], key=c["key"], severity=c["severity"], members=c["members"]))
        counts["new"] += 1
    for key, (f, doc) in existing.items():
        if key not in keys and doc.get("status") in ("open", "acknowledged"):
            doc["status"] = "resolved"
            run.write(f"portfolio/findings/{f.name}", ydump(doc))
            run.log("portfolio.finding.resolved", f"{doc['id']}: the condition no longer holds", dict(finding=doc["id"], rule=doc.get("rule"), key=key, by="portfolio-check"))
            counts["resolved"] += 1
    run.state.setdefault("counters", {})["finding"] = top
    counts["open"] = counts["new"] + counts["seen"]
    return counts
