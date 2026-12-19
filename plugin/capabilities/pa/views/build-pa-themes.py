#!/usr/bin/env python3
"""Themes, for the Console's PA screen: the latest themes snapshot, every theme, workstream and carried item with its detail.

    build-pa-themes.py <project-state dir> [--as-of ISO] --out page.html [--json data.json]

Themes are private: this runs only over the person's own private project. With no snapshot yet, an empty state.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for d in (HERE.parent / "engine" / "lib", HERE / "engine" / "lib"):
    if d.exists():
        sys.path.insert(0, str(d))
import details as D  # noqa: E402
import themes  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--as-of")
    ap.add_argument("--out", required=True)
    ap.add_argument("--json")
    a = ap.parse_args()
    root = Path(a.dir) / "pa"
    snaps = sorted((root / "themes").glob("20*-W*.json"))
    data, out = {"week": None}, "<title>Themes</title><p>No themes yet.</p>"
    snap, problems = themes.latest(root)   # a snapshot the cloud routine wrote is measured and checked here first
    if snap:
        try:
            wk = snap["week"]
            m = snap.get("measured") or {}
            units = {u["id"]: u for u in m.get("units") or []}
            cands = {c["key"]: c for c in m.get("candidates") or []}
            s = themes.summary(snap, top=7)
            by_key = {t.get("key"): t for t in snap.get("themes") or []}
            for row in s["themes"]:
                row["detail"] = D.theme(by_key.get(row["key"]) or {}, cands.get(row["key"]), units, wk)
            peak = max([v["hours"] + v["builds"] + v["items"] for v in s["time"].values()] or [1]) or 1
            data = dict(s, weeks=[p.stem for p in snaps], problems=problems,
                        time=[{"name": k, **v, "pct": round(100 * (v["hours"] + v["builds"] + v["items"]) / peak), "detail": D.workstream(k, v, wk)} for k, v in s["time"].items()],
                        loops=[dict(l, detail=D.loop(l, wk)) for l in snap.get("loops") or []],
                        units_total=m.get("units_total", 0), footprints=len(cands),
                        counts={t: sum(1 for u in units.values() if (u["type"] == t) or (t == "item" and u["type"] in ("win", "wip", "challenge"))) for t in ("item", "meeting", "build")},
                        notebook_matches=sum(1 for c in cands.values() if c.get("notebook")))
            out = themes.to_html(snap)
        except (ValueError, KeyError, TypeError) as e:
            data = {"week": None, "error": e.__class__.__name__}
    elif problems:
        data["problems"] = problems
    try:
        data["to_write"] = themes.to_write(root)   # read by the weekly routine: the week to describe, and its measurement
    except (ValueError, KeyError, TypeError) as e:
        data["to_write"] = {"error": e.__class__.__name__}
    Path(a.out).write_text(out)
    if a.json:
        Path(a.json).write_text(json.dumps(data, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
