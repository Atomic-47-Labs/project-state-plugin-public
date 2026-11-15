#!/usr/bin/env python3
"""The PA's own stats, for the Console's PA screen: runs, sources, drafts, automation, routines, the longer view.

    build-pa-stats.py <project-state dir> [--as-of ISO] --out page.html [--json data.json]

Computed from the files the PA syncs to the private project (engine/lib/stats.py); nothing estimated.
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
import stats  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--as-of")
    ap.add_argument("--out", required=True)
    ap.add_argument("--json")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.as_of[:10]) if a.as_of else dt.date.today()
    data = stats.compute(Path(a.dir), today, layout="cloud")
    Path(a.out).write_text("<title>PA stats</title><p>See the Console.</p>")
    if a.json:
        Path(a.json).write_text(json.dumps(data, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
