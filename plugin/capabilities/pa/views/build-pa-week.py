#!/usr/bin/env python3
"""The week map, for the Console's PA screen: one week as layers over time. The schedule, what ran, what the person
did, and the themes the week resolved into.

    build-pa-week.py <project-state dir> [--as-of ISO] --out page.html [--json data.json]

Computed from the files the PA syncs to the private project (engine/lib/weekmap.py). A slot with no record is shown
as not run, never filled in. Themes are private: this runs only over the person's own private project.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for d in (HERE.parent / "engine" / "lib", HERE / "engine" / "lib"):
    if d.exists():
        sys.path.insert(0, str(d))
import weekmap  # noqa: E402
from pa_lib import parse_ts  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--as-of")
    ap.add_argument("--out", required=True)
    ap.add_argument("--json")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.as_of[:10]) if a.as_of else dt.date.today()
    now = parse_ts(a.as_of) if a.as_of and len(a.as_of) > 10 else None
    try:
        data = weekmap.compute(Path(a.dir), today, layout="cloud", now=now)
    except (ValueError, KeyError, TypeError) as e:
        data = {"week": None, "error": e.__class__.__name__}
    Path(a.out).write_text("<title>PA week map</title><p>See the Console.</p>")
    if a.json:
        Path(a.json).write_text(json.dumps(data, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
