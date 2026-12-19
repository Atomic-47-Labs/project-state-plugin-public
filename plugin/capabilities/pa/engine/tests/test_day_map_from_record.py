"""The day map drawn from the day record (docs/PA-DAY-RECORD-SPEC.md sections 6.1 and 6.3). Run: python3 -m unittest discover -s tests -v

A closed day is drawn from its lines: meetings planned (the dated brief) against held, transcripts, work in and out,
documents, conversations and achievements, with a one-line summary. A day with lines and no close is labelled not
closed; a day with none keeps the older drawing, labelled rebuilt. Only titles, names and counts are shown.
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

import daymap  # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=-6))   # America/Regina


def z(day: int, h: float) -> str:
    return (dt.datetime(2026, 11, day, tzinfo=TZ) + dt.timedelta(hours=h)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


NOW = dt.datetime(2026, 11, 21, 11, 0, tzinfo=TZ)
HEADER = {"schema": 2, "counters": {"item": 3, "wp": {}}, "sweeps": [{"at": z(19, 9), "assignments": 0, "replies": 0, "added": 1, "closed": 0}]}
ITEMS = {"owed/L-1": {"id": "L-1", "kind": "owed-by-me", "title": "Send the deck", "date": z(19, 9.5), "status": "open"},
         "assignment/L-2_1.1": {"id": "L-2", "kind": "assignment", "title": "Draft the reply", "date": z(19, 10), "status": "reported", "wp": "WP-1"}}
BRIEF19 = {"schema": "pa-brief/cos-1", "date": "2026-11-19", "today": [{"when": "10:00", "title": "Client call"}, {"when": "Due", "title": "Weekly status"}],
           "meetings": [{"id": "ev1", "title": "Client call", "start": "10:00", "end": "11:00", "outside": True},
                        {"id": "ev2", "title": "Board prep", "start": "15:00", "end": "15:30", "outside": False}]}
LOG = [
    {"ts": z(19, 9.5), "event": "pa.item.added", "id": "L-1", "title": "Send the deck", "kind": "owed-by-me", "status": "open", "source": "mail", "summary": "PRIVATE-SUMMARY"},
    {"ts": z(19, 10), "event": "pa.item.added", "id": "L-2", "title": "Draft the reply", "kind": "assignment", "status": "waiting-worker", "wp": "WP-1", "source": "channel"},
    {"ts": z(19, 10), "event": "pa.assignment.received", "id": "WP-1", "item": "L-2", "title": "Draft the reply"},
    {"ts": z(19, 11.2), "event": "pa.meeting.held", "id": "ev1", "title": "Client call", "start": "10:02", "end": "10:48", "guests_n": 3, "outside": True},
    {"ts": z(19, 12), "event": "pa.transcript.ready", "id": "t1", "title": "Client call", "at": z(19, 11.5), "meeting": "ev1", "action_items_n": 3},
    {"ts": z(19, 12.5), "event": "pa.doc.written", "id": "doc1", "title": "Reply draft", "link": "https://example.test/doc", "by": "pa", "verb": "created"},
    {"ts": z(19, 13), "event": "pa.item.status", "id": "L-2", "title": "Draft the reply", "from": "waiting-worker", "to": "reported", "wp": "WP-1"},
    {"ts": z(19, 13), "event": "pa.assignment.reported", "id": "WP-1", "item": "L-2", "title": "Draft the reply", "summary": "PRIVATE-SUMMARY"},
    {"ts": z(19, 18.5), "event": "pa.conversation", "id": "slack:Mia:2026-11-19", "title": "Mia on Slack", "with": ["Mia"], "channel": "slack", "threads_n": 2, "items_n": 0},
    {"ts": z(19, 18.55), "event": "pa.achievement", "id": "ach:WP-0", "title": "Bid sent", "from": ["WP-0"]},
    {"ts": z(19, 18.6), "event": "pa.day.closed", "id": "2026-11-19", "title": "Day closed 2026-11-19", "planned_meetings_n": 2, "held_n": 1},
    {"ts": z(20, 10), "event": "pa.meeting.held", "id": "ev9", "title": "Stand-up", "start": "09:30", "end": "09:45", "guests_n": 4, "outside": False},
]


def build(root: Path) -> Path:
    for name, body in ITEMS.items():
        p = root / "signals" / "items" / f"{name}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(body))
    (root / "signals" / "ledger.json").write_text(json.dumps(HEADER))
    (root / "profile.yaml").write_text("person:\n  id: maya\n  timezone: America/Regina\n")
    (root / "briefs").mkdir()
    (root / "briefs" / "2026-11-19.json").write_text(json.dumps(BRIEF19))
    (root / "briefs" / "latest.json").write_text(json.dumps(dict(BRIEF19, date="2026-11-21", meetings=[])))
    (root / "logs").mkdir()
    (root / "logs" / "activity.ndjson").write_text("\n".join(json.dumps(x) for x in LOG) + "\n")
    return root


def day(root, d):
    return daymap.compute(root, dt.date(2026, 11, d), now=NOW)


class AClosedDay(unittest.TestCase):
    def test_drawn_from_its_record(self):
        with tempfile.TemporaryDirectory() as d:
            y = day(build(Path(d)), 19)
            self.assertEqual(y["record"], {"state": "closed", "label": "Closed",
                                           "summary": "Planned 2 meetings, held 1 · 1 transcript · 2 items in, 1 done · 1 document · 1 conversation · 1 achievement"})
            self.assertTrue(y["brief"]["today"], "the dated brief is that day's own plan")
            you = {m["key"]: m for m in y["marks"] if m["layer"] == "you"}
            held = you["mp0"]
            self.assertEqual((held["shape"], held["state"], held["h"], held["h2"]), ("bar", "ran", 10.033, 10.8), "held 10:02-10:48, solid")
            self.assertTrue(held["out"])
            self.assertEqual(you["mp1"]["state"], "next")
            self.assertTrue(you["mp1"]["label"].endswith("not held"))
            self.assertEqual(you["mp0-tr"]["shape"], "pip")
            self.assertEqual(you["mp0-tr"]["h"], 11.5, "the transcript at the time it arrived")
            self.assertNotIn("m0", you, "the brief's start-time row is not drawn twice")
            by = {k: [m["label"] for m in y["marks"] if m["layer"] == k] for k in ("in", "out", "docs", "conv", "ach")}
            self.assertEqual(by, {"in": ["Send the deck", "Draft the reply"], "out": ["Draft the reply"], "docs": ["Reply draft"],
                                  "conv": ["Mia · slack · 2 threads"], "ach": ["Bid sent"]}, "the received line for WP-1 is its item's, not drawn twice")
            self.assertEqual([l["id"] for l in y["layers"]], ["you", "due", "wait", "fit", "run", "in", "out", "docs", "conv", "ach", "tick"])
            self.assertEqual(y["layers"][0]["sub"], "planned 2 meetings, held 1")
            self.assertNotIn("Not closed", " ".join(y["limits"]))

    def test_the_list_is_exact_and_what_changed_is_marked(self):
        with tempfile.TemporaryDirectory() as d:
            y = day(build(Path(d)), 19)
            self.assertEqual(y["limits"], [], "every item on the list is on the record")
            fit = [m for m in y["marks"] if m["layer"] == "fit"]
            self.assertEqual([(m["key"], m.get("changed")) for m in fit], [("c-L-2", True)])

    def test_no_message_text_is_shown(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertNotIn("PRIVATE", json.dumps(day(build(Path(d)), 19)))


class NotClosedAndRebuilt(unittest.TestCase):
    def test_a_day_with_lines_and_no_close_is_not_closed(self):
        with tempfile.TemporaryDirectory() as d:
            y = day(build(Path(d)), 20)
            self.assertEqual((y["record"]["state"], y["record"]["label"]), ("recorded", "Not closed"))
            self.assertIn("Not closed", " ".join(y["limits"]))
            self.assertEqual([m["shape"] for m in y["marks"] if m["layer"] == "you"], ["bar"], "a meeting held without a plan is still drawn")

    def test_a_day_without_lines_keeps_the_older_drawing(self):
        with tempfile.TemporaryDirectory() as d:
            y = day(build(Path(d)), 18)
            self.assertEqual((y["record"]["state"], y["record"]["label"], y["record"]["summary"]), ("rebuilt", "Rebuilt, not recorded", None))
            self.assertIn("Rebuilt, not recorded", " ".join(y["limits"]))
            self.assertNotIn("in", [l["id"] for l in y["layers"]])

    def test_today_is_recorded_so_far(self):
        with tempfile.TemporaryDirectory() as d:
            root = build(Path(d))
            y = daymap.compute(root, dt.date(2026, 11, 20), now=dt.datetime(2026, 11, 20, 12, 0, tzinfo=TZ))
            self.assertFalse(y["past"])
            self.assertEqual(y["record"]["label"], "Recorded so far")


if __name__ == "__main__":
    unittest.main()


class ReviewFindings(unittest.TestCase):
    """Each case the tier B review found (2026-12-14), held in place."""

    def with_log(self, extra, brief=None):
        d = tempfile.mkdtemp()
        root = build(Path(d))
        if brief is not None:
            (root / "briefs" / "2026-11-19.json").write_text(json.dumps(brief))
        (root / "logs" / "activity.ndjson").write_text("\n".join(json.dumps(x) for x in LOG + extra) + "\n")
        return root

    def test_finished_work_counts_once(self):
        root = self.with_log([{"ts": z(19, 16), "event": "pa.assignment.closed", "id": "WP-1", "item": "L-2", "title": "Draft the reply"},
                              {"ts": z(19, 16), "event": "pa.item.archived", "id": "L-2", "wp": "WP-1", "title": "Draft the reply", "status": "closed", "how": "done"}])
        y = day(root, 19)
        self.assertEqual([m["label"] for m in y["marks"] if m["layer"] == "out"], ["Draft the reply"])
        self.assertIn("1 done", y["record"]["summary"])

    def test_without_a_plan_only_the_held_row_gives_way(self):
        root = self.with_log([], brief={"date": "2026-11-19", "today": [{"when": "10:00", "title": "Client call"}, {"when": "15:00", "title": "Board prep"}]})
        you = [m for m in day(root, 19)["marks"] if m["layer"] == "you" and m["shape"] != "pip"]
        self.assertEqual(sorted((m["shape"], m["label"]) for m in you), [("bar", "10:02 Client call"), ("pill", "15:00 Board prep")])

    def test_a_held_meeting_whose_plan_has_no_start_is_still_drawn(self):
        b = dict(BRIEF19, meetings=[dict(BRIEF19["meetings"][0], start=None), BRIEF19["meetings"][1]])
        you = {m["key"]: m for m in day(self.with_log([], brief=b), 19)["marks"] if m["layer"] == "you"}
        self.assertEqual((you["mp0"]["shape"], you["mp0"]["h"]), ("bar", 10.033))

    def test_odd_fields_do_not_break_the_map(self):
        root = self.with_log([{"ts": z(19, 18.52), "event": "pa.conversation", "id": "mail:x", "with": [{"name": "Ana"}, None], "channel": "mail", "threads_n": "2"},
                              {"ts": z(19, 18.53), "event": "pa.conversation", "id": "mail:y", "with": "Mia Smith", "channel": "mail", "threads_n": 1},
                              {"ts": z(19, 18.56), "event": "pa.achievement", "id": "ach:z", "title": "Z", "from": [None, "WP-9"]}],
                             brief=dict(BRIEF19, meetings=5))
        y = day(root, 19)
        conv = sorted(m["label"] for m in y["marks"] if m["layer"] == "conv")
        self.assertEqual(conv, ["Ana · mail · 2 threads", "Mia Smith · mail · 1 thread", "Mia · slack · 2 threads"])

    def test_held_counts_the_plan_and_names_the_rest(self):
        root = self.with_log([{"ts": z(19, 17), "event": "pa.meeting.held", "id": "ev7", "title": "Drop-in", "start": "16:00", "end": "16:30"}])
        self.assertTrue(day(root, 19)["record"]["summary"].startswith("Planned 2 meetings, held 1, 1 more held"))

    def test_a_late_close_does_not_open_the_next_day(self):
        root = self.with_log([{"ts": z(21, 0.3), "event": "pa.day.closed", "id": "2026-11-20", "title": "Day closed 2026-11-20"}])
        import ledger_items as L
        import stats
        lines = L.activity(stats.Files(root))
        self.assertEqual(L.day_state(lines, dt.date(2026, 11, 20), TZ), "closed")
        self.assertEqual(L.day_state(lines, dt.date(2026, 11, 21), TZ), "rebuilt")

    def test_a_reopened_item_is_open_on_later_days(self):
        import ledger_items as L
        t = lambda d, h: L.when(z(d, h))
        lines = [{"event": "pa.item.added", "id": "I1", "status": "open", "at": t(16, 9), "happened": t(16, 9)},
                 {"event": "pa.item.status", "id": "I1", "from": "open", "to": "closed", "at": t(17, 9), "happened": t(17, 9)},
                 {"event": "pa.item.status", "id": "I1", "from": "closed", "to": "open", "at": t(18, 9), "happened": t(18, 9)}]
        item = {"id": "I1", "kind": "owed-by-me", "title": "x", "date": z(16, 9), "status": "open"}
        self.assertEqual([i["status"] for i in L.as_of([item], lines, t(19, 23))[0]], ["open"])
        self.assertEqual(L.as_of([item], lines, t(17, 12))[0], [], "closed on the 17th")
