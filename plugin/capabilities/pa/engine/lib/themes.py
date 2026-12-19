"""Personal themes for the week: what your week was about, measured before it is described.

Borrowed from notella's themes layer (notella-plugin, skills/notella-themes): the numbers come first and are computed
by rule, the words come second. `measure()` turns the week's evidence into footprints and compares them with last
week's snapshot; the session (skill pa-themes) names and describes the themes; `check()` refuses a write whose themes
cite evidence that does not exist, or disagree with the measured weight or trajectory without saying why in
`delta_notes`; `save()` keeps one dated snapshot per ISO week, so "rising" is a diff between two files, not a
sentence the model chose to write.

Evidence is the week's flight log (weekly/<week>.json): its items, meetings and build sessions. Each unit gets an id
(i3, m2, b5). Two kinds of footprint:
  thread   one of your workstreams (the log's threads): where the week went
  topic    a word or two-word phrase that recurs across units, threads or days: what the week was about
  person   a name that recurs the same way: who the week was with

Themes are personal. They live in the person's private project and never go into the flight log the team sees.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Optional

SCHEMA = 1
WEIGHTS = ("primary", "secondary", "emerging", "fading")
TRAJECTORIES = ("rising", "steady", "declining", "new")

# thresholds (notella's are monthly and page-based; these are weekly and unit-based)
PRIMARY_SHARE, PRIMARY_MIN = 0.12, 4      # ≥12% of the week's units, and at least 4
SECONDARY_MIN = 3                         # a footprint needs 3 units to count at all
TOPIC_SPREAD = 2                          # a topic must span 2 threads or 2 days
RISING, DECLINING = 1.5, 0.67             # share this week vs last week's snapshot
LOOKBACK = 4                              # "new" means absent from the last 4 snapshots
MAX_TOPICS = 12

STOP = set("""a an and are as at be been but by can could did do does done for from had has have he her his how i if in
into is it its just me more most my no not now of off on once one only or our out over own same she so some such than
that the their them then there these they this those through to too under until up very was we were what when where
which while who why will with would you your about after again all also am any because before being below between both
during each few further here let new next per via vs get got make made via week weeks day days today tomorrow monday
tuesday wednesday thursday friday saturday sunday mon tue wed thu fri sat sun jan feb mar apr may jun jul aug sep oct
nov dec january february march april june july august september october november december am pm re fwd call meeting
sync chat check checkin check-in quick follow followup follow-up update updates notes note item items thing things
working work done still yet back first last two three set run ran use used using see sent send open show shown confirm
confirmed close closed decide decided sign signed ask asked add added fix fixed move moved turn review reviewed draft
drafted prepare prepared plan need needs keep ship shipped start started finish wrap share shared met meet ready went
going take took give gave put told tell said say""".split())


def _norm(word: str) -> str:
    w = word.lower().strip("-'’")
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def terms(text: str, exclude: Iterable[str] = ()) -> set[str]:
    """Words and adjacent two-word phrases, lower-cased and singular, without stopwords, numbers or excluded words."""
    ex = set(exclude)
    words = [_norm(w) for w in re.findall(r"[A-Za-z][A-Za-z'’\-]+", text or "")]
    keep = [w if (len(w) >= 3 and w not in STOP and w not in ex) else None for w in words]
    out = {w for w in keep if w}
    out |= {f"{a} {b}" for a, b in zip(keep, keep[1:]) if a and b and a != b}
    return out


# ─── Evidence ─────────────────────────────────────────────────────────────────

def units(week: dict) -> list[dict]:
    """The week's evidence: one unit per item, meeting and build session, with a stable id."""
    out = []
    for n, i in enumerate(week.get("items") or []):
        out.append({"id": f"i{n}", "type": i.get("lane") or "item", "thread": i.get("th"), "day": i.get("w") or i.get("dl"),
                    "title": i.get("t") or "", "text": f"{i.get('t') or ''}. {i.get('d') or ''}", "carried": bool(i.get("carried"))})
    for n, m in enumerate(week.get("meetings") or []):
        hours = max(0.0, float(m.get("end") or 0) - float(m.get("start") or 0))
        out.append({"id": f"m{n}", "type": "meeting", "thread": m.get("thread"), "day": m.get("day"), "title": m.get("title") or "",
                    "text": m.get("title") or "", "hours": round(hours, 2)})
    for n, b in enumerate(week.get("builds") or []):
        out.append({"id": f"b{n}", "type": "build", "thread": b.get("thread"), "day": b.get("day"), "title": b.get("title") or "",
                    "text": b.get("title") or ""})
    return out


def _thread_words(week: dict) -> set[str]:
    words = set()
    for k, v in (week.get("threads") or {}).items():
        words |= {_norm(w) for w in re.findall(r"[A-Za-z]+", f"{k} {(v or {}).get('name', '')}")}
    return words


def _is_name(term: str, group: list[dict]) -> bool:
    """A single word written with a capital everywhere it appears, other than as the first word of a title or sentence."""
    if " " in term:
        return False
    seen = 0
    for u in group:
        for sentence in re.split(r"(?<=[.!?:;])\s+|\n", u["text"]):
            words = re.findall(r"[A-Za-z][A-Za-z'’\-]+", sentence)
            for w in words[1:]:
                if _norm(w) == term:
                    if not w[0].isupper():
                        return False
                    seen += 1
    return seen >= 2


def _same(a: str, b: str) -> bool:
    ta, tb = terms(a), terms(b)
    ta, tb = {t for t in ta if " " not in t}, {t for t in tb if " " not in t}
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.6


# ─── Notella bridge ───────────────────────────────────────────────────────────

def notebook_themes(notella_dir: Optional[Path]) -> list[dict]:
    """The latest notella themes snapshot, if this person keeps one (longitudinal/themes.json). Names and movement only."""
    if not notella_dir:
        return []
    f = Path(notella_dir).expanduser() / "longitudinal" / "themes.json"
    try:
        snap = json.loads(f.read_text())
    except (OSError, ValueError):
        return []
    return [{"name": t.get("name"), "weight": t.get("weight"), "trajectory": t.get("trajectory"),
             "related": t.get("related_themes") or []} for t in snap.get("themes") or [] if t.get("name")]


def _notebook_match(label: str, notebook: list[dict]) -> Optional[str]:
    mine = {w for w in label.lower().replace("-", " ").split() if w not in STOP}
    for t in notebook:
        names = [t["name"], *t.get("related", [])]
        theirs = {_norm(w) for n in names for w in str(n).lower().replace("-", " ").split() if w not in STOP}
        if mine & theirs:
            return t["name"]
    return None


# ─── Measure ──────────────────────────────────────────────────────────────────

def snapshots(root: Path) -> list[dict]:
    out = []
    for f in sorted((root / "themes").glob("20*-W*.json")):
        try:
            out.append(json.loads(f.read_text()))
        except ValueError:
            continue
    return out


def _weight(n: int, total: int, is_new: bool) -> str:
    if n >= PRIMARY_MIN and total and n / total >= PRIMARY_SHARE:
        return "primary"
    return "emerging" if is_new else "secondary"


def _trajectory(share: float, prev: Optional[dict]) -> str:
    if not prev or not prev.get("share"):
        return "new"
    r = share / prev["share"]
    return "rising" if r > RISING else "declining" if r < DECLINING else "steady"


def measure(week: dict, previous_weeks: list[dict] = (), previous_snaps: list[dict] = (),
            notebook: list[dict] = ()) -> dict:
    """Footprints, measured weight and trajectory, the delta against last week, carried loops and time split."""
    us = units(week)
    total = len(us)
    names = {k: (v or {}).get("name", k) for k, v in (week.get("threads") or {}).items()}
    prev_snaps = [s for s in previous_snaps if s.get("week") and s["week"] < week["week"]][-LOOKBACK:]
    last = prev_snaps[-1] if prev_snaps else None
    last_c = {c["key"]: c for c in (last or {}).get("measured", {}).get("candidates", [])}
    seen_before = {c["key"] for s in prev_snaps for c in s.get("measured", {}).get("candidates", [])}

    # thread footprints
    foot: dict[str, dict] = {}
    by_thread = defaultdict(list)
    for u in us:
        if u["thread"]:
            by_thread[u["thread"]].append(u)
    for th, group in by_thread.items():
        if len(group) >= SECONDARY_MIN:
            foot[f"thread:{th}"] = {"kind": "thread", "label": names.get(th, th), "units": group}

    # topic footprints: recurring terms that cross threads or days
    exclude = _thread_words(week)
    hits = defaultdict(list)
    for u in us:
        for t in terms(u["text"], exclude):
            hits[t].append(u)
    topics = []
    for t, group in hits.items():
        if len(group) < SECONDARY_MIN:
            continue
        spread = max(len({u["thread"] for u in group}), len({str(u["day"]) for u in group}))
        if spread >= TOPIC_SPREAD:
            topics.append((t, group))
    # a phrase beats its words when it covers most of their footprint; then keep the biggest distinct ones
    topics.sort(key=lambda x: (-len(x[1]), -len(x[0])))
    chosen: list[tuple[str, list]] = []
    for t, group in topics:
        ids = {u["id"] for u in group}
        clash = next((c for c in chosen if len(ids & {u["id"] for u in c[1]}) >= 0.8 * min(len(ids), len(c[1]))), None)
        if clash:
            if " " in t and " " not in clash[0] and t.split()[0] in clash[0].split() + [clash[0]] or (" " in t and clash[0] in t.split()):
                chosen[chosen.index(clash)] = (t, group)
            continue
        chosen.append((t, group))
        if len(chosen) >= MAX_TOPICS:
            break
    for t, group in chosen:
        kind = "person" if _is_name(t, group) else "topic"
        foot[f"{kind}:{t}"] = {"kind": kind, "label": t.title() if kind == "person" else t, "units": group}

    candidates = []
    for key, f in foot.items():
        n = len(f["units"])
        share = round(n / total, 3) if total else 0.0
        candidates.append({
            "key": key, "kind": f["kind"], "label": f["label"], "units": n, "share": share,
            "weight": _weight(n, total, key not in seen_before and bool(prev_snaps)),
            "trajectory": _trajectory(share, last_c.get(key)),
            "evidence": [u["id"] for u in f["units"]],
            "threads": sorted({names.get(u["thread"], u["thread"]) for u in f["units"] if u["thread"]}),
            "days": len({str(u["day"]) for u in f["units"]}),
            "hours": round(sum(u.get("hours", 0) for u in f["units"]), 2),
            "notebook": _notebook_match(f["label"], notebook),
        })
    candidates.sort(key=lambda c: (-c["units"], c["key"]))

    keys = {c["key"] for c in candidates}
    now = {c["key"]: c for c in candidates}
    fading = [{"key": k, "label": c["label"], "last_units": c["units"]} for k, c in last_c.items()
              if k not in keys or now[k]["units"] <= 1]
    delta = {
        "previous_snapshot": (last or {}).get("week"),
        "themes_new": sorted(k for k in keys if k not in last_c) if last else [],
        "themes_gone": sorted(f["key"] for f in fading),
        "weight_changes": [{"key": k, "from": last_c[k]["weight"], "to": now[k]["weight"]} for k in sorted(keys & set(last_c))
                           if last_c[k]["weight"] != now[k]["weight"]],
        "trajectory_changes": [{"key": k, "from": last_c[k]["trajectory"], "to": now[k]["trajectory"]} for k in sorted(keys & set(last_c))
                               if last_c[k]["trajectory"] != now[k]["trajectory"]],
    }

    # open loops: carried items, and how many weeks they have been carried
    loops = []
    for u in us:
        if not u.get("carried"):
            continue
        weeks = 1 + sum(1 for w in previous_weeks if any(_same(u["title"], i.get("t") or "") for i in w.get("items") or []))
        loops.append({"id": u["id"], "title": u["title"], "thread": names.get(u["thread"], u["thread"]), "weeks": weeks})
    loops.sort(key=lambda x: -x["weeks"])

    time = defaultdict(lambda: {"meetings": 0, "hours": 0.0, "builds": 0, "items": 0})
    for u in us:
        t = time[names.get(u["thread"], u["thread"] or "other")]
        if u["type"] == "meeting":
            t["meetings"] += 1
            t["hours"] = round(t["hours"] + u.get("hours", 0), 2)
        elif u["type"] == "build":
            t["builds"] += 1
        else:
            t["items"] += 1

    return {"schema": SCHEMA, "week": week["week"], "label": week.get("label"), "units_total": total,
            "units": [{k: u[k] for k in ("id", "type", "thread", "day", "title")} for u in us],
            "candidates": candidates, "delta": delta, "fading": fading, "loops": loops,
            "time": dict(sorted(time.items(), key=lambda kv: -(kv[1]["hours"] + kv[1]["builds"] + kv[1]["items"]))),
            "notebook": list(notebook)}


# ─── Check and save ───────────────────────────────────────────────────────────

def check(doc: dict, measured: dict) -> list[str]:
    """Refuse ungrounded themes and unexplained disagreements with the measurement (notella's checks, weekly)."""
    errs = []
    if doc.get("week") != measured.get("week"):
        errs.append(f"week is {doc.get('week')!r}; the measurement is for {measured.get('week')!r}")
    ids = {u["id"] for u in measured.get("units", [])}
    cands = {c["key"]: c for c in measured.get("candidates", [])}
    notes = str(doc.get("delta_notes") or "")
    themes = doc.get("themes") or []
    if not 1 <= len(themes) <= 7:
        errs.append(f"{len(themes)} themes: a week has between 1 and 7")
    for t in themes:
        name = t.get("name") or t.get("key") or "?"
        for f in ("key", "name", "description", "weight", "trajectory", "evidence"):
            if not t.get(f):
                errs.append(f"theme {name!r}: {f} is missing")
        if t.get("weight") and t["weight"] not in WEIGHTS:
            errs.append(f"theme {name!r}: weight {t['weight']!r} is not one of {', '.join(WEIGHTS)}")
        if t.get("trajectory") and t["trajectory"] not in TRAJECTORIES:
            errs.append(f"theme {name!r}: trajectory {t['trajectory']!r} is not one of {', '.join(TRAJECTORIES)}")
        missing = [e for e in t.get("evidence") or [] if e not in ids]
        if missing:
            errs.append(f"theme {name!r}: evidence {', '.join(missing)} is not in this week's units")
        if len(t.get("evidence") or []) < 2:
            errs.append(f"theme {name!r}: a theme needs at least 2 pieces of evidence")
        c = cands.get(t.get("key"))
        explained = (t.get("key") or "") in notes or (t.get("name") or "~") in notes
        if c is None:
            if not explained:
                errs.append(f"theme {name!r}: key {t.get('key')!r} was not measured; say why in delta_notes, or use a measured key")
        else:
            for f in ("weight", "trajectory"):
                if t.get(f) != c[f] and not explained:
                    errs.append(f"theme {name!r}: {f} {t.get(f)!r} disagrees with the measured {c[f]!r}; match it or explain in delta_notes")
    return errs


def save(root: Path, doc: dict, measured: dict) -> Path:
    """One snapshot per ISO week: the words and, beside them, the measurement they were checked against."""
    out = dict(doc, schema=SCHEMA, measured={k: measured[k] for k in ("units_total", "units", "candidates", "delta", "fading", "loops", "time")})
    if not out.get("loops"):
        out["loops"] = measured["loops"]   # empty means "keep what was measured"
    d = root / "themes"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{doc['week']}.json"
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    tmp.replace(f)
    return f


# ─── Measured on the server ───────────────────────────────────────────────────
# The cloud weekly routine cannot run this engine: it writes the flight log, reads the measurement from the Themes
# screen (`to_write`), and writes only the words. The screens measure again from the same files and check the words
# before showing them, so a snapshot is never shown unmeasured or unchecked.

KEPT = ("units_total", "units", "candidates", "delta", "fading", "loops", "time")


def _load(f: Path) -> Optional[dict]:
    try:
        x = json.loads(f.read_text())
    except (OSError, ValueError):
        return None
    return x if isinstance(x, dict) else None


def measure_from(root: Path, week: str, _depth: int = 0) -> Optional[dict]:
    """The measurement for one week from the files on file: weekly/<week>.json, the earlier logs, and the earlier
    snapshots (themselves completed, so a run of routine-written weeks still has trajectories). None without a log."""
    log = _load(root / "weekly" / f"{week}.json")
    if not log or not log.get("week"):
        return None
    earlier = [x for x in (_load(f) for f in sorted((root / "weekly").glob("20*-W*.json")) if f.stem < week) if x]
    snaps = []
    if _depth < LOOKBACK:
        for f in sorted((root / "themes").glob("20*-W*.json")):
            if f.stem < week:
                s = _load(f)
                done = complete(root, s, _depth + 1)[0] if s else None
                if done:
                    snaps.append(done)
    return measure(log, earlier, snaps)


def complete(root: Path, snap: Optional[dict], _depth: int = 0) -> tuple[Optional[dict], list[str]]:
    """A snapshot as save() writes it, and what is wrong with it. One that already holds its measurement is returned
    as it is. One written without it (by the cloud weekly routine) is measured here and its words are checked; a
    snapshot whose words fail the check is not returned, and the problems say why."""
    if not isinstance(snap, dict) or not snap.get("week"):
        return None, ["not a themes snapshot"]
    if snap.get("measured"):
        return snap, []
    m = measure_from(root, snap["week"], _depth)
    if m is None:
        return None, [f"no flight log for {snap['week']} to measure the themes against"]
    problems = check(snap, m)
    if problems:
        return None, problems
    out = dict(snap, schema=SCHEMA, measured={k: m[k] for k in KEPT})
    if not out.get("loops"):
        out["loops"] = m["loops"]
    return out, []


def latest(root: Path, week: Optional[str] = None) -> tuple[Optional[dict], list[str]]:
    """The snapshot to show: the one for `week` if given and good, else the newest good one. With the problems of any
    newer snapshot that was refused."""
    problems: list[str] = []
    files = sorted((root / "themes").glob("20*-W*.json"))
    if week:
        files = sorted(files, key=lambda f: (f.stem == week, f.stem))
    for f in reversed(files):
        snap, errs = complete(root, _load(f))
        if snap:
            return snap, problems
        problems += [f"{f.stem}: {e}" for e in errs]
    return None, problems


def to_write(root: Path) -> Optional[dict]:
    """What the weekly routine needs before it writes the words: the newest flight log's week, when that week has no
    good snapshot yet, with its measurement and why any words already written for it were refused. None when there is
    nothing to write."""
    logs = sorted((root / "weekly").glob("20*-W*.json"))
    if not logs:
        return None
    week = logs[-1].stem
    have = _load(root / "themes" / f"{week}.json")
    problems: list[str] = []
    if have:
        snap, problems = complete(root, have)
        if snap:
            return None
    m = measure_from(root, week)
    if m is None:
        return None
    return {"week": week, "label": m.get("label"), "problems": problems,
            "measured": {k: m[k] for k in ("units_total", "units", "candidates", "delta", "fading", "loops")}}


def summary(snap: dict, top: int = 3) -> dict:
    """What a page shows: the themes in weight order, the movement, the loops. Used by My day and the Weekly tab."""
    order = {w: n for n, w in enumerate(WEIGHTS)}
    themes = sorted(snap.get("themes") or [], key=lambda t: (order.get(t.get("weight"), 9), -len(t.get("evidence") or [])))
    cands = {c["key"]: c for c in (snap.get("measured") or {}).get("candidates", [])}
    rows = [{"key": t.get("key"), "name": t.get("name"), "description": t.get("description"), "so_what": t.get("so_what"),
             "weight": t.get("weight"), "trajectory": t.get("trajectory"), "evidence": len(t.get("evidence") or []),
             "threads": (cands.get(t.get("key")) or {}).get("threads", []), "notebook": (cands.get(t.get("key")) or {}).get("notebook")}
            for t in themes]
    return {"week": snap.get("week"), "label": snap.get("label"), "momentum": snap.get("momentum"), "themes": rows,
            "top": rows[:top], "emerging": snap.get("emerging") or [], "fading": snap.get("fading") or [],
            "loops": (snap.get("loops") or [])[:6], "time": (snap.get("measured") or {}).get("time", {}),
            "delta": (snap.get("measured") or {}).get("delta", {}), "delta_notes": snap.get("delta_notes") or ""}


# ─── The themes page ──────────────────────────────────────────────────────────

TYPE_LABEL = {"win": "Win", "wip": "In progress", "challenge": "Challenge", "meeting": "Meeting", "build": "Build"}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
PAGE_CSS = """
.theme{display:grid;gap:10px;padding:16px 18px 18px}
.theme h3{margin:0;font:600 19px/1.25 var(--f-head);color:var(--ink);text-wrap:balance}
.theme p{margin:0;color:var(--ink-2);max-width:68ch}
.theme .next{border-left:3px solid var(--terra);padding:6px 0 6px 12px;color:var(--ink)}
.theme .meta{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:13px;color:var(--mid)}
.theme details summary{cursor:pointer;color:var(--terra-deep);font-size:13px}
.theme details ul{margin:8px 0 0;padding:0;list-style:none;display:grid;gap:4px}
.theme details li{display:grid;grid-template-columns:5.5em 1fr;gap:10px;font-size:13.5px;color:var(--ink-2)}
.theme details li span{color:var(--mid);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
.themes{display:grid;gap:16px}
.split{display:grid;gap:8px;padding:14px 18px 16px}
.split .ln{display:grid;grid-template-columns:minmax(7em,11em) 1fr auto;gap:12px;align-items:center;font-size:13.5px}
.split .bar{height:8px;border-radius:4px;background:var(--rule-soft);overflow:hidden}
.split .bar i{display:block;height:100%;background:var(--terra)}
.split .ln b{font-weight:600;color:var(--ink)}
.split .ln span{color:var(--mid);white-space:nowrap}
.mom{padding:14px 18px 16px;margin:0;max-width:72ch;color:var(--ink-2)}
@media (max-width:560px){.split .ln{grid-template-columns:1fr auto}.split .bar{grid-column:1/-1;order:3}}
"""


def to_html(snap: dict, *, person: str = "", generated: str = "") -> str:
    """A page of its own for the week's themes, in the Console look of My day. Private: the owner's eyes only."""
    import html as _h
    import page as _page   # the Console tokens and parts My day uses, so the two pages match
    e = lambda x: _h.escape(str(x if x is not None else ""), quote=True)
    n_ = lambda n, word: f"{n:g} {word}" if n == 1 else f"{n:g} {word}s"   # 1 meeting, 2 meetings
    s = summary(snap, top=7)
    m = snap.get("measured") or {}
    units = {u["id"]: u for u in m.get("units") or []}
    first = (person or "Your").split()[0]
    owner = f"{first}'s" if person else "Your"
    week_no = str(s.get("week") or "")[-2:].lstrip("0")
    themes_ = s["themes"]
    top = themes_[0]["name"] if themes_ else "nothing measured yet"
    sev = lambda w: {"primary": "critical", "emerging": "watch"}.get(w, "clear")

    def day(u):
        d = u.get("day")
        return DAYS[d] if isinstance(d, int) and 0 <= d < 7 else str(d or "")

    cards = []
    for t in snap.get("themes") or []:
        c = next((x for x in m.get("candidates", []) if x["key"] == t.get("key")), {})
        ev = "".join(f'<li><span>{e(TYPE_LABEL.get(units[i]["type"], units[i]["type"]))} · {e(day(units[i]))}</span>{e(units[i]["title"])}</li>'
                     for i in t.get("evidence") or [] if i in units)
        meta = [n_(len(t.get("evidence") or []), 'piece') + ' of evidence']
        if c.get("threads"):
            meta.append(", ".join(c["threads"][:4]))
        if c.get("hours"):
            meta.append(n_(round(c['hours'], 1), 'hour') + ' in meetings')
        if c.get("notebook"):
            meta.append(f'also in your notebooks ({c["notebook"]})')
        cards.append(
            f'<section class="section"><div class="theme">'
            f'<div style="display:flex;gap:10px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap">'
            f'<h3>{e(t.get("name"))}</h3><span class="sev {sev(t.get("weight"))}">{e(str(t.get("weight", "")).capitalize())} · {e(t.get("trajectory"))}</span></div>'
            f'<p>{e(t.get("description"))}</p>'
            + (f'<p class="next"><b>Next week:</b> {e(t.get("so_what"))}</p>' if t.get("so_what") else "")
            + f'<div class="meta">{"".join(f"<span>{e(x)}</span>" for x in meta)}</div>'
            + (f'<details><summary>The evidence</summary><ul>{ev}</ul></details>' if ev else "")
            + '</div></section>')

    time_ = s.get("time") or {}
    peak = max([v["hours"] + v["builds"] + v["items"] for v in time_.values()] or [1]) or 1
    split = "".join(
        f'<div class="ln"><b>{e(k)}</b><div class="bar"><i style="width:{round(100 * (v["hours"] + v["builds"] + v["items"]) / peak)}%"></i></div>'
        f'<span>{n_(v["meetings"], "meeting")} · {round(v["hours"], 1):g} h · {n_(v["builds"], "build")} · {n_(v["items"], "item")}</span></div>'
        for k, v in time_.items())
    loops = s.get("loops") or []
    all_loops = snap.get("loops") or []
    loop_rows = [{"title": l["title"], "sub": l.get("thread") or "", "sev": "at-risk" if l["weeks"] >= 3 else "watch" if l["weeks"] == 2 else "clear",
                  "pill": f'{l["weeks"]} week{"s" if l["weeks"] != 1 else ""}'} for l in all_loops]
    fading = [{"title": f.get("name") or f.get("label") or f.get("key"), "sub": f.get("why_it_matters") or "", "sev": "watch", "pill": "Fading"}
              for f in (snap.get("fading") or m.get("fading") or [])]
    d = m.get("delta") or {}
    moved = len(d.get("themes_new") or []) + len(d.get("weight_changes") or []) + len(d.get("trajectory_changes") or [])
    meeting_h = sum(v["hours"] for v in time_.values())
    stats = [(len(themes_), "Themes", "this week", ""), (m.get("units_total", 0), "Pieces of evidence", "items, meetings, builds", ""),
             (f"{round(meeting_h, 1):g}", "Hours in meetings", n_(sum(v["meetings"] for v in time_.values()), "meeting"), ""),
             (len(all_loops), "Carried", "into next week", "warn" if all_loops else ""),
             (moved if d.get("previous_snapshot") else "–", "Changed", f"since {d['previous_snapshot']}" if d.get("previous_snapshot") else "first snapshot", "")]
    stats_html = "".join(f'<div class="stat {c}"><span class="v">{e(v)}</span><span class="l">{e(l)}</span><span class="s">{e(sub)}</span></div>'
                         for v, l, sub, c in stats)
    notes = f'<p class="lede" style="font-size:14px">Where the words disagree with the measurement: {e(snap["delta_notes"])}</p>' if snap.get("delta_notes") else ""
    return f"""<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{_h.escape(owner, quote=False)} Week {e(week_no)} Themes</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Montserrat:wght@400;500;600;700&family=Carlito:wght@400;700&display=swap">
<style>{_page.CSS}{PAGE_CSS}</style>
<nav class="topnav" aria-label="PA" id="top"><span class="wordmark"><span class="diamond"></span>PROJECT·STATE</span><span class="vdiv"></span>
<span class="ctx">{e(owner)} PA · private</span><span class="vdiv"></span>
<a class="nitem" href="#top" aria-current="page">Themes</a><a class="nitem" href="#time">Time</a><a class="nitem" href="#carrying">Carrying</a></nav>
<main class="page">
<div style="display:grid;gap:6px"><span class="kicker">{e(owner)} PA / {e(s.get("label") or s.get("week"))} · only you see this page</span>
<span class="eyebrow">Your themes</span><h1>Your week was about <em>{e(top[0].lower() + top[1:] if top else top)}</em>.</h1>
<p class="lede">{n_(len(themes_), "theme")}, measured from this week's flight log before they were described. Each one cites its evidence.</p></div>
<div class="stats">{stats_html}</div>
{f'<section class="section"><div class="section-head"><h2>How the week moved</h2></div><p class="mom">{e(s.get("momentum"))}</p></section>' if s.get("momentum") else ""}
{notes}
<div class="themes">{"".join(cards) or '<p class="empty">No themes yet. Ask Claude: "what was my week about".</p>'}</div>
<div class="grid-2">
<div class="col"><section class="section" id="time"><div class="section-head"><h2>Where the week went</h2><span class="sub">By workstream</span></div><div class="split">{split or '<p class="empty">No meetings or builds recorded.</p>'}</div></section>
<section class="section"><div class="section-head"><h2>Going quiet</h2><span class="sub">Big last week, little this week</span></div>{_page._rows(fading, "Nothing went quiet." if d.get("previous_snapshot") else "Measured from next week on.", two=True)}</section></div>
<div class="col"><section class="section" id="carrying"><div class="section-head"><h2>Still carrying</h2><span class="sub">{n_(len(all_loops), "item")} carried into next week</span></div>{_page._rows(loop_rows, "Nothing carried.", two=True)}</section></div>
</div>
</main>
<div class="statusbar"><span>Measured from the {e(s.get("label") or s.get("week"))} flight log · {m.get("units_total", 0)} pieces of evidence{" · notella: " + str(sum(1 for c in m.get("candidates", []) if c.get("notebook"))) + " matched" if any(c.get("notebook") for c in m.get("candidates", [])) else ""}</span><span>Built {e(generated)}</span></div>
"""
