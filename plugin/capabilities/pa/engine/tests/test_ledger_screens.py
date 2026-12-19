"""The day map, the week map and the stats, read from the chief-of-staff ledger. Run: python3 -m unittest discover -s tests -v

When the project keeps the per-item ledger the three screens are computed from it: the items, the ledger header, the
morning brief and the pa.* lines of the activity log. A run on file is never shown as missed, a day with no record is
never shown as a run, a brief from another day is named and not drawn, and only an item's one-line title is shown.
Without a ledger the screens behave as before (test_daymap.py, test_pa.py).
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
import ledger_items as L  # noqa: E402
import stats  # noqa: E402
import weekmap  # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=-6))            # America/Regina, no daylight saving
TODAY = dt.date(2026, 11, 20)                       # a Friday
NOW = dt.datetime(2026, 11, 20, 11, 0, tzinfo=TZ)   # 17:00 UTC


def z(day: int, h: float) -> str:
    """A local hour on a day of November 2026 as the UTC timestamp the routines store."""
    return (dt.datetime(2026, 11, day, tzinfo=TZ) + dt.timedelta(hours=h)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


HEADER = {"schema": 2, "cursor": {"slack_ts": "1795270715.000000", "gmail_epoch": 1795270715}, "counters": {"item": 9, "wp": {"20261118": 2, "20261119": 3, "20261120": 1}},
          "sweeps": [{"at": z(19, 16.5), "assignments": 0, "replies": 0, "added": 0, "closed": 0, "note": "PRIVATE-NOTE"},
                     {"at": z(20, 8.25), "assignments": 1, "replies": 0, "added": 1, "closed": 0}, {"at": z(20, 9.5), "assignments": 0, "replies": 0, "added": 0, "closed": 0}],
          "scout": {"last": z(20, 9.65), "found": 1, "posted": 1}, "morning": {"last": z(20, 5.5), "link": "https://example.test/brief"},
          "evening": {"last": z(19, 18.5), "drafts": 0, "meetings": 3, "decisions": 1, "link": "https://example.test/prep"},
          "meeting_prep": {"done": [{"at": "2026-11-19T08:47", "id": "ev1", "start": "2026-11-19T09:00"}, {"at": "2026-11-20T09:47", "id": "ev2", "start": "2026-11-20T10:00"}]}}
ITEMS = {
    "owed/L-20261118-001": {"id": "L-20261118-001", "kind": "owed-by-me", "title": "Choose the shortlist", "date": z(18, 9), "status": "asked", "where": "slack:C1/1.2"},
    "promise/L-20261119-002": {"id": "L-20261119-002", "kind": "promise", "title": "Prepare the team for the visit", "owner": "Allan Wong", "date": z(19, 14), "status": "open"},
    "assignment/L-20261120-003_1795.1": {"id": "L-20261120-003", "kind": "assignment", "title": "Whose name goes on the disclosure", "owner": "Sam", "date": z(20, 8.2), "status": "question",
                                         "question": "PRIVATE-QUESTION", "wp": "WP-20261120-001", "where": "https://example.test/thread"},
    "assignment/L-20261119-004_1795.2": {"id": "L-20261119-004", "kind": "assignment", "title": "Back-schedule for the bid", "owner": "Ana Ruiz", "date": z(19, 10), "status": "reported",
                                         "result": "PRIVATE-RESULT", "wp": "WP-20261119-002"},
    "assignment/L-20261120-005_1795.3": {"id": "L-20261120-005", "kind": "assignment", "title": "Find competitors", "owner": "David", "date": z(20, 10.5), "status": "waiting-worker", "wp": "WP-20261120-002"},
}
BRIEF = {"schema": "pa-brief/cos-1", "date": str(TODAY), "late_total": 7,
         "today": [{"when": "09:00", "title": "Stand-up", "sub": "Internal", "sev": "clear", "pill": "Internal"}, {"when": "14:00", "title": "Client onboarding", "sub": "Guests", "sev": "watch", "pill": "Guests"},
                   {"when": "Due", "title": "Weekly status", "sub": "portal", "sev": "watch", "pill": "Due today"}],
         "decisions": [{"when": "21 days", "title": "Is the CRM in scope?", "sub": "needed by 30 Oct", "sev": "critical", "pill": "Overdue",
                        "detail": {"title": "Revisit the scope", "what": "Open decision past needed-by", "why": "It blocks the go", "prompt": "Help me decide the scope.", "record": {"path": "decisions/x.yaml", "project": "o/p"}}}],
         "late": [{"when": "51 days", "title": "Model validation", "sub": "M06", "sev": "at-risk", "pill": "Late"}]}
LOG = [{"ts": z(17, 6), "event": "orchestrator.digest", "summary": "not the PA's"},
       {"ts": z(18, 9.1), "event": "pa.assignment.received", "id": "WP-20261118-001", "summary": "PRIVATE-SUMMARY"},
       {"ts": z(18, 12.1), "event": "pa.assignment.reported", "id": "WP-20261118-001", "summary": "PRIVATE-SUMMARY"},
       {"ts": z(19, 10), "event": "pa.assignment.received", "id": "WP-20261119-002"}, {"ts": z(19, 15), "event": "pa.assignment.reported", "id": "WP-20261119-002"},
       {"ts": z(19, 15.5), "event": "pa.finding.posted", "id": "L-20261119-002"}, {"ts": z(20, 8.3), "event": "pa.assignment.received", "id": "WP-20261120-001"},
       {"ts": z(20, 9), "event": "pa.assignment.closed", "id": "WP-20261118-001"},
       {"ts": z(20, 9.1), "event": "pa.item.archived", "id": "L-20261118-009", "summary": "An ask that was answered", "kind": "owed-by-me", "status": "closed", "closed_at": z(20, 9)},
       {"ts": z(20, 9.2), "event": "pa.items.archived", "items": [{"id": "L-20261118-007", "kind": "assignment", "what": "An older one", "state": "closed", "since": z(18, 9)}]}]


def build(root: Path, cloud: bool = False, brief=BRIEF, ledger: bool = True) -> Path:
    base = root / "pa" if cloud else root
    (base / "signals").mkdir(parents=True, exist_ok=True)
    (base / "profile.yaml").write_text("person:\n  id: maya\n  timezone: America/Regina\n")
    if ledger:
        for name, body in ITEMS.items():
            p = base / "signals" / "items" / f"{name}.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(body))
        (base / "signals" / "ledger.json").write_text(json.dumps(HEADER))
    if brief is not None:
        (base / "briefs").mkdir(exist_ok=True)
        (base / "briefs" / "latest.json").write_text(json.dumps(brief))
    (root / "logs").mkdir(exist_ok=True)
    (root / "logs" / "activity.ndjson").write_text("\n".join(json.dumps(x) for x in LOG) + "\n{broken\n")
    return root


class Shared(unittest.TestCase):
    def test_the_log_reader_keeps_pa_lines_and_survives_a_broken_one(self):
        with tempfile.TemporaryDirectory() as d:
            f = stats.Files(build(Path(d)))
            lines = L.activity(f)
            self.assertEqual(len(lines), len(LOG) - 1)
            self.assertEqual({x["id"] for x in L.archived(lines)}, {"L-20261118-009", "L-20261118-007"})
            self.assertEqual(sorted(L.report_hours(lines)), [3.0, 5.0], "the third assignment has no reported line and is left out")
            self.assertEqual(L.median_report_hours(lines), 4.0)
            wk = L.counted(lines, dt.datetime(2026, 11, 16, tzinfo=TZ), dt.datetime(2026, 11, 23, tzinfo=TZ))
            self.assertEqual(wk, {"received": 3, "reported": 2, "closed": 1, "findings": 1, "questions": 0})
            self.assertEqual(L.activity(stats.Files(Path(d) / "nowhere")), [])
            self.assertIsNone(L.median_report_hours([]))

    def test_a_day_has_a_record_only_when_a_file_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            f = stats.Files(build(Path(d)))
            recs = L.day_records(L.load(f)["header"], L.activity(f), TZ)
            self.assertEqual(sorted(recs), [dt.date(2026, 11, d_) for d_ in (18, 19, 20)], "the 17th has only another skill's line: no record")
            self.assertEqual(L.summary(recs[dt.date(2026, 11, 19)]), "1 sweep · evening prep · 1 meeting prep · 3 packages · 3 logged")
            self.assertEqual(recs[dt.date(2026, 11, 19)][0]["kind"], "meeting-prep", "a time written without a zone is the person's own")


class APastDay(unittest.TestCase):
    """Yesterday's day map is the list as it stood at the end of yesterday, rebuilt from the items' own dates."""

    def test_the_list_as_it_stood(self):
        with tempfile.TemporaryDirectory() as d:
            f = stats.Files(build(Path(d)))
            led, lines = L.load(f), L.activity(f)
            got, limits = L.as_of(led["items"], lines, dt.datetime(2026, 11, 19, 12, 0, tzinfo=TZ))
            by = {it["id"]: it["status"] for it in got}
            self.assertEqual(by, {"L-20261118-001": "asked", "L-20261119-004": "working", "L-20261118-007": "working"},
                             "begun by noon on the 19th; the bid was reported at 15:00, the older one archived on the 20th")
            self.assertEqual(len(limits), 2, "the archived ask carries no start date and is named as left out")

    def test_yesterdays_day_map(self):
        with tempfile.TemporaryDirectory() as d:
            root = build(Path(d))
            y = daymap.compute(root, TODAY - dt.timedelta(days=1), now=NOW)
            by = {k: [m["key"] for m in y["marks"] if m["layer"] == k] for k in ("wait", "fit", "run", "you", "due")}
            self.assertEqual((y["date"], y["past"], y["now"]), ("2026-11-19", True, 24.0))
            self.assertEqual(by, {"wait": ["w-L-20261118-001", "w-L-20261119-002"], "fit": ["c-L-20261119-004"], "run": ["p-L-20261118-007"], "you": [], "due": []})
            self.assertEqual([r["title"] for r in y["resolve"]][-1], "What ran that day")
            self.assertTrue("".join(y["verdict_parts"]).startswith("2 items waited on you"))
            self.assertTrue(y["limits"])
            later = daymap.compute(root, TODAY, now=NOW + dt.timedelta(days=1))
            self.assertTrue(later["past"] and later["brief"]["today"], "the brief on file is that day's own")
            self.assertTrue("".join(later["verdict_parts"]).endswith("in that morning's brief."))
            self.assertEqual(later["next"]["headline"], "no more meetings that day")
            today = daymap.compute(root, TODAY, now=NOW)
            self.assertFalse(today["past"])
            self.assertEqual(len([m for m in today["marks"] if m["layer"] == "wait"]), 3, "today keeps the list as it stands")


class DayFromTheLedger(unittest.TestCase):
    def day(self, root, **kw):
        return daymap.compute(root, TODAY, now=NOW, **kw)

    def test_items_brief_and_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self.day(build(Path(tmp)))
            self.assertEqual((d["source"], d["ran"], d["brief"]), ("ledger", True, {"date": str(TODAY), "today": True}))
            by = {}
            for m in d["marks"]:
                by.setdefault(m["layer"], []).append(m)
            self.assertEqual([m["key"] for m in by["wait"]], ["w-L-20261118-001", "w-L-20261119-002", "w-L-20261120-003"], "oldest first")
            self.assertEqual([m["key"] for m in by["fit"]], ["c-L-20261119-004"])
            self.assertEqual([m["key"] for m in by["run"]], ["p-L-20261120-005"])
            first = by["wait"][0]
            self.assertTrue(first["label"].startswith("2 days · Choose the shortlist"))
            self.assertEqual(first["h"], 7.0, "an older item sits at the left edge")
            self.assertAlmostEqual(by["wait"][2]["h"], 8.2, places=2)
            facts = {x["k"]: x["v"] for x in by["wait"][2]["detail"]["facts"]}
            self.assertEqual((facts["With"], facts["Link"], facts["Package"]), ("Sam", "https://example.test/thread", "WP-20261120-001"))
            self.assertEqual({x["k"]: x["v"] for x in first["detail"]["facts"]}["Where"], "slack:C1/1.2")
            self.assertEqual([(m["label"], m["state"]) for m in by["you"]], [("09:00 Stand-up", "yours"), ("14:00 Client onboarding", "next")])
            self.assertEqual(sorted(m["key"] for m in by["due"]), ["d2", "l0", "q0"])
            q = next(m for m in by["due"] if m["key"] == "q0")
            self.assertEqual((q["detail"]["record"]["path"], q["detail"]["what"]), ("decisions/x.yaml", "Open decision past needed-by"))
            self.assertEqual(sum(1 for m in by["tick"] if m["shape"] == "pip"), 2, "today's two sweeps; yesterday's is not today's")
            self.assertEqual(sorted(m["label"] for m in by["tick"] if m["shape"] == "pill"), ["05:30 morning brief", "09:39 scout", "09:47 meeting prep"])
            self.assertEqual([r["title"] for r in d["resolve"]], ["Waiting on you", "Your PA's work", "What ran today"])
            self.assertEqual(len(d["resolve"][2]["rows"]), 4)
            self.assertNotIn("has not run", json.dumps(d))
            self.assertEqual("".join(d["verdict_parts"]), "3 items wait on you, the oldest for 2 days; 2 meetings and 2 due or to decide in this morning's brief.")
            self.assertEqual((d["next"]["key"], d["next"]["headline"]), ("w-L-20261118-001", "3h 00m before Client onboarding"))
            self.assertEqual((d["fit"]["open"], d["fit"]["segs"]), ("–", []), "the brief has no meeting lengths: open time is not worked out")
            self.assertIn("length", d["fit"]["unknown"])
            self.assertEqual([l["id"] for l in d["layers"]], ["you", "due", "wait", "fit", "run", "tick"])

    def test_a_brief_from_another_day_is_named_not_drawn(self):
        for brief, words in ((dict(BRIEF, date="2026-11-19"), "the one on file is for 2026-11-19"), (None, "no morning brief for today")):
            with tempfile.TemporaryDirectory() as tmp:
                d = self.day(build(Path(tmp), brief=brief))
                self.assertFalse(any(m["layer"] in ("you", "due") for m in d["marks"]))
                self.assertIn(words, "".join(d["verdict_parts"]))
                self.assertIn("no morning brief for today", "".join(d["verdict_parts"]))
                you = next(l for l in d["layers"] if l["id"] == "you")
                self.assertIn("not an empty day", you["detail"]["what"])
                self.assertEqual(len([m for m in d["marks"] if m["layer"] == "wait"]), 3, "the list does not depend on the brief")

    def test_only_titles_are_shown_and_the_cloud_layout_reads_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = daymap.compute(build(Path(tmp), cloud=True), TODAY, layout="cloud", now=NOW)
            text = json.dumps(d)
            self.assertNotIn("PRIVATE", text)
            w = next(m for m in d["marks"] if m["key"] == "w-L-20261120-003")
            self.assertEqual(w["detail"]["record"], {"path": "pa/signals/items/assignment/L-20261120-003_1795.3".replace("_1795.3", "_1795.1") + ".json", "label": "Open the item"})
            self.assertEqual(w["detail"]["source"], w["detail"]["record"]["path"])


class WeekFromTheLedger(unittest.TestCase):
    def test_a_day_with_a_record_is_not_missed_and_a_day_without_is_not_a_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = weekmap.compute(build(Path(tmp)), TODAY, now=NOW)
            self.assertEqual(w["source"], "ledger")
            self.assertNotIn("net", [l["id"] for l in w["layers"]])
            day = {m["d"]: m for m in w["marks"] if m["layer"] == "tick" and m["shape"] == "summary"}
            self.assertEqual({d_: m["state"] for d_, m in day.items()}, {0: "before", 1: "before", 2: "ran", 3: "ran", 4: "ran"})
            self.assertEqual((day[0]["label"], day[1]["label"]), ("no record", "no record"))
            self.assertEqual(day[2]["label"], "2 packages · 2 logged")
            self.assertEqual(day[3]["label"], "1 sweep · evening prep · 1 meeting prep · 3 packages · 3 logged")
            self.assertFalse([m for m in w["marks"] if m["layer"] in ("run", "tick") and m["state"] == "missed"], "nothing is drawn as missed on a day with a record")
            self.assertEqual(sorted(m["label"] for m in w["marks"] if m["layer"] == "run"), ["05:30 morning brief", "09:39 scout", "1 meeting prep", "1 meeting prep", "18:30 evening prep"])
            self.assertEqual(sorted(m["label"] for m in w["marks"] if m["layer"] == "pages"), ["Evening prep", "My day"])
            self.assertEqual(sum(1 for m in w["marks"] if m["shape"] == "pip"), 3)
            rows = {r["title"]: r["pill"] for r in w["resolve"][2]["rows"]}
            self.assertEqual((rows["Weekdays with a record"], rows["Sweeps on file"], rows["Packages numbered"], rows["Lines in the activity log"]), ("3 of 3", "3", "6", "9"))
            self.assertTrue("".join(w["verdict_parts"]).startswith("Your PA left a record on 3 of 3 weekdays so far; "))
            self.assertNotIn("PRIVATE", json.dumps(w))

    def test_a_gap_after_the_first_record_is_no_record_not_a_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build(Path(tmp))
            head = dict(HEADER, counters={"item": 9, "wp": {"20261118": 2}}, sweeps=[], scout={}, morning={}, evening={}, meeting_prep={"done": []})
            (root / "signals" / "ledger.json").write_text(json.dumps(head))
            (root / "logs" / "activity.ndjson").write_text(json.dumps(LOG[1]) + "\n")
            w = weekmap.compute(root, TODAY, now=NOW)
            day = {m["d"]: (m["state"], m["label"]) for m in w["marks"] if m["layer"] == "tick" and m["shape"] == "summary"}
            self.assertEqual(day[3], ("missed", "no record"))
            self.assertNotIn(4, day, "today is not over at 11:00: it is neither a run nor a gap yet")
            self.assertEqual(day[2][0], "ran")
            self.assertEqual({r["title"]: r["pill"] for r in w["resolve"][2]["rows"]}["Weekdays with a record"], "1 of 2")
            self.assertIn("not a claim that nothing ran", next(m for m in w["marks"] if m["d"] == 3 and m["layer"] == "tick")["detail"]["why"])


class StatsFromTheLedger(unittest.TestCase):
    def test_every_number_is_traceable(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = stats.compute(build(Path(tmp)), TODAY, now=NOW)
            t = {x["l"]: x for x in s["tiles"]}
            self.assertEqual(list(t), ["Waiting on you", "Results to confirm", "Open items", "Received · reported · closed", "Findings posted", "Median time to report"])
            self.assertEqual((t["Waiting on you"]["v"], t["Waiting on you"]["s"]), ("3", "Oldest 2 days"))
            self.assertEqual((t["Results to confirm"]["v"], t["Results to confirm"]["s"]), ("1", "Oldest 1 day"))
            self.assertEqual((t["Open items"]["v"], t["Open items"]["s"]), ("5", "3 assignments · 1 ask · 1 promise"))
            self.assertIn({"k": "assignment", "v": "1 question, 1 reported, 1 waiting-worker"}, t["Open items"]["detail"]["facts"])
            self.assertEqual(t["Received · reported · closed"]["v"], "3 · 2 · 1")
            self.assertEqual(t["Findings posted"]["v"], "1")
            self.assertEqual((t["Median time to report"]["v"], t["Median time to report"]["s"]), ("4 h", "Across 2 assignments"))
            self.assertTrue(all(x["detail"]["source"] for x in s["tiles"]))
            states = {x["date"][-2:]: x["state"] for x in s["days"]}
            self.assertEqual((states["17"], states["18"], states["19"], states["20"]), ("before", "ran", "ran", "ran"))
            self.assertEqual("".join(s["verdict_parts"]), "3 items wait on you; your PA left a record on 3 of 3 working days.")
            self.assertEqual([r["title"] for r in s["routines"]], ["Sweep", "Scout", "Morning brief", "Evening prep", "Meeting prep", "Flight log"])
            self.assertEqual(s["routines"][5]["pill"], "No record", "no weekly run in the header yet")
            self.assertIn("3 on file", s["routines"][0]["sub"])
            self.assertEqual([r["title"] for r in s["sources"]], ["Slack (sweeps)", "Mail (sweeps)"])
            self.assertTrue(s["sources"][0]["sub"].startswith("Read up to 2026-"))
            for k in ("as_of", "started", "verdict", "tiles", "days", "drafts", "decided", "sources", "ladder", "routines", "longer"):   # what the Console page reads
                self.assertIn(k, s)
            self.assertNotIn("PRIVATE", json.dumps(s))

    def test_a_number_that_cannot_be_known_is_a_dash_with_the_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build(Path(tmp), cloud=True)
            (root / "logs" / "activity.ndjson").write_text(json.dumps(LOG[0]) + "\n")
            head = dict(HEADER, scout={}, cursor={})
            (root / "pa" / "signals" / "ledger.json").write_text(json.dumps(head))
            s = stats.compute(root, TODAY, layout="cloud", now=NOW)
            t = {x["l"]: x for x in s["tiles"]}
            for name in ("Received · reported · closed", "Findings posted", "Median time to report"):
                self.assertEqual(t[name]["v"], "–")
                self.assertIn("activity log", t[name]["detail"]["why"])
            scout = next(r for r in s["routines"] if r["title"] == "Scout")
            self.assertEqual(scout["pill"], "No record")
            self.assertEqual(s["sources"][0]["pill"], "No record")
            self.assertEqual(t["Waiting on you"]["detail"]["source"], "pa/signals/items/")

    def test_without_a_ledger_nothing_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build(Path(tmp), ledger=False)
            s = stats.compute(root, TODAY)
            self.assertEqual([x["l"] for x in s["tiles"]][:2], ["Morning runs", "Items watched"])
            self.assertNotIn("source", s)
            self.assertNotIn("source", daymap.compute(root, TODAY, now=NOW))
            self.assertNotIn("source", weekmap.compute(root, TODAY, now=NOW))
            self.assertEqual(daymap.compute(Path(tmp) / "empty", TODAY), {"date": None})


if __name__ == "__main__":
    unittest.main()
