#!/usr/bin/env python3
"""promote — render a finding, or a shortlisted candidate, as an intel proposal for the house inbox
(docs/RESEARCH-CAPABILITY-SPEC.md §6.12).

    python3 promote.py <facility> RES-F-NNN [--entity INT-E-NNN|"name"] [--as-of YYYY-MM-DD]
    python3 promote.py <facility> RES-L-NNN [--type competitor] [--as-of YYYY-MM-DD]

Prints templates/intel-proposal.md filled from the finding, and the path it belongs at
(documents/inbox/research-promotion-<RES-F id>.md). research-mandate promote writes it there through project-state —
the ONLY write a promotion makes. intel-ingest drains it into an intel claim that cites the finding; the finding then
gains a became: edge. Refuses (exit 1) when intel is not enabled on the project, when capabilities.research.crossings.
intel is `off`, or when the finding is superseded, withdrawn or still provisional (only established evidence crosses).

A candidate (RES-L) crosses as a proposed intel ENTITY: who it is, the scores with the findings they cite, the
established findings that would become its first claims, and the pages those findings read — the sources intel
could watch. It is refused unless the candidate is `shortlisted`: shortlisting is the person's decision, so
admitting a player to intel's watch list stays theirs. The path is documents/inbox/research-promotion-<RES-L id>.md,
and it is still the only write; intel-ingest drains it into the entity and its claims, and the candidate then gains
a became: edge. Nothing here writes intel's schema.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CAP = HERE.parent
sys.path.insert(0, str(CAP / "views"))
from _research import Facility, to_date  # noqa: E402

# research category → intel claim category (INTEL-CI-SPEC §3.7); unmapped categories go to intel as `market`
INTEL_CATEGORY = {"pricing": "pricing", "offering": "product", "technology": "product", "organisation": "leadership", "programme": "partnership",
                  "market": "market", "statistic": "market", "regulation": "compliance", "event": "go-to-market", "literature": "market", "method": "product"}
# research source tier → intel source class (INTEL-CI-SPEC §3.8)
INTEL_CLASS = {"primary": "vendor-primary", "secondary": "press", "tertiary": "third-party-research", "speculative": "inference"}


def priority(total, top=3.0) -> str:
    """The score band → intel priority. Never P0: what decides strategy is a person's call."""
    try:
        share = float(total) / top
    except (TypeError, ValueError):
        return "P3"
    return "P1" if share >= 0.8 else "P2" if share >= 0.5 else "P3"


def candidate(fx, cid, etype, intel) -> int:
    c = next((x for x in fx.candidates if x.get("id") == cid), None)
    types = intel.get("entity_types") or ["vendor", "competitor", "regulator", "partner", "infrastructure", "adjacent", "self"]
    why = None
    if not c:
        why = f"no candidate {cid}"
    elif c.get("became"):
        why = f"{cid} has already crossed into intel ({c.get('became')})"
    elif c.get("status") != "shortlisted":
        why = f"{cid} is {c.get('status')} — only a shortlisted candidate crosses into intel; shortlisting is the person's decision"
    elif etype not in types or etype == "self":
        why = f"type {etype!r} is not one intel tracks here ({', '.join(x for x in types if x != 'self')})"
    if why:
        print(f"promote: refused — {why}", file=sys.stderr)
        return 1
    names = {str(n).strip().lower() for n in [c.get("name")] + list(c.get("aliases") or []) if n}
    match = None
    edir = fx.fac / "intel" / "entities"
    if edir.is_dir():
        import yaml
        for f in sorted(edir.glob("INT-E-*.yaml")):
            e = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            if str(e.get("name") or "").strip().lower() in names:
                match = e.get("id")
                break
    scores = c.get("scores") or []
    cited = list(dict.fromkeys(i for s in scores for i in s.get("finding_ids") or []))
    cross, held = [], []
    for i in cited:
        f = fx.by_id.get(i)
        if f and f.get("status") == "established" and not fx.superseded(f):
            cross.append(f)
        else:
            held.append((i, "missing" if not f else "superseded" if fx.superseded(f) else str(f.get("status"))))
    urls = list(dict.fromkeys(str(e.get("ref")) for f in cross for e in f.get("evidence") or [] if isinstance(e, dict) and str(e.get("ref") or "").startswith("http")))
    prof = c.get("profile") or {}
    profile = "\n".join(f"- {k}: {v}" for k, v in prof.items() if v not in (None, "", [])) or "- (no profile recorded)"
    srows = "\n".join(f"| {s.get('criterion')} | {s.get('score')} | {' '.join(str(s.get('justification') or '').split()) or '—'} | {', '.join(s.get('finding_ids') or []) or '—'} |" for s in scores) or "| — | — | not scored | — |"
    frows = []
    for f in cross:
        ev = "; ".join(f"\"{e.get('excerpt') or ''}\" — {e.get('ref')} (source date {e.get('source_date') or '?'})" for e in f.get("evidence") or [] if isinstance(e, dict))
        frows.append(f"- **{f['id']}** — {f['claim']}\n  - evidence: {ev}\n  - suggested intel claim: category {INTEL_CATEGORY.get(str(f.get('category')), 'market')} · epistemic status {f.get('epistemic_status')}"
                     f" · source class {INTEL_CLASS.get(str(f.get('source_tier')), 'inference')} · confidence {f.get('confidence')}")
    tpl = (CAP / "templates" / "intel-entity-proposal.md").read_text(encoding="utf-8")
    body = tpl.split("-->", 1)[1].lstrip("\n")
    pr = priority(c.get("total"))
    front = (f"---\nkind: research-promotion\ntarget: intel\nproposes: entity\nproposed_by: research-mandate\ncandidate: {c['id']}\nmandate: {c.get('mandate_id')}\n"
             f"name: \"{c.get('name')}\"\nentity_type: {etype}\npriority: {pr}\nmatches: {match or '~'}\nfindings: [{', '.join(f['id'] for f in cross)}]\nproposed_at: {fx.today}\n---\n\n")
    body = (body.replace("<name>", str(c.get("name"))).replace("<aliases>", ", ".join(c.get("aliases") or []) or "none").replace("<type>", etype).replace("<priority>", pr)
            .replace("<total>", str(c.get("total") if c.get("total") is not None else "not scored")).replace("<match>", f"matches {match}: intel updates that entity instead of creating one" if match else "no entity of this name is on file: intel creates one")
            .replace("<profile>", profile).replace("<scores>", srows).replace("<findings>", "\n".join(frows) or "- none: no established finding is cited by its scores, so the entity arrives with no claim")
            .replace("<held>", "\n".join(f"- {i} ({s}) stays in research" for i, s in held) or "- none")
            .replace("<urls>", "\n".join(f"- {u}" for u in urls) or "- none")
            .replace("<RES-L id>", c["id"]).replace("<RES-M id>", str(c.get("mandate_id"))))
    print(f"# → documents/inbox/research-promotion-{c['id']}.md", file=sys.stderr)
    print(front + body, end="")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("facility")
    ap.add_argument("finding")
    ap.add_argument("--entity", default=None)
    ap.add_argument("--type", default="competitor", help="for a candidate: the intel entity type it would become")
    ap.add_argument("--as-of")
    a = ap.parse_args(argv)
    fac = Path(a.facility)
    fx = Facility(fac if (fac / "manifest.yaml").exists() else fac / "project-state", to_date(a.as_of) or dt.date.today())
    caps = fx.manifest.get("capabilities") or {}
    intel = caps.get("intel") or {}
    why = None
    if not intel or intel.get("enabled") is False:
        why = "intel is not enabled on this project — a promotion has nowhere to land"
    elif str((fx.cap.get("crossings") or {}).get("intel", "auto")) == "off":
        why = "capabilities.research.crossings.intel is off"
    if not why and a.finding.startswith("RES-L-"):
        return candidate(fx, a.finding, a.type, intel)
    f = fx.by_id.get(a.finding)
    if not f:
        why = why or f"no finding {a.finding}"
    elif fx.superseded(f):
        why = why or f"{a.finding} is superseded by {fx.superseded_by[a.finding]} — promote the current finding"
    elif f.get("status") != "established":
        why = why or f"{a.finding} is {f.get('status')} — only established evidence crosses into intel"
    if why:
        print(f"promote: refused — {why}", file=sys.stderr)
        return 1
    tpl = (CAP / "templates" / "intel-proposal.md").read_text(encoding="utf-8")
    body = tpl.split("-->", 1)[1].lstrip("\n") if "-->" in tpl else tpl.split("---\n", 2)[2]
    ev = "\n".join(f"- \"{e.get('excerpt') or ''}\" — {e.get('ref')} (source date {e.get('source_date') or '?'})" for e in f.get("evidence") or [] if isinstance(e, dict))
    epi = f.get("epistemic_status")
    front = (f"---\nkind: research-promotion\ntarget: intel\nproposed_by: research-mandate\nfinding: {f['id']}\nmandate: {f.get('mandate_id')}\n"
             f"entity_hint: \"{a.entity or 'for intel to resolve'}\"\nproposed_at: {fx.today}\n---\n\n")
    body = (body.replace("<one-line claim>", f["claim"]).replace("<the finding's claim>", f["claim"]).replace("<each evidence item: excerpt, ref, source date>", "\n" + ev)
            .replace("<tier>", str(f.get("source_tier"))).replace("<confidence>", str(f.get("confidence"))).replace("<status>", str(epi), 1)
            .replace("<n>", str(f.get("independent_sources"))).replace("<provisional|established>", str(f.get("status")))
            .replace("<intel category>", INTEL_CATEGORY.get(str(f.get("category")), "market")).replace("<mapped>", str(epi), 1)
            .replace("<mapped>", INTEL_CLASS.get(str(f.get("source_tier")), "inference")).replace("<RES-F id>", f["id"])
            .replace("<RES-M id>", str(f.get("mandate_id"))).replace("<RES-S id>", str(f.get("step_id"))))
    print(f"# → documents/inbox/research-promotion-{f['id']}.md", file=sys.stderr)
    print(front + body, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
