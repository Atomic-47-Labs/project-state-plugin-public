#!/usr/bin/env python3
"""The day map, for the Console's PA screen: one day as layers over time. The calendar, the open time and what could
go in it, what is due and late, what waits on the person, and what the PA did.

    build-pa-day.py <project-state dir> [--as-of ISO] [--day] --out page.html [--json data.json]

Computed from the files the PA syncs to the private project (engine/lib/daymap.py). A suggestion is never on the
calendar, and a slot with no record is shown as not run, never filled in. This runs only over the person's own
private project.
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
import daymap  # noqa: E402
from pa_lib import parse_ts  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--as-of")
    ap.add_argument("--out", required=True)
    ap.add_argument("--json")
    ap.add_argument("--day", action="store_true", help="the --as-of date was asked for: draw that day, even yesterday")
    a = ap.parse_args()
    now = parse_ts(a.as_of) if a.as_of and len(a.as_of) > 10 else None
    try:
        # the person's own day, not the server's: 01:00 UTC is still yesterday in Vancouver
        import yaml
        from pa_lib import local_date_of, local_today
        try:
            tz = ((yaml.safe_load((Path(a.dir) / "pa" / "profile.yaml").read_text()) or {}).get("person") or {}).get("timezone")
        except (OSError, yaml.YAMLError):
            tz = None
        asked = dt.date.fromisoformat(a.as_of[:10]) if a.as_of else None
        if now is not None:
            today = local_date_of(a.as_of, tz) or asked
        elif a.day and asked is not None:
            today = asked             # the person picked this day (the Console's earlier/later arrows)
        elif asked is None or abs((local_today(tz) - asked).days) <= 1:
            today = local_today(tz)   # the server passes its own (UTC) date: within a day of the person's, it means "today"
        else:
            today = asked             # a day in the past or a frozen demonstration date: its record, as of the end of it
        data = daymap.compute(Path(a.dir), today, layout="cloud", now=now)
    except (ValueError, KeyError, TypeError) as e:
        data = {"date": None, "error": e.__class__.__name__}
    Path(a.out).write_text("<title>PA day map</title><p>See the Console.</p>")
    if a.json:
        Path(a.json).write_text(json.dumps(data, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
