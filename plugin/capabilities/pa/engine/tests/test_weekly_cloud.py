"""The weekly flight log and themes from the cloud routine. Run: python3 -m unittest discover -s tests -v

The cloud weekly routine cannot run the themes engine. It writes the flight log, reads the measurement from the Themes
screen (`to_write`), and writes only the words. The screens measure the same files, check the words, and never show
a snapshot that fails the check; the Weekly screen names what is wrong with a log it cannot draw.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # capabilities/pa/engine
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ledger_items as L  # noqa: E402
import stats  # noqa: E402
import themes  # noqa: E402
import weekmap  # noqa: E402
from test_pa import W1, W2  # noqa: E402   the two fixture weeks the themes tests already use

VIEWS = ROOT.parent / "views"
PAGE = {"title": "Week 46 Flight Log", "monday": "2026-11-09", "today": "2026-11-11", "headline": "Pilots multiplied.", "runway": [], "footer": "Sources: test.",
        "days": ["MON 9", "TUE 10", "WED 11", "THU 12", "FRI 13"], "now": {"day": 2, "h": 18}}


def log(w: dict, **over) -> dict:
    """A fixture week as the routine writes it: every field the page needs, threads with colours, a due on each wip."""
    threads = {k: dict(v, color={"ps": "ps", "bd": "bd", "ops": "internal"}[k]) for k, v in w["threads"].items()}
    items = [dict(i, **({"due": "2026-11-13", "dl": "Fri", "status": "open"} if i["lane"] == "wip" else {})) for i in w["items"]]
    return {**w, **PAGE, "threads": threads, "items": items, **over}


def words(measured: dict, **over) -> dict:
    """The words a routine writes for a measured week: one theme on the pilot topic, copied from the measurement."""
    c = next(c for c in measured["candidates"] if c["key"] == "topic:pilot")
    t = dict({"key": c["key"], "name": "Pilots multiplying", "description": "More pilots across two workstreams.", "so_what": "Name a coverage owner.",
              "weight": c["weight"], "trajectory": c["trajectory"], "evidence": c["evidence"][:3]}, **over)
    return {"week": measured["week"], "label": measured.get("label"), "themes": [t], "momentum": "Pilots are accelerating.", "delta_notes": ""}


def cloud(tmp: Path, weeks=(W1, W2)) -> Path:
    pa = tmp / "pa"
    (pa / "weekly").mkdir(parents=True)
    (pa / "themes").mkdir()
    for w in weeks:
        (pa / "weekly" / f"{w['week']}.json").write_text(json.dumps(log(w)))
    return pa


def build(name: str, tmp: Path) -> dict:
    out = tmp / f"{name}.json"
    r = subprocess.run([sys.executable, str(VIEWS / f"build-pa-{name}.py"), str(tmp), "--out", str(tmp / "x.html"), "--json", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(out.read_text())


class MeasuredOnTheServer(unittest.TestCase):
    def test_words_without_a_measurement_are_measured_and_checked(self):
        with tempfile.TemporaryDirectory() as d:
            pa = cloud(Path(d))
            m = themes.measure_from(pa, "2026-W46")
            self.assertEqual(m["week"], "2026-W46")
            snap, problems = themes.complete(pa, words(m))
            self.assertEqual(problems, [])
            self.assertEqual(set(snap["measured"]), set(themes.KEPT))
            self.assertEqual(snap["loops"], m["loops"], "empty loops means keep what was measured")
            bad, problems = themes.complete(pa, words(m, evidence=["i0", "x99"]))
            self.assertIsNone(bad)
            self.assertTrue(any("not in this week's units" in p for p in problems))
            self.assertEqual(themes.complete(pa, {"week": "2026-W40", "themes": []}), (None, ["no flight log for 2026-W40 to measure the themes against"]))

    def test_a_week_of_routine_written_words_still_has_a_trajectory(self):
        with tempfile.TemporaryDirectory() as d:
            pa = cloud(Path(d))
            m1 = themes.measure_from(pa, "2026-W45")
            (pa / "themes" / "2026-W45.json").write_text(json.dumps(words(m1)))   # no measurement in the file
            m2 = themes.measure_from(pa, "2026-W46")
            self.assertEqual(m2["delta"]["previous_snapshot"], "2026-W45")
            self.assertEqual(next(c for c in m2["candidates"] if c["key"] == "topic:pilot")["trajectory"], "rising")

    def test_to_write_names_the_week_until_good_words_are_on_file(self):
        with tempfile.TemporaryDirectory() as d:
            pa = cloud(Path(d))
            tw = themes.to_write(pa)
            self.assertEqual((tw["week"], tw["problems"]), ("2026-W46", []))
            self.assertEqual(set(tw["measured"]), {"units_total", "units", "candidates", "delta", "fading", "loops"})
            m = themes.measure_from(pa, "2026-W46")
            (pa / "themes" / "2026-W46.json").write_text(json.dumps(words(m, trajectory="steady")))
            tw = themes.to_write(pa)
            self.assertTrue(tw["problems"] and "disagrees with the measured" in tw["problems"][0], "refused words come back with the reason")
            (pa / "themes" / "2026-W46.json").write_text(json.dumps(words(m)))
            self.assertIsNone(themes.to_write(pa))
            with tempfile.TemporaryDirectory() as e:
                self.assertIsNone(themes.to_write(Path(e)), "no flight log, nothing to write")


class Screens(unittest.TestCase):
    def test_the_themes_screen_shows_checked_words_and_what_to_write(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            pa = cloud(tmp)
            data = build("themes", tmp)
            self.assertIsNone(data["week"])
            self.assertEqual(data["to_write"]["week"], "2026-W46")
            m = themes.measure_from(pa, "2026-W46")
            (pa / "themes" / "2026-W46.json").write_text(json.dumps(words(m, evidence=["x1", "x2"])))
            data = build("themes", tmp)
            self.assertIsNone(data["week"], "refused words are never shown")
            self.assertTrue(data["problems"])
            self.assertTrue(data["to_write"]["problems"])
            (pa / "themes" / "2026-W46.json").write_text(json.dumps(words(m)))
            data = build("themes", tmp)
            self.assertEqual((data["week"], data["themes"][0]["name"], data["to_write"], data["problems"]), ("2026-W46", "Pilots multiplying", None, []))
            self.assertTrue(data["units_total"])
            self.assertIn("Pilots multiplying", (tmp / "x.html").read_text())

    def test_the_weekly_screen_names_what_is_wrong_with_a_log(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            pa = cloud(tmp, weeks=(W1,))
            bad = log(W1, threads={"ps": {"name": "Project State", "color": "nope"}})
            (pa / "weekly" / "2026-W45.json").write_text(json.dumps(bad))
            data = build("weekly", tmp)
            self.assertEqual(data["week"], "2026-W45")
            self.assertTrue(any("unknown colour" in p for p in data["problems"]))
            (pa / "weekly" / "2026-W45.json").write_text(json.dumps(log(W1)))
            m = themes.measure_from(pa, "2026-W45")
            (pa / "themes" / "2026-W45.json").write_text(json.dumps(words(m)))
            data = build("weekly", tmp)
            self.assertNotIn("problems", data)
            self.assertEqual(data["themes"]["top"][0]["name"], "Pilots multiplying")
            self.assertNotIn("Pilots multiplying", (tmp / "x.html").read_text(), "themes never go on the flight log page")

    def test_the_week_map_knows_the_cloud_routine(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            today = dt.date(2026, 11, 11)   # the Wednesday of 2026-W46
            pa = cloud(tmp)
            (pa / "profile.yaml").write_text("person:\n  id: maya\n  timezone: America/Regina\n")
            (pa / "signals").mkdir()
            header = {"schema": 2, "weekly": {"last": "2026-11-12T00:05:00Z", "week": "2026-W46", "items": 6, "themes": 1}}
            (pa / "signals" / "ledger.json").write_text(json.dumps(header))
            m = themes.measure_from(pa, "2026-W46")
            (pa / "themes" / "2026-W46.json").write_text(json.dumps(words(m)))
            (pa / "weekly" / "2026-W46.json").write_text(json.dumps(log(W2, week="2026-W46", written=None)))
            now = dt.datetime(2026, 11, 11, 20, 0, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
            w = weekmap.compute(tmp, today, layout="cloud", now=now)
            weekly = [mk for mk in w["marks"] if mk["layer"] == "weekly"]
            self.assertEqual([mk["label"] for mk in weekly], ["18:05 log written"], "the header's run places the log; no 'routine off'")
            self.assertEqual(next(l for l in w["layers"] if l["id"] == "weekly")["sub"], "Wed 18:00")
            self.assertEqual([t["name"] for t in w["themes"]], ["Pilots multiplying"])
            self.assertEqual(w["measured_at"], {"d": 2, "h": 18.08}, "without a log line the header's weekly run dates the themes")
            self.assertEqual([mk["label"] for mk in w["marks"] if mk["layer"] == "themes"], ["18:05 themes measured"])
            (tmp / "logs").mkdir(exist_ok=True)
            (tmp / "logs" / "activity.ndjson").write_text(json.dumps({"ts": "2026-11-12T00:09:00Z", "event": "pa.themes.written", "id": "2026-W46", "summary": "1 themes"}) + "\n")
            w = weekmap.compute(tmp, today, layout="cloud", now=now)
            self.assertEqual([mk["label"] for mk in w["marks"] if mk["layer"] == "themes"], ["18:09 themes measured"], "the log line is the exact time")
            self.assertEqual(L.summary([dict(r, src="header") for r in L.runs(header)]), "flight log")
            s = stats.compute(tmp, today, layout="cloud", now=now)
            row = next(r for r in s["routines"] if r["title"] == "Flight log")
            self.assertEqual(row["pill"], "On record")


class TheRoutineWords(unittest.TestCase):
    def test_the_template_keeps_themes_private_and_writes_only_its_files(self):
        t = (ROOT.parent / "templates" / "cloud-routines" / "pa-weekly.md").read_text()
        for must in ("Never name a theme in the post.", 'capability "pa-themes"', "to_write", 'capability "pa-weekly"', "PA-WEEKLY-RESULT",
                     "pa/weekly/<THE WEEK>.json", "pa.weekly.written", "📒"):
            self.assertIn(must, t)
        self.assertNotIn("create_draft(", t)
        shared = (ROOT.parent / "templates" / "cloud-routines" / "_format-and-log.md").read_text()
        self.assertIn("pa.weekly.written, pa.themes.written", shared)
        for c in themes.COLORS if hasattr(themes, "COLORS") else []:
            self.assertIn(c, t)
        import weekly
        for c in weekly.COLORS:
            self.assertIn(c, t, f"the template lists every thread colour the page accepts ({c})")


if __name__ == "__main__":
    unittest.main()
