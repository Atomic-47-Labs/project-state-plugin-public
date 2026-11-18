#!/usr/bin/env python3
"""themes — the deterministic half of intel-themes (docs/INTEL-THEMES-SPEC.md §1–2).

    python3 themes.py <facility> plan [--json]                         → what needs reading against the themes
    python3 themes.py <facility> assign <draft.json> [--at YYYY-MM-DD] → the ledger lines to append, on stdout
    python3 themes.py <facility> orphans [--json]                      → claims that fit no theme, and their clusters
    python3 themes.py <facility> landscape [--generated-at ISO]        → the projection, on stdout
    python3 themes.py <facility> reframe [--json]                      → the signals that the themes may need changing
    python3 themes.py <facility> propose <draft.json> [--id INT-R-NNN] → one proposal record (YAML), on stdout
    python3 themes.py <facility> apply INT-R-NNN accept|reject|withdraw --by <person> [--reason …] → the writes, as JSON
    python3 themes.py <facility> stance <draft.json> [--id INT-P-NNN]  → one stance record (YAML), on stdout
    python3 themes.py <facility> stances [--json]                      → where we stand, what is missing, what is due a review
    python3 themes.py <facility> check [--json]                        → validator check 24

A theme (intel/themes/INT-T-NNN.yaml) is one way the field is divided: a definition and inclusion criteria.
Which claim belongs where is recorded AFTER the claim, in an append-only ledger (intel/themes/ledger.ndjson);
claims are never edited and themes change, so the ledger is where the two meet. The latest line for a claim wins.

plan       The active themes with their criteria, and the claims that need a line: never read (unassigned), or read
           against a catalogue that has since changed (outdated). Each carries the themes whose categories include
           the claim's, as a hint — the category is the candidate set, never the test.
assign     Takes the skill's picks — per claim the themes and, for each, the inclusion criterion that admitted it —
           and prints the ledger lines. It refuses a claim that does not exist, is superseded or is out of scope, a
           theme that is not active, a criterion the theme does not have, a pick with no reason, and an orphan
           (themes: []) with no note. Judgment in, lines out; the script never decides where a claim belongs.
orphans    The claims read against every active theme that fit none, by entity, category and month, and the clusters
           among them (one category, two or more entities). An orphan is not an unassigned claim: somebody looked.
landscape  Player × theme, computed: for each player and each active theme, the claims filed there and the level they
           support — leads, ships, signals, absent — or blank where nobody looked. Every level is an inference from
           cited claims. The levels are diffed against the last generation (state/intel.json), so every move is listed.
reframe    Five signals, computed from the ledger: an orphan cluster (→ add), two themes sharing most of their claims
           (→ merge), one theme holding too much of the field (→ split), a criterion that admits nothing or nearly
           everything (→ redefine), a theme no new claim has reached (→ retire). A signal already proposed is marked
           pending; one a person rejected stays quiet until its evidence has grown.
propose    Takes the skill's draft — the kind of change and the themes as they would stand — and assembles the
           record: the themes as they stand now, the evidence, the signal, what accepting it would touch, and the
           objections it can compute (thin evidence, one player, one origin, stale, all inferred, vendor framing).
           An objection never blocks a proposal; it is printed with it, and the person rules knowing it.
apply      The ruling. Only a person rules: it refuses a ruler that is a skill, a rejection with no reason, a
           proposal already ruled, and a proposal whose themes have changed since it was written. It prints the
           writes for the skill to make through project-state; it writes nothing itself.
stance     Our position on one theme — parity, differentiate, gap, ignore — as a person decided it. It refuses a stance
           with no person or no decision record behind it, a gap that does not say what closes it, an offering or a
           claim that does not exist. A change of stance is a new record that supersedes the old; nothing is edited.
stances    Per active theme: the current stance or its absence, where it disagrees with the landscape, and whether a
           review is due (a material change in the theme since, a newer theme version, a mismatch). Review due is
           derived every time and never changes a stance.
check      Themes are well formed and changed only with history behind them; every reference to a theme resolves
           (dimensions, map components, offerings); every ledger line names real claims, real themes and a reason;
           the written landscape equals what the claims and the ledger give as of its date; an edited file is a fork.

Reads only; the skill writes through project-state.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from intel_lib import Facility, sha256, split_front, to_date  # noqa: E402

import yaml  # noqa: E402

LEDGER = "intel/themes/ledger.ndjson"
LANDSCAPE = "intel/themes/landscape.md"
STATUSES = ["proposed", "active", "merged", "retired"]
REQUIRED = ["id", "name", "status", "version", "definition", "includes", "since"]
DEFAULT_ENTITY_TYPES = ["competitor", "partner", "adjacent", "self"]
# what a deal taught us is filed by intel-winloss and intel-deal-coach, not under a theme
DEAL_CATEGORIES = {"objection", "win-loss", "sales-tactic", "product-gap"}
SHIPS_CATEGORIES = {"product", "feature", "integration"}
PROOF_CATEGORIES = {"customer", "partnership"}
PROOF_CLASSES = {"third-party-research", "buyer-direct", "review-platform"}
CHANGES = ["add", "split", "merge", "redefine", "retire"]
REFRAME_STATUSES = ["proposed", "accepted", "rejected", "withdrawn"]
THEME_FIELDS = ["name", "definition", "includes", "excludes", "categories"]
FRAMING_CATEGORIES = {"positioning", "messaging", "go-to-market"}
POSITIONS = ["parity", "differentiate", "gap", "ignore", "undecided"]
DECISION_ID = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]*$")
RANK = {"leads": 3, "ships": 2, "signals": 1, "absent": 0, None: -1}
LEVELS = ["leads", "ships", "signals", "absent"]
LEVEL_LABEL = {"leads": "Leads", "ships": "Ships", "signals": "Signals", "absent": "Absent", None: "—"}
CRITERION = re.compile(r"^includes\[(\d+)\]")


class ThemeError(ValueError):
    pass


def not_a_person(by) -> bool:
    by = str(by or "").strip()
    return not by or by.lower().startswith(("intel-", "project-", "research-", "routine:", "routine-", "skill:")) or by.lower() in ("claude", "agent", "routine", "unattended")


def settings(f: Facility):
    s = f.comp.get("themes") or {}
    return {"entity_types": s.get("entity_types") or DEFAULT_ENTITY_TYPES, "orphan_alert_share": float(s.get("orphan_alert_share", 0.15)), "min_claims": int(s.get("min_claims", 5)),
            "merge_overlap": float(s.get("merge_overlap", 0.6)), "split_share": float(s.get("split_share", 0.35)), "quiet_days": int(s.get("quiet_days", 365)),
            "repropose_growth": float(s.get("repropose_growth", 0.5))}


def active(f: Facility):
    return {i: t for i, t in sorted(f.themes.items()) if t.get("status") == "active"}


def catalogue(f: Facility):
    """A short fingerprint of what a claim was read against: every active theme at its version."""
    return sha256(" ".join(f"{i}@{t.get('version')}" for i, t in active(f).items()))[:12]


def in_scope(f: Facility, c):
    e = f.entities.get(f.subject(c)) or {}
    return e.get("type") in settings(f)["entity_types"] and c.get("category") not in DEAL_CATEGORIES


def scope_claims(f: Facility):
    return [c for c in sorted(f.claims.values(), key=lambda c: c["id"]) if f.current(c, f.as_of) and (to_date(c.get("created")) or f.as_of) <= f.as_of and in_scope(f, c)]


def read_ledger(f: Facility):
    """(lines, problems). A line dated after the facility's as-of date is not yet read."""
    p = f.root / LEDGER
    lines, problems = [], []
    if not p.exists():
        return lines, problems
    for n, raw in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except Exception as e:
            problems.append(f"{LEDGER}:{n}: not JSON ({e})")
            continue
        if not isinstance(row, dict):
            problems.append(f"{LEDGER}:{n}: not an object")
            continue
        row["_n"] = n
        at = to_date(row.get("at"))
        if at is None or at <= f.as_of:
            lines.append(row)
    return lines, problems


def latest(f: Facility):
    out = {}
    for row in read_ledger(f)[0]:
        if row.get("claim"):
            out[row["claim"]] = row
    return out


def line_state(f: Facility, row, cat=None):
    """current | outdated — outdated when a theme it names is no longer active or has moved on, or, for an orphan,
    when the catalogue it was read against has changed (a new or redefined theme might now admit it)."""
    th = active(f)
    names = row.get("themes") or []
    if not names:
        return "current" if row.get("catalogue") == (cat or catalogue(f)) else "outdated"
    for i in names:
        if i not in th or int((row.get("versions") or {}).get(i, 0)) != int(th[i].get("version") or 0):
            return "outdated"
    return "current"


def brief(f: Facility, c):
    return {"id": c["id"], "subject": f.subject(c), "subject_name": f.name(f.subject(c)), "category": c.get("category"), "statement": " ".join(str(c.get("statement") or "").split()),
            "status": c.get("epistemic_status"), "confidence": c.get("confidence"), "freshness": f.freshness(c), "created": str(c.get("created") or "")[:10]}


def sort_out(f: Facility):
    """Every in-scope claim in one of four piles: filed (in themes), orphan (read, fits none), unassigned (never
    read), outdated (read against themes that have since changed)."""
    cat, last, th = catalogue(f), latest(f), active(f)
    piles = {"filed": [], "orphan": [], "unassigned": [], "outdated": []}
    for c in scope_claims(f):
        row = last.get(c["id"])
        if row is None or not th:
            piles["unassigned"].append((c, row))
        elif line_state(f, row, cat) == "outdated":
            piles["outdated"].append((c, row))
        elif row.get("themes"):
            piles["filed"].append((c, row))
        else:
            piles["orphan"].append((c, row))
    return piles


def plan(f: Facility):
    th = active(f)
    piles = sort_out(f)
    todo = []
    for pile in ("unassigned", "outdated"):
        for c, row in piles[pile]:
            b = brief(f, c)
            b["why"] = pile
            b["was"] = (row or {}).get("themes")
            b["candidates"] = [i for i, t in th.items() if c.get("category") in (t.get("categories") or [])]
            todo.append(b)
    return {"as_of": f.as_of.isoformat(), "catalogue": catalogue(f),
            "themes": [{"id": i, "name": t.get("name"), "version": t.get("version"), "definition": " ".join(str(t.get("definition") or "").split()),
                        "includes": list(t.get("includes") or []), "excludes": list(t.get("excludes") or []), "categories": list(t.get("categories") or [])} for i, t in th.items()],
            "counts": {k: len(v) for k, v in piles.items()}, "to_read": todo}


# ── assignment ───────────────────────────────────────────────────────────────
def assign(f: Facility, draft: dict, at=None, by="intel-themes"):
    th = active(f)
    if not th:
        raise ThemeError("no active theme — run intel-themes init first")
    cat = catalogue(f)
    at = at or f.as_of.isoformat()
    lines, seen = [], set()
    for pick in draft.get("claims") or []:
        cid = pick.get("claim")
        c = f.claims.get(cid)
        if c is None:
            raise ThemeError(f"{cid}: no such claim")
        if cid in seen:
            raise ThemeError(f"{cid}: assigned twice in one draft")
        seen.add(cid)
        if not f.current(c, f.as_of):
            raise ThemeError(f"{cid}: superseded by {f.superseded_by.get(cid)}; only current claims are filed")
        if not in_scope(f, c):
            raise ThemeError(f"{cid}: out of scope ({(f.entities.get(f.subject(c)) or {}).get('type')} · {c.get('category')}) — themes file claims about players and us, not deal lessons")
        names, versions, basis = [], {}, {}
        for t in pick.get("themes") or []:
            tid = t.get("theme")
            if tid not in f.themes:
                raise ThemeError(f"{cid}: {tid} is not a theme")
            if tid not in th:
                raise ThemeError(f"{cid}: {tid} is {f.themes[tid].get('status')}, not active")
            if tid in names:
                raise ThemeError(f"{cid}: {tid} named twice")
            k = t.get("criterion")
            inc = th[tid].get("includes") or []
            if not isinstance(k, int) or isinstance(k, bool) or not (0 <= k < len(inc)):
                raise ThemeError(f"{cid} → {tid}: criterion {k!r} is not one of its {len(inc)} inclusion criteria (0-based)")
            why = " ".join(str(t.get("why") or "").split())
            if not why:
                raise ThemeError(f"{cid} → {tid}: no reason given — say what in the claim meets includes[{k}]")
            names.append(tid)
            versions[tid] = int(th[tid].get("version") or 0)
            basis[tid] = f"includes[{k}]: {why}"
        note = " ".join(str(pick.get("note") or "").split())
        if not names and not note:
            raise ThemeError(f"{cid}: an orphan needs a note — what the claim is about that no theme covers")
        line = {"claim": cid, "themes": names, "versions": versions, "basis": basis, "catalogue": cat, "at": at, "by": by}
        if note:
            line["note"] = note
        lines.append(line)
    return lines


# ── orphans ──────────────────────────────────────────────────────────────────
def orphans(f: Facility):
    s = settings(f)
    piles = sort_out(f)
    orph = piles["orphan"]
    read = len(piles["filed"]) + len(orph)
    share = round(len(orph) / read, 3) if read else None
    groups = defaultdict(list)
    for c, _ in orph:
        groups[c.get("category")].append(c)
    clusters = []
    for cat, cs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), str(kv[0]))):
        ents = sorted({f.subject(c) for c in cs})
        if len(cs) >= 2 and len(ents) >= 2:
            clusters.append({"category": cat, "claims": [c["id"] for c in cs], "entities": ents, "entity_names": [f.name(e) for e in ents], "meets_min": len(cs) >= s["min_claims"]})
    return {"as_of": f.as_of.isoformat(), "catalogue": catalogue(f), "themes": len(active(f)),
            "counts": {"in_scope": sum(len(v) for v in piles.values()), "filed": len(piles["filed"]), "orphans": len(orph), "unassigned": len(piles["unassigned"]), "outdated": len(piles["outdated"])},
            "share": share, "alert_at": s["orphan_alert_share"], "alert": share is not None and share >= s["orphan_alert_share"],
            "by_entity": dict(Counter(f.name(f.subject(c)) for c, _ in orph).most_common()), "by_category": dict(Counter(c.get("category") for c, _ in orph).most_common()),
            "by_month": dict(sorted(Counter(str(c.get("created") or "")[:7] for c, _ in orph).items())),
            "clusters": clusters, "orphans": [{**brief(f, c), "note": row.get("note")} for c, row in orph]}


# ── the landscape ────────────────────────────────────────────────────────────
def level(f: Facility, cs):
    """The level a set of claims supports (spec §1.3). None when there is no claim: nobody looked."""
    if not cs:
        return None
    known = [c for c in cs if c.get("epistemic_status") != "unknown"]
    if not known:
        return "absent"
    ships = [c for c in known if c.get("category") in SHIPS_CATEGORIES and c.get("epistemic_status") in ("verified", "reported")]
    if not ships:
        return "signals"
    # proof it is chosen is a different claim from the one that says it ships: a customer or a partnership, or what a
    # buyer, a reviewer or a researcher says about something other than the product's existence
    proof = [c for c in known if c.get("category") in PROOF_CATEGORIES or ((c.get("source") or {}).get("class") in PROOF_CLASSES and c.get("category") not in SHIPS_CATEGORIES)]
    return "leads" if proof else "ships"


def players(f: Facility):
    """Us first, then the in-scope competitors by priority, then every other player a filed claim is about."""
    s = settings(f)
    order = ([f.self_id] if f.self_id in f.entities else []) + sorted(f.in_scope(), key=lambda e: (str((f.entities[e] or {}).get("priority") or "P9"), e))
    rest = sorted(e for e, d in f.entities.items() if d.get("type") in s["entity_types"] and e not in order)
    return order + rest


def build(f: Facility, previous=None):
    th = active(f)
    piles = sort_out(f)
    by = defaultdict(list)
    for c, row in piles["filed"]:
        for t in row.get("themes") or []:
            by[(f.subject(c), t)].append(c)
    rows, cites = [], set()
    for e in players(f):
        cells = {}
        for t in th:
            cs = by.get((e, t)) or []
            lv = level(f, cs)
            if cs:
                ids = [c["id"] for c in cs]
                cites.update(ids)
                cells[t] = {"level": lv, "claims": ids, "stale": all(f.freshness(c) == "stale" for c in cs)}
        if cells or e == f.self_id or e in f.in_scope():
            rows.append({"entity": e, "name": f.name(e), "self": e == f.self_id, "cells": cells})
    counts = Counter()
    for r in rows:
        for t in th:
            counts[(r["cells"].get(t) or {}).get("level") or "blank"] += 1
    moves = []
    prev = previous or {}
    if prev:
        for r in rows:
            for t in th:
                new, old = (r["cells"].get(t) or {}).get("level"), (prev.get(r["entity"]) or {}).get(t)
                if new != old:
                    moves.append({"entity": r["entity"], "theme": t, "from": old, "to": new, "claims": (r["cells"].get(t) or {}).get("claims") or []})
    o = orphans(f)
    health = {"themes": len(th), "players": len(rows), "cells": len(rows) * len(th), **{k: counts.get(k, 0) for k in LEVELS + ["blank"]},
              "stale": sum(1 for r in rows for c in r["cells"].values() if c["stale"]), "moves": len(moves),
              "orphans": o["counts"]["orphans"], "unassigned": o["counts"]["unassigned"] + o["counts"]["outdated"], "orphan_share": o["share"]}
    stand = {t: {"id": ss[0]["id"], "position": ss[0].get("position")} for t, ss in current_stances(f).items() if t in th and ss}
    return {"themes": [{"id": i, "name": t.get("name"), "version": t.get("version")} for i, t in th.items()], "rows": rows, "moves": moves,
            "claims": sorted(cites), "health": health, "orphans": o, "stances": stand}


def _prev(f: Facility):
    rec = (f.state.get("projections") or {}).get(LANDSCAPE) or {}
    return rec.get("levels") if isinstance(rec, dict) else None


def render(f: Facility, built: dict, generated_at: str) -> str:
    fm = {"kind": "landscape", "generated_at": generated_at, "generator": "intel-themes", "catalogue": catalogue(f), "themes": built["themes"],
          "rows": built["rows"], "stances": built.get("stances") or {}, "moves": built["moves"], "claims": built["claims"], "health": built["health"]}
    head = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000)
    names = {t["id"]: t["name"] for t in built["themes"]}
    cite = lambda ids: " ".join(f"[{i}]" for i in ids)  # noqa: E731
    L = ["# Landscape — who plays where", "",
         "> Generated from claims and the theme ledger; not edited. A level is an inference from the claims filed under a",
         "> theme: **leads** (ships it, and a customer, partnership or third-party claim shows it is chosen for it), **ships**",
         "> (a verified or reported product, feature or integration claim), **signals** (says so, or the evidence is inferred),",
         "> **absent** (we looked and found nothing). A blank cell means nobody looked.", ""]
    L += ["| Player | " + " | ".join(names.values()) + " |", "|---|" + "---|" * len(names)]
    for r in built["rows"]:
        cells = []
        for t in names:
            c = r["cells"].get(t)
            cells.append((LEVEL_LABEL[c["level"]] + (" (stale)" if c["stale"] else "") + " " + cite(c["claims"])) if c else " ")
        L.append(f"| {'**us** · ' if r['self'] else ''}{r['name']} | " + " | ".join(cells) + " |")
        if r["self"]:
            st = built.get("stances") or {}
            L.append("| *our stance* | " + " | ".join((f"*{st[t]['position']}* ({st[t]['id']})" if t in st else "*none recorded*") for t in names) + " |")
    L += ["", "## What moved since the last landscape", ""]
    L += [f"- **{f.name(m['entity'])}** on *{names.get(m['theme'], m['theme'])}*: {LEVEL_LABEL[m['from']].lower() if m['from'] else 'blank'} → {LEVEL_LABEL[m['to']].lower() if m['to'] else 'blank'} {cite(m['claims'])} *(inferred)*"
          for m in built["moves"]] or ["- Nothing moved: this is the first landscape, or every player held its level. <!-- non-material -->"]
    o = built["orphans"]
    L += ["", "## Claims that fit no theme", ""]
    if o["counts"]["orphans"]:
        L.append(f"- {o['counts']['orphans']} of {o['counts']['filed'] + o['counts']['orphans']} claims read fit no theme ({round((o['share'] or 0) * 100)}%)" + (" — at or over the alert level." if o["alert"] else ".") + " <!-- non-material -->")
        for c in o["clusters"]:
            L.append(f"- **{c['category']}**: {len(c['claims'])} claims across {', '.join(c['entity_names'])} {cite(c['claims'])} *(inferred: a cluster, not yet a theme)*")
    else:
        L.append("- Every claim read sits in a theme. <!-- non-material -->")
    L += ["", "## What this landscape cannot see", ""]
    if o["counts"]["unassigned"] or o["counts"]["outdated"]:
        L.append(f"- {o['counts']['unassigned']} claim(s) have not been read against the themes and {o['counts']['outdated']} were read against themes that have since changed. Run intel-themes assign. <!-- non-material -->")
    blank = built["health"]["blank"]
    L.append(f"- {blank} of {built['health']['cells']} cells are blank: no claim is filed there, so nobody has looked. <!-- non-material -->" if blank else "- Every cell has a claim behind it. <!-- non-material -->")
    return "---\n" + head + "---\n\n" + "\n".join(L) + "\n"


def landscape(f: Facility, generated_at=None):
    if not active(f):
        raise ThemeError("no active theme — run intel-themes init first")
    generated_at = generated_at or dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return render(f, build(f, _prev(f)), generated_at)


def levels_of(fm: dict):
    """What the next generation diffs against: {entity: {theme: level}} — recorded in state/intel.json."""
    return {r["entity"]: {t: c.get("level") for t, c in (r.get("cells") or {}).items()} for r in fm.get("rows") or []}


# ── reframe: signals, proposals, the ruling (spec §3) ────────────────────────
def snapshot(t: dict):
    return {"name": t.get("name"), "version": t.get("version"), "definition": " ".join(str(t.get("definition") or "").split()),
            "includes": list(t.get("includes") or []), "excludes": list(t.get("excludes") or []), "categories": list(t.get("categories") or [])}


def signals(f: Facility):
    """What the ledger says about the themes. Each signal: type, the change it suggests, the themes, the evidence, a
    value against its threshold, and a stable key — so a proposal can name its signal and a rejection can quiet it."""
    s, th = settings(f), active(f)
    piles = sort_out(f)
    by_theme = defaultdict(list)          # theme → [(claim, row)]
    for c, row in piles["filed"]:
        for t in row.get("themes") or []:
            by_theme[t].append((c, row))
    filed_total = len(piles["filed"])
    out = []
    groups = defaultdict(list)
    for c, _ in piles["orphan"]:
        groups[c.get("category")].append(c)
    for cat, cs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), str(kv[0]))):
        if len(cs) >= 2:
            out.append({"type": "orphan-cluster", "suggests": "add", "key": f"orphan-cluster:{cat}", "themes": [], "evidence": sorted(c["id"] for c in cs),
                        "value": len(cs), "threshold": s["min_claims"], "detail": f"{len(cs)} orphan {cat} claims across {len({f.subject(c) for c in cs})} player(s)"})
    ids = list(th)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            ca, cb = {c["id"] for c, _ in by_theme[a]}, {c["id"] for c, _ in by_theme[b]}
            small = min(len(ca), len(cb))
            if small >= 2 and len(ca & cb) / small >= s["merge_overlap"]:
                out.append({"type": "overlap", "suggests": "merge", "key": f"overlap:{a}+{b}", "themes": [a, b], "evidence": sorted(ca & cb), "value": round(len(ca & cb) / small, 2),
                            "threshold": s["merge_overlap"], "detail": f"{len(ca & cb)} of the smaller theme's {small} claims sit in both"})
    for t in ids:
        n = len(by_theme[t])
        if filed_total and n >= 2 * s["min_claims"] and n / filed_total >= s["split_share"]:
            out.append({"type": "sprawl", "suggests": "split", "key": f"sprawl:{t}", "themes": [t], "evidence": sorted(c["id"] for c, _ in by_theme[t]), "value": round(n / filed_total, 2),
                        "threshold": s["split_share"], "detail": f"{n} of {filed_total} filed claims"})
        inc = th[t].get("includes") or []
        if n >= s["min_claims"] and inc:
            used = Counter()
            for _, row in by_theme[t]:
                m = CRITERION.match(str((row.get("basis") or {}).get(t) or ""))
                if m:
                    used[int(m.group(1))] += 1
            dead = [k for k in range(len(inc)) if not used.get(k)]
            top = used.most_common(1)[0] if used else (None, 0)
            if dead or (len(inc) > 1 and top[1] / n >= 0.9):
                what = (f"includes[{', '.join(str(k) for k in dead)}] admitted nothing" if dead else f"includes[{top[0]}] admitted {top[1]} of {n}")
                out.append({"type": "drift", "suggests": "redefine", "key": f"drift:{t}", "themes": [t], "evidence": sorted(c["id"] for c, _ in by_theme[t]),
                            "value": {"by_criterion": {str(k): used.get(k, 0) for k in range(len(inc))}}, "threshold": None, "detail": what})
        dates = [d for d in (f.claim_date(c) for c, _ in by_theme[t]) if d] or [to_date(th[t].get("since"))]
        newest = max([d for d in dates if d], default=None)
        if newest and (f.as_of - newest).days >= s["quiet_days"]:
            out.append({"type": "quiet", "suggests": "retire", "key": f"quiet:{t}", "themes": [t], "evidence": sorted(c["id"] for c, _ in by_theme[t]), "value": (f.as_of - newest).days,
                        "threshold": s["quiet_days"], "detail": f"no new claim since {newest}"})
    prior = defaultdict(list)
    for r in sorted(f.reframes.values(), key=lambda r: r["id"]):
        prior[(r.get("signal") or {}).get("key")].append(r)
    for sig in out:
        sig["state"], sig["proposal"] = "open", None
        for r in prior.get(sig["key"]) or []:
            if r.get("status") == "proposed":
                sig["state"], sig["proposal"] = "pending", r["id"]
            elif r.get("status") == "rejected":
                old = set(r.get("evidence") or [])
                growth = len(set(sig["evidence"]) - old) / max(1, len(old))
                if growth < s["repropose_growth"] and sig["state"] == "open":
                    sig["state"], sig["proposal"] = "quiet", r["id"]
    return {"as_of": f.as_of.isoformat(), "catalogue": catalogue(f), "to_read": len(piles["unassigned"]) + len(piles["outdated"]), "signals": out,
            "open": [x["key"] for x in out if x["state"] == "open"], "pending": sorted(r["id"] for r in f.reframes.values() if r.get("status") == "proposed")}


def objections(f: Facility, ids, change):
    """The attacks a script can make on the evidence. None of them blocks; each is printed with the proposal."""
    s = settings(f)
    if change == "retire":
        return []
    cs = [f.claims[i] for i in ids if i in f.claims]
    out = []
    if len(cs) < s["min_claims"]:
        out.append({"kind": "thin-evidence", "detail": f"{len(cs)} claim(s), threshold {s['min_claims']}"})
    if not cs:
        return out
    ents = {f.subject(c) for c in cs}
    if len(ents) == 1:
        out.append({"kind": "single-player", "detail": f"every claim is about {f.name(next(iter(ents)))} — that is a product, not a theme"})
    origin = lambda c: re.sub(r"^https?://(www\.)?", "", str((c.get("source") or {}).get("ref") or "")).split("/")[0].lower()  # noqa: E731
    if len(cs) > 1 and len({origin(c) for c in cs}) == 1:
        out.append({"kind": "single-origin", "detail": f"every claim traces to {origin(cs[0]) or 'one source'}"})
    stale = [c for c in cs if f.freshness(c) == "stale"]
    if len(stale) * 2 > len(cs):
        out.append({"kind": "stale", "detail": f"{len(stale)} of {len(cs)} claims are past twice their half-life"})
    if not any(c.get("epistemic_status") in ("verified", "reported") for c in cs):
        out.append({"kind": "all-inferred", "detail": "no verified or reported claim among the evidence"})
    if all((c.get("source") or {}).get("class") == "vendor-primary" and c.get("category") in FRAMING_CATEGORIES for c in cs):
        out.append({"kind": "vendor-framing", "detail": "every claim is a vendor's own positioning or messaging — a category one vendor named is not yet a division of the field"})
    return out


def _theme_def(d, where):
    if not isinstance(d, dict):
        raise ThemeError(f"{where}: a theme is a mapping")
    extra = set(d) - set(THEME_FIELDS)
    if extra:
        raise ThemeError(f"{where}: unknown field(s) {', '.join(sorted(extra))} — a proposal sets {', '.join(THEME_FIELDS)}")
    if not str(d.get("name") or "").strip() or not str(d.get("definition") or "").strip():
        raise ThemeError(f"{where}: a theme needs a name and a definition")
    inc = d.get("includes")
    if not isinstance(inc, list) or not inc or not all(str(x).strip() for x in inc):
        raise ThemeError(f"{where}: a theme needs at least one inclusion criterion a reader can apply to one claim")
    return {"name": str(d["name"]).strip(), "definition": " ".join(str(d["definition"]).split()), "includes": [str(x).strip() for x in inc],
            "excludes": [str(x).strip() for x in d.get("excludes") or []], "categories": list(d.get("categories") or [])}


def next_id(existing, prefix, counter=0, n=1):
    top = max([int(m.group(1)) for i in existing for m in [re.fullmatch(prefix + r"-(\d+)", str(i))] if m] + [int(counter or 0)])
    return [f"{prefix}-{top + k:03d}" for k in range(1, n + 1)]


def propose(f: Facility, draft: dict, rid=None, by="intel-themes"):
    th = active(f)
    change = draft.get("kind_of_change")
    if change not in CHANGES:
        raise ThemeError(f"kind_of_change {change!r} is not one of {', '.join(CHANGES)}")
    sig_all = signals(f)
    key = draft.get("signal")
    if key:
        sig = next((x for x in sig_all["signals"] if x["key"] == key), None)
        if sig is None:
            raise ThemeError(f"signal {key!r} is not one the ledger shows today (run themes.py reframe)")
        if sig["state"] == "pending":
            raise ThemeError(f"signal {key} already has a proposal waiting for a ruling: {sig['proposal']}")
        if sig["state"] == "quiet":
            raise ThemeError(f"signal {key} was rejected in {sig['proposal']} and its evidence has not grown enough to raise it again")
        touched = list(draft.get("themes") or sig["themes"])
        evidence = list(sig["evidence"])
        signal = {"type": sig["type"], "key": sig["key"], "value": sig["value"], "threshold": sig["threshold"]}
    else:
        who = str(draft.get("requested_by") or "").strip()
        if not who or who.startswith("intel-"):
            raise ThemeError("a proposal with no signal behind it is a person's request: name them in requested_by")
        touched = list(draft.get("themes") or [])
        evidence = list(dict.fromkeys(draft.get("evidence") or []))
        signal = {"type": "manual", "key": None, "value": None, "threshold": None, "requested_by": who}
    for t in touched:
        if t not in f.themes:
            raise ThemeError(f"{t} is not a theme")
        if t not in th:
            raise ThemeError(f"{t} is {f.themes[t].get('status')}; only an active theme can be changed")
    for i in evidence:
        if i not in f.claims:
            raise ThemeError(f"evidence {i} is not a claim")
    after = [_theme_def(d, f"after.themes[{n}]") for n, d in enumerate((draft.get("after") or {}).get("themes") or [])]
    want = {"add": (0, 1, 1), "split": (1, 2, 9), "merge": (2, 1, 1), "redefine": (1, 1, 1), "retire": (1, 0, 0)}[change]
    if (len(touched) < want[0] if change == "merge" else len(touched) != want[0]) or not (want[1] <= len(after) <= want[2]):
        shape = {"add": "no existing theme and one new theme", "split": "one theme and two or more new themes", "merge": "two or more themes and the one they become",
                 "redefine": "one theme and its new wording", "retire": "one theme and nothing after"}[change]
        raise ThemeError(f"a {change} names {shape}; got {len(touched)} theme(s) and {len(after)} after")
    if change == "redefine" and after[0] == {k: v for k, v in snapshot(th[touched[0]]).items() if k != "version"}:
        raise ThemeError("a redefine that changes nothing")
    if not evidence and change in ("split", "merge", "redefine"):
        evidence = sorted({c["id"] for c, row in sort_out(f)["filed"] if set(row.get("themes") or []) & set(touched)})
    rationale = " ".join(str(draft.get("rationale") or "").split())
    if not rationale:
        raise ThemeError("a proposal says why, in one or two sentences about the claims")
    piles = sort_out(f)
    reread = len({c["id"] for c, row in piles["filed"] if set(row.get("themes") or []) & set(touched)}) + len(piles["orphan"])
    effect = {"claims_to_reread": reread,
              "dimensions": [d.get("id") for d in f.comp.get("dimensions") or [] if isinstance(d, dict) and d.get("theme") in touched],
              "components": [f"{m.get('id')}:{c.get('id')}" for m in f.comp.get("maps") or [] if isinstance(m, dict) for c in m.get("components") or [] if isinstance(c, dict) and c.get("theme") in touched],
              "offerings": [o.get("id") for o in f.comp.get("offerings") or [] if isinstance(o, dict) and set(o.get("themes") or []) & set(touched)],
              "stances": sorted(s["id"] for t in touched for s in current_stances(f).get(t) or []),
              "predictions": sorted(i for i, p in f.predictions.items() if p.get("outcome") == "open" and p.get("theme") in touched)}
    rid = rid or next_id(f.reframes, "INT-R", (f.state.get("counters") or {}).get("reframe"))[0]
    return {"id": rid, "kind_of_change": change, "status": "proposed", "themes": touched, "before": {t: snapshot(th[t]) for t in touched}, "after": {"themes": after},
            "evidence": evidence, "signal": signal, "effect": effect, "objections": objections(f, evidence, change), "rationale": rationale, "proposed_by": by,
            "created": f.as_of.isoformat(), "ruling": None, "applied": None}


def apply(f: Facility, rid, decision, by, reason=None, at=None):
    """The ruling, as the writes it takes. A person rules; this refuses anyone else."""
    r = f.reframes.get(rid)
    if r is None:
        raise ThemeError(f"{rid} is not a proposal")
    if r.get("status") != "proposed":
        raise ThemeError(f"{rid} is already {r.get('status')}")
    if decision not in ("accept", "reject", "withdraw"):
        raise ThemeError("a ruling is accept, reject or withdraw")
    by = str(by or "").strip()
    if not_a_person(by):
        raise ThemeError("only a person rules on a change to the themes — name them (an unattended run parks the proposal)")
    reason = " ".join(str(reason or "").split())
    if decision in ("reject", "withdraw") and not reason:
        raise ThemeError(f"a {decision} says why — the reason is what stops the same signal being raised again")
    at = at or f.as_of.isoformat()
    status = {"accept": "accepted", "reject": "rejected", "withdraw": "withdrawn"}[decision]
    patch = {"status": status, "ruling": {"decision": decision, "by": by, "at": at, "reason": reason or None}, "last_modified": at}
    events = [{"event": "intel.reframe.ruled", "payload": {"id": rid, "decision": decision, "by": by, "reason": reason or None, "themes": []}}]
    writes, counter = [], None
    if decision == "accept":
        change, touched = r.get("kind_of_change"), list(r.get("themes") or [])
        for t in touched:
            cur = f.themes.get(t) or {}
            if cur.get("status") != "active" or cur.get("version") != ((r.get("before") or {}).get(t) or {}).get("version"):
                raise ThemeError(f"{rid} was written against {t} v{((r.get('before') or {}).get(t) or {}).get('version')}; it is now {cur.get('status')} v{cur.get('version')} — withdraw it and propose again")
        defs = (r.get("after") or {}).get("themes") or []
        new_ids = next_id(f.themes, "INT-T", (f.state.get("counters") or {}).get("theme"), len(defs) if change != "redefine" else 0)

        def bumped(t, change_word, **over):
            doc = {k: v for k, v in f.themes[t].items() if not k.startswith("_")}
            doc["version"] = int(doc.get("version") or 1) + 1
            doc["history"] = list(doc.get("history") or []) + [{"version": doc["version"], "reframe": rid, "date": at, "change": change_word}]
            doc.update(over)
            return doc

        def created(tid, d, **over):
            return {"id": tid, "name": d["name"], "status": "active", "version": 1, "definition": d["definition"], "includes": d["includes"], "excludes": d.get("excludes") or [],
                    "categories": d.get("categories") or [], "parent": None, "merged_into": None, "mandate": None, "since": at, "history": [], "created_by": rid, **over}
        if change == "redefine":
            writes.append({"op": "update", "path": f"intel/themes/{touched[0]}.yaml", "doc": bumped(touched[0], "redefine", **defs[0])})
            events.append({"event": "intel.theme.revised", "payload": {"id": touched[0], "version": writes[-1]["doc"]["version"], "reframe": rid}})
        elif change == "retire":
            writes.append({"op": "update", "path": f"intel/themes/{touched[0]}.yaml", "doc": bumped(touched[0], "retire", status="retired")})
            events.append({"event": "intel.theme.retired", "payload": {"id": touched[0], "reframe": rid}})
        else:
            for tid, d in zip(new_ids, defs):
                writes.append({"op": "create", "path": f"intel/themes/{tid}.yaml", "doc": created(tid, d, parent=touched[0] if change == "split" else None)})
                events.append({"event": "intel.theme.added", "payload": {"id": tid, "name": d["name"], "version": 1, "reframe": rid}})
            if change == "split":
                writes.append({"op": "update", "path": f"intel/themes/{touched[0]}.yaml", "doc": bumped(touched[0], "split", status="retired")})
                events.append({"event": "intel.theme.retired", "payload": {"id": touched[0], "reframe": rid, "split_into": new_ids}})
            if change == "merge":
                for t in touched:
                    writes.append({"op": "update", "path": f"intel/themes/{t}.yaml", "doc": bumped(t, "merge", status="merged", merged_into=new_ids[0])})
                    events.append({"event": "intel.theme.merged", "payload": {"id": t, "merged_into": new_ids[0], "reframe": rid}})
            if new_ids:
                counter = int(new_ids[-1].rsplit("-", 1)[1])
        written = [w["doc"]["id"] for w in writes]
        patch["applied"] = {"themes": written, "at": at}
        events[0]["payload"]["themes"] = written
    return {"reframe": {"path": f"intel/reframes/{rid}.yaml", "patch": patch}, "themes": writes, "counters": ({"theme": counter} if counter else {}), "events": events,
            "then": ["intel-themes assign", "intel-themes landscape"] if decision == "accept" else [],
            "offer_mandate": decision == "accept" and r.get("kind_of_change") == "add"}


# ── stance (spec §4) ─────────────────────────────────────────────────────────
def closes(f: Facility, ref) -> bool:
    """A gap's closes_with is `none`, or the id of a milestone or objective on file (M07, O03, or the full file stem)."""
    ref = str(ref or "").strip()
    if ref.lower() == "none":
        return True
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", ref):
        return False
    return any((f.root / d).is_dir() and (list((f.root / d).glob(f"{ref}.yaml")) or list((f.root / d).glob(f"{ref}-*.yaml"))) for d in ("milestones", "objectives"))


def current_stances(f: Facility):
    """{theme: [stances not superseded]} — one each when the record is sound; check() fails more."""
    gone = {s.get("supersedes") for s in f.stances.values() if s.get("supersedes")}
    out = defaultdict(list)
    for i, s in sorted(f.stances.items()):
        if i not in gone and (to_date(s.get("created")) or f.as_of) <= f.as_of:
            out[s.get("theme")].append(s)
    return out


def stance(f: Facility, draft: dict, sid=None):
    th = active(f)
    t = draft.get("theme")
    if t not in f.themes:
        raise ThemeError(f"{t} is not a theme")
    if t not in th:
        raise ThemeError(f"{t} is {f.themes[t].get('status')}; a stance is taken on an active theme")
    pos = draft.get("position")
    if pos not in POSITIONS:
        raise ThemeError(f"position {pos!r} is not one of {', '.join(POSITIONS)}")
    why = " ".join(str(draft.get("rationale") or "").split())
    if not why:
        raise ThemeError("a stance says why, in words a seller or a board member could repeat — ignore and undecided included")
    by = str(draft.get("decided_by") or "").strip()
    if not_a_person(by):
        raise ThemeError("a stance is a person's decision — name them in decided_by")
    dec = draft.get("decision")
    if pos != "undecided":
        if not DECISION_ID.match(str(dec or "")):
            raise ThemeError("a stance cites its decision record (decisions/YYYY-MM-DD-<slug>) — write the decision first")
        if not (f.root / "decisions" / f"{dec}.yaml").exists():
            raise ThemeError(f"decisions/{dec}.yaml is not on file — write the decision through project-state, then the stance")
    known = {o.get("id") for o in f.comp.get("offerings") or [] if isinstance(o, dict)}
    offers = list(dict.fromkeys(draft.get("offerings") or []))
    for o in offers:
        if o not in known:
            raise ThemeError(f"offering {o!r} is not declared in competitive.offerings")
    ev = list(dict.fromkeys(draft.get("evidence") or []))
    for i in ev:
        if i not in f.claims:
            raise ThemeError(f"evidence {i} is not a claim")
        if not f.current(f.claims[i], f.as_of):
            raise ThemeError(f"evidence {i} was superseded by {f.superseded_by.get(i)}; cite the current claim")
    closes = draft.get("closes_with")
    closes = str(closes).strip() if closes not in (None, "") else None
    if pos == "gap" and not closes:
        raise ThemeError("a gap names the milestone or objective that closes it, or says `none` — a gap we choose to live with")
    if pos != "gap" and closes:
        raise ThemeError(f"closes_with belongs to a gap, not to {pos}")
    if pos == "gap" and not globals()["closes"](f, closes):
        raise ThemeError(f"closes_with {closes!r} is not a milestone or objective on file — name one (M07, O03), or say `none`")
    prev = current_stances(f).get(t) or []
    if len(prev) > 1:
        raise ThemeError(f"{t} has {len(prev)} current stances ({', '.join(s['id'] for s in prev)}); fix the record first")
    if prev and prev[0].get("position") == pos and " ".join(str(prev[0].get("rationale") or "").split()) == why and prev[0].get("theme_version") == th[t].get("version"):
        raise ThemeError(f"{prev[0]['id']} already says this")
    sid = sid or next_id(f.stances, "INT-P", (f.state.get("counters") or {}).get("stance"))[0]
    return {"id": sid, "theme": t, "theme_version": int(th[t].get("version") or 1), "position": pos, "rationale": why, "offerings": offers, "evidence": ev, "closes_with": closes,
            "decision": dec if pos != "undecided" else None, "decided_by": by, "supersedes": prev[0]["id"] if prev else None, "created": f.as_of.isoformat()}


def stances(f: Facility):
    th = active(f)
    cur = current_stances(f)
    lv = levels_of(build(f)) if th else {}
    me = lv.get(f.self_id) or {}
    last = latest(f)
    out = []
    for t, theme in th.items():
        ss = cur.get(t) or []
        s = ss[0] if ss else None
        pos = (s or {}).get("position")
        mine = me.get(t)
        others = {e: v.get(t) for e, v in lv.items() if e != f.self_id}
        mism = []
        if pos == "differentiate":
            ahead = sorted(f.name(e) for e, v in others.items() if v == "leads")
            if ahead and mine != "leads":
                mism.append(f"we say differentiate; {', '.join(ahead)} lead{'s' if len(ahead) == 1 else ''} here and we are at {mine or 'blank'}")
        elif pos == "parity" and mine in ("absent", None):
            mism.append(f"we say parity; the claims about us show {'nothing filed' if mine is None else 'absent'} here")
        elif pos == "ignore":
            n = sorted(f.name(e) for e, v in others.items() if RANK[v] >= 2)
            if len(n) >= 3:
                mism.append(f"we say ignore; {len(n)} tracked players ship here ({', '.join(n)})")
        due = []
        if s:
            if int(theme.get("version") or 1) > int(s.get("theme_version") or 1):
                due.append(f"the theme has changed since (v{s.get('theme_version')} → v{theme.get('version')})")
            made = to_date(s.get("created"))
            for x in sorted(f.changes.values(), key=lambda x: x["id"]):
                when = to_date(x.get("detected_at"))
                if x.get("significance") == "material" and made and when and made < when <= f.as_of and any(t in ((last.get(c) or {}).get("themes") or []) for c in x.get("after") or []):
                    due.append(f"{x['id']}: a material {x.get('change_type')} change on {f.name(x.get('subject'))} since the stance")
            due += mism
        out.append({"theme": t, "name": theme.get("name"), "version": theme.get("version"), "our_level": mine,
                    "stance": ({k: s.get(k) for k in ("id", "position", "rationale", "decision", "decided_by", "created", "theme_version", "closes_with", "offerings", "evidence")} if s else None),
                    "missing": s is None or pos == "undecided", "mismatches": mism, "review_due": due})
    stranded = [{"stance": s["id"], "theme": t, "status": (f.themes.get(t) or {}).get("status"), "position": s.get("position"),
                 "successors": sorted(([(f.themes.get(t) or {}).get("merged_into")] if (f.themes.get(t) or {}).get("merged_into") else []) + [i for i, x in th.items() if x.get("parent") == t])}
                for t, ss in sorted(cur.items(), key=lambda kv: str(kv[0])) for s in ss if t not in th]
    return {"as_of": f.as_of.isoformat(), "themes": out, "stranded": stranded,
            "counts": {"active": len(th), "with_stance": sum(1 for x in out if not x["missing"]), "missing": sum(1 for x in out if x["missing"]),
                       "review_due": sum(1 for x in out if x["review_due"]), "stranded": len(stranded)}}


# ── the check (validator 24) ─────────────────────────────────────────────────
def check(f: Facility):
    problems = []
    for i, t in sorted(f.themes.items()):
        rel = t.get("_path") or i
        for k in REQUIRED:
            if t.get(k) in (None, "", []):
                problems.append(f"{rel}: {k} is required")
        if t.get("status") not in STATUSES:
            problems.append(f"{rel}: status {t.get('status')!r} is not one of {', '.join(STATUSES)}")
        v = t.get("version")
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            problems.append(f"{rel}: version must be a whole number from 1")
        else:
            hist = t.get("history") or []
            got = sorted(h.get("version") for h in hist if isinstance(h, dict) and isinstance(h.get("version"), int))
            if got != list(range(2, v + 1)):
                problems.append(f"{rel}: version {v} needs one history line per version from 2 — a theme changes only by a ruled reframe")
            for h in hist:
                ref = str(h.get("reframe") or "") if isinstance(h, dict) else ""
                rr = f.reframes.get(ref)
                if not re.fullmatch(r"INT-R-\d{3,}", ref):
                    problems.append(f"{rel}: a history line names no reframe (INT-R-NNN)")
                elif rr is None or rr.get("status") != "accepted" or i not in ((rr.get("applied") or {}).get("themes") or []):
                    problems.append(f"{rel}: history names {ref}, which is not an accepted proposal that changed this theme")
        if t.get("created_by") and (f.reframes.get(t["created_by"]) or {}).get("status") != "accepted":
            problems.append(f"{rel}: created_by {t['created_by']} is not an accepted proposal")
        for k in ("parent", "merged_into"):
            if t.get(k) and t[k] not in f.themes:
                problems.append(f"{rel}: {k} {t[k]} is not a theme")
        if t.get("status") == "merged" and not t.get("merged_into"):
            problems.append(f"{rel}: a merged theme names the theme it merged into")
    pending = Counter()
    for i, r in sorted(f.reframes.items()):
        rel = r.get("_path") or i
        for k in ("kind_of_change", "status", "after", "signal", "proposed_by", "created"):
            if r.get(k) in (None, ""):
                problems.append(f"{rel}: {k} is required")
        if r.get("kind_of_change") not in CHANGES:
            problems.append(f"{rel}: kind_of_change {r.get('kind_of_change')!r} is not one of {', '.join(CHANGES)}")
        if r.get("status") not in REFRAME_STATUSES:
            problems.append(f"{rel}: status {r.get('status')!r} is not one of {', '.join(REFRAME_STATUSES)}")
        for t in r.get("themes") or []:
            if t not in f.themes:
                problems.append(f"{rel}: {t} is not a theme")
        for c in r.get("evidence") or []:
            if c not in f.claims:
                problems.append(f"{rel}: evidence {c} is not a claim")
        rule = r.get("ruling") or {}
        if r.get("status") == "proposed":
            pending[(r.get("signal") or {}).get("key")] += 1
            if rule:
                problems.append(f"{rel}: carries a ruling but is still proposed")
        else:
            if not_a_person(rule.get("by")):
                problems.append(f"{rel}: {r.get('status')} with no person behind the ruling — only a person rules")
            if r.get("status") in ("rejected", "withdrawn") and not rule.get("reason"):
                problems.append(f"{rel}: {r.get('status')} with no reason")
        if r.get("status") == "accepted":
            for t in (r.get("applied") or {}).get("themes") or [None]:
                if t not in f.themes:
                    problems.append(f"{rel}: accepted, but the theme it wrote ({t}) is not on file")
    known_offers = {o.get("id") for o in f.comp.get("offerings") or [] if isinstance(o, dict)}
    for i, s in sorted(f.stances.items()):
        rel = s.get("_path") or i
        for k in ("theme", "theme_version", "position", "rationale", "decided_by", "created"):
            if s.get(k) in (None, ""):
                problems.append(f"{rel}: {k} is required")
        if s.get("position") not in POSITIONS:
            problems.append(f"{rel}: position {s.get('position')!r} is not one of {', '.join(POSITIONS)}")
        if s.get("theme") not in f.themes:
            problems.append(f"{rel}: {s.get('theme')} is not a theme")
        if not_a_person(s.get("decided_by")):
            problems.append(f"{rel}: no person behind the stance — a stance is a person's decision")
        if s.get("position") != "undecided" and not (DECISION_ID.match(str(s.get("decision") or "")) and (f.root / "decisions" / f"{s.get('decision')}.yaml").exists()):
            problems.append(f"{rel}: decision {s.get('decision')!r} is not a record under decisions/")
        if s.get("position") == "gap" and not s.get("closes_with"):
            problems.append(f"{rel}: a gap says what closes it, or `none`")
        elif s.get("position") == "gap" and not closes(f, s.get("closes_with")):
            problems.append(f"{rel}: closes_with {s.get('closes_with')!r} is not a milestone or objective on file")
        prev = s.get("supersedes")
        if prev and (prev not in f.stances or f.stances[prev].get("theme") != s.get("theme")):
            problems.append(f"{rel}: supersedes {prev}, which is not a stance on the same theme")
        for o in s.get("offerings") or []:
            if o not in known_offers:
                problems.append(f"{rel}: offering {o!r} is not declared in competitive.offerings")
        for c in s.get("evidence") or []:
            if c not in f.claims:
                problems.append(f"{rel}: evidence {c} is not a claim")
    for t, ss in sorted(current_stances(Facility(f.root, "9999-12-31")).items(), key=lambda kv: str(kv[0])):
        if len(ss) > 1:
            problems.append(f"intel/stances: {t} has {len(ss)} current stances ({', '.join(s['id'] for s in ss)}) — a new stance supersedes the old")
    for key, n in pending.items():
        if key and n > 1:
            problems.append(f"intel/reframes: {n} proposals wait on the same signal ({key})")
    refs = [(f"dimension {d.get('id')}", d.get("theme")) for d in f.comp.get("dimensions") or [] if isinstance(d, dict)]
    refs += [(f"map {m.get('id')} · component {c.get('id')}", c.get("theme")) for m in f.comp.get("maps") or [] if isinstance(m, dict) for c in m.get("components") or [] if isinstance(c, dict)]
    refs += [(f"offering {o.get('id')}", t) for o in f.comp.get("offerings") or [] if isinstance(o, dict) for t in o.get("themes") or []]
    for where, t in refs:
        if t and t not in f.themes:
            problems.append(f"manifest: {where} names {t}, which is not a theme")
    g = Facility(f.root, "9999-12-31")
    lines, bad = read_ledger(g)
    problems += bad
    for row in lines:
        where = f"{LEDGER}:{row['_n']}"
        if row.get("claim") not in f.claims:
            problems.append(f"{where}: {row.get('claim')} is not a claim")
        if to_date(row.get("at")) is None:
            problems.append(f"{where}: no date (at)")
        names = row.get("themes")
        if not isinstance(names, list):
            problems.append(f"{where}: themes must be a list (empty for an orphan)")
            continue
        for t in names:
            if t not in f.themes:
                problems.append(f"{where}: {t} is not a theme")
                continue
            ver = (row.get("versions") or {}).get(t)
            if not isinstance(ver, int) or ver < 1 or ver > int(f.themes[t].get("version") or 0):
                problems.append(f"{where}: {t} recorded at version {ver!r}; the theme is at {f.themes[t].get('version')}")
            if not CRITERION.match(str((row.get("basis") or {}).get(t) or "")):
                problems.append(f"{where}: no basis for {t} — a line names the inclusion criterion that admitted the claim")
        if not names and not row.get("note"):
            problems.append(f"{where}: an orphan line carries a note")
    p = f.root / LANDSCAPE
    if p.exists():
        text = p.read_text(encoding="utf-8")
        fm, _ = split_front(text)
        if fm.get("kind") != "landscape":
            problems.append(f"{LANDSCAPE}: not a landscape (kind {fm.get('kind')!r})")
        else:
            on = to_date(fm.get("generated_at")) or f.as_of
            h = Facility(f.root, on.isoformat())
            if fm.get("catalogue") == catalogue(h):
                built = build(h, None)
                if levels_of(fm) != levels_of(built):
                    problems.append(f"{LANDSCAPE}: the levels are not what the claims and the ledger give as of {on}")
                if any(set((c.get("claims") or [])) - set(f.claims) for r in fm.get("rows") or [] for c in (r.get("cells") or {}).values()):
                    problems.append(f"{LANDSCAPE}: a cell cites a claim that does not exist")
            rec = (f.state.get("projections") or {}).get(LANDSCAPE) or {}
            want = rec.get("sha256") if isinstance(rec, dict) else rec
            if want and sha256(text) != want:
                problems.append(f"{LANDSCAPE}: fork — the file was edited after generation; regenerate it")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("facility")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "orphans", "check"):
        p = sub.add_parser(name); p.add_argument("--json", action="store_true"); p.add_argument("--as-of")
    p = sub.add_parser("assign"); p.add_argument("draft"); p.add_argument("--at"); p.add_argument("--by", default="intel-themes"); p.add_argument("--as-of")
    p = sub.add_parser("landscape"); p.add_argument("--generated-at"); p.add_argument("--as-of")
    p = sub.add_parser("reframe"); p.add_argument("--json", action="store_true"); p.add_argument("--as-of")
    p = sub.add_parser("propose"); p.add_argument("draft"); p.add_argument("--id"); p.add_argument("--by", default="intel-themes"); p.add_argument("--as-of")
    p = sub.add_parser("stance"); p.add_argument("draft"); p.add_argument("--id"); p.add_argument("--as-of")
    p = sub.add_parser("stances"); p.add_argument("--json", action="store_true"); p.add_argument("--as-of")
    p = sub.add_parser("apply"); p.add_argument("id"); p.add_argument("decision"); p.add_argument("--by", required=True); p.add_argument("--reason"); p.add_argument("--at"); p.add_argument("--as-of")
    a = ap.parse_args(argv)
    f = Facility(a.facility, getattr(a, "as_of", None))
    try:
        if a.cmd == "plan":
            out = plan(f)
            if a.json:
                print(json.dumps(out, indent=2, default=str))
            else:
                c = out["counts"]
                print(f"{len(out['themes'])} active theme(s) · {c['filed']} filed · {c['orphan']} orphan · {c['unassigned']} never read · {c['outdated']} to re-read")
                for t in out["to_read"]:
                    print(f"  {t['id']} · {t['subject_name']} · {t['category']} · {t['why']}" + (f" · try {', '.join(t['candidates'])}" if t["candidates"] else ""))
            return 0
        if a.cmd == "assign":
            for line in assign(f, json.loads(Path(a.draft).read_text(encoding="utf-8")), a.at, a.by):
                print(json.dumps(line, ensure_ascii=False))
            return 0
        if a.cmd == "orphans":
            out = orphans(f)
            if a.json:
                print(json.dumps(out, indent=2, default=str))
            else:
                c = out["counts"]
                print(f"{c['orphans']} orphan(s) of {c['filed'] + c['orphans']} read" + (f" ({round(out['share'] * 100)}%, alert at {round(out['alert_at'] * 100)}%)" if out["share"] is not None else "")
                      + f" · {c['unassigned']} never read · {c['outdated']} to re-read")
                for cl in out["clusters"]:
                    print(f"  cluster · {cl['category']}: {', '.join(cl['claims'])} across {', '.join(cl['entity_names'])}" + ("" if cl["meets_min"] else " (below min_claims)"))
            return 0
        if a.cmd == "landscape":
            sys.stdout.write(landscape(f, a.generated_at))
            return 0
        if a.cmd == "reframe":
            out = signals(f)
            if a.json:
                print(json.dumps(out, indent=2, default=str))
            else:
                print(f"{len(out['signals'])} signal(s), {len(out['open'])} open · {len(out['pending'])} proposal(s) waiting for a ruling" + (f" · {out['to_read']} claim(s) not yet read — assign first" if out["to_read"] else ""))
                for x in out["signals"]:
                    print(f"  {x['state']:7} {x['key']} → {x['suggests']}: {x['detail']}" + (f" ({x['proposal']})" if x["proposal"] else ""))
            return 0
        if a.cmd == "propose":
            sys.stdout.write(yaml.safe_dump(propose(f, json.loads(Path(a.draft).read_text(encoding="utf-8")), a.id, a.by), sort_keys=False, allow_unicode=True, width=1000))
            return 0
        if a.cmd == "stance":
            sys.stdout.write(yaml.safe_dump(stance(f, json.loads(Path(a.draft).read_text(encoding="utf-8")), a.id), sort_keys=False, allow_unicode=True, width=1000))
            return 0
        if a.cmd == "stances":
            out = stances(f)
            if a.json:
                print(json.dumps(out, indent=2, default=str))
            else:
                c = out["counts"]
                print(f"{c['with_stance']} of {c['active']} theme(s) have a stance · {c['missing']} missing · {c['review_due']} due a review · {c['stranded']} on a theme that is no longer active")
                for x in out["themes"]:
                    print(f"  {x['theme']} {x['name']}: " + (f"{x['stance']['position']} ({x['stance']['id']})" if x["stance"] else "no stance") + f" · we are at {x['our_level'] or 'blank'}"
                          + "".join(f"\n      review: {d}" for d in x["review_due"]))
            return 0
        if a.cmd == "apply":
            print(json.dumps(apply(f, a.id, a.decision, a.by, a.reason, a.at), indent=2, default=str, ensure_ascii=False))
            return 0
    except ThemeError as e:
        print(f"themes: refused — {e}", file=sys.stderr)
        return 1
    problems = check(f)
    if a.json:
        print(json.dumps({"themes": len(f.themes), "problems": problems}, indent=2))
    else:
        print(f"{len(f.themes)} theme(s) checked, {len(problems)} problem(s)")
        for p in problems:
            print(f"  {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
