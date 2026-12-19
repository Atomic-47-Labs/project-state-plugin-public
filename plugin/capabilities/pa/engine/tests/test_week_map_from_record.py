"""The week map rolled up from the day record (docs/PA-DAY-RECORD-SPEC.md section 6.2). Run: python3 -m unittest discover -s tests -v

One line a day of meetings held against planned, transcripts, work in and out and documents; the achievements as
their own row; a day without its close marked not closed; a week with no record keeps its rows as before. The
fixture is the day map's (test_day_map_from_record.py): Thu 19 Nov closed, Fri 20 Nov written but not closed.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # capabilities/pa/engine
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import weekmap  # noqa: E402
import test_day_map_from_record as F  # noqa: E402


def week(root):
    return weekmap.compute(root, dt.date(2026, 11, 21), now=F.NOW)


class WeekFromTheRecord(unittest.TestCase):
    def test_one_line_a_day_and_the_achievements_row(self):
        with tempfile.TemporaryDirectory() as d:
            w = week(F.build(Path(d)))
            self.assertEqual(w["record"], {"closed": 1, "recorded": 1})
            rec = {m["d"]: (m["label"], m["state"], m["detail"]["pill"]) for m in w["marks"] if m["layer"] == "record"}
            self.assertEqual(rec, {3: ("held 1 of 2 · 1 transcript · 2 in, 1 out · 1 doc", "ran", "Closed"),
                                   4: ("not closed · 1 held · 0 in, 0 out", "missed", "Not closed")})
            self.assertEqual([(m["d"], m["label"]) for m in w["marks"] if m["layer"] == "ach"], [(3, "Bid sent")])
            ids = [l["id"] for l in w["layers"]]
            self.assertEqual(ids[ids.index("work") + 1: ids.index("work") + 3], ["ach", "record"])
            self.assertEqual(next(l for l in w["layers"] if l["id"] == "record")["sub"], "1 closed · 1 not closed")

    def test_no_message_text_is_shown(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertNotIn("PRIVATE", json.dumps(week(F.build(Path(d)))))

    def test_a_week_without_the_record_keeps_its_rows(self):
        with tempfile.TemporaryDirectory() as d:
            root = F.build(Path(d))
            log = root / "logs" / "activity.ndjson"
            keep = [x for x in F.LOG if x["event"] not in ("pa.item.status", "pa.meeting.held", "pa.transcript.ready", "pa.conversation", "pa.achievement", "pa.day.closed")]
            log.write_text("\n".join(json.dumps(x) for x in keep) + "\n")
            w = week(root)
            self.assertEqual(w["record"], {"closed": 0, "recorded": 0})
            self.assertFalse({"ach", "record"} & {l["id"] for l in w["layers"]})


if __name__ == "__main__":
    unittest.main()
