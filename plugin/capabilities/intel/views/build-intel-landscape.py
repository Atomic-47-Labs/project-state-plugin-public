#!/usr/bin/env python3
"""build-intel-landscape — the themes, who plays where, and the claims that fit no theme.

    python3 build-intel-landscape.py <facility-dir> [--out FILE] [--as-of YYYY-MM-DD] [--json FILE]

Reads intel/themes/ (the theme records, the ledger and the landscape projection intel-themes writes) and the
claims they cite. Writes ONE file (default <facility>/intel/reports/landscape.html) and nothing else: the themes
with their definitions and inclusion criteria, the player × theme grid with the level in every cell and the
claims behind it, what moved since the last landscape, and the orphans — the claims read against every theme
that fit none — with their clusters. The numbers come from scripts/themes.py, so the report, the skill and the
validator agree.
--json gives the same as data (with the rendered HTML). Declared in surfaces.yaml (`reports:`); no scripts, no
external resources.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from intel_lib import Facility, split_front, to_date  # noqa: E402
import themes  # noqa: E402
import predict  # noqa: E402


def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def ident(s) -> str:
    """A value used in a class name: letters, digits, _ and - only (escaping is not enough there)."""
    return re.sub(r"[^A-Za-z0-9_-]", "-", "" if s is None else str(s))


def chip(f: Facility, cid, on):
    c = f.claims.get(cid)
    fr = "unknown" if not c or c.get("epistemic_status") == "unknown" else f.freshness(c, on)
    tip = esc(f"{cid} · {f.name(f.subject(c)) if c else '?'} · {(c or {}).get('category')} · {(c or {}).get('epistemic_status')} · {fr}: {' '.join(str((c or {}).get('statement', '')).split())[:180]}")
    return f'<span class="lcite{" is-stale" if fr == "stale" else ""}" title="{tip}"><i class="dot d-{fr}"></i>{esc(str(cid).replace("INT-", ""))}</span>'


def render(f: Facility):
    th = themes.active(f)
    orph = themes.orphans(f)
    filed = {}
    for c, row in themes.sort_out(f)["filed"]:
        for t in row.get("themes") or []:
            filed[t] = filed.get(t, 0) + 1
    sr = themes.stances(f)
    stand = {x["theme"]: x for x in sr["themes"]}
    p = f.root / themes.LANDSCAPE
    fm = split_front(p.read_text(encoding="utf-8"))[0] if p.exists() else {}
    on = to_date(fm.get("generated_at")) or f.as_of
    h = fm.get("health") or {}
    cards = "".join(
        f'<article class="lth"><div class="eyebrow">{esc(i)} · v{esc(t.get("version"))} · {esc(filed.get(i, 0))} claim(s) filed</div><h3>{esc(t.get("name"))}</h3>'
        f'<p>{esc(" ".join(str(t.get("definition") or "").split()))}</p>'
        + '<ul class="linc">' + "".join(f"<li>{esc(x)}</li>" for x in t.get("includes") or []) + "</ul>"
        + ('<ul class="lexc">' + "".join(f"<li>{esc(x)}</li>" for x in t.get("excludes") or []) + "</ul>" if t.get("excludes") else "") + "</article>"
        for i, t in th.items())
    grid = ""
    if fm.get("kind") == "landscape":
        cols = fm.get("themes") or []
        head = "".join(f'<th>{esc(t.get("name"))}<span>{esc(t.get("id"))} · v{esc(t.get("version"))}</span></th>' for t in cols)
        body = []
        for r in fm.get("rows") or []:
            tds = []
            for t in cols:
                c = (r.get("cells") or {}).get(t.get("id"))
                if not c:
                    tds.append('<td class="lcell l-blank"><span class="lv">nobody looked</span></td>')
                    continue
                lv = c.get("level")
                tds.append(f'<td class="lcell l-{ident(lv)}{" is-stale" if c.get("stale") else ""}"><span class="lv">{esc(themes.LEVEL_LABEL.get(lv, lv))}</span>'
                           + ('<span class="lstale">stale</span>' if c.get("stale") else "") + f'<div class="lc">{" ".join(chip(f, i, on) for i in c.get("claims") or [])}</div></td>')
            body.append(f'<tr><th class="lp">{"<em>us</em> " if r.get("self") else ""}{esc(r.get("name"))}</th>{"".join(tds)}</tr>')
            if r.get("self"):
                sts = []
                for t in cols:
                    s = stand.get(t.get("id")) or {}
                    st = s.get("stance")
                    flag = '<span class="sdue">review due</span>' if s.get("review_due") else ""
                    sts.append(f'<td class="scell s-{ident(st["position"])}"><span class="sp">{esc(st["position"])}</span>{flag}<span class="sid">{esc(st["id"])} · {esc(st["created"])}</span></td>' if st
                               else '<td class="scell s-none"><span class="sp">no stance</span></td>')
                body.append(f'<tr class="srow"><th class="lp">our stance</th>{"".join(sts)}</tr>')
        names = {t.get("id"): t.get("name") for t in cols}
        lab = lambda v: esc(themes.LEVEL_LABEL.get(v, v).lower() if v else "blank")  # noqa: E731
        moves = "".join(f'<li><b>{esc(f.name(m.get("entity")))}</b> on <i>{esc(names.get(m.get("theme"), m.get("theme")))}</i>: {lab(m.get("from"))} → {lab(m.get("to"))} {" ".join(chip(f, i, on) for i in m.get("claims") or [])}</li>'
                        for m in fm.get("moves") or []) or "<li class=none>Nothing moved: this is the first landscape, or every player held its level.</li>"
        behind = fm.get("catalogue") != themes.catalogue(f)
        grid = (f'<section class="lsec"><header><h2>Who plays where</h2><p>generated {esc(on)} · every level is an inference from the claims filed under the theme'
                + (' · <b class="warn">the themes have changed since — regenerate</b>' if behind else "") + '</p></header>'
                f'<div class="ltbl"><table><thead><tr><th></th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'
                '<div class="llegend"><span class="l-leads">Leads · ships it and is chosen for it</span><span class="l-ships">Ships · a verified or reported product claim</span>'
                '<span class="l-signals">Signals · says so, or inferred</span><span class="l-absent">Absent · we looked, nothing found</span><span class="l-blank">Blank · nobody looked</span></div>'
                f'<h3>What moved since the last landscape</h3><ul class="lmoves">{moves}</ul></section>')
    elif th:
        grid = '<section class="lsec"><p class="none">No landscape yet. Run <b>intel-themes landscape</b>.</p></section>'
    c = orph["counts"]
    share = orph["share"]
    pct = round((share or 0) * 100)
    clusters = "".join(f'<li><b>{esc(cl["category"])}</b> · {len(cl["claims"])} claims across {esc(", ".join(cl["entity_names"]))} {" ".join(chip(f, i, f.as_of) for i in cl["claims"])}'
                       + ("" if cl["meets_min"] else ' <span class="none">(fewer than min_claims: a proposal carries thin-evidence)</span>') + "</li>" for cl in orph["clusters"])
    rows = "".join(f'<tr><td>{chip(f, o["id"], f.as_of)}</td><td>{esc(o["subject_name"])}</td><td>{esc(o["category"])}</td><td>{esc(o["statement"][:200])}</td><td class="lnote">{esc(o.get("note"))}</td></tr>' for o in orph["orphans"])
    orphans_html = ('<section class="lsec"><header><h2>Claims that fit no theme</h2><p>read against every active theme, admitted by none — the early sign that the themes no longer describe the field</p></header>'
                    f'<div class="lmeter{" is-alert" if orph["alert"] else ""}"><div class="lbar"><i style="width:{min(100, pct)}%"></i><b style="left:{min(100, round(orph["alert_at"] * 100))}%"></b></div>'
                    f'<span><b>{esc(c["orphans"])}</b> of {esc(c["filed"] + c["orphans"])} read ({pct}%) · alert at {round(orph["alert_at"] * 100)}%</span>'
                    f'<span>{esc(c["unassigned"])} never read · {esc(c["outdated"])} to re-read</span></div>'
                    + (f'<h3>Clusters</h3><ul class="lmoves">{clusters}</ul>' if clusters else "")
                    + (f'<div class="ltbl"><table class="lorph"><thead><tr><th>Claim</th><th>Player</th><th>Category</th><th>Statement</th><th>Why it fits nowhere</th></tr></thead><tbody>{rows}</tbody></table></div>' if rows
                       else '<p class="none">Every claim read sits in a theme.</p>') + "</section>") if th else ""
    def tdef(d):
        return (f'<div class="rdef"><b>{esc(d.get("name"))}</b><p>{esc(d.get("definition"))}</p><ul class="linc">' + "".join(f"<li>{esc(x)}</li>" for x in d.get("includes") or []) + "</ul>"
                + ('<ul class="lexc">' + "".join(f"<li>{esc(x)}</li>" for x in d.get("excludes") or []) + "</ul>" if d.get("excludes") else "") + "</div>")
    props = []
    for rid, r in sorted(f.reframes.items()):
        if r.get("status") != "proposed":
            continue
        sig = r.get("signal") or {}
        obj = "".join(f'<li><b>{esc(o.get("kind"))}</b> {esc(o.get("detail"))}</li>' for o in r.get("objections") or []) or '<li class="none">No objection a script can raise.</li>'
        eff = r.get("effect") or {}
        touches = ", ".join(x for x in [f'{eff.get("claims_to_reread", 0)} claim(s) re-read'] + [f"{k}: {', '.join(str(v) for v in eff.get(k))}" for k in ("dimensions", "components", "offerings") if eff.get(k)])
        props.append(f'<article class="rprop"><div class="eyebrow">{esc(rid)} · {esc(r.get("kind_of_change"))} · {esc(sig.get("type"))} · proposed {esc(r.get("created"))}</div>'
                     f'<p class="rwhy">{esc(r.get("rationale"))}</p><div class="rba"><div><h4>As it stands</h4>'
                     + ("".join(tdef(v) for v in (r.get("before") or {}).values()) or '<p class="none">No theme covers this yet.</p>')
                     + '</div><div><h4>As proposed</h4>' + ("".join(tdef(v) for v in (r.get("after") or {}).get("themes") or []) or '<p class="none">Retired: nothing replaces it.</p>') + '</div></div>'
                     f'<h4>Evidence</h4><div class="lc">{" ".join(chip(f, i, f.as_of) for i in r.get("evidence") or []) or "<span class=none>none</span>"}</div>'
                     f'<h4>Objections</h4><ul class="robj">{obj}</ul><p class="rtouch">Accepting it touches: {esc(touches)}. Only a person rules: <code>intel-themes rule {esc(rid)} accept | reject | withdraw</code></p></article>')
    ruled = [r for _, r in sorted(f.reframes.items()) if r.get("status") != "proposed"]
    hist = "".join(f'<li><b>{esc(r.get("id"))}</b> {esc(r.get("kind_of_change"))} · {esc(r.get("status"))} by {esc((r.get("ruling") or {}).get("by"))} on {esc((r.get("ruling") or {}).get("at"))}'
                   + (f' — {esc((r.get("ruling") or {}).get("reason"))}' if (r.get("ruling") or {}).get("reason") else "") + "</li>" for r in ruled)
    reframes_html = ('<section class="lsec"><header><h2>Proposed changes to the themes</h2><p>written by a run from what the ledger shows; nothing changes until a person rules</p></header>'
                     + ("".join(props) or '<p class="none">No proposal is waiting.</p>') + (f'<h3>Ruled</h3><ul class="lmoves">{hist}</ul>' if hist else "") + "</section>") if (th and f.reframes) else ""
    srows = []
    for x in sr["themes"]:
        st = x["stance"]
        if st:
            why = f'<p>{esc(st["rationale"])}</p><div class="lc">{" ".join(chip(f, i, f.as_of) for i in st.get("evidence") or [])}</div>' \
                  + (f'<p class="smeta">closes with <b>{esc(st["closes_with"])}</b></p>' if st.get("closes_with") else "") \
                  + f'<p class="smeta">{esc(st["id"])} · decided by {esc(st["decided_by"])} on {esc(st["created"])}' + (f' · decision {esc(st["decision"])}' if st.get("decision") else "") + "</p>"
        else:
            why = '<p class="none">No stance recorded. <code>intel-themes stance ' + esc(x["theme"]) + "</code></p>"
        due = "".join(f"<li>{esc(d)}</li>" for d in x["review_due"])
        srows.append(f'<tr><th class="lp">{esc(x["name"])}<span class="sid">{esc(x["theme"])} · v{esc(x["version"])}</span></th>'
                     f'<td><span class="sp s-{ident((st or {}).get("position") or "none")}">{esc((st or {}).get("position") or "none")}</span></td>'
                     f'<td><span class="lv">{esc(themes.LEVEL_LABEL.get(x["our_level"], x["our_level"]) if x["our_level"] else "blank")}</span></td><td>{why}</td>'
                     f'<td>{("<ul class=sdl>" + due + "</ul>") if due else "<span class=none>—</span>"}</td></tr>')
    stranded = "".join(f'<li><b>{esc(s["stance"])}</b> ({esc(s["position"])}) is on {esc(s["theme"])}, now {esc(s["status"])}' + (f' — take a stance on {esc(", ".join(s["successors"]))}' if s["successors"] else "") + "</li>" for s in sr["stranded"])
    stance_html = ('<section class="lsec"><header><h2>Where we stand</h2><p>our position on each theme, as a person decided it · a review is flagged, never applied</p></header>'
                   '<div class="ltbl"><table class="lst"><thead><tr><th>Theme</th><th>Stance</th><th>The claims show us at</th><th>Why</th><th>Review due</th></tr></thead><tbody>' + "".join(srows) + "</tbody></table></div>"
                   + (f'<h3>On a theme that is no longer active</h3><ul class="lmoves">{stranded}</ul>' if stranded else "") + "</section>") if th else ""
    sc, pp = predict.score(f), predict.plan(f)
    def frow(x, state):
        return (f'<tr><td><b>{esc(x["id"])}</b><span class="sid">{esc(x["made_by"])} · made {esc(x["created"])}</span></td><td>{esc(x["subject_name"])}</td><td>{esc(x["statement"])}<span class="sid">settles on: {esc(x["settles_on"])}</span></td>'
                f'<td><span class="lv">{esc(x["probability"])}</span></td><td>{esc(x["due"])}</td><td>{state}{(" " + chip(f, x["claim"], f.as_of)) if x.get("claim") else ""}</td></tr>')
    seen, frows = set(), []
    for x in pp["awaiting_confirmation"]:
        seen.add(x["id"]); frows.append(frow(x, f'<span class="sdue">proposed {esc(x["proposed"])} — waits for a person</span>'))
    for x in pp["overdue"]:
        seen.add(x["id"]); frows.append(frow(x, '<span class="sdue">past due</span>'))
    for q in predict.made(f):
        if q["id"] not in seen:
            b = predict.brief(f, q)
            frows.append(frow(b, f'<span class="sp s-{"differentiate" if b["outcome"] == "held" else "gap" if b["outcome"] == "failed" else "none"}">{esc(b["outcome"])}</span>'))
    mk = "".join(f'<div class="fmk"><div class="eyebrow">{esc("the run" if m == "intel-predict" else "people")} · {esc(v["made"])} made · {esc(v["confirmed"])} confirmed · {esc(v["open"])} open</div>'
                 + (f'<b class="fbr">Brier {esc(v["brier"])}</b>' if v["brier"] is not None else "") + f'<p>{esc(v["text"])}</p>'
                 + ('<div class="fbands">' + "".join(f'<span title="{esc(b["held"])} of {esc(b["made"])} held"><i style="height:{round(100 * b["held"] / b["made"]) if b["made"] else 0}%"></i><em>{esc(b["band"])}</em><u>{esc(b["held"])}/{esc(b["made"])}</u></span>' for b in v["bands"]) + "</div>" if v["enough"] else "")
                 + "</div>" for m, v in sc["makers"].items() if v["made"])
    forecasts_html = ('<section class="lsec"><header><h2>Forecasts</h2><p>dated, falsifiable, about players · a run proposes an outcome, a person confirms it · only confirmed outcomes are scored</p></header>'
                      f'<div class="fmks">{mk}</div><div class="ltbl"><table class="lst"><thead><tr><th>Forecast</th><th>Player</th><th>What we said</th><th>Probability</th><th>Due</th><th>Outcome</th></tr></thead><tbody>{"".join(frows)}</tbody></table></div></section>') if frows else ""
    if not th:
        top = '<section class="lsec"><p class="none">No themes yet. Run <b>intel-themes init</b>: it proposes the first themes from the dimensions, the map components and the claims, for a person to confirm.</p></section>'
    else:
        top = (f'<section class="lsec"><header><h2>How the field divides</h2><p>{len(th)} active theme(s) · a theme changes only by a person\'s ruling</p></header><div class="lths">{cards}</div></section>')
    fragment = f'<div class="lhealth"><span><b>{len(th)}</b> themes</span><span><b>{esc(h.get("players", 0))}</b> players</span><span><b>{esc(h.get("leads", 0))}</b> leads</span><span><b>{esc(h.get("ships", 0))}</b> ships</span>' \
               f'<span><b>{esc(h.get("signals", 0))}</b> signals</span><span><b>{esc(h.get("absent", 0))}</b> absent</span><span><b>{esc(h.get("blank", 0))}</b> blank</span><span><b>{esc(h.get("moves", 0))}</b> moved</span>' \
               f'<span><b>{esc(c["orphans"])}</b> orphans</span><span><b>{len(props)}</b> to rule on</span><span><b>{sr["counts"]["missing"]}</b> without a stance</span><span><b>{sr["counts"]["review_due"]}</b> stance(s) to review</span></div>' + top + grid + stance_html + reframes_html + forecasts_html + orphans_html
    data = {"themes": [{"id": i, "name": t.get("name"), "version": t.get("version"), "definition": t.get("definition"), "includes": t.get("includes") or [], "filed": filed.get(i, 0)} for i, t in th.items()],
            "landscape": ({"path": themes.LANDSCAPE, "generated": on.isoformat(), "rows": fm.get("rows") or [], "moves": fm.get("moves") or [], "health": h} if fm.get("kind") == "landscape" else None),
            "orphans": {k: orph[k] for k in ("counts", "share", "alert_at", "alert", "by_entity", "by_category", "by_month", "clusters", "orphans")},
            "stances": sr, "forecasts": {"score": sc, "plan": {k: pp[k] for k in ("counts", "overdue", "awaiting_confirmation")}},
            "reframes": [{k: r.get(k) for k in ("id", "kind_of_change", "status", "themes", "signal", "objections", "rationale", "created", "ruling")} for _, r in sorted(f.reframes.items())], "html": fragment}
    return data


CSS = """
.ls-root{--paper:#F4F2EC;--card:#FFFFFF;--ink:#1D232B;--muted:#626B76;--rule:#DAD6CC;--soft:#F7F5F0;--accent:#2F5D8C;--leads:#1F6B4A;--ships:#2F5D8C;--signals:#946400;--absent:#687384;--stale:#B3261E;--fresh:#2B7A52;--aging:#946400;--unknown:#687384;
--display:"Archivo","Avenir Next Condensed","Helvetica Neue",Arial,sans-serif;--body:"Public Sans",-apple-system,"Segoe UI",Roboto,sans-serif;--mono:"IBM Plex Mono",ui-monospace,Menlo,Consolas,monospace;color:var(--ink);font:14.5px/1.5 var(--body)}
@media (prefers-color-scheme:dark){.ls-root{--paper:#11161C;--card:#181F28;--ink:#E4E8EE;--muted:#9AA3AF;--rule:#2C3542;--soft:#1D2530;--accent:#8DB2E0;--leads:#6CCB98;--ships:#8DB2E0;--signals:#E3B55A;--absent:#9AA5B4;--stale:#F28B82;--fresh:#6CCB98;--aging:#E3B55A;--unknown:#9AA5B4}}
.ls-root{min-width:0;max-width:100%}.ls-root .lsec,.ls-root .ltbl{min-width:0;max-width:100%}
.ls-root .eyebrow{font:500 11px/1.3 var(--mono);letter-spacing:.09em;text-transform:uppercase;color:var(--muted)}
.ls-root .none{color:var(--muted);font-style:italic}.ls-root .warn{color:var(--stale)}
.lhealth{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 18px}.lhealth span{font:500 12px/1 var(--mono);border:1px solid var(--rule);border-radius:999px;padding:6px 9px;background:var(--card)}
.lsec{background:var(--card);border:1px solid var(--rule);border-radius:10px;padding:18px 20px;margin:0 0 24px}
.lsec header{border-bottom:2px solid var(--ink);padding-bottom:10px;margin-bottom:14px}.lsec h2{font-family:var(--display);font-size:clamp(20px,2.6vw,26px);margin:0;line-height:1.2}.lsec header p{margin:4px 0 0;color:var(--muted);font-size:13px}
.lsec h3{font-family:var(--display);font-size:16px;margin:18px 0 8px}
.lths{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px}.lth{border:1px solid var(--rule);border-radius:8px;padding:12px 14px;background:var(--soft)}.lth h3{margin:4px 0 6px}.lth p{margin:0 0 8px;font-size:13.5px}
.lth ul{margin:0;padding-left:18px;font-size:13px;display:flex;flex-direction:column;gap:3px}.linc li::marker{content:"+ ";color:var(--leads)}.lexc{margin-top:6px!important}.lexc li::marker{content:"− ";color:var(--stale)}
.ltbl{overflow-x:auto}.ltbl table{border-collapse:collapse;width:100%;font-size:13px}.ltbl th,.ltbl td{text-align:left;vertical-align:top;padding:9px 10px;border-bottom:1px solid var(--rule)}
.ltbl thead th{font:600 12px/1.3 var(--body);min-width:150px}.ltbl thead th span{display:block;font:500 10.5px var(--mono);color:var(--muted);margin-top:2px}
.ltbl th.lp{font-weight:600;min-width:150px}.ltbl th.lp em{font:600 10.5px var(--mono);font-style:normal;text-transform:uppercase;letter-spacing:.06em;color:var(--accent);margin-right:4px}
.lcell{border-left:3px solid var(--rule)}.lv{font:700 12px var(--mono);letter-spacing:.03em}.lc{display:flex;flex-wrap:wrap;gap:4px;margin-top:6px}.lstale{font:600 10.5px var(--mono);color:var(--stale);margin-left:6px}
.lcell.l-leads{border-left-color:var(--leads);background:color-mix(in srgb,var(--leads) 12%,var(--card))}.lcell.l-leads .lv{color:var(--leads)}
.lcell.l-ships{border-left-color:var(--ships);background:color-mix(in srgb,var(--ships) 8%,var(--card))}.lcell.l-ships .lv{color:var(--ships)}
.lcell.l-signals{border-left-color:var(--signals)}.lcell.l-signals .lv{color:var(--signals)}.lcell.l-absent .lv{color:var(--absent)}
.lcell.l-blank{border-left-style:dashed}.lcell.l-blank .lv{font-weight:400;font-style:italic;color:var(--muted)}
.lcell.is-stale{background-image:repeating-linear-gradient(45deg,color-mix(in srgb,var(--stale) 14%,transparent) 0 2px,transparent 2px 7px)}
.llegend{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:12px;color:var(--muted);margin-top:10px}.llegend span{border-left:3px solid var(--rule);padding-left:6px}
.llegend .l-leads{border-color:var(--leads)}.llegend .l-ships{border-color:var(--ships)}.llegend .l-signals{border-color:var(--signals)}.llegend .l-blank{border-left-style:dashed}
.lmoves{margin:0;padding-left:18px;display:flex;flex-direction:column;gap:5px}
.lcite{display:inline-flex;align-items:center;gap:4px;font:500 11px/1 var(--mono);border:1px solid var(--rule);background:var(--card);padding:3px 5px;border-radius:4px;white-space:nowrap}.lcite.is-stale{border-color:var(--stale);color:var(--stale)}
.ls-root .dot{width:7px;height:7px;border-radius:50%;display:inline-block}.ls-root .d-fresh{background:var(--fresh)}.ls-root .d-aging{background:var(--aging)}.ls-root .d-stale{background:var(--stale)}.ls-root .d-unknown{border:1.5px solid var(--unknown)}
.lmeter{display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center;font-size:13px}.lbar{position:relative;flex:1 1 220px;max-width:360px;height:10px;border-radius:5px;background:var(--soft);border:1px solid var(--rule)}
.lbar i{position:absolute;inset:0 auto 0 0;border-radius:5px;background:var(--accent)}.lmeter.is-alert .lbar i{background:var(--stale)}.lbar b{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--ink)}
.ltbl table.lst thead th,.ltbl table.lorph thead th{min-width:0}.lorph{margin-top:14px}.lorph td.lnote{color:var(--muted)}
.srow th,.srow td{border-bottom:2px solid var(--ink);background:var(--soft)}.srow th.lp{font:600 10.5px var(--mono);text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.sp{font:700 12px var(--mono);letter-spacing:.03em;padding:3px 7px;border-radius:4px;border:1px solid var(--rule);background:var(--card)}.sid{display:block;font:500 10.5px var(--mono);color:var(--muted);margin-top:4px}
.s-differentiate .sp,.sp.s-differentiate{color:var(--leads);border-color:var(--leads)}.s-parity .sp,.sp.s-parity{color:var(--ships);border-color:var(--ships)}.s-gap .sp,.sp.s-gap{color:var(--stale);border-color:var(--stale)}
.s-ignore .sp,.sp.s-ignore,.s-undecided .sp,.sp.s-undecided,.s-none .sp,.sp.s-none{color:var(--muted);font-weight:500}.s-none .sp,.sp.s-none{border-style:dashed;font-style:italic}
.sdue{font:600 10.5px var(--mono);color:var(--stale);margin-left:6px}.lst td p{margin:0 0 6px}.smeta{font:500 11px var(--mono);color:var(--muted)}.sdl{margin:0;padding-left:16px;color:var(--stale);font-size:12.5px}.lst code{font:500 12px var(--mono)}
.fmks{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-bottom:14px}.fmk{border:1px solid var(--rule);border-radius:8px;padding:12px 14px;background:var(--soft)}.fmk p{margin:6px 0 0;font-size:13.5px}
.fbr{font:700 20px var(--display);display:block;margin-top:4px}.fbands{display:flex;gap:10px;align-items:flex-end;height:96px;margin-top:10px}.fbands span{position:relative;flex:1;height:64px;border:1px solid var(--rule);border-radius:4px;background:var(--card);display:flex;align-items:flex-end}
.fbands i{display:block;width:100%;background:var(--accent);border-radius:0 0 3px 3px}.fbands em{position:absolute;bottom:-18px;left:0;right:0;text-align:center;font:500 10.5px var(--mono);font-style:normal;color:var(--muted)}.fbands u{position:absolute;top:-16px;left:0;right:0;text-align:center;font:600 10.5px var(--mono);text-decoration:none}
.rprop{border:1px solid var(--rule);border-left:4px solid var(--signals);border-radius:8px;padding:14px 16px;margin:0 0 14px;background:var(--soft)}.rprop h4{font:600 10.5px/1.2 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--muted);margin:14px 0 6px}
.rwhy{margin:6px 0 0;font-size:15px}.rba{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px}.rdef{border:1px solid var(--rule);border-radius:6px;padding:10px 12px;background:var(--card);margin-bottom:8px}.rdef p{margin:4px 0 6px;font-size:13.5px}
.rdef ul{margin:0;padding-left:18px;font-size:13px}.robj{margin:0;padding-left:18px;display:flex;flex-direction:column;gap:4px}.robj b{font:600 11px var(--mono);color:var(--stale);margin-right:6px}
.rtouch{margin:12px 0 0;font-size:13px;color:var(--muted)}.rtouch code{font:500 12px var(--mono);color:var(--ink)}
"""

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — Landscape</title><style>body{{margin:0;background:#F4F2EC}}@media (prefers-color-scheme:dark){{body{{background:#11161C}}}}.wrap{{max-width:1180px;margin:0 auto;padding:28px 16px 56px}}
.top-h h1{{font-family:var(--display);font-size:clamp(28px,4vw,40px);margin:6px 0 0}}.top-h p{{color:var(--muted);max-width:72ch}}{css}</style></head>
<body><div class="wrap ls-root"><div class="top-h"><div class="eyebrow">intel capability · landscape · generated by build-intel-landscape · {now}</div><h1>{title} — who plays where</h1>
<p>Themes are how the field is divided; a person decides them. Each claim is filed under the themes whose criteria it meets, and the level in every cell is computed from the claims filed there. Nothing here is verified, and every move since the last landscape is listed.</p></div>
{body}</div></body></html>
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("facility"); ap.add_argument("--out"); ap.add_argument("--as-of"); ap.add_argument("--json")
    a = ap.parse_args(argv)
    f = Facility(a.facility, a.as_of)
    data = render(f)
    name = ((f.manifest.get("project") or {}).get("name")) or f.root.parent.name
    now = f.as_of.isoformat() if a.as_of else dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M")
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps({"generator": "capabilities/intel/views/build-intel-landscape.py", "as_of": f.as_of.isoformat(), "project": name, "css": CSS, **data}, indent=2, default=str))
    out = Path(a.out) if a.out else f.root / "intel" / "reports" / "landscape.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(PAGE.format(title=esc(name), now=esc(now), css=CSS, body=data["html"]), encoding="utf-8")
    print(f"intel-landscape → {out}\n  as of {f.as_of} · {len(data['themes'])} theme(s) · {data['orphans']['counts']['orphans']} orphan(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
