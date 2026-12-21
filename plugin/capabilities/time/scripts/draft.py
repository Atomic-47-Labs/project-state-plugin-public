#!/usr/bin/env python3
"""draft — turn a day's evidence into draft events (docs/TIMEKEEPING-SPEC.md §2, §2.3, §4 Tick, §7 step 1; W-316).

Two halves, because evidence never leaves the person who owns it:

    python3 draft.py rows  <project-state> --project ORG/NAME --person ID --day D
        On the person's machine. Reads their staged evidence (capture.py's store) and prints the time.draft document
        for time/drafts/<person>/<day>.yaml: one row per thing they did, with a join key, title, span, seconds, a
        proposed allocation and its basis, and evidence pointers. No raw rows, no text beyond titles.

    python3 draft.py merge <project-state> --day D [--today D]
        Anywhere the project is (the cloud scheduler, after the harvest window). Joins every person's rows for the day
        into events and prints a plan, never writing:
            {"write": [{path, data}], "withdraw": [paths], "kept": [{path, why}], "unjoined": n}

Joining (one event per thing, every participant on it):
    a calendar id or meeting record id they share; the same work package on the same day for build work;
    the same channel, thread or document; and, for meetings with no shared id, the same title overlapping by 80%.

Allocation, per row, first match wins (the v0.1 fallthrough):
    1 evidenced — a W-NN in the branch, PR or commit; a [W-NN] or [M-NN] tag in a title; a session tagged with
      /time start (state/time.json session_tags);
    2 inferred  — the profile's allocation_patterns (regex on title, folder, repo, channel or doc);
    3 unassigned.
A W-NN resolves only through workloads/W-NN.yaml to a milestone that exists: nothing invents a milestone, and no event
carries a billable flag (billable is decided from the profile when an entry is written).

Re-runs: event ids come from the join key, so the same evidence drafts the same event. A re-run rewrites only
participant rows nobody has attested, keeps attested rows exactly, never touches an event it did not draft, and
withdraws its own drafts no row supports any more, unless someone attested them.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cp  # noqa: E402
import timecore as tc  # noqa: E402
from backfill import MS_TAG, WP, resolver, slug  # noqa: E402

TYPE = {"cc": "build", "git": "build", "calendar": "meeting", "meetings": "meeting", "slack": "discussion",
        "gmail": "discussion", "drive": "document", "jira": "plan", "browser": "plan", "manual": "plan"}
PER_ITEM = 300          # a message, mail or ticket change stands for five minutes, inferred
GIT_BEFORE = 1800       # a commit with no session around it stands for the half hour before it, inferred
UNKNOWN_MEETING = 1800  # a meeting with no usable length (none, or all day) is drafted at 30 minutes, inferred
LONGEST_MEETING = 8 * 3600
RANK = {"evidenced": 0, "inferred": 1, "unassigned": 2}


def _t(s) -> dt.datetime:
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _span(rows):
    return min(r["start"] for r in rows), max(r.get("end") or r["start"] for r in rows)


# ── allocation ──────────────────────────────────────────────────────────────────────────────────────
class Allocator:
    def __init__(self, ps: Path):
        self.from_text, self.from_ids = resolver(ps)
        prof = tc.profile(ps)
        self.patterns = [(re.compile(p["match"], re.I), p.get("field", "title"), p) for p in prof.get("allocation_patterns") or []]
        state = tc.yload(ps / "state" / "time.json") or {}
        self.tags = state.get("session_tags") or {}
        self.ms = {f.stem for f in (ps / "milestones").glob("*.yaml")}

    def __call__(self, texts: list[str], fields: dict, session: str | None = None):
        tag = self.tags.get(session or "")
        if tag:
            got = self.from_ids([tag.get("work_package") if isinstance(tag, dict) else tag])
            if got:
                return got, "evidenced"
        for t in texts:
            got = self.from_text(t or "")
            if got:
                return got, "evidenced"
        for rx, field, p in self.patterns:
            if rx.search(str(fields.get(field) or "")):
                got = self.from_ids([p["work_package"]]) if p.get("work_package") else []
                if not got and p.get("milestone") in self.ms:
                    got = [{"milestone": p["milestone"], "work_package": None, "refs": [], "share": 1}]
                if got:
                    return got, "inferred"
        return [{"milestone": tc.UNASSIGNED, "work_package": None, "refs": [], "share": 1}], "unassigned"


def refs_in(texts: list[str], prof: dict) -> list[str]:
    schemes = {s if isinstance(s, str) else s.get("id") for s in prof.get("reference_schemes") or []}
    keys = sorted({k for t in texts for k in cp.KEY.findall(t or "")})
    return [f"jira:{k}" for k in keys] if "jira" in schemes else []


# ── half 1: one person's rows ────────────────────────────────────────────────────────────────────────
def rows(ps: Path, project: str, person: str, day: str, today: str | None = None) -> dict:
    today = today or dt.date.today().isoformat()
    alloc = Allocator(ps)
    prof = tc.profile(ps)
    d = cp.store(project) / day
    ev = {lane: [json.loads(l) for l in (d / f"{lane}.ndjson").read_text().splitlines() if l.strip()]
          for lane in cp.LANES if (d / f"{lane}.ndjson").exists()}
    out = []
    prev = tc.yload(ps / "time" / "drafts" / person / f"{day}.yaml") or {}
    state_of = {r.get("key"): r.get("state") for r in prev.get("rows") or [] if r.get("state") not in (None, "open")}
    # the 7-day attestation clock runs from when a row was first drafted, not from the day it describes
    drafted_on = {r.get("key"): r.get("drafted_on") for r in prev.get("rows") or [] if r.get("drafted_on")}

    def meeting_seconds(r):
        secs = (_t(r["end"]) - _t(r["start"])).total_seconds()
        return (secs, None) if 0 < secs <= LONGEST_MEETING else (UNKNOWN_MEETING, "inferred")

    gap = int(prof.get("window_gap_seconds") or tc.WINDOW_GAP)

    def add(key, lane, title, rs, seconds, a_texts, fields, session=None, agent=0, outputs=None, basis_floor=None,
            spans=None):
        a, basis = alloc(a_texts, fields, session)
        if basis_floor and RANK[basis] < RANK[basis_floor]:
            basis = basis_floor
        for x in a:
            x["refs"] = refs_in(a_texts, prof)
        s, e = _span(rs)
        first = a[0]
        assigned = first["milestone"] != tc.UNASSIGNED
        out.append({"key": key, "lane": lane, "type": TYPE[lane], "title": title, "start": s, "end": e,
                    "seconds": int(seconds), "agent_seconds": int(agent),
                    # the stretches this work ran, on and off (attended, agent, commits); a measure, never attested
                    "window": tc.window(spans or [(r["start"], r.get("end") or r["start"]) for r in rs], gap),
                    "allocation": a, "basis": basis,
                    # read by timecore.day() and time-attest: a clean row is evidenced and has a milestone
                    "confidence": "evidenced" if basis == "evidenced" else "inferred",
                    "milestone": first["milestone"] if assigned else None,
                    "work_package": first.get("work_package") if assigned else None,
                    "state": state_of.get(key, "open"), "drafted_on": drafted_on.get(key, today),
                    "evidence": sorted({r["pointer"] for r in rs}), "outputs": outputs or []})

    # meetings: a meeting record overlapping a calendar event is the same meeting
    cal, meet = ev.get("calendar", []), list(ev.get("meetings", []))
    seen_cal = set()
    for c in cal:
        k = f"cal:{c.get('event_id') or c['pointer']}"
        if k in seen_cal:  # the same event on two of the person's calendars
            continue
        seen_cal.add(k)
        twin = next((m for m in meet if _overlap(c, m) >= 0.5), None)
        rs = [c] + ([twin] if twin else [])
        if twin:
            meet.remove(twin)
        secs, floor = meeting_seconds(c)
        add(k, "calendar", c.get("title") or "Meeting", rs, secs, [c.get("title")], {"title": c.get("title")},
            outputs=[twin["pointer"]] if twin else [], basis_floor=floor)
    for m in meet:
        secs, floor = meeting_seconds(m)
        add(f"meet:{m.get('meeting_id') or m['pointer']}", "meetings", m.get("title") or "Meeting", [m],
            secs, [m.get("title")], {"title": m.get("title")}, outputs=[m["pointer"]], basis_floor=floor)

    # build work: sessions and commits by work package (or session tag), one row per allocation
    groups = defaultdict(lambda: {"cc": [], "git": []})
    source: dict[str, set] = defaultdict(set)
    wp_commits = [(r["start"], w) for r in ev.get("git", [])
                  for w in WP.findall((r.get("branch") or "") + " " + (r.get("subject") or ""))[:1]]
    for r in ev.get("cc", []):
        wp, how = task_of_turn(r, alloc.tags, wp_commits)
        if wp:
            source[wp].add(how)
        groups[wp or f"folder:{r.get('folder')}"]["cc"].append(r)
    for r in ev.get("git", []):
        wp = next(iter(WP.findall((r.get("branch") or "") + " " + (r.get("subject") or ""))), None)
        groups[wp or f"repo:{r.get('repo')}"]["git"].append(r)
    for g, lanes in sorted(groups.items()):
        cc_, git_ = lanes["cc"], lanes["git"]
        att = [(r["start"], r["end"]) for r in cc_ if r.get("mode") == "attended"]
        spans = None
        if not att:  # commits alone: the half hour before each, inferred
            att = [(_iso(_t(r["start"]) - dt.timedelta(seconds=GIT_BEFORE)), r["start"]) for r in git_]
            spans = att
        agent = sum(int((_t(r["end"]) - _t(r["start"])).total_seconds()) for r in cc_ if r.get("mode") == "agent")
        texts = [r.get("branch") for r in cc_ + git_] + [r.get("subject") for r in git_]
        first = (cc_ or git_)[0]
        is_wp = bool(WP.fullmatch(g))
        title = f"Build {g}" if is_wp else f"Build in {Path(str(first.get('folder') or first.get('repo'))).name}"
        add(f"wp:{g}:{day}" if is_wp else f"build:{person}:{_place(g)}:{day}", "cc" if cc_ else "git", title,
            cc_ + git_, tc.attended_seconds(att, tc.profile(ps).get("attended_gap_seconds", 600)),
            texts if not is_wp else [g] + texts,
            {"folder": first.get("folder"), "repo": first.get("repo"), "title": title},
            session=(cc_[0].get("session") if cc_ else None), agent=agent,
            basis_floor=None if cc_ else "inferred", spans=spans)
        if is_wp and source.get(g):  # where the turns' task came from (T-D28): marker, tag, branch, commits
            out[-1]["task_from"] = sorted(source[g])

    # discussion, mail, documents, tickets: by channel, thread, document, ticket
    for lane, key_of, title_of in [
        ("slack", lambda r: f"slack:{r.get('channel')}:{day}", lambda r: f"Discussion in {r.get('channel')}"),
        ("gmail", lambda r: f"mail:{r.get('thread')}", lambda r: f"Correspondence with {', '.join(r.get('domains') or []) or 'external'}"),
        ("drive", lambda r: f"doc:{r.get('doc')}:{day}", lambda r: f"Edited {r.get('title') or 'a document'}"),
        ("jira", lambda r: f"jira:{r.get('key')}:{day}", lambda r: f"{r.get('key')} {r.get('action') or 'updated'}"),
    ]:
        by = defaultdict(list)
        for r in ev.get(lane, []):
            by[key_of(r)].append(r)
        for k, rs in sorted(by.items()):
            if lane == "drive":
                secs = tc.attended_seconds([(r["start"], r["end"]) for r in rs])
            else:
                secs = sum(min(int(r.get("count") or 1) * PER_ITEM,
                               max(PER_ITEM, int((_t(r["end"]) - _t(r["start"])).total_seconds()))) for r in rs)
            texts = [title_of(rs[0]), rs[0].get("key"), rs[0].get("title")]
            add(k, lane, title_of(rs[0]), rs, secs, texts,
                {"title": title_of(rs[0]), "channel": rs[0].get("channel"), "doc": rs[0].get("doc")}, basis_floor="inferred")
    # manual: what the person said they did (W-333 review), one row per item, its own span; no end means no hours yet,
    # so it is drafted as needing hours, never guessed. Inferred: nothing but the person's word stands behind it
    for r in ev.get("manual", []):
        what = str(r.get("what") or "Manual entry")[:120]
        secs = max(0, int((_t(r["end"]) - _t(r["start"])).total_seconds())) if r.get("end") else 0
        add(f"manual:{r['pointer']}", "manual", what, [r], min(secs, LONGEST_MEETING), [what], {"title": what},
            basis_floor="inferred")
        if not secs:
            out[-1]["needs_hours"] = True
    # browser-only client tools (W-323): one row per allowlisted domain, its spans' attended time, ticket keys as refs.
    # A VPN span (W-324) is never time by itself; it bounds a browser row, which is marked when it falls outside all of them
    vpn_spans = ev.get("vpn", [])
    by_dom = defaultdict(list)
    for r in ev.get("browser", []):
        by_dom[r.get("domain")].append(r)
    for dom, rs in sorted(by_dom.items()):
        keys = sorted({k for r in rs for k in r.get("keys") or []})
        title = f"Work in {dom}" + (f" ({', '.join(keys[:3])})" if keys else "")
        add(f"web:{dom}:{day}", "browser", title, rs, tc.attended_seconds([(r["start"], r["end"]) for r in rs]),
            [title, *keys, *(r.get("title") or "" for r in rs)], {"title": title, "domain": dom}, basis_floor="inferred")
        if vpn_spans and not any(_overlap(r, v) > 0 for r in rs for v in vpn_spans):
            out[-1]["outside_vpn"] = True
    # the person's working window for the day, across every row: the stretches they were on this project
    day_window = tc.window([b for r in out for b in r["window"]["blocks"]], gap)
    return {"person": person, "date": day, "window": day_window,
            "rows": sorted(out, key=lambda r: (r["start"], r["key"]))}


def task_of_turn(r: dict, tags: dict, wp_commits: list) -> tuple[str | None, str | None]:
    """A turn's work package, first match (T-D28): the person's marker, their /time start tag, the branch (as the hook
    or the transcript saw it), a commit with a W-NN made during the turn. None when nothing names one."""
    if r.get("task") and r.get("task_from") == "marker":
        return r["task"], "marker"
    tag = tags.get(r.get("session") or "")
    tag = tag.get("work_package") if isinstance(tag, dict) else tag
    if tag:
        return tag, "tag"
    if r.get("task"):
        return r["task"], r.get("task_from") or "branch"
    hit = next(iter(WP.findall((r.get("branch") or "").upper())), None)
    if hit:
        return hit, "branch"
    lo, hi = r["start"], r.get("end") or r["start"]
    hit = next((w for t, w in wp_commits if lo <= t <= hi), None)
    return (hit, "commits") if hit else (None, None)


def _place(g: str) -> str:
    """A folder or repo group's key part: its last name and a hash of the whole path, so two folders whose paths
    share a long prefix (…/Documents/WORKSONA/x and …/Documents/WORKSONA/y) never draft under one key."""
    kind, _, where = g.partition(":")
    return f"{kind}-{slug(Path(where).name or where, 30)}-{hashlib.sha256(g.encode()).hexdigest()[:6]}"


def _overlap(a: dict, b: dict) -> float:
    s, e = max(_t(a["start"]), _t(b["start"])), min(_t(a["end"]), _t(b["end"]))
    shorter = min((_t(a["end"]) - _t(a["start"])).total_seconds(), (_t(b["end"]) - _t(b["start"])).total_seconds()) or 1
    return max(0.0, (e - s).total_seconds()) / shorter


# ── half 2: join everyone's rows into events ─────────────────────────────────────────────────────────
def _event_id(day: str, key: str, title: str) -> str:
    return f"{day}-{slug(title, 30)}-{hashlib.sha256(key.encode()).hexdigest()[:6]}"


def _roles(ps: Path) -> dict:
    return {p.get("person"): p.get("role") or next(iter(p.get("roles") or []), None) for p in tc.profile(ps).get("people") or []}


def merge(ps: Path, day: str, today: str | None = None) -> dict:
    today = today or dt.date.today().isoformat()
    drafts, refused = {}, []
    for f in sorted((ps / "time" / "drafts").glob(f"*/{day}.yaml")):
        doc = tc.yload(f) or {}
        who = f.parent.name  # the folder is the person; a file naming someone else is refused, never credited
        if doc.get("person") not in (None, who):
            refused.append({"path": f"time/drafts/{who}/{day}.yaml", "why": f"names {doc.get('person')!r}, not {who!r}"})
            continue
        drafts[who] = [r for r in doc.get("rows") or [] if r.get("state", "open") not in ("discarded", "expired")]

    # a merged PR's time block already carries a person's time on its work package for its window (W-319):
    # their session rows on that work package are not drafted a second time
    pr_cover = [(ev["allocation"][0].get("work_package"), str((ev.get("pr") or {}).get("since") or ev["start"])[:10],
                 str(ev.get("end") or ev["start"])[:10], {p.get("person") for p in ev.get("participants") or []})
                for ev in tc.events(ps).values() if (ev.get("pr") or {}).get("block") and ev.get("allocation")]

    def covered(person, r):
        return str(r.get("key", "")).startswith("wp:") and any(
            wp and r.get("work_package") == wp and lo <= day <= hi and person in who for wp, lo, hi, who in pr_cover)

    # join: by key; then meetings with no shared id by title and 80% overlap
    groups: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for person, rs in sorted(drafts.items()):
        for r in rs:
            if not covered(person, r):
                groups[r["key"]].append((person, r))
    meetingish = [k for k in groups if k.startswith(("cal:", "meet:"))]
    alias = {}
    for i, a in enumerate(meetingish):
        for b in meetingish[i + 1:]:
            if alias.get(b) or alias.get(a) == b:
                continue
            ra, rb = groups[a][0][1], groups[b][0][1]
            if (ra["title"] or "").casefold() == (rb["title"] or "").casefold() and _overlap(ra, rb) >= 0.8:
                alias[b] = alias.get(a, a)
    for b, a in alias.items():
        groups[a] += groups.pop(b)

    roles = _roles(ps)
    gap = int(tc.profile(ps).get("window_gap_seconds") or tc.WINDOW_GAP)
    existing = tc.events(ps)
    wanted, plan = {}, {"write": [], "withdraw": [], "kept": [], "unjoined": 0, "refused": refused}
    id_of_key = {}
    for ev_id, ev in existing.items():
        dr_ = ev.get("drafted") or {}
        if dr_.get("day") == day:
            for k in dr_.get("keys") or [dr_.get("key")]:
                id_of_key.setdefault(k, ev_id)
    for key, members in sorted(groups.items()):
        rs = [r for _, r in members]
        anchor = min(rs, key=lambda r: (RANK[r["basis"]], r["start"]))
        def what(r):  # agreement is on milestone and work package; references are pooled, not voted on
            return json.dumps([(x.get("milestone"), x.get("work_package"), x.get("share", 1)) for x in r["allocation"]])
        votes = Counter(what(r) for r in rs if r["basis"] == anchor["basis"])
        winner = votes.most_common(1)[0][0]
        allocation = json.loads(json.dumps(next(r for r in rs if what(r) == winner)["allocation"]))
        for i, line in enumerate(allocation):
            line["refs"] = sorted({ref for r in rs if what(r) == winner for ref in (r["allocation"][i].get("refs") or [])})
        disagree = len({what(r) for r in rs if r["basis"] != "unassigned"}) > 1
        conf = "evidenced" if anchor["basis"] == "evidenced" and not disagree else "inferred"
        s, e = _span(rs)
        title = anchor["title"]
        keys = sorted({r["key"] for r in rs})
        # an event already drafted for any of these keys keeps its id, whatever the anchor or title is now
        eid = next((id_of_key[k] for k in keys if k in id_of_key), None) or _event_id(day, keys[0], title)
        since = {(p.get("person"), p.get("mode")): p.get("drafted_on")
                 for p in (existing.get(eid) or {}).get("participants") or [] if p.get("drafted_on")}
        parts = {}
        for person in sorted({p for p, _ in members}):
            mine = [r for p, r in members if p == person]
            basis = min((r["basis"] for r in mine), key=RANK.get)
            parts[person] = {"person": person, "role": roles.get(person), "seconds": _own(mine, "seconds"),
                             "mode": "attended", "attested": False, "basis": basis,
                             "drafted_on": since.get((person, "attended"), today)}
            win = _window(mine, gap)
            if win["seconds"]:  # rows drafted before the window existed carry none: their span stands in
                parts[person]["window"] = win
            if all(r.get("needs_hours") for r in mine):  # a manual row with no end: the person enters the hours
                parts[person]["needs_hours"] = True
            agent = _own(mine, "agent_seconds")
            if agent:  # agent time: its own row, recorded and costed, never a person's entry
                parts[(person, "agent")] = {"person": person, "role": roles.get(person), "seconds": agent,
                                            "mode": "agent", "attested": False,
                                            "drafted_on": since.get((person, "agent"), today)}
        if len({p["person"] for p in parts.values()}) == 1:
            plan["unjoined"] += 1
        data = {"id": eid, "title": title, "type": anchor["type"], "start": s, "end": e,
                "participants": list(parts.values()), "allocation": allocation,
                "outputs": sorted({o for r in rs for o in r.get("outputs") or []}),
                "evidence": sorted({p for r in rs for p in r.get("evidence") or []}),
                "source": "harvested", "confidence": conf, "status": "draft",
                "drafted": {"key": key, "keys": keys, "day": day}}
        path = tc.event_path(eid)
        wanted[path] = True
        old = existing.get(eid)
        if old is None:
            plan["write"].append({"path": path, "data": data})
            continue
        if not old.get("drafted"):
            plan["kept"].append({"path": path, "why": "not drafted by this run"})
            continue
        if old.get("status") != "draft" or any(p.get("attested") for p in old.get("participants") or []):
            # keep attested rows exactly; add or refresh only rows nobody has attested
            done = {p["person"] for p in old["participants"] if p.get("attested")}
            fresh = {(p["person"], p["mode"]): p for p in data["participants"] if p["person"] not in done}
            rows_ = [p if p["person"] in done else fresh.pop((p["person"], p.get("mode")), None)
                     for p in old["participants"]]
            rows_ = [p for p in rows_ if p] + list(fresh.values())  # keep the event's order; new people last
            merged = dict(old, participants=rows_,
                          evidence=sorted(set(old.get("evidence") or []) | set(data["evidence"])))
            merged.pop("_path", None)
            if _same(merged, {k: v for k, v in old.items() if k != "_path"}):
                plan["kept"].append({"path": path, "why": "attested; nothing new"})
            else:
                plan["write"].append({"path": path, "data": merged})
            continue
        clean = {k: v for k, v in old.items() if k != "_path"}
        if not _same(clean, data):
            plan["write"].append({"path": path, "data": data})

    for eid, ev in existing.items():
        dr = ev.get("drafted") or {}
        if dr.get("day") != day or ev["_path"] in wanted:
            continue
        if ev.get("status") == "draft" and not any(p.get("attested") for p in ev.get("participants") or []):
            plan["withdraw"].append(ev["_path"])
        else:
            plan["kept"].append({"path": ev["_path"], "why": "no longer supported, but attested"})
    return plan


def _window(rows_: list[dict], gap: int) -> dict:
    """One person's working window across their rows in one event: the union of each row's blocks."""
    spans = [b for r in rows_ for b in ((r.get("window") or {}).get("blocks")
                                         or [[r["start"], r.get("end") or r["start"]]])]
    return tc.window(spans, gap)


def _own(rows_: list[dict], field: str) -> int:
    """One person's seconds across their rows in one event: overlapping rows are the same time (take the largest),
    separate ones add up. Two copies of one meeting are one hour, not two."""
    total, cluster_end, best = 0, None, 0
    for r in sorted(rows_, key=lambda r: r["start"]):
        end = r.get("end") or r["start"]
        if cluster_end is not None and r["start"] < cluster_end:
            best = max(best, int(r.get(field) or 0)); cluster_end = max(cluster_end, end)
        else:
            total += best; best = int(r.get(field) or 0); cluster_end = end
    return total + best


def _same(a: dict, b: dict) -> bool:
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("rows"); r.add_argument("ps"); r.add_argument("--project", required=True)
    r.add_argument("--person", required=True); r.add_argument("--day", required=True); r.add_argument("--today")
    m = sub.add_parser("merge"); m.add_argument("ps"); m.add_argument("--day", required=True); m.add_argument("--today")
    a = ap.parse_args(argv)
    if a.cmd == "rows":
        print(json.dumps(rows(Path(a.ps), a.project, a.person, a.day, a.today), indent=1))
    else:
        print(json.dumps(merge(Path(a.ps), a.day, a.today), indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
