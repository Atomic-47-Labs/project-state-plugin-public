#!/usr/bin/env python3
"""My day, for the Console's PA screen (services/state-mcp/src/capabilities.mjs runs this over a private project).

    build-pa-myday.py <project-state dir> [--as-of ISO] --out page.html [--json data.json]

The cloud reads nobody's mail, so it does not compute the brief: the person's own Claude runs the PA each morning and
deposits pa/briefs/latest.json (the page's view model) into their private project. Since 0.5.0 the morning routine
writes it (templates/cloud-routines/pa-morning.md, step 7, schema "pa-brief/cos-1"); the engine's own run still can. This draws it, in the Console look,
with the same renderer the person's local run uses (engine/lib/page.py), so the two never drift. With no brief yet,
it draws an empty state that says how to start.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for d in (HERE.parent / "engine" / "lib", HERE / "engine" / "lib"):   # the repo layout, or vendor/pa/ beside views/
    if d.exists():
        sys.path.insert(0, str(d))
import page  # noqa: E402


def empty_state(reason: str) -> str:
    return f"""<title>My day</title>
<style>{page.CSS}</style>
<main class="page">
<div style="display:grid;gap:6px"><span class="eyebrow">My day</span>
<h1>Your PA has <em>not run yet</em>.</h1>
<p class="lede">{html.escape(reason)}</p></div>
<div class="callout"><span><b style="font-family:var(--f-head)">Start:</b> in the Claude desktop app, say "set up my PA", then "run my PA". Each morning's run lands here.</span></div>
</main>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--as-of")
    ap.add_argument("--out", required=True)
    ap.add_argument("--json")
    a = ap.parse_args()
    src = Path(a.dir) / "pa" / "briefs" / "latest.json"
    summary = {"ran": False}
    if not src.exists():
        out = empty_state("Nothing has been deposited into this project yet.")
    else:
        try:
            v = json.loads(src.read_text())
            v["date"] = dt.date.fromisoformat(str(v["date"])[:10])
            out = page.to_html(v, a.as_of or v.get("generated") or "")
            steps = {s["n"]: s["b"] for s in v.get("steps") or []}
            # the Console's PA screen draws natively from this: the whole view model, dates as text
            summary = dict(json.loads(json.dumps(v, default=str)), ran=True, steps_by_name=steps)
        except (ValueError, KeyError, TypeError) as e:
            out = empty_state(f"The latest brief could not be read ({e.__class__.__name__}). The next run will replace it.")
    Path(a.out).write_text(out)
    if a.json:
        Path(a.json).write_text(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
