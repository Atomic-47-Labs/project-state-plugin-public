"""The ledger reader. Run: python3 -m unittest discover -s tests -v

The screens read the per-item ledger through one module; a missing or half-written ledger never breaks a screen,
and the stats never mistake the ledger header for a day's signals.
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

NOW = dt.datetime(2026, 11, 21, 15, 0, tzinfo=dt.timezone.utc)
HEADER = {"schema": 2, "cursor": {"slack_ts": "1795270715.000000", "gmail_epoch": 1795270715}, "counters": {"item": 56, "wp": {"20261121": 1}},
          "posted": ["1795270756.829759"],
          "sweeps": [{"at": "2026-11-20T22:02:56Z", "assignments": 0, "replies": 0, "added": 0, "closed": 0, "note": "quiet"},
                     {"at": "2026-11-21T14:18:35Z", "assignments": 1, "replies": 0, "added": 1, "closed": 0, "note": "filed"}],
          "scout": {"cursor_epoch": 1795228807, "found": 0, "last": "2026-11-21T02:40:07Z", "posted": 0},
          "morning": {"last": "2026-11-20T12:31:35Z", "doc": "d1", "link": "https://example.test/brief"},
          "evening": {"last": "2026-11-21T01:42:00Z", "drafts": 0, "meetings": 4, "decisions": 2, "link": "https://example.test/prep"},
          "meeting_prep": {"done": [{"at": "2026-11-20T15:18", "id": "ev1", "start": "2026-11-20T15:30"}]}}
ITEMS = {
    "assignment/L-20261121-056_1795270690.067669": {"id": "L-20261121-056", "kind": "assignment", "title": "Find competitors", "owner": "David",
                                                    "date": "2026-11-21T14:18:10Z", "status": "waiting-worker", "wp": "WP-20261121-001"},
    "assignment/L-20261120-040_1795203619.603559": {"id": "L-20261120-040", "kind": "assignment", "title": "Data-handling letter", "owner": "Allan Wong",
                                                    "date": "2026-11-20T19:15:03Z", "status": "reported", "result": "drafted"},
    "assignment/L-20261121-054_1795221637.024529": {"id": "L-20261121-054", "kind": "assignment", "title": "Access for Vij", "owner": "Lee Marsh",
                                                    "date": "2026-11-21T00:40:37Z", "status": "question", "question": "has access?"},
    "owed/L-20261119-011": {"id": "L-20261119-011", "kind": "owed-by-me", "title": "Choose the shortlist", "date": "2026-11-19T14:17:19Z", "status": "asked"},
    "promise/L-20261119-028": {"id": "L-20261119-028", "kind": "promise", "title": "Prepare the team", "owner": "Allan Wong", "date": "2026-11-19T22:58:04Z", "status": "open"},
    # an item written before the fields were renamed
    "owed/L-20261118-002": {"id": "L-20261118-002", "kind": "owed-by-me", "what": "An older ask", "who": "Ana Ruiz", "since": "2026-11-18T10:00:00Z", "state": "open"},
}


def build(root: Path, cloud: bool) -> stats.Files:
    base = root / "pa" if cloud else root
    for name, body in ITEMS.items():
        p = base / "signals" / "items" / f"{name}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(body))
    (base / "signals" / "ledger.json").write_text(json.dumps(HEADER))
    (base / "signals" / "items" / "owed" / "broken.json").write_text("{not json")
    return stats.Files(root, "cloud" if cloud else "local")


class LedgerItems(unittest.TestCase):
    def test_reads_both_layouts(self):
        for cloud in (False, True):
            with tempfile.TemporaryDirectory() as d:
                led = L.load(build(Path(d), cloud))
                self.assertEqual(len(led["items"]), len(ITEMS), "a file that is not JSON is skipped, not fatal")
                self.assertEqual(led["header"]["schema"], 2)
                self.assertEqual([it["id"] for it in led["items"]][0], "L-20261118-002", "oldest first")

    def test_missing_ledger_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            led = L.load(stats.Files(Path(d)))
            self.assertEqual(led, {"header": {}, "items": []})
            self.assertEqual(L.runs(led["header"]), [])

    def test_old_field_names_and_thread_from_file_name(self):
        with tempfile.TemporaryDirectory() as d:
            by = {it["id"]: it for it in L.load(build(Path(d), False))["items"]}
            old = by["L-20261118-002"]
            self.assertEqual((old["title"], old["owner"], old["status"], old["date"]), ("An older ask", "Ana Ruiz", "open", "2026-11-18T10:00:00Z"))
            self.assertEqual(by["L-20261121-056"]["thread_ts"], "1795270690.067669")
            self.assertEqual(by["L-20261119-011"].get("thread_ts"), None)
            self.assertEqual(by["L-20261119-028"]["path"], "signals/items/promise/L-20261119-028.json")

    def test_groups(self):
        with tempfile.TemporaryDirectory() as d:
            items = L.load(build(Path(d), False))["items"]
            self.assertEqual({it["id"] for it in L.waiting_on_owner(items)}, {"L-20261118-002", "L-20261119-011", "L-20261119-028", "L-20261121-054"})
            self.assertEqual([it["id"] for it in L.pa_work(items)], ["L-20261121-056"])
            self.assertEqual([it["id"] for it in L.to_confirm(items)], ["L-20261120-040"])
            self.assertEqual(L.counts(items)["owed-by-me"], {"open": 1, "asked": 1})
            every = L.waiting_on_owner(items) + L.pa_work(items) + L.to_confirm(items)
            self.assertEqual(len(every), len(items), "every listed item lands in exactly one group")

    def test_ages_and_runs(self):
        with tempfile.TemporaryDirectory() as d:
            led = L.load(build(Path(d), False))
            by = {it["id"]: it for it in led["items"]}
            self.assertEqual(L.age_days(by["L-20261119-011"], NOW), 2.0)
            self.assertIsNone(L.age_days({"date": "not a date"}, NOW))
            runs = L.runs(led["header"])
            self.assertEqual([r["kind"] for r in runs], ["morning", "meeting-prep", "sweep", "evening", "scout", "sweep"])
            self.assertEqual(runs[-1]["added"], 1)
            self.assertEqual(next(r for r in runs if r["kind"] == "evening")["decisions"], 2)


class StatsIgnoresTheLedger(unittest.TestCase):
    def test_latest_signals_is_a_dated_file(self):
        """ledger.json sorts after every dated file; the stats must not read it as the latest day's signals."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            build(root, False)
            (root / "signals" / "2026-11-16.json").write_text(json.dumps({"date": "2026-11-16", "report": [{"source": "gcal", "signals": 4}]}))
            s = stats.compute(root, dt.date(2026, 11, 21))
            cal = next(r for r in s["sources"] if r["title"] == "Calendar")
            self.assertEqual(cal["pill"], "4 read")


if __name__ == "__main__":
    unittest.main()
