#!/usr/bin/env python3
"""The weekly flight log, for the Console's PA screen.

    build-pa-weekly.py <project-state dir> [--as-of ISO] --out page.html [--json data.json]

Renders pa/weekly/<latest week>.json with the flight-log template (engine/lib/weekly.py), so the Console shows exactly
the page the person reviews before the leadership meeting. With no week on file, an empty state.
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
import weekly  # noqa: E402

EMPTY = """<title>Weekly flight log</title>
<style>body{margin:0;font:15px/1.5 "IBM Plex Sans",system-ui,sans-serif;background:#f2f4f8;color:#131a26}
main{max-width:720px;margin:0 auto;padding-block:48px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]) body{background:#0e131d;color:#e7ebf2}}
:root[data-theme="dark"] body{background:#0e131d;color:#e7ebf2}</style>
<main><h1>No flight log yet</h1><p>In the Claude desktop app, say "build this week's log", or switch on the weekly flight log routine.</p></main>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--as-of")
    ap.add_argument("--out", required=True)
    ap.add_argument("--json")
    a = ap.parse_args()
    weeks = sorted((Path(a.dir) / "pa" / "weekly").glob("20*-W*.json"))
    summary = {"week": None}
    out = EMPTY
    if weeks:
        try:
            data = json.loads(weeks[-1].read_text())
            problems = weekly.check(data)
            if problems:   # read by the weekly routine after it writes the log: what to fix
                summary = {"week": data.get("week"), "problems": problems}
                raise ValueError("flight log data has problems")
            out = weekly.render(data)
            s = weekly.summary(data)
            names = {k: v.get("name", k) for k, v in (data.get("threads") or {}).items()}
            item = lambda i: {"title": i.get("t"), "detail": i.get("d"), "thread": names.get(i.get("th"), i.get("th")), "when": i.get("w") or i.get("dl"),
                              "due": i.get("due"), "carried": bool(i.get("carried")), "sev": i.get("sev")}
            wk = data["week"]
            lane = lambda xs, ln: [dict(it, detail=D.weekly_item(it, ln, wk)) for it in (item(i) for i in xs)]
            summary = {"week": wk, "label": data.get("label"), "headline": data.get("headline"), "meta": data.get("meta"),
                       "meetings": s["meetings"], "builds": s["builds"], "carried": s["carried"], "countdown": s["countdown"],
                       "wins": lane(s["wins"], "win"), "wips": lane(s["wips"], "wip"), "challenges": lane(s["challenges"], "challenge"),
                       "runway": [dict(r, detail=D.runway(r, wk)) for r in data.get("runway") or []], "sources": data.get("footer")}
        except (ValueError, KeyError, TypeError) as e:
            out = EMPTY.replace("No flight log yet", f"The latest flight log could not be drawn ({e.__class__.__name__})")
    # personal themes (pa-themes): the snapshot for the log's week, else the latest; private like the rest of this project
    if sorted((Path(a.dir) / "pa" / "themes").glob("20*-W*.json")):
        try:
            snap, _ = themes.latest(Path(a.dir) / "pa", summary.get("week"))
            summary["themes"] = themes.summary(snap, top=5) if snap else None
        except (ValueError, KeyError, TypeError):
            summary["themes"] = None
    Path(a.out).write_text(out)
    if a.json:
        Path(a.json).write_text(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
