"""The day map. Run: python3 -m unittest discover -s tests -v

The map draws what was recorded and what is fixed, and only suggests the rest: a suggestion is never on the calendar,
it is placed in open time before it stops being useful, and a slot with no record is not run.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent   # capabilities/pa/engine
sys.path.insert(0, str(ROOT / "lib"))

import daymap  # noqa: E402

TODAY = dt.date(2026, 11, 16)                       # a Monday
TZ = dt.timezone(dt.timedelta(hours=-6))            # America/Regina, no daylight saving
STATES = {"ran", "yours", "next", "missed", "sug", "open"}


def z(h: float) -> str:
    """A local hour today as the UTC timestamp the PA stores."""
    return (dt.datetime.combine(TODAY, dt.time(), TZ) + dt.timedelta(hours=h)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def meeting(i, title, a, b, ext=0):
    return {"id": f"gcal:g{i}", "source": "gcal", "kind": "meeting", "title": title, "date": TODAY.isoformat(), "time": f"{int(a):02d}:{int(a % 1 * 60):02d}",
            "attendees": 3, "external_attendees": ext, "external": bool(ext), "event_id": f"g{i}", "start_at": z(a), "end_at": z(b), "status": None}


def order(wid, lane, kind, title, created, expires, state="presented", **kw):
    return dict({"id": wid, "lane": lane, "kind": kind, "title": title, "created": created, "expires": expires, "state": state, "verdict": None, "verdict_at": None}, **kw)


class DayMapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.root = Path(self.tmp.name)
        (r / "profile.yaml").write_text(yaml.safe_dump({"person": {"id": "maya", "timezone": "America/Regina"}}))
        for d in ("signals", "horizon", "work-orders", "runs", "routines"):
            (r / d).mkdir()
        (r / "signals" / f"{TODAY}.json").write_text(json.dumps({"date": str(TODAY), "signals": [
            meeting(1, "Growth desk stand-up", 9, 9.5), meeting(2, "Regina bid / no-bid", 11, 12, ext=2), meeting(3, "CO-02 walk-through", 13, 13.75, ext=1),
            meeting(4, "Pipeline review", 13.75, 14.5), meeting(5, "1:1 with Sam", 14.5, 15), meeting(6, "Board pack check-in", 16.5, 17)]}))
        (r / "signals" / "watch.json").write_text(json.dumps({"schema": 1, "hits": {"s1": {"id": "s1", "source": "slack", "kind": "mention", "where": "co-02", "author": "Robert",
            "reason": "Robert mentioned you in #co-02", "first_seen": z(10.2), "state": "raised"}}}))
        mine = lambda kind, title, date, **kw: dict({"id": title, "source": "crm-tasks", "kind": kind, "title": title, "date": date, "ownership": "mine"}, **kw)
        (r / "horizon" / f"{TODAY}.json").write_text(json.dumps({"today": str(TODAY), "candidates": [
            mine("report", "Tender digest", "2026-11-16", time="17:00", project="tessera-ai/growth-desk", source="ps-due", score=80, reasons=["due today"], points=[{"label": "due today", "pts": 25}]),
            mine("crm-task", "Confirm Regina reference customer letter", "2026-11-11", score=70), mine("crm-task", "Send Robert the CO-02 signature copy", "2026-11-14", score=60)]}))
        for o in (order("WO-011", "comms", "follow-up", "Nudge Robert on the CO-02 signature", "2026-11-13T15:00:00Z", "2026-11-16"),
                  order("WO-012", "docs", "meeting-prep", "Prep note: Regina bid / no-bid", "2026-11-14T15:00:00Z", "2026-11-19"),
                  order("WO-009", "docs", "draft", "Tender cover note", "2026-11-12T15:00:00Z", "2026-11-17", state="shipped", verdict="approved", verdict_at=z(8.33), seconds_to_verdict=90)):
            (r / "work-orders" / f"{o['id']}.yaml").write_text(yaml.safe_dump(o))
        (r / "runs" / f"{TODAY}.ndjson").write_text("\n".join(json.dumps(x) for x in [
            {"ts": z(5.5), "step": "run.start"}, {"ts": z(5.5), "step": "intake", "signals": 90, "errors": []}, {"ts": z(5.51), "step": "lookahead", "candidates": 16, "questions": 2},
            {"ts": z(5.52), "step": "run.end"}, {"ts": z(8), "step": "tick", "jobs": 0}, {"ts": z(9), "step": "tick", "jobs": 1}, {"ts": z(10), "step": "tick", "jobs": 0}]) + "\n")
        (r / "routines" / "tender-digest.yaml").write_text(yaml.safe_dump({"id": "tender-digest", "title": "Tender digest", "enabled": True, "trigger": {"type": "schedule", "at": "09:00", "days": ["mon"]},
                                                                           "runs": [{"at": z(9.03), "outcome": "drafted"}]}))
        (r / "routines" / "daily-wrap.yaml").write_text(yaml.safe_dump({"id": "daily-wrap", "title": "Daily wrap", "enabled": True, "trigger": {"type": "schedule", "at": "17:30", "days": ["mon", "tue"]}}))

    def tearDown(self):
        self.tmp.cleanup()

    def at(self, h):
        return daymap.compute(self.root, TODAY, now=dt.datetime.combine(TODAY, dt.time(), TZ) + dt.timedelta(hours=h))

    def test_work_is_suggested_in_open_time_before_it_stops_being_useful(self):
        d = self.at(10 + 40 / 60)
        self.assertTrue(all(m["state"] in STATES for m in d["marks"]))
        self.assertEqual([m["label"] for m in d["marks"] if m["layer"] == "fit" and m["shape"] == "bar"], ["1h 00m open", "1h 30m open", "1h 00m open", "1h 30m open", "1h 00m open"])
        self.assertEqual(d["fit"]["open_min"], 230)   # 20 minutes left before the 11:00, then 60, 90 and 60
        sug = {m["key"]: m for m in d["marks"] if m["state"] == "sug"}
        self.assertAlmostEqual(sug["s-WO-012"]["h"], 10.667, places=2)          # the prep note, read before its meeting
        self.assertAlmostEqual(sug["s-prep-m2"]["h"], 12.0, places=2)           # prep to ask for, in the last open hour before 13:00
        digest = next(m for m in sug.values() if m["label"].startswith("Tender digest"))
        self.assertAlmostEqual(digest["h"], 15.0, places=2)                     # 45 minutes needs the one long block, before 17:00
        self.assertEqual(digest["detail"]["act"]["label"], "Hold this time")
        self.assertIn("nothing is placed until you do", digest["detail"]["act"]["note"])
        for m in sug.values():                                                  # nothing suggested inside a meeting or in the past
            self.assertGreaterEqual(m["h"], d["now"] - 1e-6)
            self.assertFalse(any(x["h"] - 1e-6 <= m["h"] < x["h2"] - 1e-6 for x in d["marks"] if x["layer"] == "you" and x["shape"] == "block"), m["label"])
        self.assertTrue(d["fit"]["fits"])
        self.assertEqual(d["fit"]["work_min"], sum(s["min"] for s in d["fit"]["segs"]))
        self.assertEqual(d["next"]["key"], "s-WO-012")
        self.assertIn("20 min before Regina bid / no-bid", d["next"]["headline"])

    def test_tight_spots_are_named_and_the_calendar_is_never_filled_in(self):
        d = self.at(10 + 40 / 60)
        self.assertEqual("".join(d["verdict_parts"]), "Today fits; the tight spot is 13:00 to 15:00: 3 meetings with no break.")
        you = {m["key"]: m for m in d["marks"] if m["layer"] == "you" and m["shape"] == "pill"}
        self.assertEqual((you["m0"]["state"], you["m1"]["state"], you["m2"]["state"]), ("yours", "next", "missed"))   # past · prep ready · outside guests, no prep
        self.assertIn({"t": "no prep", "tone": "bad"}, you["m2"]["detail"]["tags"])
        self.assertIn("s-prep-m2", you["m2"]["detail"]["related"])
        self.assertTrue(any(m["shape"] == "line" and (m["h"], m["h2"]) == (13.0, 15.0) for m in d["marks"]))
        tight = [r["pill"] for r in d["resolve"][1]["rows"]]
        self.assertEqual(sorted(set(tight)), ["Last day", "No break", "No prep"])
        wait = {m["key"]: m for m in d["marks"] if m["layer"] == "wait"}
        self.assertEqual(wait["w-WO-012"]["h2"], 11.0)                           # a prep note is useful until its meeting starts
        self.assertEqual(wait["w-WO-011"]["detail"]["pill"], "Last day")
        self.assertEqual(wait["w-WO-011"]["detail"]["meter"]["pct"], 100)
        late = [m for m in d["marks"] if m["layer"] == "due" and m["state"] == "missed"]
        self.assertEqual([m["detail"]["late"]["days"] for m in late], [5, 2])
        self.assertTrue(any(m["key"] == "h0" and abs(m["h"] - 10.2) < 0.01 for m in d["marks"]))

    def test_the_pa_layers_show_records_and_slots(self):
        d = self.at(10 + 40 / 60)
        pips = [m for m in d["marks"] if m["shape"] == "pip"]
        self.assertEqual([m["state"] for m in pips], ["ran"] * 3 + ["next"] * 8)
        self.assertEqual(sum(1 for m in pips if m.get("job")), 1)
        run = next(m for m in d["marks"] if m["key"] == "run")
        self.assertEqual((run["state"], run["label"]), ("ran", "05:31 run · 16 items"))
        self.assertEqual(run["h"], 7.0)                                           # before the axis starts: pinned to its left edge
        tick = {m["key"]: m["state"] for m in d["marks"] if m["layer"] == "tick" and m["shape"] == "pill"}
        self.assertEqual(tick, {"r-tender-digest-0": "ran", "r-daily-wrap": "next"})
        self.assertEqual([r["title"] for r in d["resolve"][2]["rows"]][:1], ["Tender cover note"])
        self.assertEqual(d["resolve"][2]["rows"][-1]["pill"], "3 of 3")
        late = self.at(12.5)                                                      # the 11:00 and 12:00 checks left no record
        self.assertEqual([m["state"] for m in late["marks"] if m["shape"] == "pip"][3:5], ["missed", "missed"])

    def test_a_day_that_does_not_fit_says_so(self):
        d = self.at(17 + 50 / 60)
        self.assertFalse(d["fit"]["fits"])
        self.assertTrue("".join(d["verdict_parts"]).startswith("Today does not fit: "))
        self.assertIn("Does not fit", [r["pill"] for r in d["resolve"][1]["rows"]])
        self.assertFalse(any(m["state"] == "sug" and m["h"] < 17.8 for m in d["marks"]))

    def test_the_cloud_layout_and_an_empty_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(daymap.compute(Path(tmp), TODAY), {"date": None})
            cloud = Path(tmp) / "pa"
            import shutil
            shutil.copytree(self.root, cloud)
            (cloud / "runs" / "summary.json").write_text(json.dumps({"schema": 1, "days": {str(TODAY): [json.loads(x) for x in (cloud / "runs" / f"{TODAY}.ndjson").read_text().splitlines()]}}))
            (cloud / "runs" / f"{TODAY}.ndjson").unlink()
            d = daymap.compute(Path(tmp), TODAY, layout="cloud", now=dt.datetime.combine(TODAY, dt.time(10, 40), TZ))
            self.assertEqual(d["fit"]["open_min"], 230)
            self.assertTrue(next(m for m in d["marks"] if m["key"] == "run")["detail"]["source"].startswith("pa/runs/summary.json"))
            json.dumps(d)                                                          # the builder writes it as JSON


if __name__ == "__main__":
    unittest.main()
