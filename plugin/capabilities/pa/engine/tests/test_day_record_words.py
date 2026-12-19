"""The routines' words for the day record (docs/PA-DAY-RECORD-SPEC.md). Run: python3 -m unittest discover -s tests -v

The shared blocks are pasted into each routine by hand, and copies drifted before (the evening routine's event list
lacked the weekly events). These tests hold every copy to the shared text, and check that each routine writes the
lines the day map is to be drawn from.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent.parent / "templates" / "cloud-routines"   # capabilities/pa/templates/cloud-routines


def text(name: str) -> str:
    return (HERE / name).read_text()


def log_block(t: str) -> str:
    lines = t.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith("LOG THE WORK."))
    j = i + 1
    while j < len(lines) and lines[j].startswith("- "):
        j += 1
    return "\n".join(lines[i:j])


SHARED_LOG = log_block(text("_format-and-log.md"))
LEDGER = {k: v.strip() for k, v in re.findall(r"## (\w+)\n\n(.*?)(?=\n## |\Z)", text("_ledger.md"), re.S)}
USES = {"pa-sweep.md": "full", "pa-scout.md": "full", "pa-evening.md": "full", "pa-worker.md": "worker", "pa-morning.md": "read", "pa-meeting-prep.md": "read"}


class TheSharedBlocks(unittest.TestCase):
    def test_every_routine_logs_by_the_same_rules(self):
        for f in sorted(HERE.glob("pa-*.md")):
            self.assertEqual(log_block(f.read_text()), SHARED_LOG, f"{f.name}: LOG THE WORK differs from _format-and-log.md")

    def test_every_routine_keeps_the_ledger_by_the_same_rules(self):
        for name, block in USES.items():
            self.assertIn(LEDGER[block], text(name), f"{name}: THE LEDGER differs from _ledger.md ## {block}")

    def test_the_log_names_every_day_record_event(self):
        for ev in ("pa.item.status", "pa.meeting.held", "pa.transcript.ready", "pa.conversation", "pa.achievement", "pa.day.closed", "pa.doc.written"):
            self.assertIn(ev, SHARED_LOG)
        self.assertIn("never message or transcript text", SHARED_LOG)

    def test_a_status_change_is_always_a_line(self):
        for block in ("full", "worker"):
            self.assertIn("When `status` changes, log_append pa.item.status", LEDGER[block])


class TheRoutines(unittest.TestCase):
    def test_the_morning_keeps_a_dated_plan(self):
        t = text("pa-morning.md")
        self.assertIn("pa/briefs/<today>.json", t)
        self.assertIn('"meetings": every meeting on today\'s calendar', t)
        self.assertIn("exactly THREE files", t)

    def test_meeting_prep_records_what_was_held(self):
        t = text("pa-meeting-prep.md")
        step0, step1 = t.index("0. AFTER MEETINGS"), t.index("1. THE CALENDAR")
        self.assertLess(step0, step1, "the after-meeting step runs before the early stop")
        for must in ("pa.meeting.held", "pa.transcript.ready", "Never read, quote or store the transcript itself", "held: the list"):
            self.assertIn(must, t)

    def test_the_evening_closes_the_day_last(self):
        t = text("pa-evening.md")
        close = t.index("8. THE DAY CLOSE")
        self.assertGreater(close, t.index("7. POST ONE MESSAGE"), "the day close runs after the post")
        for must in ("pa.conversation", "pa.achievement", "pa.day.closed", "never thread titles", "day close:"):
            self.assertIn(must, t[close:])
        self.assertLess(t.index("pa.achievement with id", close), t.index("log_append pa.day.closed", close), "day.closed is the last line")

    def test_the_day_close_counts_the_local_day_not_the_utc_date(self):
        # ts is UTC: in Vancouver, yesterday's evening lines (and yesterday's day close) carry today's UTC date.
        t = text("pa-evening.md")
        close = t[t.index("8. THE DAY CLOSE"):]
        self.assertIn("TODAY'S LINES are the log lines whose `ts` (always UTC) falls on TODAY in {{TIMEZONE_CITY}}", close)
        self.assertIn("since = the day before TODAY", close)
        self.assertNotIn("with since <TODAY>", close)

    def test_the_after_meeting_step_has_a_fixed_lookup_budget(self):
        t = text("pa-meeting-prep.md")
        step0 = t[t.index("0. AFTER MEETINGS"):t.index("1. THE CALENDAR")]
        self.assertIn("at most 4 lookups", step0)
        self.assertEqual(step0.count("one list_meetings call"), 1, "one transcript listing per run, not one per meeting")
        self.assertIn("one per run", step0)


if __name__ == "__main__":
    unittest.main()
