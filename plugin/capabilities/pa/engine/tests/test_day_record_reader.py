"""The day record, read (docs/PA-DAY-RECORD-SPEC.md section 10 step 2). Run: python3 -m unittest discover -s tests -v

`day_lines` gives one day's lines in the person's own time, by when each thing happened; `day_state` says whether a
day is closed, recorded but not closed, or rebuilt; `as_of` gives each item's exact status from its pa.item.added and
pa.item.status lines and rebuilds only the items the record does not cover. Fixed fixtures, America/Regina (UTC-6).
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

import ledger_items as L  # noqa: E402
import stats  # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=-6))


def z(day: int, h: float) -> str:
    """A local hour on a day of November 2026 as the UTC timestamp the server stores."""
    return (dt.datetime(2026, 11, day, tzinfo=TZ) + dt.timedelta(hours=h)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def end(day: int, h: float = 23.99) -> dt.datetime:
    return dt.datetime(2026, 11, day, tzinfo=TZ) + dt.timedelta(hours=h)


ITEMS = {   # on the list now
    "assignment/L-A_1.1": {"id": "L-A", "kind": "assignment", "title": "Back-schedule", "date": z(18, 9), "status": "reported", "wp": "WP-1"},
    "owed/L-B": {"id": "L-B", "kind": "owed-by-me", "title": "Older ask", "date": z(17, 9), "status": "open"},
    "owed/L-C": {"id": "L-C", "kind": "owed-by-me", "title": "Closed by a status line", "date": z(19, 13), "status": "closed"},
    "promise/L-D": {"id": "L-D", "kind": "promise", "title": "Changed once", "date": z(16, 9), "status": "open"},
}
LOG = [
    {"ts": z(16, 10), "event": "pa.meeting.held", "id": "ev0", "title": "Backfilled call", "backfill": True, "at": z(16, 9)},
    {"ts": z(18, 9), "event": "pa.item.added", "id": "L-A", "title": "Back-schedule", "kind": "assignment", "status": "question", "wp": "WP-1"},
    {"ts": z(19, 10), "event": "pa.item.status", "id": "L-D", "title": "Changed once", "from": "asked", "to": "open"},
    {"ts": z(19, 11), "event": "pa.item.status", "id": "L-A", "title": "Back-schedule", "from": "question", "to": "waiting-worker", "wp": "WP-1"},
    {"ts": z(19, 13), "event": "pa.item.added", "id": "L-C", "title": "Closed by a status line", "kind": "owed-by-me", "status": "open"},
    {"ts": z(19, 15), "event": "pa.item.status", "id": "L-A", "title": "Back-schedule", "from": "waiting-worker", "to": "reported", "wp": "WP-1"},
    {"ts": z(19, 15.5), "event": "pa.meeting.held", "id": "ev1", "title": "Client call", "start": "14:00", "end": "15:00", "guests_n": 3, "outside": True},
    {"ts": z(19, 18.6), "event": "pa.day.closed", "id": "2026-11-19", "title": "Day closed 2026-11-19", "held_n": 1},   # 00:36 UTC on the 20th
    {"ts": z(20, 8), "event": "pa.transcript.ready", "id": "t1", "title": "Client call", "at": z(19, 16), "meeting": "ev1", "action_items_n": 2},
    {"ts": z(20, 9), "event": "pa.item.status", "id": "L-C", "title": "Closed by a status line", "from": "open", "to": "closed"},
    {"ts": z(20, 10), "event": "pa.meeting.held", "id": "ev2", "title": "Stand-up", "start": "09:30", "end": "09:45", "guests_n": 4, "outside": False},
    {"ts": z(20, 11), "event": "pa.item.archived", "id": "L-E", "title": "Archived, never on the record", "kind": "owed-by-me", "status": "closed", "date": z(15, 9), "closed_at": z(20, 11)},
]


def lines(since=None):
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for name, body in ITEMS.items():
            p = root / "signals" / "items" / f"{name}.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(body))
        (root / "logs").mkdir()
        (root / "logs" / "activity.ndjson").write_text("\n".join(json.dumps(x) for x in LOG) + "\n{broken\n")
        f = stats.Files(root)
        return L.load(f)["items"], L.activity(f, since=since)


class DayLines(unittest.TestCase):
    def test_a_day_is_the_local_day_by_when_it_happened(self):
        _, ls = lines()
        nineteenth = [x["id"] for x in L.day_lines(ls, dt.date(2026, 11, 19), TZ)]
        self.assertIn("2026-11-19", nineteenth, "the close written at 18:36 local is the 19th's, though its UTC date is the 20th")
        self.assertIn("t1", nineteenth, "a transcript found the next morning falls on the day of the meeting")
        self.assertNotIn("t1", [x["id"] for x in L.day_lines(ls, dt.date(2026, 11, 20), TZ)])
        self.assertEqual([x["id"] for x in L.day_lines(ls, dt.date(2026, 11, 16), TZ)], ["ev0"], "a backfilled line sits on its historical day")
        times = [x["happened"] for x in L.day_lines(ls, dt.date(2026, 11, 19), TZ)]
        self.assertEqual(times, sorted(times), "oldest first")

    def test_the_lines_own_at_is_kept_apart_from_when_it_was_written(self):
        _, ls = lines()
        t1 = next(x for x in ls if x["id"] == "t1")
        self.assertEqual(t1["at"], L.when(z(20, 8)))
        self.assertEqual(t1["happened"], L.when(z(19, 16)))

    def test_since_leaves_out_older_lines(self):
        utc_20th = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
        _, ls = lines(since=utc_20th)
        self.assertTrue(all(x["at"] >= utc_20th for x in ls))
        self.assertEqual([x["id"] for x in ls], ["2026-11-19", "t1", "L-C", "ev2", "L-E"], "the 19th's close was written after 00:00 UTC on the 20th")


class DayState(unittest.TestCase):
    def test_closed_recorded_or_rebuilt(self):
        _, ls = lines()
        self.assertEqual(L.day_state(ls, dt.date(2026, 11, 19), TZ), "closed")
        self.assertEqual(L.day_state(ls, dt.date(2026, 11, 20), TZ), "recorded", "lines but no close: drawn as not closed")
        self.assertEqual(L.day_state(ls, dt.date(2026, 11, 17), TZ), "rebuilt")
        self.assertEqual(L.day_state(ls, dt.date(2026, 11, 16), TZ), "recorded", "a backfilled meeting is a record line")

    def test_the_record_starts_at_its_first_live_line(self):
        _, ls = lines()
        self.assertEqual(L.record_start(ls), L.when(z(19, 10)), "the backfilled line on the 16th is not the record starting")
        self.assertIsNone(L.record_start([]))


class ExactAsOf(unittest.TestCase):
    def status(self, at):
        items, ls = lines()
        got, limits = L.as_of(items, ls, at)
        return {it["id"]: (it["status"], it["status_from"]) for it in got}, limits

    def test_each_status_is_the_one_it_had_then(self):
        by, _ = self.status(end(19, 12))
        self.assertEqual(by["L-A"], ("waiting-worker", "record"), "changed at 11:00, reported only at 15:00")
        self.assertEqual(self.status(end(18))[0]["L-A"], ("question", "record"), "the status it was added with")
        self.assertEqual(self.status(end(19))[0]["L-A"], ("reported", "record"))
        self.assertEqual(self.status(end(18))[0]["L-D"], ("asked", "record"), "before its first change: that change's `from`")
        self.assertEqual(by["L-D"], ("open", "record"))

    def test_a_status_line_to_a_finished_status_closes_the_item(self):
        self.assertEqual(self.status(end(19))[0]["L-C"], ("open", "record"))
        self.assertNotIn("L-C", self.status(end(20, 12))[0])

    def test_what_the_record_does_not_cover_is_rebuilt_and_said_so(self):
        by, limits = self.status(end(19))
        self.assertEqual(by["L-B"], ("open", "rebuilt"))
        self.assertEqual(by["L-E"], ("open", "rebuilt"), "archived on the 20th with no record lines: open on the 19th")
        self.assertEqual(limits, ["2 of 5 items began before the day record, so their status is rebuilt from their own dates and may show further along than it was that day."])

    def test_with_no_record_the_old_rebuild_stands(self):
        items, ls = lines()
        old = [x for x in ls if x["event"] not in L.RECORD and x["event"] != "pa.item.added"]
        got, limits = L.as_of(items, old, end(19))
        self.assertTrue(all(it["status_from"] == "rebuilt" for it in got))
        self.assertTrue(limits[0].startswith("Rebuilt from each item's own dates"))


if __name__ == "__main__":
    unittest.main()
