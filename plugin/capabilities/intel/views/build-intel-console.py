#!/usr/bin/env python3
"""build-intel-console — the four Intel screens, one question each (docs/INTEL-CI-SPEC.md §18).

    python3 build-intel-console.py <facility-dir> --tab now|market|players|evidence [--out FILE] [--as-of YYYY-MM-DD]
                                                 [--json FILE] [--days 30]

    now       What changed, what it does to us, and what needs a person. At most six cards, each a sentence, a small
              picture and one or two things to do. Says so when nothing moved.
    market    The map as the one picture of the field, with our stance on each component, where that stance is under
              pressure, open forecasts and what is forming at the edge; then how we compare, as a colour grid in
              which a blank is visibly a blank.
    players   A card per player: what they say they are, the last thing they did, how fresh our picture of them is.
    evidence  Everything about our own filing — what is behind, contested, unknown, stale, unread — each line with the
              one thing that fixes it.

Every number and every sentence here is computed from the claims, the changes and the projections on file; nothing is
authored. A button carries the words to say to Claude (data-ask), a file to open (data-open) or a tab to go to
(data-tab): the Console wires them; the standalone page shows the words as the button's title. Reads only.
Writes ONE file (default <facility>/intel/reports/<tab>.html). --json gives the same as data with the rendered HTML,
for the Console (view_capability intel-now | intel-market | intel-players | intel-evidence).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from intel_lib import Facility, split_front, to_date, yload  # noqa: E402
import monitor  # noqa: E402
import predict  # noqa: E402
import themes  # noqa: E402
import wardley  # noqa: E402

TABS = ["now", "market", "players", "evidence"]
WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"]
PRIORITY = {"P0": "WATCH CLOSELY", "P1": "TRACKING"}
QUIET_DAYS = 30   # a player we have recorded nothing from in this long has gone quiet
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def ident(s) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "-", "" if s is None else str(s))


def num(n: int) -> str:
    return WORDS[n] if 0 <= n < len(WORDS) else str(n)


def day(d) -> str:
    d = to_date(d)
    return f"{d.day} {MONTHS[d.month - 1]}" if d else "?"


def plain(s) -> str:
    """A line from a projection without its citations and inference marks."""
    s = re.sub(r"\[(?:INT-[A-Z]-\d+|MAP:[a-z0-9-]+)[^\]]*\]", "", str(s or ""))
    s = re.sub(r"\*\((?:inferred|hypothesis)[^)]*\)\*|<!--.*?-->|\*\*|(?<!\w)\*(?!\s)|(?<!\s)\*(?!\w)", "", s)
    return " ".join(s.split()).strip(" ·-—")


def sentence(s, n=140) -> str:
    s = " ".join(str(s or "").split())
    m = re.match(r"(.+?[.!?])(\s|$)", s)
    s = m.group(1) if m and len(m.group(1)) >= 24 else s
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def clause(s, n=96) -> str:
    """The first clause of a claim, for a headline: up to a semicolon, a dash or the sentence's end."""
    s = " ".join(str(s or "").split())
    head = re.split(r"\s*;\s+|\s+[—–]\s+", s, 1)[0]
    head = head if len(head) >= 24 else s
    head = sentence(head, n).rstrip(".")
    return head + ("" if head.endswith(("…", "?", "!")) else ".")


def btn(label, ask=None, open_=None, tab=None, kind="") -> str:
    attrs = (f' data-ask="{esc(ask)}" title="{esc("Ask Claude: " + ask)}"' if ask else "") + (f' data-open="{esc(open_)}" data-title="{esc(label)}"' if open_ else "") + (f' data-tab="{esc(tab)}"' if tab else "")
    return f'<button type="button" class="ix-btn{(" " + kind) if kind else ""}"{attrs}>{esc(label)}</button>'


class Model:
    def __init__(self, f: Facility, days=30):
        self.f, self.days = f, days
        self.th = themes.active(f)
        self.sr = themes.stances(f) if self.th else {"themes": [], "stranded": [], "counts": {"active": 0, "with_stance": 0, "missing": 0, "review_due": 0, "stranded": 0}}
        self.built = themes.build(f) if self.th else None
        self.lv = themes.levels_of(self.built) if self.built else {}
        self.tname = {i: t.get("name") for i, t in f.themes.items()}
        self.proposals = [r for _, r in sorted(f.reframes.items()) if r.get("status") == "proposed"]
        self.pp = predict.plan(f)
        self.signals = f._dir("signals")
        self.cards = self._battlecards()
        self.matrix = self._matrix()
        self.changes = sorted((x for x in f.changes.values() if to_date(x.get("detected_at")) and to_date(x["detected_at"]) <= f.as_of), key=lambda x: (str(x.get("detected_at")), x["id"]), reverse=True)
        self.project = ((f.manifest.get("project") or {}).get("name")) or f.root.parent.name

    def name(self, e):
        return "us" if e == self.f.self_id else self.f.name(e)

    def _battlecards(self):
        out = {}
        for p in sorted((self.f.root / "intel" / "battlecards").glob("*.md")):
            fm, body = split_front(p.read_text(encoding="utf-8"))
            sid, gen = fm.get("subject"), to_date(fm.get("generated_at"))
            behind = sum(1 for c in self.f.current_claims(sid) if c.get("material") and gen and (to_date(c.get("created")) or gen) > gen)
            rec = {"path": f"intel/battlecards/{p.name}", "subject": sid, "generated": gen, "behind": behind, "body": body}
            if sid not in out or (gen and out[sid]["generated"] and gen > out[sid]["generated"]):
                out[sid] = rec
        return out

    def _matrix(self):
        best = None
        for p in sorted((self.f.root / "intel" / "matrices").glob("*.md")):
            fm, _ = split_front(p.read_text(encoding="utf-8"))
            if fm.get("kind") == "matrix" and (best is None or (not fm.get("audience") and best[1].get("audience")) or str(fm.get("generated_at")) > str(best[1].get("generated_at"))):
                best = (f"intel/matrices/{p.name}", fm)
        return best

    def newest(self, e):
        """The most recent day a player said or did something we recorded: the source date of a claim, or a signal.
        A claim that only records that we looked and found nothing does not count."""
        ds = [self.f.claim_date(c) for c in self.f.claims.values() if self.f.subject(c) == e and c.get("epistemic_status") != "unknown"] + [to_date(s.get("date")) for s in self.signals.values() if e in (s.get("entities_referenced") or [])]
        ds = [d for d in ds if d and d <= self.f.as_of]
        return max(ds) if ds else None


# ── Now ──────────────────────────────────────────────────────────────────────
def tab_now(m: Model):
    f = m.f
    since = f.as_of - dt.timedelta(days=m.days)
    cards, strips, refreshed = [], [], set()
    recent = [x for x in m.changes if to_date(x["detected_at"]) >= since]
    shown = [x for x in recent if x.get("significance") == "material"][:3]
    for x in shown:
        a = f.claims.get((x.get("after") or [None])[0]) or {}
        b = f.claims.get((x.get("before") or [None])[0]) or {}
        e = x.get("subject")
        last = themes.latest(f)
        touched = sorted({t for c in x.get("after") or [] for t in (last.get(c) or {}).get("themes") or [] if t in m.th})
        lines = [sentence(x.get("recommended_action"), 220)] if x.get("recommended_action") else []
        for t in touched:
            st = next((s for s in m.sr["themes"] if s["theme"] == t), None)
            lines.append(f"It lands in {m.tname.get(t)}, where " + (f"our stance is {st['stance']['position']}." if st and st["stance"] else "we have taken no stance."))
        card = m.cards.get(e)
        buttons = []
        if card and card["behind"] and e not in refreshed:
            refreshed.add(e)
            buttons.append(btn("Refresh the battlecard", ask=f"Regenerate the battlecard for {f.name(e)} in {m.project}."))
        if a.get("_path"):
            buttons.append(btn("Show the evidence", open_=a["_path"], kind="ghost"))
        vis = (f'<div class="ix-ba"><div class="was"><span>before</span>{esc(sentence(b.get("statement"), 120))}</div><div class="arr" aria-hidden="true">↓</div><div class="is"><span>now</span>{esc(sentence(a.get("statement"), 120))}</div></div>'
               if b.get("statement") and a.get("statement") else "")
        cards.append({"kind": "change", "tag": str(x.get("change_type") or "change").upper(), "tone": "terra", "meta": f"{f.name(e)} · {day(x['detected_at'])}",
                      "head": clause(a.get("statement") or f"{f.name(e)}: a {x.get('change_type')} change"), "vis": vis, "forus": lines, "buttons": buttons, "id": x["id"]})
    for s in m.sr["themes"]:
        if not s["review_due"]:
            continue
        pos = s["stance"]["position"]
        mis = s["mismatches"][0].split("; ", 1)[-1] if s["mismatches"] else None
        lead = sorted(f.name(e) for e, v in m.lv.items() if e != f.self_id and v.get(s["theme"]) == "leads")
        ladder = "".join(f'<div class="ix-rung"><span>{esc(lv.upper())}</span>' + ("".join(f'<b class="who{" me" if e == f.self_id else ""}">{esc(m.name(e).capitalize() if e == f.self_id else m.name(e))}</b>' for e, v in m.lv.items() if v.get(s["theme"]) == lv) or "<i>nobody</i>") + "</div>"
                         for lv in ("leads", "ships", "signals"))
        cards.append({"kind": "stance", "tag": "OUR STANCE", "tone": "red", "meta": s["name"],
                      "head": (f"We say we differentiate on {s['name'].lower()}. {lead[0]} is the one being chosen." if mis and pos == "differentiate" and lead
                               else f"Our stance on {s['name'].lower()} is {pos}, and {mis}." if mis else f"Our stance on {s['name'].lower()} ({pos}) is due a review."),
                      "vis": f'<div class="ix-ladder">{ladder}</div>', "forus": [d[0].upper() + d[1:] + "." for d in s["review_due"] if not mis or d != s["mismatches"][0]][:2],
                      "buttons": [btn("Review the stance", ask=f"Review our stance on {s['name']} ({s['theme']}) for {m.project}."), btn("See it on the map", tab="market", kind="ghost")], "id": s["stance"]["id"]})
    for r in m.proposals:
        after = ((r.get("after") or {}).get("themes") or [{}])
        kind = r.get("kind_of_change")
        n = len(r.get("evidence") or [])
        ents = len({f.subject(f.claims[c]) for c in r.get("evidence") or [] if c in f.claims})
        dots = "".join(f'<i class="{"" if i < 6 else "more"}"></i>' for i in range(min(n, 6)))
        head = (f"{after[0].get('name')} keeps coming up, and our themes have no place for it." if kind == "add" else
                f"Proposed: {kind} {', '.join(m.tname.get(t, t) for t in r.get('themes') or [])}.")
        obj = [f"{o.get('kind').replace('-', ' ').capitalize()}: {o.get('detail')}." for o in r.get("objections") or []][:2]
        cards.append({"kind": "proposal", "tag": "FORMING" if kind == "add" else "THEMES", "tone": "blue", "meta": f"{ents} player(s) · {n} claim(s)", "head": head,
                      "vis": f'<div class="ix-form"><div class="ring">{dots}</div><p>{esc(sentence(r.get("rationale"), 180))}</p></div>', "forus": obj,
                      "buttons": [btn("Add the theme" if kind == "add" else "Accept", ask=f"Accept theme proposal {r['id']} for {m.project}."),
                                  btn("Not a theme" if kind == "add" else "Reject", ask=f"Reject theme proposal {r['id']} for {m.project}, because …", kind="ghost")], "id": r["id"]})
    missing = [s for s in m.sr["themes"] if s["missing"]]
    if missing:
        cards.append({"kind": "missing", "tag": "OUR STANCE", "tone": "grey", "meta": f"{len(missing)} of {len(m.sr['themes'])} themes",
                      "head": f"We have taken no stance on {', '.join(s['name'].lower() for s in missing[:3])}.", "vis": "",
                      "forus": ["Until we do, nothing can say whether a move there helps or hurts us."],
                      "buttons": [btn("Take a stance", ask=f"Take our stance on {missing[0]['name']} ({missing[0]['theme']}) for {m.project}.")], "id": "stance-missing"})
    for x in m.pp["awaiting_confirmation"]:
        strips.append({"p": x["probability"], "eyebrow": f"A forecast we made on {day(x['created'])}", "text": f"“{x['statement']}” It looks like it {x['proposed']}.",
                       "buttons": [btn(f"Confirm it {x['proposed']}", ask=f"Confirm forecast {x['id']} as {x['proposed']} for {m.project}.", kind="good")]
                       + ([btn("Show the claim", open_=f.claims[x["claim"]]["_path"], kind="ghost")] if x.get("claim") in f.claims else []), "id": x["id"]})
    for x in m.pp["overdue"]:
        strips.append({"p": x["probability"], "eyebrow": f"A forecast past its date ({day(x['due'])})", "text": f"“{x['statement']}” Nobody has said how it turned out.",
                       "buttons": [btn("Check it", ask=f"Resolve forecast {x['id']} for {m.project}.")], "id": x["id"]})
    changed, need = len(shown), sum(1 for c in cards if c["kind"] != "change") + len(strips)
    extra = max(0, len(cards) - 6)
    cards = cards[:6]
    if not changed and not need:
        head = "Nothing moved, and nothing needs you."
    else:
        head = (f"{num(changed)} thing{'s' if changed != 1 else ''} changed. " if changed else "Nothing changed. ") + (f"{num(need)} need{'' if need != 1 else 's'} you." if need else "Nothing needs you.")
    quiet = []
    for e in f.in_scope():
        d = m.newest(e)
        if d and (f.as_of - d).days > QUIET_DAYS:
            quiet.append(f"{f.name(e)}, nothing new in {(f.as_of - d).days} days")
    open_fc = [p for p in predict.made(f) if p.get("outcome") == "open" and not (p.get("resolved") or {}).get("proposed")]
    hidden = len(recent) - len(shown)
    foot = ([f"<span><b>Quiet:</b> {esc('; '.join(quiet[:2]))}</span>"] if quiet else []) \
        + ([f"<span><b>Still open:</b> {num(len(open_fc)).lower()} forecast{'s' if len(open_fc) != 1 else ''}, next due {esc(day(min(str(p.get('due')) for p in open_fc)))}</span>"] if open_fc else []) \
        + ([f"<span><b>Not shown:</b> {hidden} smaller change{'s' if hidden != 1 else ''} from the last {m.days} days</span>"] if hidden else []) \
        + ([f"<span><b>And:</b> {extra} more waiting</span>"] if extra else [])

    def card(c):
        return (f'<article class="ix-card"><div class="ix-tag"><b class="t-{c["tone"]}">{esc(c["tag"])}</b><span>{esc(c["meta"])}</span></div><h2>{esc(c["head"])}</h2>{c["vis"]}'
                + "".join(f"<p>{esc(x)}</p>" for x in c["forus"]) + f'<div class="ix-acts">{"".join(c["buttons"])}</div></article>')
    body = (f'<h1 class="ix-h1">{esc(head)}</h1><p class="ix-lede">What moved in the last {m.days} days, what it does to us, and what you can do about it. Evidence is one click away.</p>'
            + (f'<div class="ix-cards">{"".join(card(c) for c in cards)}</div>' if cards else "")
            + "".join(f'<div class="ix-strip"><div class="p">{esc(s["p"])}</div><div class="t"><div class="ix-eyebrow">{esc(s["eyebrow"])}</div><div class="s">{esc(s["text"])}</div></div><div class="ix-acts">{"".join(s["buttons"])}</div></div>' for s in strips)
            + (f'<div class="ix-foot">{"".join(foot)}</div>' if foot else ""))
    return {"headline": head, "counts": {"changed": changed, "need_you": need, "cards": len(cards), "strips": len(strips)},
            "cards": [{k: c[k] for k in ("kind", "id", "tag", "meta", "head")} for c in cards], "html": body}


# ── Market ───────────────────────────────────────────────────────────────────
def tab_market(m: Model):
    f = m.f
    parts, maps_out = [], []
    stance = {s["theme"]: s for s in m.sr["themes"]}
    forming = []
    if m.th:
        names = {(r.get("signal") or {}).get("key"): ((r.get("after") or {}).get("themes") or [{}])[0].get("name") for r in m.proposals}
        for cl in themes.orphans(f)["clusters"]:
            forming.append({"label": f"{names.get('orphan-cluster:' + str(cl['category'])) or str(cl['category']).capitalize()}?", "detail": f"forming · {len(cl['claims'])} claims, {len(cl['entities'])} players"})
    for mp in sorted((f.root / "intel" / "maps").glob("*.md")):
        fm, body = split_front(mp.read_text(encoding="utf-8"))
        if fm.get("kind") != "map":
            continue
        slug = ident(fm.get("slug") or mp.stem)
        declared = next((x for x in f.comp.get("maps") or [] if isinstance(x, dict) and x.get("id") == fm.get("slug")), {}) or {}
        ctheme = {c.get("id"): c.get("theme") for c in declared.get("components") or [] if isinstance(c, dict) and c.get("theme") in m.th}
        ov, said = {}, []
        for cid, t in ctheme.items():
            s = stance.get(t) or {}
            leaders = sorted(m.name(e) for e, v in m.lv.items() if e != f.self_id and v.get(t) == "leads")
            press = bool(s.get("mismatches"))
            fcs = [f"{p.get('probability')} · {sentence(p.get('statement'), 46)}" for p in predict.made(f) if p.get("outcome") == "open" and p.get("theme") == t]
            ov[cid] = {"stance": (s.get("stance") or {}).get("position"), "pressure": (f"{leaders[0]} leads here" if press and leaders else "under pressure" if press else None), "forecasts": fcs}
            said.append((0 if press else 1, cid, t, s, leaders))
        svg = wardley.svg(fm, overlays={"components": ov, "forming": forming})
        toggles = "".join(f'<input type="checkbox" id="{slug}-{k}" checked><label for="{slug}-{k}">{esc(l)}</label>' for k, l in (("stance", "Our stance"), ("pressure", "Under pressure"), ("forecasts", "Forecasts"), ("forming", "Forming")))
        css = "".join(f'.ix-map#{slug}:has(#{slug}-{k}:not(:checked)) {sel}{{display:none}}' for k, sel in (("stance", ".wm-stance"), ("pressure", ":is(.wm-pressure,.wm-pressure-t)"), ("forecasts", ".wm-forecast"), ("forming", ".wm-forming")))
        cname = {c["id"]: c.get("name") or c["id"] for c in fm.get("components") or []}
        panels = []
        for _, cid, t, s, leaders in sorted(said, key=lambda x: (x[0], str(x[1])))[:3]:
            st = s.get("stance")
            rows = "".join(f'<div><span>{esc(m.name(e).capitalize() if e == f.self_id else m.name(e))}</span><b class="l-{ident(v.get(t))}">{esc(themes.LEVEL_LABEL.get(v.get(t)))}</b></div>' for e, v in m.lv.items() if v.get(t))
            head = (f"We chose to {st['position']} here, and {leaders[0] if leaders else 'someone else'} is the one being chosen." if s.get("mismatches") and st and st["position"] == "differentiate"
                    else f"Our stance here is {st['position']}." if st else "We have taken no stance here.")
            acts = btn("Review the stance" if st else "Take a stance", ask=f"{'Review' if st else 'Take'} our stance on {m.tname.get(t)} ({t}) for {m.project}.")
            lead_e = next((e for e, v in m.lv.items() if e != f.self_id and v.get(t) == "leads"), None)
            if lead_e in m.cards:
                acts += btn(f"Open {f.name(lead_e)}'s battlecard", open_=m.cards[lead_e]["path"], kind="ghost")
            panels.append(f'<article class="ix-card"><div class="ix-eyebrow">{esc(cname.get(cid, cid))} · {esc(m.tname.get(t))}</div><h2>{esc(head)}</h2><div class="ix-rows">{rows}</div>'
                          + (f'<p>Stance taken {esc(day(st["created"]))}.</p>' if st else "") + f'<div class="ix-acts">{acts}</div></article>')
        if not ctheme:
            panels.append('<article class="ix-card hint"><div class="ix-eyebrow">Not linked yet</div><h2>The map does not know our stance yet.</h2><p>Name a theme on each component and the map shows where we chose to compete, and where that choice is under pressure.</p>'
                          '<div class="ix-acts">' + btn("Link the map to our themes", ask="Link the components of the " + str(fm.get("slug")) + " map to our themes for " + m.project + ".") + "</div></article>")
        notes, sec = {}, None
        for line in body.splitlines():
            if line.startswith("## "):
                sec = line[3:].strip()
            elif line.startswith("- ") and sec and "non-material" not in line:
                notes.setdefault(sec, []).append(plain(re.sub(r"\[MAP:([a-z0-9-]+)\]", lambda mm: cname.get(mm.group(1), mm.group(1)), line[2:])))
        ncards = "".join(f'<article class="ix-card note"><div class="ix-eyebrow">{esc(label)}</div>' + "".join(f"<p>{esc(x)}</p>" for x in notes[key][:2]) + "</article>"
                         for key, label in (("Where to build", "Build"), ("Where to buy or use", "Buy or use"), ("What is moving and what it does to us", "Moving")) if notes.get(key))
        hyp = sum(1 for p in fm.get("placements") or [] if p.get("epistemic_status") == "hypothesis")
        parts.append(f'<section class="ix-map" id="{slug}"><style>{css}</style><h1 class="ix-h1">{esc(fm.get("need"))}</h1>'
                     f'<p class="ix-lede">For {esc(re.sub(r"^(An?) ", lambda mm: mm.group(1).lower() + " ", str(fm.get("user") or "the buyer")))}. One picture of the field: what it is made of, where we chose to compete, and where that choice is under pressure.'
                     + (f" {num(hyp)} of {len(fm.get('placements') or [])} placements are still a guess." if hyp else "") + "</p>"
                     f'<div class="ix-toggles"><span class="ix-eyebrow">Show</span>{toggles}</div><div class="ix-mapbox">{svg}</div>'
                     f'<div class="ix-cards">{"".join(panels)}</div>' + (f'<div class="ix-cards three">{ncards}</div>' if ncards else "")
                     + f'<div class="ix-acts">{btn("Open the map file", open_=f"intel/maps/{mp.name}", kind="ghost")}</div></section>')
        maps_out.append({"slug": slug, "path": f"intel/maps/{mp.name}", "linked": len(ctheme), "pressure": sum(1 for o in ov.values() if o["pressure"]), "forming": len(forming)})
    if not maps_out:
        parts.append('<h1 class="ix-h1">No picture of the market yet.</h1><p class="ix-lede">A map places each part of the market from new to commodity, so you can see where to compete.</p>'
                     f'<div class="ix-acts">{btn("Draw the market map", ask=f"Draw a market map for {m.project} around <the customer need>.")}</div>')
    grid = None
    if m.matrix:
        path, fm = m.matrix
        dims = [d for d in fm.get("dimensions") or [] if d.get("scored")]
        cell = {(c["subject"], c["dimension"]): c for c in fm.get("cells") or []}
        subs = fm.get("subjects") or []
        blanks = {s["id"]: sum(1 for d in dims if (cell.get((s["id"], d["id"])) or {}).get("state", "no-claim") == "no-claim") for s in subs}

        def gcell(s, d):
            c = cell.get((s["id"], d["id"])) or {"state": "no-claim"}
            tip = esc(f"{s['name']} · {d['label']}: {c.get('value') or 'no claim'}")
            if c["state"] == "no-claim":
                return f'<div class="g blank" title="{tip}"></div>'
            if c["state"] == "unknown":
                return f'<div class="g unk" title="{tip}">not stated</div>'
            if c["state"] == "contested" or c.get("score") is None:
                return f'<div class="g unk" title="{tip}">{"contested" if c["state"] == "contested" else "—"}</div>'
            sc = c["score"]
            return f'<div class="g s{min(5, max(1, int(round(float(sc)))))}" title="{tip}">{"~" if c.get("provisional") else ""}{esc(int(sc) if float(sc) == int(sc) else sc)}' + ('<em>stale</em>' if c.get("stale") else "") + "</div>"
        rows = "".join(f'<div class="gn">{"Us" if s.get("self") else esc(s["name"])}</div>' + "".join(gcell(s, d) for d in dims) for s in subs)
        known = sorted(subs, key=lambda s: blanks[s["id"]])
        nm = lambda s: "ourselves" if s.get("self") else s["name"]  # noqa: E731
        me = next((s for s in subs if s.get("self")), None)
        line = (f"We know {nm(known[0])} best and {nm(known[-1])} least. " if len(known) > 1 and blanks[known[0]["id"]] != blanks[known[-1]["id"]] else "") + "A blank is not a zero: nobody has looked."
        act = (btn(f"Fill our {num(blanks[me['id']]).lower()} blank{'s' if blanks[me['id']] != 1 else ''}", ask=f"Research what we can evidence about our own product for the comparison in {m.project}: " + ", ".join(d["label"] for d in dims if (cell.get((me["id"], d["id"])) or {}).get("state", "no-claim") == "no-claim") + ".")
               if me and blanks[me["id"]] else btn(f"Research {known[-1]['name']}", ask=f"Research {known[-1]['name']} for {m.project}.") if known and blanks[known[-1]["id"]] else "")
        parts.append(f'<section class="ix-panel"><div class="ix-ph"><div><h2>How we compare</h2><p>{esc(line)}</p></div><div class="ix-acts">{act}</div></div>'
                     f'<div class="ix-gridwrap"><div class="ix-grid" style="grid-template-columns:150px repeat({len(dims)},minmax(0,1fr))"><div></div>' + "".join(f'<div class="gh">{esc(d["label"])}</div>' for d in dims) + rows + "</div></div>"
                     f'<div class="ix-legend"><span>Score out of 5, from the buyer\'s side</span><span>~ means inferred</span><span>Dashed means no claim</span><span>Hover a cell for what the claim says</span></div>'
                     f'<div class="ix-acts">{btn("Open the comparison file", open_=path, kind="ghost")}</div></section>')
        grid = {"path": path, "blanks": blanks, "dimensions": [d["id"] for d in dims]}
    return {"maps": maps_out, "grid": grid, "html": "".join(parts)}


# ── Players ──────────────────────────────────────────────────────────────────
def tab_players(m: Model):
    f = m.f
    order = sorted(f.in_scope(), key=lambda e: (str(f.entities[e].get("priority") or "P9"), e))
    order += sorted((e for e, d in f.entities.items() if d.get("type") in ("partner", "adjacent") and e not in order and f.current_claims(e)), key=lambda e: (str(f.entities[e].get("priority") or "P9"), e))
    months = []
    y, mo = f.as_of.year, f.as_of.month
    for _ in range(6):
        months.append((y, mo))
        y, mo = (y, mo - 1) if mo > 1 else (y - 1, 12)
    months.reverse()
    since = f.as_of - dt.timedelta(days=m.days)
    cells_stale = {(r["entity"], t): c["stale"] for r in (m.built or {}).get("rows", []) for t, c in r["cells"].items()}
    cards, moving, quiet, out = [], 0, 0, []
    for i, e in enumerate(order):
        ent = f.entities[e]
        cur = f.current_claims(e)
        fr = Counter("unknown" if c.get("epistemic_status") == "unknown" else f.freshness(c) for c in cur)
        pos = next((c for c in sorted(cur, key=lambda c: str(c.get("created")), reverse=True) if c.get("category") in ("positioning", "messaging") and c.get("epistemic_status") != "unknown"), None)
        ch = next((x for x in m.changes if x.get("subject") == e and x.get("significance") != "noise"), None)
        newest = m.newest(e)
        idle = (f.as_of - newest).days if newest else None
        is_moving = bool(ch and to_date(ch["detected_at"]) >= since)
        is_quiet = idle is None or idle > QUIET_DAYS
        moving += is_moving
        quiet += (is_quiet and not is_moving)
        act = Counter((d.year, d.month) for d in (to_date(c.get("created")) for c in f.claims.values() if f.subject(c) == e) if d)
        top = max([act.get(k, 0) for k in months] + [1])
        bars = "".join(f'<i class="{"hot" if act.get(k, 0) == top and act.get(k, 0) > 1 else "" if act.get(k, 0) else "nil"}" style="height:{max(4, round(44 * act.get(k, 0) / top))}px" title="{MONTHS[k[1] - 1]}: {act.get(k, 0)} claim(s)"></i>' for k in months)
        fresh_bar = "".join(f'<i class="f-{k}" style="flex:{fr[k]}"></i>' for k in ("fresh", "aging", "stale", "unknown") if fr.get(k))
        fresh_txt = f"{len(cur)} claim{'s' if len(cur) != 1 else ''}: " + ", ".join(f"{fr[k]} {'that says we looked and found nothing' if k == 'unknown' else k}" for k in ("fresh", "aging", "stale", "unknown") if fr.get(k)) if cur else "no claims on file"
        plays = "".join(f'<span class="l-{ident(lv)}">{esc(themes.LEVEL_LABEL.get(lv))} {esc(str(m.tname.get(t)).lower())}{", stale" if cells_stale.get((e, t)) else ""}</span>' for t, lv in (m.lv.get(e) or {}).items() if lv)
        card = m.cards.get(e)
        acts = []
        if not fr.get("fresh") and cur:
            acts.append(btn("Refresh what we know", ask=f"Refresh what we know about {f.name(e)} for {m.project}."))
        if card:
            acts.append(btn("Before a call", open_=card["path"], kind="" if fr.get("fresh") else "ghost"))
            if card["behind"]:
                acts.append(btn(f"Card is {card['behind']} claim{'s' if card['behind'] != 1 else ''} behind. Refresh", ask=f"Regenerate the battlecard for {f.name(e)} in {m.project}.", kind="warn"))
        elif fr.get("fresh"):
            acts.append(btn("Write a battlecard", ask=f"Write a battlecard for {f.name(e)} in {m.project}."))
        if fr.get("fresh"):
            acts.append(btn("Forecast their next move", ask=f"Make a forecast about what {f.name(e)} does next, for {m.project}.", kind="ghost"))
        after = f.claims.get((ch.get("after") or [None])[0]) if ch else None
        move = (f'<div class="ix-move hot"><b>Last move, {esc(day(ch["detected_at"]))}:</b> {esc(clause((after or {}).get("statement") or ch.get("change_type"), 110))}</div>' if is_moving
                else f'<div class="ix-move"><b>Last move:</b> ' + (f"none seen in {idle} days." if idle is not None else "nothing on file.") + "</div>")
        cards.append(f'<article class="ix-card player{" first" if i == 0 else ""}"><div class="ix-pt"><h2>{esc(f.name(e))}</h2><span class="pr{" p0" if ent.get("priority") == "P0" else ""}">{esc(PRIORITY.get(ent.get("priority"), "NOTED"))}</span></div>'
                     + (f'<p class="say">“{esc(sentence(pos["statement"], 150))}”</p>' if pos else '<p class="say none">We have no line from them on what they are.</p>') + move
                     + f'<div class="ix-spark" role="img" aria-label="Claims logged per month over six months">{bars}</div><div class="ix-fresh"><div class="bar" role="img" aria-label="{esc(fresh_txt)}">{fresh_bar}</div><span>{esc(fresh_txt)}</span></div>'
                     + (f'<div class="ix-plays">{plays}</div>' if plays else "") + f'<div class="ix-acts">{"".join(acts)}</div></article>')
        out.append({"entity": e, "name": f.name(e), "moving": is_moving, "quiet": is_quiet, "idle_days": idle, "claims": len(cur), "fresh": fr.get("fresh", 0), "card_behind": (card or {}).get("behind")})
    cdir = f.root / "research" / "candidates"
    cands = [c for c in (yload(p) for p in sorted(cdir.glob("RES-L-*.yaml"))) if isinstance(c, dict) and not c.get("became") and c.get("status") in ("scored", "shortlisted")] if cdir.is_dir() else []
    if cands:
        cands.sort(key=lambda c: -(c.get("total") or 0))
        short = next((c for c in cands if c.get("status") == "shortlisted"), None)
        cards.append('<article class="ix-card hint"><div class="ix-eyebrow">From discovery</div><h2>' + esc(f"{num(len(cands))} candidate{'s' if len(cands) != 1 else ''} the search has scored wait{'s' if len(cands) == 1 else ''} here.") + "</h2>"
                     + "".join(f'<div class="ix-cand"><span>{esc(c.get("name"))}</span><b>{esc(c.get("total"))}</b><em>{esc(c.get("status"))}</em></div>' for c in cands[:3])
                     + '<p>Adding one to the watch list is your call.</p><div class="ix-acts">'
                     + (btn(f"Add {short.get('name')}", ask=f"Promote research candidate {short.get('id')} to intel for {m.project}.") if short else "") + btn("See the longlist", ask=f"Show me the research longlist for {m.project}.", kind="ghost") + "</div></article>")
    head = ("We are not tracking anyone yet." if not order else
            (f"{num(moving)} {'is' if moving == 1 else 'are'} moving. " if moving else "Nobody moved this month. ") + (f"{num(quiet)} {'has' if quiet == 1 else 'have'} gone quiet." if quiet else ""))
    detail = ""
    if order:
        e = order[0]
        tl = "".join(f'<li><b>{esc(day(x["detected_at"]))}</b> {esc(clause((f.claims.get((x.get("after") or [None])[0]) or {}).get("statement") or ("A " + str(x.get("change_type")) + " change"), 120))}</li>' for x in [x for x in m.changes if x.get("subject") == e][:4])
        card = m.cards.get(e)
        boxes = ""
        if card:
            sec, got = None, {}
            for line in card["body"].splitlines():
                if line.startswith("## "):
                    sec = line[3:].strip().lower()
                elif sec in ("when they win", "when we win") and line.startswith("- "):
                    got.setdefault(sec, plain(line[2:]))
                elif sec == "avoid saying" and line.startswith("|") and not re.match(r"\|\s*(Line|-)", line):
                    cells = [c.strip() for c in line.strip("|").split("|")]
                    got.setdefault(sec, f"{plain(cells[0]).strip(chr(34))}: {plain(cells[1]) if len(cells) > 1 else ''}")
            boxes = "".join(f'<div class="ix-box {cls}"><span>{esc(label)}</span>{esc(got[key])}</div>' for key, label, cls in (("when they win", "THEY WIN WHEN", "bad"), ("when we win", "WE WIN WHEN", "good"), ("avoid saying", "DO NOT SAY", "")) if got.get(key))
        if tl or boxes:
            detail = (f'<section class="ix-panel split">' + (f'<div><div class="ix-eyebrow">{esc(f.name(e))} · what they did</div><ol class="ix-tl">{tl}</ol></div>' if tl else "")
                      + (f'<div class="wide"><div class="ix-eyebrow">{esc(f.name(e))} · before a call</div><div class="ix-boxes">{boxes}</div><div class="ix-acts">{btn("Open the full card", open_=card["path"])}</div></div>' if boxes else "") + "</section>")
    body = (f'<h1 class="ix-h1">{esc(head.strip())}</h1><p class="ix-lede">A card per player: what they say they are, the last thing they did, and how fresh our picture of them is.</p>'
            + (f'<div class="ix-cards">{"".join(cards)}</div>' if cards else f'<div class="ix-acts">{btn("Add a competitor", ask=f"Research <competitor> for {m.project}.")}</div>') + detail)
    return {"headline": head.strip(), "players": out, "candidates": len(cands), "html": body}


# ── Evidence ─────────────────────────────────────────────────────────────────
def tab_evidence(m: Model):
    f = m.f
    rows = []
    for e, c in m.cards.items():
        if c["behind"]:
            rows.append(("red", f"{f.name(e)}'s battlecard is {num(c['behind']).lower()} claim{'s' if c['behind'] != 1 else ''} behind.", "A seller reading it today is working from an older picture.",
                         btn("Regenerate", ask=f"Regenerate the battlecard for {f.name(e)} in {m.project}."), ""))
    for a, b in f.open_conflicts():
        ca, cb = f.claims[a], f.claims[b]
        rows.append(("red", f"Two sources disagree about {f.name(f.subject(ca))} ({ca.get('category')}).", f"{sentence(ca.get('statement'), 110)} / {sentence(cb.get('statement'), 110)}",
                     btn("Settle it", ask=f"Resolve the conflict between {a} and {b} for {m.project}."), ""))
    cur = [c for c in f.claims.values() if f.current(c, f.as_of) and (to_date(c.get("created")) or f.as_of) <= f.as_of]
    for c in cur:
        if c.get("epistemic_status") == "unknown" and c.get("material") and (f.entities.get(f.subject(c)) or {}).get("priority") == "P0":
            rows.append(("amber", f"We do not know something that matters about {f.name(f.subject(c))}.", sentence(c.get("statement"), 150),
                         btn("Research it", ask=f"Research this open unknown for {m.project}: {sentence(c.get('statement'), 120)}"), ""))
    stale = [c for c in cur if c.get("material") and c.get("epistemic_status") != "unknown" and f.freshness(c) == "stale"]
    if stale:
        who = "; ".join(dict.fromkeys(f"{f.name(f.subject(c))} · {c.get('category')}" for c in stale))
        rows.append(("amber", f"{num(len(stale))} claim{'s' if len(stale) != 1 else ''} that matter{'s' if len(stale) == 1 else ''} {'has' if len(stale) == 1 else 'have'} gone stale.", who[:180],
                     btn("Refresh" if len(stale) == 1 else "Refresh them", ask=f"Refresh the stale material claims for {m.project}."), ""))
    mp = monitor.plan(f)
    srcs = [s for s in (f.watch.get("sources") or []) if isinstance(s, dict) and s.get("status", "active") == "active"]
    if mp.get("overdue"):
        od = [d for d in mp["due"] if d["id"] in mp["overdue"]]
        segs = "".join(f'<i class="{"bad" if s.get("id") in mp["overdue"] else ""}"></i>' for s in srcs)
        rows.append(("amber", f"{num(len(od))} watched page{'s' if len(od) != 1 else ''} {'has' if len(od) == 1 else 'have'} never been read.", "; ".join(f"{n}: {k} page{'s' if k != 1 else ''}" for n, k in Counter(d["name"] for d in od).most_common()),
                     btn("Read it now" if len(od) == 1 else "Read them now", ask=f"Run the intel monitor for {m.project}."), f'<div class="ix-segs" role="img" aria-label="{len(srcs)} watched sources, {len(od)} never read">{segs}</div>'))
    elif mp.get("due"):
        rows.append(("grey", f"{num(len(mp['due']))} watched page{'s' if len(mp['due']) != 1 else ''} {'is' if len(mp['due']) == 1 else 'are'} due a read.", "", btn("Run the monitor", ask=f"Run the intel monitor for {m.project}."), ""))
    if m.th:
        tp = themes.plan(f)["counts"]
        n = tp["unassigned"] + tp["outdated"]
        if n:
            rows.append(("grey", f"{num(n)} claim{'s' if n != 1 else ''} {'has' if n == 1 else 'have'} not been filed under a theme.", "The map cannot show what has not been filed.",
                         btn("File them", ask=f"File the new claims under our themes for {m.project}."), ""))
    if m.pp["unwatched"]:
        n = len(m.pp["unwatched"])
        rows.append(("grey", f"{num(n)} forecast{'s' if n != 1 else ''} rest{'s' if n == 1 else ''} on a page nothing is watching.", "; ".join(x["watch"] for x in m.pp["unwatched"])[:180],
                     btn("Watch it", ask=f"Add the forecasts' pages to the intel watch list for {m.project}."), ""))
    fr = Counter("unknown" if c.get("epistemic_status") == "unknown" else f.freshness(c) for c in cur)
    known = len(cur) - fr.get("unknown", 0)
    red = sum(1 for r in rows if r[0] == "red")
    head = ("The picture holds. Nothing to fix." if not rows else
            ("The picture has holes. " if red >= 3 else "The picture mostly holds. ") + f"{num(len(rows))} fix{'es' if len(rows) != 1 else ''} would make it solid.")
    bar = "".join(f'<i class="f-{k}" style="flex:{fr[k]}"></i>' for k in ("fresh", "aging", "stale") if fr.get(k))
    lines = "".join(f'<div class="ix-row"><i class="dot {sev}"></i><div class="t"><b>{esc(title)}</b>{extra}' + (f"<span>{esc(sub)}</span>" if sub else "") + f'</div><div class="ix-acts">{b}</div></div>' for sev, title, sub, b, extra in rows)
    cov = ""
    if m.matrix:
        tot = ((m.matrix[1].get("totals") or {}).get("all") or {}).get("rows") or []
        subs = {s["id"]: s for s in m.matrix[1].get("subjects") or []}
        cov = ('<article class="ix-card"><div class="ix-eyebrow">How much of each player is evidenced</div>'
               + "".join(f'<div class="ix-cov"><span>{"Us" if (subs.get(r["subject"]) or {}).get("self") else esc((subs.get(r["subject"]) or {}).get("name") or r["subject"])}</span><div><i class="{"ok" if (r.get("coverage") or 0) >= 0.6 else "mid" if (r.get("coverage") or 0) >= 0.3 else "low"}" style="width:{max(2, round(100 * (r.get("coverage") or 0)))}%"></i></div><b>{round(100 * (r.get("coverage") or 0))}%</b></div>' for r in tot)
               + "<p>Share of what a buyer weighs that we can back with a claim.</p></article>")
    ask = ('<article class="ix-card"><div class="ix-eyebrow">Looking for a claim?</div><label for="ix-q">Ask what we know</label><div class="ix-ask"><input id="ix-q" type="text" placeholder="What does our main competitor charge?">'
           f'<button type="button" class="ix-btn" data-ask-input="ix-q" data-ask-prefix="{esc("Ask intel for " + m.project + ": ")}">Ask</button></div><p>Answers come from the claims, with their sources, or say we do not know.</p></article>')
    body = (f'<div class="ix-top"><div><h1 class="ix-h1">{esc(head)}</h1><p class="ix-lede">Everything about our own filing lives here, out of the way of the market. Each line has the one thing that fixes it.</p></div>'
            + (f'<div class="ix-fresh big"><div class="bar" role="img" aria-label="{fr.get("fresh", 0)} of {known} claims are fresh">{bar}</div><span><b>{fr.get("fresh", 0)} of {known}</b> claims are fresh</span></div>' if known else "") + "</div>"
            + (f'<section class="ix-list">{lines}</section>' if lines else "") + f'<div class="ix-cards">{cov}{ask}</div>')
    return {"headline": head, "fixes": [{"severity": r[0], "title": r[1]} for r in rows], "claims": {"current": len(cur), "fresh": fr.get("fresh", 0), "aging": fr.get("aging", 0), "stale": fr.get("stale", 0), "unknown": fr.get("unknown", 0)}, "html": body}


BUILD = {"now": tab_now, "market": tab_market, "players": tab_players, "evidence": tab_evidence}

CSS = """
.ix-root{--ground:#F3EFE6;--card:#FFFFFF;--ink:#1D232B;--muted:#5C6570;--rule:#DAD6CC;--soft:#F7F5F0;--chip:#E8E2D6;--terra:#B4532A;--terra-bg:#F6E3D9;--terra-ink:#8A3A19;--red:#A8281F;--red-bg:#F4DADA;--red-ink:#8C1F18;
--blue:#2F5D8C;--blue-bg:#E0E8F1;--blue-ink:#23486F;--green:#1F6B4A;--amber:#C28A1B;--amber-ink:#6B4600;--grey:#8E99A6;--btn:#1D232B;--btn-ink:#FFFFFF;
--display:"Archivo","Avenir Next Condensed","Helvetica Neue",Arial,sans-serif;--body:"Public Sans",-apple-system,"Segoe UI",Roboto,sans-serif;--mono:"IBM Plex Mono",ui-monospace,Menlo,Consolas,monospace;
color:var(--ink);font:16px/1.45 var(--body);min-width:0;max-width:100%;display:flex;flex-direction:column;gap:22px}
@media (prefers-color-scheme:dark){.ix-root{--ground:#11161C;--card:#181F28;--ink:#E4E8EE;--muted:#9AA3AF;--rule:#2C3542;--soft:#1D2530;--chip:#26303C;--terra:#E08A5E;--terra-bg:#3A261C;--terra-ink:#F0B090;--red:#F28B82;--red-bg:#3A1F1D;--red-ink:#F7B1AB;
--blue:#8DB2E0;--blue-bg:#1C2B3D;--blue-ink:#B6CFEE;--green:#6CCB98;--amber:#E3B55A;--amber-ink:#EFCF8E;--grey:#6F7B89;--btn:#E4E8EE;--btn-ink:#11161C}}
.ix-root *{box-sizing:border-box}.ix-root p{margin:0}
.ix-h1{margin:0;font:700 clamp(28px,4vw,42px)/1.1 var(--display);letter-spacing:-.01em;max-width:24ch}.ix-lede{color:var(--muted);font-size:17px;max-width:64ch;margin-top:8px!important}
.ix-eyebrow{font:500 12px/1.3 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.ix-cards{display:flex;flex-wrap:wrap;gap:18px;align-items:stretch}.ix-card{flex:1 1 300px;min-width:0;background:var(--card);border:1px solid var(--rule);border-radius:14px;padding:20px;display:flex;flex-direction:column;gap:14px}
.ix-card h2{margin:0;font:600 22px/1.2 var(--display)}.ix-card.hint{border:2px dashed var(--rule);background:transparent}.ix-card.note{gap:8px;padding:16px}.ix-card.note p{font-size:14.5px}.ix-card label{font-weight:600}
.ix-tag{display:flex;gap:8px;align-items:center;font:500 12px var(--mono);color:var(--muted);flex-wrap:wrap}.ix-tag b{padding:4px 8px;border-radius:6px;font-weight:600}
.t-terra{background:var(--terra-bg);color:var(--terra-ink)}.t-red{background:var(--red-bg);color:var(--red-ink)}.t-blue{background:var(--blue-bg);color:var(--blue-ink)}.t-grey{background:var(--chip);color:var(--ink)}
.ix-acts{margin-top:auto;display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.ix-btn{min-height:44px;padding:0 18px;border-radius:10px;border:1px solid var(--btn);background:var(--btn);color:var(--btn-ink);font:600 15px var(--body);cursor:pointer;text-align:left}
.ix-btn.ghost{background:var(--card);color:var(--ink);border-color:var(--rule);font-weight:500}.ix-btn.good{background:var(--green);border-color:var(--green);color:#fff}.ix-btn.warn{background:var(--card);color:var(--red-ink);border-color:var(--red)}
.ix-btn:focus-visible{outline:3px solid var(--blue);outline-offset:2px}.ix-btn.copied::after{content:" · copied";font-weight:400}
.ix-said{font:400 13.5px/1.4 var(--body);color:var(--muted);border-left:3px solid var(--rule);padding:2px 0 2px 10px;flex-basis:100%}.ix-said q{color:var(--ink)}
.ix-ba{background:var(--soft);border-radius:10px;padding:12px 14px;display:flex;flex-direction:column;gap:6px;font-size:14px}.ix-ba span{display:block;font:600 10.5px var(--mono);text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.ix-ba .was{color:var(--muted);text-decoration:line-through;text-decoration-color:var(--grey)}.ix-ba .was span{text-decoration:none}.ix-ba .arr{color:var(--muted);line-height:1}.ix-ba .is{font-weight:600}
.ix-ladder{background:var(--soft);border-radius:10px;padding:12px 14px;display:flex;flex-direction:column;gap:6px;font-size:14px}.ix-rung{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.ix-rung span{width:62px;font:500 11.5px var(--mono);color:var(--muted)}
.ix-rung .who{border:1px solid var(--grey);padding:3px 10px;border-radius:999px;font-weight:600}.ix-rung:first-child .who{background:var(--green);border-color:var(--green);color:#fff}.ix-rung .who.me{background:var(--blue);border-color:var(--blue);color:#fff}.ix-rung i{color:var(--muted)}
.ix-form{background:var(--soft);border-radius:10px;padding:12px 14px;display:flex;gap:14px;align-items:center;font-size:14px}.ix-form .ring{width:72px;height:72px;flex:none;border:2px dashed var(--blue);border-radius:50%;display:flex;flex-wrap:wrap;gap:4px;align-items:center;justify-content:center;align-content:center;padding:12px}
.ix-form .ring i{width:11px;height:11px;border-radius:50%;background:var(--blue)}
.ix-strip{display:flex;flex-wrap:wrap;gap:16px;align-items:center;background:var(--card);border:1px solid var(--rule);border-radius:14px;padding:16px 20px}.ix-strip .p{width:52px;height:52px;border-radius:50%;background:var(--btn);color:var(--btn-ink);display:flex;align-items:center;justify-content:center;font:600 16px var(--mono);flex:none}
.ix-strip .t{flex:1 1 340px;min-width:0}.ix-strip .s{font-size:17px;font-weight:600}.ix-strip .ix-acts{margin:0}
.ix-foot{display:flex;flex-wrap:wrap;gap:8px 28px;color:var(--muted);font-size:14px;border-top:1px solid var(--rule);padding-top:14px}.ix-foot b{color:var(--ink)}
.ix-map{display:flex;flex-direction:column;gap:16px}.ix-toggles{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.ix-toggles input{position:absolute;opacity:0;pointer-events:none}
.ix-toggles label{min-height:40px;display:inline-flex;align-items:center;padding:0 14px;border-radius:999px;border:1px solid var(--rule);background:var(--card);font:500 14px var(--body);cursor:pointer}
.ix-toggles input:checked+label{background:var(--btn);color:var(--btn-ink);border-color:var(--btn)}.ix-toggles input:focus-visible+label{outline:3px solid var(--blue);outline-offset:2px}
.ix-mapbox{background:var(--card);border:1px solid var(--rule);border-radius:14px;padding:12px;overflow-x:auto}.ix-mapbox .wm{width:100%;min-width:700px;height:auto;display:block;font-family:var(--body)}
.ix-root .wm-band0{fill:var(--card)}.ix-root .wm-band1{fill:var(--soft)}.ix-root .wm-stage{fill:var(--muted);font:600 11px var(--mono);letter-spacing:.05em}.ix-root .wm-axis{stroke:var(--muted);stroke-width:1.2}.ix-root .wm-ax{fill:var(--muted);font:500 10.5px var(--mono)}
.ix-root .wm-arrowhead{fill:var(--muted)}.ix-root .wm-anchor circle{fill:var(--ink)}.ix-root .wm-anchor-t{fill:var(--ink);font:700 13px var(--display)}.ix-root .wm-need{fill:var(--muted);font:italic 12px var(--body)}.ix-root .wm-link{stroke:var(--rule);stroke-width:1.4}
.ix-root .wm-dot{fill:var(--blue);stroke:var(--card);stroke-width:2}.ix-root .wm-hypothesis .wm-dot{fill:var(--card);stroke:var(--amber);stroke-width:2.4;stroke-dasharray:3 2}.ix-root .wm-label{fill:var(--ink);font:600 13px var(--body);paint-order:stroke;stroke:var(--card);stroke-width:4px;stroke-linejoin:round}.ix-root .wm-hatch{stroke:var(--red);stroke-width:2}.ix-root .wm-leader{stroke:var(--mid,#888);stroke-width:.8;stroke-dasharray:2 2}
.ix-root .wm-moving{stroke:var(--terra);stroke-width:2;stroke-dasharray:5 3}.ix-root .wm-moved{stroke:var(--muted);stroke-width:1.5;stroke-dasharray:2 3}.ix-root .wm-ghost{fill:none;stroke:var(--muted);stroke-dasharray:2 2}
.ix-root .wm-pressure{fill:none;stroke:var(--red);stroke-width:3}.ix-root .wm-pressure-t{fill:var(--red-ink);font:600 11.5px var(--body)}.ix-root .wm-stance{fill:var(--muted);font:600 10.5px var(--mono);letter-spacing:.04em}.ix-root .wm-s-differentiate{fill:var(--green)}.ix-root .wm-s-gap{fill:var(--red-ink)}
.ix-root .wm-forecast{fill:var(--ink);font:500 11px var(--mono)}.ix-root .wm-forming circle{fill:none;stroke:var(--blue);stroke-width:2;stroke-dasharray:4 3}.ix-root .wm-forming-t{fill:var(--blue-ink);font:600 13px var(--body)}.ix-root .wm-forming-d{fill:var(--muted);font:500 11px var(--body)}
.ix-rows{display:flex;flex-direction:column;font-size:15px}.ix-rows div{display:flex;justify-content:space-between;gap:12px;padding:7px 0;border-bottom:1px solid var(--rule)}.ix-rows div:last-child{border:0}
.l-leads{color:var(--green)}.l-ships{color:var(--blue)}.l-signals{color:var(--amber-ink)}.l-absent{color:var(--muted)}
.ix-panel{background:var(--card);border:1px solid var(--rule);border-radius:14px;padding:22px;display:flex;flex-direction:column;gap:16px}.ix-panel h2{margin:0;font:600 22px var(--display)}.ix-panel p{color:var(--muted);font-size:15px}
.ix-panel.split{flex-direction:row;flex-wrap:wrap;gap:28px}.ix-panel.split>div{flex:1 1 280px;min-width:0;display:flex;flex-direction:column;gap:12px}.ix-panel.split>.wide{flex:2 1 400px}
.ix-ph{display:flex;flex-wrap:wrap;gap:12px;justify-content:space-between;align-items:flex-end}.ix-ph .ix-acts{margin:0}
.ix-gridwrap{overflow-x:auto}.ix-grid{display:grid;gap:6px;min-width:640px;align-items:center;font-size:13px}.ix-grid .gh{text-align:center;color:var(--muted);font-weight:600}.ix-grid .gn{font-weight:600;font-size:15px}
.ix-grid .g{height:46px;border-radius:8px;display:flex;align-items:center;justify-content:center;gap:6px;font:600 16px var(--mono)}.ix-grid .blank{border:2px dashed var(--rule)}.ix-grid .unk{background:var(--chip);font:600 12px var(--mono)}
.ix-grid .s5,.ix-grid .s4{background:var(--green);color:#fff}.ix-grid .s3{background:color-mix(in srgb,var(--green) 38%,var(--card))}.ix-grid .s2,.ix-grid .s1{background:var(--terra-bg);color:var(--terra-ink)}.ix-grid em{font:600 10px var(--mono);font-style:normal;color:var(--red-ink)}
.ix-legend{display:flex;flex-wrap:wrap;gap:6px 20px;color:var(--muted);font-size:13px}
.ix-pt{display:flex;justify-content:space-between;align-items:center;gap:10px}.ix-card.player h2{font:700 24px var(--display)}.ix-card.first{border:2px solid var(--ink)}.pr{font:600 11px var(--mono);padding:4px 8px;border-radius:5px;background:var(--chip);white-space:nowrap}.pr.p0{background:var(--btn);color:var(--btn-ink)}
.say{font-size:17px}.say.none{color:var(--muted)}.ix-move{background:var(--soft);border-radius:10px;padding:11px 14px;font-size:15px}.ix-move.hot{background:var(--terra-bg)}
.ix-spark{display:flex;align-items:flex-end;gap:4px;height:44px}.ix-spark i{flex:1;background:var(--grey);border-radius:3px;opacity:.55}.ix-spark i.hot{background:var(--terra);opacity:1}.ix-spark i.nil{opacity:.2}
.ix-fresh{display:flex;flex-direction:column;gap:6px;font-size:13px;color:var(--muted)}.ix-fresh .bar{display:flex;height:10px;border-radius:5px;overflow:hidden;background:var(--chip)}.ix-fresh.big{flex:0 1 300px;min-width:220px;font-size:14px}.ix-fresh.big .bar{height:14px;border-radius:7px}.ix-fresh b{color:var(--ink)}
.f-fresh{background:var(--green)}.f-aging{background:var(--amber)}.f-stale{background:var(--red)}.f-unknown{background:var(--grey)}
.ix-plays{display:flex;flex-wrap:wrap;gap:6px;font-size:13px}.ix-plays span{border:1px solid currentColor;padding:3px 10px;border-radius:999px;font-weight:600}
.ix-cand{display:flex;gap:10px;align-items:baseline;border-bottom:1px solid var(--rule);padding-bottom:6px}.ix-cand span{flex:1}.ix-cand b{font:600 14px var(--mono)}.ix-cand em{font:500 11px var(--mono);font-style:normal;color:var(--muted)}
.ix-tl{list-style:none;margin:0;padding:0 0 0 18px;border-left:2px solid var(--rule);display:flex;flex-direction:column;gap:12px}.ix-tl li{position:relative}.ix-tl li::before{content:"";position:absolute;left:-25px;top:6px;width:12px;height:12px;border-radius:50%;background:var(--grey)}.ix-tl li:first-child::before{background:var(--terra)}
.ix-boxes{display:flex;flex-wrap:wrap;gap:12px}.ix-box{flex:1 1 190px;min-width:0;background:var(--soft);border-radius:10px;padding:12px 14px;font-size:15px}.ix-box span{display:block;font:600 11.5px var(--mono);color:var(--muted);margin-bottom:5px}.ix-box.bad span{color:var(--red-ink)}.ix-box.good span{color:var(--green)}
.ix-top{display:flex;flex-wrap:wrap;gap:24px;align-items:flex-end;justify-content:space-between}.ix-top>div:first-child{flex:1 1 400px;min-width:0}
.ix-list{background:var(--card);border:1px solid var(--rule);border-radius:14px;overflow:hidden}.ix-row{display:flex;flex-wrap:wrap;gap:14px;align-items:center;padding:16px 20px;border-bottom:1px solid var(--rule)}.ix-row:last-child{border:0}
.ix-row .dot{width:14px;height:14px;border-radius:50%;flex:none;background:var(--grey)}.ix-row .dot.red{background:var(--red)}.ix-row .dot.amber{background:var(--amber)}.ix-row .t{flex:1 1 360px;min-width:0;display:flex;flex-direction:column;gap:3px}
.ix-row .t b{font-size:17px}.ix-row .t span{color:var(--muted);font-size:14px;overflow-wrap:anywhere}.ix-row .ix-acts{margin:0}.ix-segs{display:flex;gap:5px;margin:4px 0}.ix-segs i{width:28px;height:8px;border-radius:4px;background:var(--green)}.ix-segs i.bad{background:none;border:2px dashed var(--red)}
.ix-cov{display:flex;align-items:center;gap:12px;font-size:15px}.ix-cov span{width:96px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ix-cov div{flex:1;height:12px;background:var(--chip);border-radius:6px;overflow:hidden}.ix-cov i{display:block;height:12px}
.ix-cov i.ok{background:var(--green)}.ix-cov i.mid{background:var(--amber)}.ix-cov i.low{background:var(--red)}.ix-cov b{font:600 13px var(--mono);width:40px;text-align:right}
.ix-ask{display:flex;gap:8px;flex-wrap:wrap}.ix-ask input{flex:1 1 200px;min-height:44px;padding:0 14px;border-radius:10px;border:1px solid var(--rule);font:400 15px var(--body);color:var(--ink);background:var(--card)}
.ix-card p{font-size:15px}.ix-card>p:not(.say){color:var(--ink)}
"""

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — Intel · {tab}</title><style>body{{margin:0;background:#F3EFE6}}@media (prefers-color-scheme:dark){{body{{background:#11161C}}}}.wrap{{max-width:1180px;margin:0 auto;padding:28px 16px 56px}}
.ix-nav{{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:22px}}.ix-nav a{{padding:10px 18px;border-radius:999px;text-decoration:none;color:inherit;font:500 14px system-ui;border:1px solid #DAD6CC}}.ix-nav a[aria-current]{{background:#1D232B;color:#fff;border-color:#1D232B}}{css}</style></head>
<body><div class="wrap"><nav class="ix-nav" aria-label="Intel screens">{nav}</nav><div class="ix-root">{body}</div></div></body></html>
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("facility"); ap.add_argument("--tab", choices=TABS, default="now"); ap.add_argument("--out"); ap.add_argument("--as-of"); ap.add_argument("--json"); ap.add_argument("--days", type=int, default=30)
    a = ap.parse_args(argv)
    f = Facility(a.facility, a.as_of)
    m = Model(f, a.days)
    data = BUILD[a.tab](m)
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps({"generator": "capabilities/intel/views/build-intel-console.py", "tab": a.tab, "as_of": f.as_of.isoformat(), "project": m.project, "css": CSS, **data}, indent=2, default=str))
    out = Path(a.out) if a.out else f.root / "intel" / "reports" / f"{a.tab}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    nav = "".join('<a href="' + t + '.html"' + (' aria-current="page"' if t == a.tab else "") + ">" + t.capitalize() + "</a>" for t in TABS)
    out.write_text(PAGE.format(title=esc(m.project), tab=a.tab.capitalize(), css=CSS, nav=nav, body=data["html"]), encoding="utf-8")
    print(f"intel-{a.tab} → {out}\n  as of {f.as_of}" + (f" · {data['headline']}" if data.get("headline") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
