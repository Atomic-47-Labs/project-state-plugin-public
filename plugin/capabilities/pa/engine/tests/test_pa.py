"""Phase 1 tests. Run: python3 -m unittest discover -s tests -v

Fixtures are synthetic but follow the shapes the real connectors returned on
2026-11-12 (Project State view_today / due_between, CRM aggregate, calendar).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # capabilities/pa/engine
sys.path.insert(0, str(ROOT / "lib"))

import brief  # noqa: E402
import decisions as dec  # noqa: E402
import ledger  # noqa: E402
import page as pagemod  # noqa: E402
import rank  # noqa: E402
import signals as sig  # noqa: E402
import ta  # noqa: E402
import weekly  # noqa: E402
import workorders as wos  # noqa: E402

TODAY = dt.date(2026, 11, 12)
TZ = "America/Vancouver"
ME = "f97c9b9c-crm-me"

PROFILE = {
    "person": {"id": "david-olsson", "crm_member_id": ME, "name": "David Olsson",
               "email": "david@atomic47.co", "timezone": TZ},
    "org_domains": ["atomic47.co"],
    "scope": {"projects": [
        {"id": "worksona/sales-pipeline", "stance": "owner"},
        {"id": "worksona/ai-compute", "stance": "contributor"},
        {"id": "worksona/a47l-portfolio", "stance": "watcher"},
    ]},
    "tier": "C",
    "lanes": {"hygiene": {"enabled": True, "nightly_cap": 5}},
    "delivery": {"surface": "artifact", "brief_cap": 14},
    "horizon_days": 10,
}

PS_TODAY = {
    "project": "worksona/sales-pipeline", "today": "2026-11-12",
    "decisions_open": [],
    "outbox": {"queue": 2, "waiting": [
        {"title": "Weekly sponsor update — week ending 2026-11-06", "path": "outbox/queue/2026-11-06-weekly-sponsor-update.md"},
        {"title": "Weekly deal review", "path": "outbox/queue/2026-11-11-weekly-deal-review.md"},
    ]},
    "inbox_documents": 22,
    "activity": [{"ts": "2026-11-12T12:02:08Z", "actor": "project-orchestrator (fan-out: digest)",
                  "event": "orchestrator.digest", "summary": "Morning read: sponsor update due Nov 13, no owner"}],
    "briefing": {"crucial": [
        {"key": "report:weekly-sponsor-update", "title": "weekly-sponsor-update",
         "context": "internal.sponsor · weekly · gmail.draft · due 2026-11-13", "owner": None,
         "score": 77, "reasons": ["1d to due", "internal"], "type": "report"},
    ]},
}

PS_DUE_SALES = {
    "project": "worksona/sales-pipeline",
    "items": [{"kind": "report", "id": "weekly-sponsor-update", "title": "weekly-sponsor-update",
               "audience": "internal.sponsor", "date": "2026-11-13", "path": "reporting-matrix.yaml"}],
    "overdue": [], "not_computed": [],
}

PS_DUE_AI = {
    "project": "worksona/ai-compute",
    "items": [{"kind": "report", "id": "monday-tracker-email", "title": "Monday tracker email",
               "audience": "internal.team", "date": "2026-11-16", "path": "reporting-matrix.yaml"}],
    "overdue": [{"kind": "milestone", "id": "M01", "title": "Task 1 — Data Preparation",
                 "status": "planned", "path": "milestones/M01.yaml", "date": "2026-10-31"}],
    "not_computed": [{"id": "ised-quarterly-claim", "report": "Claim for reimbursement", "cadence": "quarterly", "why": "..."}],
}

CRM_TASKS = {"count": 3, "documents": [
    {"_id": "t1", "title": "Send revised SOW", "dueAt": {"$date": "2026-10-01T16:00:00Z"}, "status": "TODO",
     "assigneeId": ME, "body": "SECRET BODY TEXT", "updatedAt": {"$date": "2026-10-01T00:00:00Z"}},
    {"_id": "t2", "title": "Call back Calgary", "dueAt": {"$date": "2026-11-14T16:00:00Z"}, "status": "TODO", "assigneeId": ME},
    {"_id": "t3", "title": "Someone else's task", "dueAt": {"$date": "2026-11-13T16:00:00Z"}, "status": "TODO", "assigneeId": "other"},
    {"_id": "t4", "title": "Done already", "dueAt": {"$date": "2026-11-01T16:00:00Z"}, "status": "DONE", "assigneeId": ME},
]}

CRM_OPPS = {"documents": [
    {"_id": "o1", "name": "Northwind portal", "stage": "PROPOSAL", "opType": ["CLIENT"], "ownerId": ME,
     "updatedAt": {"$date": "2026-11-10T00:00:00Z"}},
    {"_id": "o2", "name": "Old lead", "stage": "NEW", "opType": ["CLIENT"], "ownerId": ME,
     "updatedAt": {"$date": "2026-09-01T00:00:00Z"}},
]}

GCAL = {"events": [
    {"id": "e1", "summary": "Standup", "start": {"dateTime": "2026-11-12T15:00:00-08:00"},
     "attendees": [{"email": "david@atomic47.co", "self": True}, {"email": "allan@atomic47.co"}],
     "description": "PRIVATE AGENDA"},
    {"id": "e2", "summary": "Northwind proposal review", "start": {"dateTime": "2026-11-13T18:00:00Z"},
     "attendees": [{"email": "david@atomic47.co", "self": True}, {"email": "m@northwind.example"}]},
    {"id": "e3", "summary": "Late-evening call", "start": {"dateTime": "2026-11-14T02:00:00Z"}, "attendees": []},
    {"id": "e4", "summary": "Declined thing", "start": {"dateTime": "2026-11-13T17:00:00Z"},
     "attendees": [{"email": "david@atomic47.co", "self": True, "responseStatus": "declined"}]},
    {"id": "e5", "summary": "Cancelled thing", "status": "cancelled", "start": {"dateTime": "2026-11-13T17:00:00Z"}},
]}


def all_signals() -> list[dict]:
    out = []
    out += sig.from_ps_today(PS_TODAY, TODAY)
    out += sig.from_ps_due(PS_DUE_SALES, TODAY)
    out += sig.from_ps_due(PS_DUE_AI, TODAY)
    out += sig.from_crm_tasks(CRM_TASKS, TODAY)
    out += sig.from_crm_opps(CRM_OPPS, TODAY)
    out += sig.from_gcal(GCAL, TODAY, TZ, ["atomic47.co"])
    return out


class IntakeTests(unittest.TestCase):
    def test_calendar_dates_are_local_and_skips(self):
        cal = {s["title"]: s for s in sig.from_gcal(GCAL, TODAY, TZ, ["atomic47.co"])}
        self.assertNotIn("Declined thing", cal)
        self.assertNotIn("Cancelled thing", cal)
        self.assertEqual(cal["Late-evening call"]["date"], "2026-11-13")  # 02:00 UTC is the evening before in Vancouver
        # Follows the system tz database: from Nov 2026 (tzdata 2026e) BC stays on UTC-7 year-round.
        from zoneinfo import ZoneInfo
        expected = dt.datetime(2026, 11, 14, 2, tzinfo=dt.timezone.utc).astimezone(ZoneInfo(TZ)).strftime("%H:%M")
        self.assertEqual(cal["Late-evening call"]["time"], expected)
        self.assertEqual(cal["Northwind proposal review"]["external_attendees"], 1)
        self.assertEqual(cal["Standup"]["external_attendees"], 0)

    def test_no_bodies_or_descriptions_kept(self):
        blob = json.dumps(all_signals())
        self.assertNotIn("SECRET BODY TEXT", blob)
        self.assertNotIn("PRIVATE AGENDA", blob)
        self.assertNotIn("m@northwind.example", blob)

    def test_done_tasks_dropped_and_queue_age(self):
        s = all_signals()
        self.assertFalse(any(x["title"] == "Done already" for x in s))
        q = {x["title"]: x for x in s if x["kind"] == "queue-item"}
        self.assertEqual(q["Weekly sponsor update — week ending 2026-11-06"]["waiting_days"], 6)


class LookaheadTests(unittest.TestCase):
    def setUp(self):
        self.h = rank.lookahead(all_signals(), PROFILE, TODAY)

    def test_crucial_and_due_merge_into_one_question(self):
        qs = [q for q in self.h["questions"] if q["title"] == "weekly-sponsor-update"]
        self.assertEqual(len(qs), 1)
        self.assertEqual(qs[0]["date"], "2026-11-13")
        self.assertFalse(any(c["title"] == "weekly-sponsor-update" for c in self.h["candidates"]))

    def test_only_my_crm_tasks(self):
        titles = {c["title"] for c in self.h["candidates"]}
        self.assertIn("Call back Calgary", titles)
        self.assertNotIn("Someone else's task", titles)

    def test_overdue_contributor_item_ranked_and_scored(self):
        m = next(c for c in self.h["candidates"] if c["kind"] == "milestone")
        self.assertIn("overdue", m["reasons"])
        self.assertLessEqual(m["score"], 100)

    def test_ps_score_not_double_counted(self):
        s = {"kind": "report", "ps_score": 77, "ps_reasons": ["1d to due"], "date": "2026-11-13", "audience": "internal.team"}
        score, reasons = rank.score(s, TODAY)
        self.assertEqual(score, 77)

    def test_meeting_soon_with_external(self):
        m = next(c for c in self.h["candidates"] if c["title"] == "Northwind proposal review")
        self.assertIn("no prep yet", m["reasons"])
        self.assertTrue(any("external" in r for r in m["reasons"]))


class RealShapeTests(unittest.TestCase):
    """Cases the first real run showed (2026-11-12)."""

    def test_bare_milestone_key_alias_and_start_dates(self):
        today = {"project": "worksona/sales-pipeline", "briefing": {"crucial": [
            {"key": "M08-sched", "title": "Orchestrator scheduling", "owner": "david-olsson-worksona", "score": 84,
             "reasons": ["overdue 90d"], "type": "milestone", "open": {"path": "milestones/M08-sched.yaml"}}]},
            "decisions_open": [{"id": "d1", "title": "HubSpot scope", "needed_by": "2026-10-30", "owner": None}]}
        due = {"project": "worksona/sales-pipeline",
               "items": [{"kind": "milestone", "id": "M71", "title": "Desktop app", "status": "planned",
                          "what": "milestone planned to start", "date": "2026-11-09", "path": "milestones/M71.yaml"}],
               "overdue": [{"kind": "milestone", "id": "M08-sched", "title": "Orchestrator scheduling", "status": "in_progress",
                            "what": "milestone past its planned end", "date": "2026-08-15", "path": "milestones/M08-sched.yaml"},
                           {"kind": "decision", "id": "d1", "title": "HubSpot scope", "status": "open",
                            "what": "open decision past its needed-by date", "date": "2026-10-30", "path": "decisions/d1.yaml"}]}
        sigs = sig.from_ps_today(today, TODAY) + sig.from_ps_due(due, TODAY)
        prof = json.loads(json.dumps(PROFILE))
        prof["person"]["aliases"] = ["david-olsson-worksona"]
        h = rank.lookahead(sigs, prof, TODAY)
        m08 = [c for c in h["candidates"] if c["item"] == "M08-sched"]
        self.assertEqual(len(m08), 1)                       # crucial + overdue merged
        self.assertEqual(m08[0]["ownership"], "mine")       # alias recognised
        self.assertEqual(m08[0]["date"], "2026-08-15")
        self.assertEqual([q["item"] for q in h["questions"]], ["d1"])   # decision once, as an ownership question
        self.assertFalse(any(c["item"] == "M71" for c in h["candidates"]))  # start date already passed
        props = {p["id"].split(":")[0] for p in rank.hygiene(sigs, prof, TODAY)}
        self.assertNotIn("milestone-late", props)           # a start date is not an end date


class HygieneTests(unittest.TestCase):
    def test_proposals(self):
        props = {p["id"].split(":")[0]: p for p in rank.hygiene(all_signals(), PROFILE, TODAY)}
        self.assertIn("owner-missing", props)
        self.assertIn("queue-stale", props)           # only the 6-day-old draft counts
        self.assertIn("1 draft", props["queue-stale"]["title"])
        self.assertIn("crm-tasks-overdue", props)
        self.assertIn("crm-opps-stale", props)
        self.assertNotIn("milestone-late", props)     # ai-compute is contributor, not owner

    def test_same_kind_combined_across_projects(self):
        props = [
            {"id": "owner-missing:a/x", "weight": 90, "title": "x: 2 crucial items with no owner", "detail": "", "action": "Name an owner for each", "project": "a/x", "refs": ["r1"]},
            {"id": "owner-missing:a/y", "weight": 90, "title": "y: 6 crucial items with no owner", "detail": "", "action": "Name an owner for each", "project": "a/y", "refs": ["r2"]},
            {"id": "crm-tasks-overdue", "weight": 65, "title": "CRM: 3 of your tasks", "detail": "", "action": "", "project": None, "refs": []},
        ]
        out = rank._combine(props)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["title"], "8 crucial items with no owner, in 2 projects")
        self.assertEqual(out[0]["detail"], "y 6, x 2")

    def test_cap(self):
        p = dict(PROFILE, lanes={"hygiene": {"nightly_cap": 2}})
        self.assertEqual(len(rank.hygiene(all_signals(), p, TODAY)), 2)


class BriefTests(unittest.TestCase):
    def test_sections_and_html(self):
        h = rank.lookahead(all_signals(), PROFILE, TODAY)
        sec = brief.sections(h, rank.hygiene(all_signals(), PROFILE, TODAY), PROFILE, [
            {"file": "gcal__primary.json", "source": "gcal"}, {"file": "ps-today__x.json", "source": "ps-today"},
            {"file": "crm-tasks__me.json", "source": "crm-tasks"}])
        self.assertEqual(len(sec["start"]), 1)
        self.assertNotEqual(sec["start"][0]["meta"].split(" · ")[0], "Meeting")
        self.assertTrue(any(i["title"] == "Standup" for i in sec["today_items"]))
        listed = [i["title"] for k in ("start", "today_items", "week") for i in sec[k]]
        self.assertIn("Send revised SOW", listed)  # overdue but under Start or summarised; never silently dropped
        total = sum(len(sec[k]) for k in ("start", "today_items", "decisions", "week", "risk", "housekeeping"))
        self.assertLessEqual(total, PROFILE["delivery"]["brief_cap"])
        sigs = all_signals()
        view = pagemod.build_view(today=TODAY, profile=PROFILE, signals=sigs, horizon=h,
                                  proposals=rank.hygiene(sigs, PROFILE, TODAY),
                                  intake_report=[{"file": "x", "source": s} for s in ("gcal", "ps-today", "crm-tasks")],
                                  run_time="05:41", review={"to_review": []}, patterns={}, lesson=None)
        html_page = pagemod.to_html(view, "2026-11-12 05:41")
        self.assertIn("<title>David's Morning Brief</title>", html_page)
        self.assertNotIn("<script", html_page)
        self.assertIn('class="stepper"', html_page)
        self.assertEqual(len(view["steps"]), 5)
        self.assertLessEqual(len(view["stats"]), 6)                     # compact stat row, at most six
        self.assertEqual("".join(view["verdict"]), "1 crucial item this week has no owner.")  # the unowned sponsor update leads
        md = brief.to_markdown(sec, PROFILE)
        self.assertIn("## Not done, and why", md)


class WorkOrderAndLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for d in ("work-orders", "patterns", "locks"):
            (self.root / d).mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _wo(self, n=0, lane="write-back", kind="crm-note"):
        return wos.create(self.root, lane=lane, kind=kind, title=f"Note {n}", why=[{"type": "meeting", "ref": f"m{n}"}],
                          person="david-olsson", day=TODAY, context="meeting-held",
                          artifact={"type": "crm-note", "ref": f"n{n}"}, source=f"src{n}")

    def test_create_is_idempotent_and_needs_why(self):
        a, b = self._wo(1), self._wo(1)
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(a["state"], "presented")
        with self.assertRaises(ValueError):
            wos.create(self.root, lane="docs", kind="x", title="t", why=[], person="p", day=TODAY)

    def test_promotion_is_proposed_after_four_of_five_then_needs_a_yes(self):
        for n in range(5):
            wo = self._wo(n)
            v = "edited" if n == 2 else "approved"
            wos.set_verdict(self.root, wo["id"], v, edit_summary="named the next step" if v == "edited" else None, seconds=60)
            pat = ledger.record(self.root, wo["pattern"], v, cls=wo["class"], seconds=60)
        self.assertEqual(pat["rung"], "proposed")
        with self.assertRaises(ValueError):
            ledger.promote(self.root, pat["key"], "scheduled", by="david-olsson")     # no skipping
        pat = ledger.promote(self.root, pat["key"], "supervised", by="david-olsson")
        self.assertEqual(pat["rung"], "supervised")

    def test_rubber_stamps_do_not_count(self):
        for n in range(6):
            wo = self._wo(n)
            wos.set_verdict(self.root, wo["id"], "approved", seconds=3)
            pat = ledger.record(self.root, wo["pattern"], "approved", cls=wo["class"], seconds=3)
        self.assertEqual(pat["rung"], "prepared")
        self.assertEqual(pat["counts"]["fast"], 6)

    def test_external_tasks_never_run_themselves(self):
        pat = ledger._new("comms.reply.x", "external")
        pat.update(rung="scheduled", recent=["A"] * 15)
        self.assertIsNone(ledger.evaluate(pat))

    def test_demotion_on_correction_at_scheduled(self):
        pat = ledger._new("docs.status.x", "internal-reversible")
        pat.update(rung="scheduled", promoted={"by": "david-olsson"})
        ledger.save(self.root, pat)
        pat = ledger.record(self.root, "docs.status.x", "edited", cls="internal-reversible", seconds=90)
        self.assertEqual(pat["rung"], "supervised")

    def test_expiry(self):
        wo = self._wo(9)
        later = TODAY + dt.timedelta(days=10)
        self.assertEqual([w["id"] for w in wos.expire_due(self.root, later)], [wo["id"]])
        self.assertEqual(wos.load(self.root, wo["id"])["state"], "expired")


class LessonTests(unittest.TestCase):
    def test_lesson_chosen_then_practised_when_item_clears(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sigs = all_signals()
            h = rank.lookahead(sigs, PROFILE, TODAY)
            lesson, learner = ta.choose(root, PROFILE, sigs, h, TODAY)
            self.assertIsNotNone(lesson)
            self.assertEqual(lesson["track"], "basics")
            ta.save_learner(root, learner)
            self.assertIn(lesson["id"], learner["lessons"])
            # Next day: the item that triggered it is gone.
            if lesson["id"] == "basics.approve-a-draft":
                sigs2 = [s for s in sigs if s["kind"] != "queue-item"]
            else:
                sigs2 = sigs
                h = dict(h, questions=[])
            h2 = rank.lookahead(sigs2, PROFILE, TODAY + dt.timedelta(days=1)) if lesson["id"] == "basics.approve-a-draft" else h
            _, learner2 = ta.choose(root, PROFILE, sigs2, h2, TODAY + dt.timedelta(days=1))
            self.assertEqual(learner2["lessons"][lesson["id"]]["state"], "practised")

    def test_lesson_steps_come_from_the_lesson_file(self):
        steps = ta.steps_for("basics.approve-a-draft", "console")
        self.assertTrue(steps and "Queue" in steps[0])


class WeeklyTests(unittest.TestCase):
    DATA = {
        "week": "2026-W46", "label": "W46", "title": "Week 46 Flight Log", "monday": "2026-11-09",
        "today": "2026-11-12", "written": "2026-11-12T07:45:00-07:00", "headline": "A <b>busy</b> week",
        "intro": "Intro", "meta": "MON 9 NOV", "tip": "Hover", "countdown": {"label": "days to Dec 7", "date": "2026-12-07"},
        "days": ["MON 9", "TUE 10", "WED 11", "THU 12", "FRI 13"], "now": {"day": 3, "h": 7.75},
        "threads": {"ps": {"name": "Project State", "color": "ps"}},
        "meetings": [{"day": 0, "start": 8, "end": 9, "thread": "ps", "title": "Demo"}], "band": None,
        "builds": [], "items": [
            {"lane": "win", "th": "ps", "t": "Shipped", "d": "x"},
            {"lane": "wip", "th": "ps", "t": "Open thing", "d": "x", "due": "2026-11-11", "dl": "Overdue"},
            {"lane": "wip", "th": "ps", "t": "Done thing", "d": "x", "due": "2026-11-13", "dl": "Fri"},
            {"lane": "challenge", "th": "ps", "t": "Hard", "d": "x"}],
        "runway": [{"d": "Fri 13 Nov", "t": "This Friday"}, {"d": "Wed 18 Nov", "t": "Next week"},
                   {"d": "Dec 7 → Jan 3", "t": "Away", "away": True}],
        "footer": "Sources",
    }

    def test_render_escapes_and_fills(self):
        out = weekly.render(self.DATA)
        self.assertNotIn("{{", out)
        self.assertIn("&lt;b&gt;busy&lt;/b&gt;", out)
        self.assertIn('class="away"', out)

    def test_check_catches_bad_threads_and_missing_due(self):
        bad = json.loads(json.dumps(self.DATA))
        bad["items"].append({"lane": "wip", "th": "nope", "t": "x", "d": "y"})
        errs = weekly.check(bad)
        self.assertTrue(any("unknown thread" in e for e in errs))
        self.assertTrue(any("due date" in e for e in errs))

    def test_carry_moves_unfinished_work_and_future_runway(self):
        nxt = weekly.carry(self.DATA, {"Done thing"})
        self.assertEqual(nxt["week"], "2026-W47")
        titles = [i["t"] for i in nxt["items"]]
        self.assertIn("Open thing", titles)
        self.assertNotIn("Done thing", titles)
        self.assertNotIn("Shipped", titles)
        self.assertTrue(all(i.get("carried") for i in nxt["items"]))
        self.assertEqual([r["t"] for r in nxt["runway"]], ["Next week", "Away"])


class RoutineTests(unittest.TestCase):
    def setUp(self):
        import routines as rts
        self.rts = rts
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for d in ("routines", "patterns", "locks"):
            (self.root / d).mkdir()
        self.r = rts.add(self.root, rts.templates()["next-steps-after-external-meetings"], by="david-olsson")
        gcal = {"events": [
            {"id": "ext1", "summary": "Northwind touchbase", "start": {"dateTime": "2026-11-13T11:00:00-07:00"},
             "end": {"dateTime": "2026-11-13T11:30:00-07:00"}, "recurringEventId": None,
             "attachments": [{"title": "Notes by Gemini", "fileUrl": "https://docs.google.com/document/d/ABC123/edit"}],
             "attendees": [{"email": "david@atomic47.co", "self": True}, {"email": "x@northwind.example"}]},
            {"id": "int1", "summary": "Standup", "start": {"dateTime": "2026-11-13T09:00:00-07:00"},
             "end": {"dateTime": "2026-11-13T09:30:00-07:00"},
             "attendees": [{"email": "david@atomic47.co", "self": True}, {"email": "a@atomic47.co"}]}]}
        self.meetings = sig.from_gcal(gcal, dt.date(2026, 11, 13), TZ, ["atomic47.co"])

    def tearDown(self):
        self.tmp.cleanup()

    def at(self, hhmm):
        h, m = map(int, hhmm.split(":"))
        return dt.datetime(2026, 11, 13, h, m, tzinfo=dt.timezone(dt.timedelta(hours=-7)))

    def test_starts_supervised_and_presents(self):
        pat = ledger.load(self.root, self.r["pattern"])
        self.assertEqual(pat["rung"], "supervised")
        self.assertEqual(self.rts.mode(self.root, self.r), "present")

    def test_only_external_meetings_after_the_grace_period(self):
        self.assertEqual(self.rts.due(self.root, self.meetings, self.at("11:40"), TZ), [])   # 10 min after: too soon
        jobs = self.rts.due(self.root, self.meetings, self.at("12:00"), TZ)
        self.assertEqual([j["item"] for j in jobs], ["ext1"])                              # the standup is internal
        self.assertEqual(jobs[0]["notes_ref"], "gdoc:ABC123")
        self.assertEqual(self.rts.due(self.root, self.meetings, self.at("18:00"), TZ), [])   # 6.5 h later: too late

    def test_claimed_jobs_do_not_run_twice(self):
        jobs = self.rts.due(self.root, self.meetings, self.at("12:00"), TZ)
        self.assertEqual(len(self.rts.claim(self.root, jobs)), 1)
        self.assertEqual(self.rts.claim(self.root, jobs), [])
        self.assertEqual(self.rts.due(self.root, self.meetings, self.at("13:00"), TZ), [])

    def test_off_means_nothing_due(self):
        self.rts.toggle(self.root, self.r["id"], False)
        self.assertEqual(self.rts.due(self.root, self.meetings, self.at("12:00"), TZ), [])

    def test_schedule_runs_once_on_its_day(self):
        self.rts.add(self.root, self.rts.templates()["weekly-flight-log"], by="david-olsson")
        wed = dt.datetime(2026, 11, 18, 18, 30, tzinfo=dt.timezone(dt.timedelta(hours=-7)))
        jobs = [j for j in self.rts.due(self.root, [], wed, TZ) if j["routine"] == "weekly-flight-log"]
        self.assertEqual(len(jobs), 1)
        self.rts.claim(self.root, jobs)
        self.assertEqual([j for j in self.rts.due(self.root, [], wed, TZ) if j["routine"] == "weekly-flight-log"], [])
        thu = wed + dt.timedelta(days=1)
        self.assertEqual([j for j in self.rts.due(self.root, [], thu, TZ) if j["routine"] == "weekly-flight-log"], [])

    def test_applies_only_once_the_task_runs_itself(self):
        pat = ledger.load(self.root, self.r["pattern"])
        pat.update(rung="automatic")
        ledger.save(self.root, pat)
        self.assertEqual(self.rts.mode(self.root, self.r), "apply")

    def test_invalid_routine_refused(self):
        with self.assertRaises(ValueError):
            self.rts.add(self.root, {"id": "x", "title": "x", "trigger": {"type": "whenever"}, "work": {}, "class": "x"}, by="d")


def _week(wid: str, items: list, meetings: list = (), builds: list = ()) -> dict:
    return {"week": wid, "label": wid[-3:], "threads": {"ps": {"name": "Project State"}, "bd": {"name": "Leads & peers"},
                                                       "ops": {"name": "Team & ops"}},
            "items": [dict(zip(("lane", "th", "t", "d", "w", "carried"), i)) for i in items],
            "meetings": [{"day": d, "start": 9, "end": 10, "thread": th, "title": t} for d, th, t in meetings],
            "builds": [{"day": d, "at": 9, "thread": th, "title": t} for d, th, t in builds]}


W1 = _week("2026-W45", [
    ("win", "bd", "Pilot kicked off with TerraFlow", "Kickoff went well.", "Mon", False),
    ("wip", "ps", "Get the pilot contract signed", "Contract with Brightline.", "Tue", False),
    ("wip", "bd", "Reply to Martin", "", "Wed", True),
    ("challenge", "ops", "The board pack is late", "", "Thu", False),
    ("wip", "ops", "Find the CRA business number", "", "Thu", True),
], meetings=[(0, "bd", "Pilot check-in with Peter"), (1, "bd", "Martin and David"), (2, "ops", "Weekly leadership meeting")],
   builds=[(1, "ps", "Pilot install script")])

W2 = _week("2026-W46", [
    ("win", "bd", "Second pilot started", "A pilot for the City.", "Mon", False),
    ("wip", "ps", "Pilot install for the City", "", "Tue", False),
    ("wip", "bd", "Reply to Martin", "", "Wed", True),
    ("wip", "ops", "Find the CRA business number", "", "Thu", True),
    ("challenge", "bd", "Pilot runs ahead of the contract", "The contract is unsigned.", "Thu", False),
    ("wip", "ps", "Pilot coverage owner for December", "", "Fri", False),
], meetings=[(0, "bd", "Pilot check-in with Peter"), (1, "bd", "Pilot kickoff with the City"), (3, "bd", "Pilot review with Peter")],
   builds=[(2, "ps", "Pilot dashboard")])


class ThemeTests(unittest.TestCase):
    def setUp(self):
        import themes
        self.th = themes
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def doc(self, m, **over):
        c = next(c for c in m["candidates"] if c["key"] == "topic:pilot")
        t = {"key": c["key"], "name": "Pilots multiplying", "description": "More pilots.", "so_what": "Name a coverage owner.",
             "weight": c["weight"], "trajectory": c["trajectory"], "evidence": c["evidence"][:3]}
        t.update(over)
        return {"week": m["week"], "label": m["label"], "themes": [t], "momentum": "", "delta_notes": ""}

    def test_measure_finds_threads_topics_and_people(self):
        m = self.th.measure(W1)
        keys = {c["key"] for c in m["candidates"]}
        self.assertIn("topic:pilot", keys)              # crosses two workstreams
        self.assertIn("thread:bd", keys)
        self.assertNotIn("topic:project", keys)         # workstream names are not topics
        self.assertTrue(all(c["trajectory"] == "new" for c in m["candidates"]))
        self.assertEqual(m["delta"]["previous_snapshot"], None)
        self.assertEqual(m["units_total"], 9)

    def test_check_refuses_ungrounded_and_unexplained(self):
        m = self.th.measure(W1)
        self.assertEqual(self.th.check(self.doc(m), m), [])
        self.assertTrue(any("not in this week's units" in e for e in self.th.check(self.doc(m, evidence=["i0", "x99"]), m)))
        self.assertTrue(any("disagrees with the measured" in e for e in self.th.check(self.doc(m, trajectory="rising"), m)))
        explained = self.doc(m, trajectory="rising")
        explained["delta_notes"] = "topic:pilot: a second pilot started mid-week."
        self.assertEqual(self.th.check(explained, m), [])
        self.assertTrue(any("was not measured" in e for e in self.th.check(self.doc(m, key="topic:made-up"), m)))

    def test_second_week_is_measured_against_the_first(self):
        m1 = self.th.measure(W1)
        self.th.save(self.root, self.doc(m1), m1)
        m2 = self.th.measure(W2, [W1], self.th.snapshots(self.root))
        pilot = next(c for c in m2["candidates"] if c["key"] == "topic:pilot")
        self.assertEqual(m2["delta"]["previous_snapshot"], "2026-W45")
        self.assertEqual(pilot["trajectory"], "rising")    # 5 of 9 last week, 8 of 10 this week… share up > 1.5x
        martin = next(l for l in m2["loops"] if "Martin" in l["title"])
        self.assertEqual(martin["weeks"], 2)
        self.assertIn("thread:ops", m2["delta"]["themes_gone"])   # Team & ops went quiet

    def test_notella_themes_are_matched(self):
        nd = self.root / "notella" / "longitudinal"
        nd.mkdir(parents=True)
        (nd / "themes.json").write_text(json.dumps({"themes": [{"name": "pilot-economics", "weight": "primary", "trajectory": "rising"}]}))
        m = self.th.measure(W1, notebook=self.th.notebook_themes(self.root / "notella"))
        self.assertEqual(next(c for c in m["candidates"] if c["key"] == "topic:pilot")["notebook"], "pilot-economics")
        self.assertEqual(self.th.notebook_themes(self.root / "nowhere"), [])

    def test_pages_show_themes_privately(self):
        m = self.th.measure(W1)
        self.th.save(self.root, self.doc(m), m)
        s = self.th.summary(self.th.snapshots(self.root)[-1])
        self.assertEqual(s["top"][0]["name"], "Pilots multiplying")
        # the Weekly builder carries them; the flight log page itself never does
        ps = self.root / "ps"
        (ps / "pa" / "weekly").mkdir(parents=True)
        (ps / "pa" / "themes").mkdir(parents=True)
        (ps / "pa" / "weekly" / "2026-W45.json").write_text(json.dumps(dict(W1, headline="h", meta="m", runway=[])))
        (ps / "pa" / "themes" / "2026-W45.json").write_text((self.root / "themes" / "2026-W45.json").read_text())
        out = self.root / "data.json"
        r = subprocess.run([sys.executable, str(ROOT.parent / "views" / "build-pa-weekly.py"), str(ps), "--out", str(self.root / "x.html"), "--json", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(out.read_text())["themes"]["top"][0]["name"], "Pilots multiplying")
        self.assertNotIn("Pilots multiplying", (self.root / "x.html").read_text())
        self.assertEqual([l["title"] for l in s["loops"]], ["Reply to Martin", "Find the CRA business number"])


class ThemePageTests(unittest.TestCase):
    def test_page_shows_themes_evidence_and_loops(self):
        import themes
        with tempfile.TemporaryDirectory() as tmp:
            m = themes.measure(W1)
            doc = ThemeTests.doc(None, m)
            doc["themes"][0]["name"] = "Pilots <multiplying>"
            snap = json.loads(themes.save(Path(tmp), doc, m).read_text())
            out = themes.to_html(snap, person="David Olsson", generated="2026-11-12 10:00")
            self.assertIn("<title>David's Week 45 Themes</title>", out)
            self.assertIn("Pilots &lt;multiplying&gt;", out)          # escaped
            self.assertIn("Pilot kicked off with TerraFlow", out)     # evidence titles come from the snapshot
            self.assertIn("Reply to Martin", out)                     # carried
            self.assertIn("only you see this page", out)
            self.assertIn('name="viewport"', out)


class PagesTests(unittest.TestCase):
    def test_weeks_accumulate_and_nothing_is_replaced(self):
        import pages
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            A = "https://claude.ai/artifact/"
            pages.add(root, kind="weekly", week="2026-W45", url=A + "w45", title="Week 45 Flight Log", by="you")
            pages.add(root, kind="weekly", week="2026-W46", url=A + "w46", title="Week 46 Flight Log")
            pages.add(root, kind="themes", week="2026-W46", url=A + "t46", title="Week 46 Themes")
            pages.add(root, kind="weekly", week="2026-W46", url=A + "w46", title="Week 46 Flight Log (fixed)")   # rerun: same link
            got = pages.load(root)
            self.assertEqual(len(got), 3)
            self.assertEqual(pages.for_week(root, "weekly", "2026-W46"), A + "w46")
            self.assertIsNone(pages.for_week(root, "weekly", "2026-W47"))
            self.assertIsNone(pages.for_week(root, "weekly", "2026-W45"))          # the person's own page is never the PA's to update
            with self.assertRaises(ValueError):
                pages.add(root, kind="weekly", url="https://example.com/x", title="x")
            out = pages.to_html(got, person="David Olsson", today=dt.date(2026, 11, 12))
            self.assertIn("This week · Week 46", out)
            self.assertIn("Week 46 Flight Log (fixed)", out)
            self.assertIn("Week 45 Flight Log", out)                                # last week stays
            self.assertLess(out.index("Week 46 Flight Log (fixed)"), out.index("Week 45 Flight Log"))
            self.assertIn("<title>David's PA Pages</title>", out)


class DetailAndStatsTests(unittest.TestCase):
    def test_every_my_day_row_has_a_detail_with_a_prompt(self):
        cands = sig.from_ps_today(PS_TODAY, TODAY) if hasattr(sig, "from_ps_today") else []
        import details as D
        m = {"kind": "meeting", "title": "Lunch", "date": "2026-11-12", "time": "12:00", "external": True, "external_attendees": 1, "attendees": 2,
             "source": "gcal", "reasons": ["today", "1 external", "no prep yet"]}
        d = D.meeting(m, {"sev": "watch", "pill": "No prep"})
        self.assertIn("Do not send anything", d["prompt"])
        self.assertEqual(d["act"]["lane"], "docs")
        q = {"kind": "milestone", "title": "M53", "date": "2026-11-13", "project": "worksona/project-state", "ownership": "unowned", "source": "ps-today", "ref": "milestones/M53.yaml"}
        a = D.assign(q, {"when": "Tomorrow", "sev": "critical"})
        self.assertEqual(a["act"]["kind"], "owner-proposal")
        self.assertIn("worksona/project-state · milestones/M53.yaml", a["source"])
        self.assertTrue(all(f["v"] not in (None, "") for f in a["facts"]))

    def test_stats_count_only_what_was_recorded(self):
        import stats
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "runs").mkdir()
            (root / "runs" / "2026-11-11.ndjson").write_text('{"ts":"2026-11-11T13:00:00Z","step":"lookahead","candidates":60,"questions":4}\n{"ts":"2026-11-11T13:01:00Z","step":"run.end"}\n')
            (root / "runs" / "2026-11-10.ndjson").write_text('{"ts":"2026-11-10T13:00:00Z","step":"run.start"}\n')   # started, never finished
            s = stats.compute(root, TODAY)
            by = {d["date"]: d["state"] for d in s["days"]}
            self.assertEqual(by["2026-11-11"], "ran")
            self.assertEqual(by["2026-11-10"], "missed")
            self.assertEqual(by["2026-11-12"], "missed")        # today, no run yet
            self.assertEqual(by["2026-11-09"], "before")        # before the PA started
            self.assertEqual(s["tiles"][0]["v"], "1 of 3")
            self.assertEqual(s["tiles"][3]["v"], "–")           # no drafts decided: not a made-up number
            # the cloud copy: only the summary syncs (the server keeps .ndjson as append-only logs)
            stats.write_run_summary(root)
            cloud = root / "cloud"
            (cloud / "pa" / "runs").mkdir(parents=True)
            (cloud / "pa" / "runs" / "summary.json").write_text((root / "runs" / "summary.json").read_text())
            c = stats.compute(cloud, TODAY, layout="cloud")
            self.assertEqual(c["tiles"][0]["v"], "1 of 3")

    def test_console_requests_become_work_orders(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PA_STATE_DIR=tmp)
            import yaml
            prof = Path(tmp) / "p.yaml"; prof.write_text(yaml.safe_dump(PROFILE))
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "pa.py"), *a], env=env, capture_output=True, text=True)
            self.assertEqual(run("init", "--profile", str(prof)).returncode, 0)
            req = Path(tmp) / "r1.json"
            req.write_text(json.dumps({"title": "Prepare a prep note: Lunch", "lane": "docs", "kind": "prep-note", "prompt": "Prepare a prep note. Do not send anything.",
                                       "note": "write a prep note", "item": {"source": "Google Calendar · 2026-11-12 12:00"}, "asked_at": "2026-11-12T17:00:00Z"}))
            bad = Path(tmp) / "r2.json"; bad.write_text(json.dumps({"title": "x", "lane": "nowhere", "kind": "k"}))
            r = run("requests", str(req), str(bad))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("docs", r.stdout)
            self.assertIn("skipped", r.stdout)
            r = run("wo", "list")
            self.assertIn("Prepare a prep note: Lunch", r.stdout)


class RunningWorkTests(unittest.TestCase):
    """Work orders that hold work running somewhere else (front door spec, section 5)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "work-orders").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _wo(self, lane="research", **kw):
        return wos.create(self.root, lane=lane, kind="brief", title="Look into it", why=[{"ref": "ask:1"}],
                          person="david-olsson", day=TODAY, **kw)

    def _dev(self):
        return self._wo("dev", workload={"project": "worksona/project-state", "repo": "Atomic-47-Labs/project-state"})

    def test_a_loop_needs_a_stop_and_a_budget(self):
        wo = self._wo()
        with self.assertRaises(ValueError):
            wos.start(self.root, wo["id"], "loop")
        with self.assertRaises(ValueError):
            wos.start(self.root, wo["id"], "loop", stop_when="the reply arrives")
        self.assertEqual(wos.load(self.root, wo["id"])["state"], "proposed")       # a refused start changes nothing
        got = wos.start(self.root, wo["id"], "loop", stop_when="the reply arrives, or 2026-11-19", budget_usd=2.0)
        self.assertEqual((got["state"], got["run"]["where"]), ("running", "loop"))
        with self.assertRaises(ValueError):
            wos.start(self.root, wo["id"], "helper")                               # already running

    def test_running_work_waits_on_a_decision_then_reports(self):
        wo = self._wo()
        wos.start(self.root, wo["id"], "helper")
        with self.assertRaises(ValueError):
            wos.report(self.root, wo["id"], "")
        with self.assertRaises(ValueError):                    # waiting means an open decision about this work order
            wos.wait(self.root, wo["id"], "D-20261112-003")
        d = dec.file(self.root, question="Send it to both contacts?", options=["Both", "Only Ana"], source="run",
                     work_order=wo["id"], day=TODAY)
        self.assertEqual((wos.load(self.root, wo["id"])["state"], wos.load(self.root, wo["id"])["waiting_on"]), ("waiting", d["id"]))
        _, moved = dec.answer(self.root, d["id"], "Only Ana", by="david-olsson")
        self.assertEqual((moved["state"], moved["waiting_on"]), ("running", None))
        done = wos.report(self.root, wo["id"], "drafts/brief.md")
        self.assertEqual((done["state"], done["run"]["result"], done["waiting_on"]), ("reported", "drafts/brief.md", None))
        s = wos.summary(self.root)
        self.assertEqual([w["id"] for w in s["back_or_waiting"]], [wo["id"]])
        self.assertEqual(s["to_review"], [])

    def test_running_work_does_not_expire(self):
        wo = self._wo()
        wos.start(self.root, wo["id"], "schedule")
        self.assertEqual(wos.expire_due(self.root, TODAY + dt.timedelta(days=60)), [])
        self.assertEqual(wos.load(self.root, wo["id"])["state"], "running")

    def test_dev_needs_a_project_and_a_repository(self):
        with self.assertRaises(ValueError):
            self._wo("dev")
        with self.assertRaises(ValueError):
            self._wo("dev", workload={"project": "worksona/project-state"})
        with self.assertRaises(ValueError):
            self._wo("docs", workload={"project": "p", "repo": "r"})
        wo = self._dev()
        self.assertEqual((wo["state"], wo["workload"]["status"], wo["workload"]["flight"]), ("proposed", None, "none"))
        with self.assertRaises(ValueError):
            wos.start(self.root, wo["id"], "helper")           # run.where is workload for dev, and only then
        self.assertEqual(wos.load(self.root, wo["id"]).get("run"), None)

    def test_the_state_follows_the_workload_status(self):
        wo = self._dev()
        with self.assertRaises(ValueError):                    # dispatched with no workload id or mailbox
            wos.workload_update(self.root, wo["id"], status="dispatched")
        with self.assertRaises(ValueError):                    # the PA does not invent a status
            wos.workload_update(self.root, wo["id"], status="done")
        got, ev = wos.workload_update(self.root, wo["id"], status="dispatched", workload_id="W-0412-retro-fix",
                                      mailbox=".cc4ps/workloads/W-0412-retro-fix", flight="asked")
        self.assertEqual((got["state"], got["run"]["where"], ev), ("dispatched", "workload", "pa.workload.dispatched"))
        with self.assertRaises(ValueError):                    # one work order, one workload
            wos.workload_update(self.root, wo["id"], workload_id="W-0999-other")
        got, ev = wos.workload_update(self.root, wo["id"], status="dispatched")
        self.assertIsNone(ev)                                  # a refresh that finds nothing new is not an event
        got, ev = wos.workload_update(self.root, wo["id"], status="in_progress", flight="cleared")
        self.assertEqual((got["state"], ev), ("running", None))
        with self.assertRaises(ValueError):                    # needs_human with nothing for the owner to decide
            wos.workload_update(self.root, wo["id"], status="needs_human")
        with self.assertRaises(ValueError):                    # nor with a decision nobody filed
            wos.workload_update(self.root, wo["id"], status="needs_human", waiting_on="D-20261112-004")
        d = dec.file(self.root, question="Apply the change to M12 (70% to 100%)?", options=["Apply", "Do not apply"],
                     recommended="Apply", why="All four acceptance checks passed.", source="reconcile", work_order=wo["id"], day=TODAY)
        self.assertEqual(wos.load(self.root, wo["id"])["state"], "running")   # filing does not move development work
        got, _ = wos.workload_update(self.root, wo["id"], status="needs_human", waiting_on=d["id"])
        self.assertEqual((got["state"], got["waiting_on"]), ("waiting", d["id"]))
        got, ev = wos.workload_update(self.root, wo["id"], status="reported", result="branch pa/W-0412-retro-fix")
        self.assertEqual((got["state"], got["waiting_on"], got["run"]["result"], ev),
                         ("reported", None, "branch pa/W-0412-retro-fix", "pa.workload.reported"))
        got, ev = wos.workload_update(self.root, wo["id"], status="reconciled")
        self.assertEqual((got["state"], ev), ("closed", "pa.workload.reconciled"))
        self.assertEqual(wos.check(got), [])

    def test_development_work_stops_at_you_approve_each_one(self):
        key = wos.pattern_key("dev", "fix", "project-state")
        for _ in range(5):
            pat = ledger.record(self.root, key, "approved", cls=wos.LANE_CLASS["dev"], seconds=60, description="a fix")
        self.assertEqual(pat["rung"], "proposed")
        ledger.promote(self.root, key, "supervised", by="david-olsson")
        for _ in range(12):
            pat = ledger.record(self.root, key, "approved", cls=wos.LANE_CLASS["dev"], seconds=60, description="a fix")
        self.assertEqual(pat["rung"], "supervised")
        self.assertFalse(pat.get("proposal"))                  # ten clean runs do not earn a schedule
        with self.assertRaises(ValueError):
            ledger.promote(self.root, key, "scheduled", by="david-olsson")
        # the same class in another lane still may
        self.assertEqual(ledger.ceiling_of("hygiene.tidy.general", "internal-consequential"), "scheduled")

    def test_command_line_files_dev_work_and_prints_the_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            import yaml
            env = dict(os.environ, PA_STATE_DIR=tmp)
            prof = Path(tmp) / "p.yaml"; prof.write_text(yaml.safe_dump(PROFILE))
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "pa.py"), *a], env=env, capture_output=True, text=True)
            self.assertEqual(run("init", "--profile", str(prof)).returncode, 0)
            why = json.dumps({"type": "request", "ref": "conversation"})
            r = run("wo", "add", "--lane", "dev", "--kind", "fix", "--title", "Fix the retro", "--why", why)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("workload.project", r.stderr)
            r = run("wo", "add", "--lane", "dev", "--kind", "fix", "--title", "Fix the retro", "--why", why,
                    "--project", "worksona/project-state", "--repo", "Atomic-47-Labs/project-state")
            self.assertEqual(r.returncode, 0, r.stderr)
            wid = r.stdout.strip()
            out = json.loads(run("wo", "workload", wid, "--status", "dispatched", "--workload-id", "W-0412-retro-fix",
                                 "--mailbox", ".cc4ps/workloads/W-0412-retro-fix").stdout)
            self.assertEqual(out["event"]["event"], "pa.workload.dispatched")
            self.assertEqual(out["state"], "dispatched")
            self.assertEqual(run("validate").stdout.strip(), "valid")
            self.assertIn('"running": 1', run("status").stdout)


class FrontDoorTests(unittest.TestCase):
    """Asking the PA files a work order; My day says what is running (front door spec, sections 4 and 9)."""

    def setUp(self):
        import yaml
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        env = dict(os.environ, PA_STATE_DIR=self.tmp.name)
        prof = self.root / "p.yaml"; prof.write_text(yaml.safe_dump(PROFILE))
        self.run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "pa.py"), *a], env=env, capture_output=True, text=True)
        self.assertEqual(self.run("init", "--profile", str(prof)).returncode, 0)

    def tearDown(self):
        self.tmp.cleanup()

    def _ask(self, *extra, title="Brief on Halden", lane="research", kind="company-brief"):
        r = self.run("ask", "--lane", lane, "--kind", kind, "--title", title, "--words", "look into them before Thursday", *extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_asking_files_one_work_order_and_asking_twice_files_no_second(self):
        a = self._ask()
        self.assertEqual((a["state"], a["event"]["event"], a["event"]["from"]), ("proposed", "pa.request.filed", "conversation"))
        self.assertEqual(self._ask()["id"], a["id"])
        self.assertNotEqual(self._ask(title="Brief on Corvane")["id"], a["id"])
        wo = wos.load(self.root, a["id"])
        self.assertEqual((wo["why"][0]["type"], wo["why"][0]["ref"]), ("request", "conversation"))

    def test_dev_requests_name_their_repository(self):
        r = self.run("ask", "--lane", "dev", "--kind", "fix", "--title", "Fix the retro")
        self.assertNotEqual(r.returncode, 0)
        a = self._ask("--project", "worksona/project-state", "--repo", "Atomic-47-Labs/project-state", title="Fix the retro", lane="dev", kind="fix")
        self.assertEqual(a["workload"]["repo"], "Atomic-47-Labs/project-state")

    def test_running_lists_what_needs_you_first(self):
        ids = [self._ask(title=t)["id"] for t in ("One", "Two", "Three")]
        self.assertEqual(json.loads(self.run("running").stdout), {"decisions": [], "checks": {"decisions_waiting": [], "workloads_stuck": []},
                                                                  "addressed_to_you": [], "needs_you": [], "running": [], "drafts_to_review": []})
        self.run("wo", "start", ids[0], "--where", "helper")
        self.run("wo", "start", ids[1], "--where", "loop", "--stop-when", "the reply arrives", "--budget", "2")
        self.run("wo", "start", ids[2], "--where", "session")
        filed = json.loads(self.run("decision", "file", "--question", "Keep checking past Friday?", "--option", "Yes", "--option", "No",
                                    "--work-order", ids[1], "--source", "run").stdout)
        self.assertEqual(filed["event"]["event"], "pa.decision.filed")
        self.run("wo", "report", ids[2], "--result", "drafts/three.md")
        out = json.loads(self.run("running").stdout)
        self.assertEqual([r["id"] for r in out["needs_you"]], [ids[1], ids[2]])     # waiting, then back
        self.assertEqual([r["pill"] for r in out["needs_you"]], ["Needs you", "Back, to check"])
        self.assertEqual([r["id"] for r in out["running"]], [ids[0]])
        self.assertIn(f"waits on {filed['id']}", out["needs_you"][0]["sub"])
        self.assertEqual([d["id"] for d in out["decisions"]], [filed["id"]])

    def test_only_an_offered_option_answers_a_decision_and_the_work_goes_on(self):
        wid = self._ask()["id"]
        self.run("wo", "start", wid, "--where", "helper")
        r = self.run("decision", "file", "--question", "Which contact?", "--option", "Ana", "--source", "run")
        self.assertNotEqual(r.returncode, 0)                                       # one option is not a decision
        r = self.run("decision", "file", "--question", "Which contact?", "--option", "Ana", "--option", "Ben", "--recommend", "Ana", "--source", "run")
        self.assertIn("needs a why", r.stderr)                                     # a recommendation says why
        args = ("decision", "file", "--question", "Which contact?", "--option", "Ana", "--option", "Ben", "--recommend", "Ana",
                "--why", "Ana signed the last order.", "--work-order", wid, "--source", "run")
        did = json.loads(self.run(*args).stdout)["id"]
        self.assertEqual(json.loads(self.run(*args).stdout)["id"], did)            # the same question twice is one decision
        self.assertEqual(wos.load(self.root, wid)["state"], "waiting")
        r = self.run("decision", "answer", did, "yes go ahead")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not one of the options", r.stderr)
        self.assertEqual(dec.load(self.root, did)["state"], "open")
        out = json.loads(self.run("decision", "answer", did, "Ben", "--note", "Ana is away").stdout)
        self.assertEqual((out["state"], out["answer"], out["resumed"], out["event"]["event"]), ("answered", "Ben", wid, "pa.decision.answered"))
        self.assertEqual(dec.load(self.root, did)["answered_by"], "david-olsson")
        self.assertNotEqual(self.run("decision", "answer", did, "Ana").returncode, 0)   # answered once
        self.assertEqual(self.run("validate").stdout.strip(), "valid")

    def test_my_day_opens_with_decisions_and_old_ones_are_flagged(self):
        d = dec.file(self.root, question="Apply the change to <M12>?", options=["Apply", "Do not apply"], recommended="Apply",
                     why="Checks passed.", source="reconcile", day=TODAY)
        rows = pagemod.decisions_view(dec.open_decisions(self.root))
        self.assertEqual((rows[0]["pill"], rows[0]["detail"]["kind"]), ("Your decision", "Decision"))
        self.assertIn("Do not answer it for me", rows[0]["detail"]["prompt"])
        later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=4)
        self.assertEqual(pagemod.decisions_view(dec.open_decisions(self.root), later)[0]["pill"], "Waiting on you")
        self.assertEqual([x["id"] for x in dec.waiting_long(self.root, later)], [d["id"]])
        self.assertEqual(dec.waiting_long(self.root), [])
        view = {"date": TODAY, "first": "David", "verdict": ["Nothing urgent. ", "A clear day", "."], "lede": "", "steps": [], "stats": [],
                "today": [], "late": [], "next_days": [], "assign": [], "house": [], "review": [], "proposed": [], "ladder": [], "lesson": None,
                "next": ["Your day is in order.", "Back to the top", "#top"], "lights": [], "late_total": 0, "assign_total": 0, "routines": [],
                "decisions": rows, "running": [{"when": "", "title": "A run", "sub": "", "sev": "clear", "pill": "Running", "state": "running"}]}
        drawn = pagemod.to_html(view, "now")
        self.assertIn("Apply the change to &lt;M12&gt;?", drawn)
        self.assertLess(drawn.index('id="decisions"'), drawn.index('id="running"'))     # decisions come first
        dec.withdraw(self.root, d["id"], "the milestone was closed by hand")
        self.assertEqual(dec.open_decisions(self.root), [])

    def test_a_dispatched_workload_nobody_picks_up_is_raised(self):
        a = self._ask("--project", "worksona/project-state", "--repo", "Atomic-47-Labs/project-state", title="Fix the retro", lane="dev", kind="fix")
        self.run("wo", "workload", a["id"], "--status", "dispatched", "--workload-id", "W-1", "--mailbox", ".cc4ps/workloads/W-1")
        self.assertEqual(json.loads(self.run("running").stdout)["checks"]["workloads_stuck"], [])
        wo = wos.load(self.root, a["id"]); wo["run"]["started"] = "2026-11-01T09:00:00Z"; wos.save(self.root, wo)
        self.assertEqual(json.loads(self.run("running").stdout)["checks"]["workloads_stuck"], [a["id"]])

    def test_my_day_shows_running_work_and_keeps_up_through_the_day(self):
        view = {"date": "2026-11-12", "first": "David", "verdict": ["Nothing urgent. ", "A clear day", "."], "lede": "", "steps": [], "stats": [],
                "today": [], "late": [], "next_days": [], "assign": [], "house": [], "review": [], "proposed": [], "ladder": [], "lesson": None,
                "next": ["Your day is in order.", "Back to the top", "#top"], "lights": [], "late_total": 0, "assign_total": 0, "routines": []}
        (self.root / "briefs" / "latest.json").write_text(json.dumps(view))       # a brief from before running work existed
        drawn = pagemod.to_html(dict(view, date=TODAY), "now")
        self.assertNotIn("Running for you", drawn)                                 # nothing running: no empty section
        wid = self._ask(title="Brief on <Halden>")["id"]
        self.run("wo", "start", wid, "--where", "helper")                          # the page follows without a morning run
        latest = json.loads((self.root / "briefs" / "latest.json").read_text())
        self.assertEqual([r["id"] for r in latest["running"]], [wid])
        self.assertEqual(latest["running"][0]["detail"]["kind"], "Running work")
        html_page = (self.root / "briefs" / "latest.html").read_text()
        self.assertIn("Running for you", html_page)
        self.assertIn("Brief on &lt;Halden&gt;", html_page)
        self.run("wo", "report", wid, "--result", "drafts/halden.md")
        self.assertIn("Back, to check", (self.root / "briefs" / "latest.html").read_text())

    def test_two_console_requests_on_one_day_are_two_work_orders(self):
        files = []
        for i, t in enumerate(("Prep note: lunch", "Prep note: dinner")):
            f = self.root / f"r{i}.json"
            f.write_text(json.dumps({"title": t, "lane": "docs", "kind": "prep-note", "asked_at": f"2026-11-12T17:0{i}:00Z"}))
            files.append(str(f))
        self.run("requests", *files)
        self.run("requests", files[0])                                             # the same request again files nothing new
        self.assertEqual(len(wos.all_orders(self.root)), 2)


class DevPathTests(unittest.TestCase):
    """Development work through cc4ps: the PA reads the workload's files and the work order follows (spec section 6)."""

    WID = "W-12-retro-fix"

    def setUp(self):
        import yaml
        self.yaml = yaml
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "pa"
        self.repo = Path(self.tmp.name) / "repo"
        (self.repo / ".cc4ps").mkdir(parents=True)
        (self.repo / ".cc4ps" / "config.yaml").write_text("schema: 1\nmailbox_root: .cc4ps/workloads\nhome: server\n")
        self.box = self.repo / ".cc4ps" / "workloads" / self.WID
        profile = dict(PROFILE, repos=[{"project": "worksona/project-state", "repo": "Atomic-47-Labs/project-state", "path": str(self.repo)}])
        env = dict(os.environ, PA_STATE_DIR=str(self.root))
        prof = Path(self.tmp.name) / "p.yaml"; prof.write_text(yaml.safe_dump(profile))
        self.run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "pa.py"), *a], env=env, capture_output=True, text=True)
        self.assertEqual(self.run("init", "--profile", str(prof)).returncode, 0)
        r = self.run("ask", "--lane", "dev", "--kind", "fix", "--title", "Fix the retro", "--project", "worksona/project-state",
                     "--repo", "Atomic-47-Labs/project-state")
        self.wo = json.loads(r.stdout)["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def _spec(self, status="dispatched", **extra):
        self.box.mkdir(parents=True, exist_ok=True)
        (self.box / "spec.yaml").write_text(self.yaml.safe_dump(dict({"workload_id": self.WID, "title": "Fix the retro", "status": status,
                                                                      "repo": {"identity": "project-state", "branch_name": "fix/retro"}}, **extra)))

    def _refresh(self):
        r = self.run("workloads", "refresh")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_link_needs_a_spec_in_the_repository_mailbox(self):
        r = self.run("workloads", "link", self.wo, "--workload-id", self.WID)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(".cc4ps/workloads", r.stderr)                 # it says where it looked
        self.assertEqual(wos.load(self.root, self.wo)["state"], "proposed")
        self._spec()
        out = json.loads(self.run("workloads", "link", self.wo, "--workload-id", self.WID).stdout)
        self.assertEqual((out["state"], out["workload"]["mailbox"], out["event"], out["has_flight"]),
                         ("dispatched", f".cc4ps/workloads/{self.WID}", "pa.workload.dispatched", False))
        self.assertNotEqual(self.run("workloads", "link", self.wo, "--workload-id", "../../etc").returncode, 0)

    def test_the_work_order_follows_claim_report_and_reconcile(self):
        self._spec()
        self.run("workloads", "link", self.wo, "--workload-id", self.WID)
        self.assertEqual(self._refresh(), {"changed": [], "unchanged": 1, "unreadable": []})
        (self.box / "claim.yaml").write_text("workload_id: W-12-retro-fix\nstatus: active\n")
        got = self._refresh()["changed"][0]
        self.assertEqual((got["from"], got["to"], got["event"]), ("dispatched", "running", None))
        (self.box / "claim.yaml").write_text("workload_id: W-12-retro-fix\nstatus: released\n")
        (self.box / "report.yaml").write_text("outcome: completed\nopen_questions: []\n")
        got = self._refresh()["changed"][0]
        self.assertEqual((got["to"], got["event"]["event"], got["report"]), ("reported", "pa.workload.reported", f".cc4ps/workloads/{self.WID}/report.yaml"))
        r = self.run("verdict", self.wo, "approved")               # not before it is reconciled
        self.assertNotEqual(r.returncode, 0)
        self._spec(status="reconciled")
        got = self._refresh()["changed"][0]
        self.assertEqual((got["to"], got["event"]["event"]), ("closed", "pa.workload.reconciled"))
        self.assertEqual(self._refresh()["changed"], [])           # closed work is not read again
        r = self.run("verdict", self.wo, "approved", "--seconds", "90")
        self.assertEqual(r.returncode, 0, r.stderr)
        wo = wos.load(self.root, self.wo)
        self.assertEqual((wo["state"], wo["verdict"]), ("closed", "approved"))
        self.assertEqual(self.run("validate").stdout.strip(), "valid")

    def test_a_workload_that_stops_for_its_owner_files_a_decision(self):
        self._spec()
        self.run("workloads", "link", self.wo, "--workload-id", self.WID)
        (self.box / "report.yaml").write_text(self.yaml.safe_dump({"outcome": "needs_human",
                                              "open_questions": [{"question": "Keep the old retro format or migrate it?"}]}))
        got = self._refresh()["changed"][0]
        self.assertEqual(got["to"], "waiting")
        d = dec.load(self.root, got["decision"])
        self.assertIn("Keep the old retro format or migrate it?", d["question"])
        self.assertEqual((d["from"]["work_order"], d["recommended"]), (self.wo, None))   # the PA does not pick
        self.assertEqual(self._refresh()["changed"], [])           # read again: no second decision
        self.assertEqual(len(dec.open_decisions(self.root)), 1)
        self.assertEqual(self.run("validate").stdout.strip(), "valid")

    def test_a_failed_workload_and_a_repository_that_is_not_here(self):
        self._spec()
        self.run("workloads", "link", self.wo, "--workload-id", self.WID)
        (self.box / "report.yaml").write_text("outcome: failed\n")
        self.assertEqual(self._refresh()["changed"][0]["to"], "failed")
        r = self.run("ask", "--lane", "dev", "--kind", "fix", "--title", "Other fix", "--project", "worksona/elsewhere", "--repo", "a/b")
        other = json.loads(r.stdout)["id"]
        wos.workload_update(self.root, other, status="dispatched", workload_id="W-1", mailbox=".cc4ps/workloads/W-1")
        out = self._refresh()
        self.assertEqual([u["work_order"] for u in out["unreadable"]], [other])   # said, not guessed
        self.assertEqual(wos.load(self.root, other)["state"], "dispatched")

    def test_triage_can_move_or_close_a_request(self):
        moved = json.loads(self.run("wo", "move", self.wo, "--lane", "docs", "--kind", "one-pager").stdout)
        wo = wos.load(self.root, self.wo)
        self.assertEqual((wo["lane"], wo["class"], wo.get("workload"), moved["state"]), ("docs", "internal-reversible", None, "proposed"))
        self.assertTrue(wo["pattern"].startswith("docs.one-pager."))
        self.assertNotEqual(self.run("wo", "close", self.wo).returncode, 0)        # a reason is required
        self.run("wo", "close", self.wo, "--reason", "too small to hand over; done in conversation")
        self.assertEqual(wos.load(self.root, self.wo)["state"], "skipped")
        self.assertEqual(ledger.all_patterns(self.root), [])                       # closing is not the owner's verdict

    def _profile(self, **dev):
        prof = Path(self.tmp.name) / "p2.yaml"
        prof.write_text(self.yaml.safe_dump(dict(PROFILE, repos=[{"project": "worksona/project-state", "repo": "Atomic-47-Labs/project-state",
                                                                   "path": str(self.repo)}], dev=dev)))
        self.assertEqual(self.run("init", "--profile", str(prof), "--force").returncode, 0)

    def test_autopilot_needs_a_flight_length_the_owner_chose(self):
        b = json.loads(self.run("workloads", "brief", self.wo).stdout)      # the test profile sets no dev block
        self.assertEqual((b["flight"], b["mailbox_root"]), (None, ".cc4ps/workloads"))
        self.assertIn("Do not include a flight block", b["flight_note"])
        self._profile(autopilot="on", flight_minutes=45)
        b = json.loads(self.run("workloads", "brief", self.wo).stdout)
        self.assertEqual(b["flight"], {"max_minutes": 45})
        self.assertIn("standing decision", b["flight_note"])
        self._profile(autopilot="off", flight_minutes=45)
        self.assertEqual(json.loads(self.run("workloads", "brief", self.wo).stdout)["flight"], None)
        import workloads as wls
        self.assertTrue(wls.check_profile({"dev": {"flight_minutes": 0}}))
        self.assertTrue(wls.check_profile({"dev": {"flight_minutes": "60"}}))
        self.assertEqual(wls.check_profile({"dev": {"autopilot": "on", "flight_minutes": 60}}), [])

    def test_a_flight_is_asked_for_once_and_a_refusal_is_final(self):
        self._profile(autopilot="on", flight_minutes=45)
        self._spec()                                                        # dispatched without a flight block
        out = json.loads(self.run("workloads", "link", self.wo, "--workload-id", self.WID).stdout)
        self.assertEqual(out["flight_plan"]["ask"], False)
        self.assertIn("no flight block", out["flight_plan"]["why"])         # the PA does not add one afterwards
        self._spec(flight={"max_minutes": 45})
        plan = json.loads(self.run("workloads", "flight", self.wo).stdout)
        self.assertEqual((plan["ask"], plan["max_minutes"]), (True, 45))
        self.assertNotEqual(self.run("workloads", "flight", self.wo, "--record", "cleared").returncode, 0)   # not before it is asked
        self.assertEqual(json.loads(self.run("workloads", "flight", self.wo, "--record", "asked").stdout)["flight"], "asked")
        self.assertEqual(json.loads(self.run("workloads", "flight", self.wo).stdout)["ask"], False)          # asked once
        self.run("workloads", "flight", self.wo, "--record", "refused")
        plan = json.loads(self.run("workloads", "flight", self.wo).stdout)
        self.assertEqual(plan["ask"], False)
        self.assertIn("not retried", plan["why"])
        self.assertNotEqual(self.run("workloads", "flight", self.wo, "--record", "asked").returncode, 0)
        self.assertEqual(wos.load(self.root, self.wo)["state"], "dispatched")   # it waits to be picked up by hand
        self.assertEqual(self.run("validate").stdout.strip(), "valid")

    def test_a_cleared_flight_shows_on_my_day_and_autopilot_off_never_asks(self):
        self._profile(autopilot="on", flight_minutes=45)
        self._spec(flight={"max_minutes": 45})
        self.run("workloads", "link", self.wo, "--workload-id", self.WID)
        self.run("workloads", "flight", self.wo, "--record", "asked")
        self.run("workloads", "flight", self.wo, "--record", "cleared")
        self.assertEqual(json.loads(self.run("running").stdout)["running"][0]["pill"], "Cleared to run")
        (self.box / "claim.yaml").write_text("status: active\n")
        self.assertEqual(self._refresh()["changed"][0]["to"], "running")
        self.assertIn("is running", json.loads(self.run("workloads", "flight", self.wo).stdout)["why"])
        self._profile(autopilot="off", flight_minutes=45)
        self.assertIn("off in your profile", json.loads(self.run("workloads", "flight", self.wo).stdout)["why"])

    def test_profile_repos_are_checked(self):
        import workloads as wls
        self.assertEqual(wls.check_profile({"repos": [{"project": "a/b"}]}), ["repos[0] needs project, repo and path"])
        two = [{"project": "a/b", "repo": "x/y", "path": "~/y"}] * 2
        self.assertIn("listed twice", wls.check_profile({"repos": two})[0])
        legacy = Path(self.tmp.name) / "legacy"; legacy.mkdir()
        self.assertEqual(wls.mailbox_roots(legacy), ["project-state/workloads"])    # no config: where cc4ps has always kept them
        self.assertEqual(json.loads(self.run("workloads", "repos").stdout)[0]["mailbox"], ".cc4ps/workloads")


class WatchTests(unittest.TestCase):
    """Watching Slack and repositories for what is addressed to the owner (front door spec, section 7)."""

    NOON = "2026-11-12T20:00:00Z"      # 12:00 in Vancouver
    NIGHT = "2026-11-13T04:00:00Z"     # 20:00 in Vancouver

    def setUp(self):
        import yaml
        self.yaml = yaml
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        env = dict(os.environ, PA_STATE_DIR=self.tmp.name)
        prof = self.root / "p.yaml"; prof.write_text(yaml.safe_dump(PROFILE))
        self.run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "pa.py"), *a], env=env, capture_output=True, text=True)
        self.assertEqual(self.run("init", "--profile", str(prof)).returncode, 0)

    def tearDown(self):
        self.tmp.cleanup()

    def _watch(self, rid, source, match, work, **trigger):
        f = self.root / f"{rid}.yaml"
        f.write_text(self.yaml.safe_dump({"id": rid, "title": rid, "trigger": dict({"type": "watch", "source": source, "match": match}, **trigger),
                                          "work": {"kind": work}, "class": "internal-reversible", "output": "x"}))
        return self.run("routine", "add", "--file", str(f))

    def _slack(self, *rows):
        (self.root / "tick" / "slack.json").write_text(json.dumps({"hits": list(rows)}))

    def _tick(self, now):
        r = self.run("tick", "--now", now)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [] if r.stdout.strip() == "nothing due" else json.loads(r.stdout)

    MENTION = {"kind": "mention", "channel": "#sales", "author": "Ana", "link": "https://slack.example/p1", "at": "2026-11-12T19:40:00Z",
               "text": "can you look at the Halden numbers before 3"}

    def test_a_watch_is_checked_before_it_is_switched_on(self):
        self.assertNotEqual(self._watch("w1", "email", "mentions-and-dms", "raise").returncode, 0)
        self.assertNotEqual(self._watch("w1", "slack", "review-requests", "raise").returncode, 0)   # a repo match on a Slack watch
        self.assertNotEqual(self._watch("w1", "slack", "channels", "raise").returncode, 0)          # which channels?
        self.assertNotEqual(self._watch("w1", "slack", "mentions-and-dms", "send-reply").returncode, 0)
        self.assertNotEqual(self._watch("w1", "slack", "mentions-and-dms", "raise", quiet_hours="evening").returncode, 0)
        r = self._watch("w1", "slack", "mentions-and-dms", "raise", quiet_hours="18:00-08:00")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Watching Slack mentions and direct messages", r.stdout)
        self.assertEqual(self.run("routine", "add", "--template", "watch-repo-reviews").returncode, 0)
        src = json.loads(self.run("watch", "sources").stdout)
        self.assertEqual((src["slack"]["kinds"], src["repo"]["kinds"]), (["dm", "mention"], ["review-request"]))
        self.assertEqual(self.run("validate").stdout.strip(), "valid")

    def test_a_mention_becomes_a_line_on_my_day_and_no_text_is_kept(self):
        self._watch("w1", "slack", "mentions-and-dms", "raise")
        self._slack(self.MENTION, {"kind": "channel", "channel": "random", "author": "Ben", "at": "2026-11-12T19:41:00Z"})
        jobs = self._tick(self.NOON)
        self.assertEqual(len(jobs), 1)                                     # the channel chatter matched no watch
        self.assertEqual((jobs[0]["settled"]["kind"], jobs[0]["event"]["event"], jobs[0]["title"]),
                         ("raise", "pa.watch.hit", "Ana mentioned you in #sales"))
        self.assertFalse((self.root / "tick" / "slack.json").exists())     # the fetch is not kept
        for f in self.root.rglob("*"):
            if f.is_file() and f.suffix in (".json", ".yaml", ".ndjson", ".html") and f.name != "p.yaml":
                self.assertNotIn("Halden numbers", f.read_text(), f.name)
        out = json.loads(self.run("running").stdout)
        self.assertEqual([r["title"] for r in out["addressed_to_you"]], ["Ana mentioned you in #sales"])
        self._slack(self.MENTION)                                           # fetched again an hour later: not raised twice
        self.assertEqual(self._tick("2026-11-12T21:00:00Z"), [])
        hid = out["addressed_to_you"][0]["id"]
        self.assertNotEqual(self.run("watch", "seen", "slack:nope").returncode, 0)
        self.assertIn("cleared 1", self.run("watch", "seen", hid).stdout)
        self.assertEqual(json.loads(self.run("running").stdout)["addressed_to_you"], [])
        self.assertEqual(self.run("validate").stdout.strip(), "valid")

    def test_quiet_hours_hold_a_hit_until_the_first_tick_after_them(self):
        self._watch("w1", "slack", "mentions-and-dms", "raise", quiet_hours="18:00-08:00")
        self._slack(dict(self.MENTION, at="2026-11-13T03:50:00Z"))
        self.assertEqual(self._tick(self.NIGHT), [])
        self.assertEqual(json.loads(self.run("running").stdout)["addressed_to_you"], [])
        got = self._tick("2026-11-13T17:00:00Z")                            # 09:00 next morning, with no new fetch
        self.assertEqual([j["title"] for j in got], ["Ana mentioned you in #sales"])

    def test_a_hit_can_become_a_draft_to_write_or_a_decision(self):
        self._watch("w1", "slack", "mentions-and-dms", "draft-reply")
        self._watch("w2", "repo", "review-requests", "file-decision")
        self._slack({"kind": "dm", "author": "Ana", "link": "https://slack.example/d1", "at": "2026-11-12T19:40:00Z"})
        (self.root / "tick" / "repo.json").write_text(json.dumps([
            {"kind": "review-request", "repo": "Atomic-47-Labs/project-state", "number": 164, "title": "Research retro fix", "author": "Fulvio",
             "link": "https://github.example/pr/164", "at": "2026-11-12T19:00:00Z", "body": "please look at the migration"}]))
        jobs = {j["settled"]["kind"]: j for j in self._tick(self.NOON)}
        wo = wos.load(self.root, jobs["draft-reply"]["settled"]["ref"])
        self.assertEqual((wo["lane"], wo["kind"], wo["state"], wo["class"], wo["why"][0]["type"]), ("comms", "reply", "proposed", "external", "watch"))
        d = dec.load(self.root, jobs["file-decision"]["settled"]["ref"])
        self.assertEqual((d["from"]["source"], d["recommended"], d["state"]), ("watch", None, "open"))
        self.assertIn("Fulvio asked for your review on Atomic-47-Labs/project-state#164", d["question"])
        # the reply still has to be drafted, so its job is open; the decision's job is finished
        import routines as rts
        self.assertIsNone(rts.load(self.root, "w1")["last_run"])
        self.assertEqual(rts.load(self.root, "w2")["last_run"]["outcome"], "prepared")
        self.assertNotIn("migration", (self.root / "signals" / "watch.json").read_text())
        html_page = pagemod.to_html({"date": TODAY, "first": "David", "verdict": ["", "", ""], "lede": "", "steps": [], "stats": [], "today": [], "late": [],
                                     "next_days": [], "assign": [], "house": [], "review": [], "proposed": [], "ladder": [], "lesson": None,
                                     "next": ["", "", "#top"], "lights": [], "late_total": 0, "assign_total": 0, "routines": [],
                                     "watch": pagemod.watch_view(__import__("watch").raised(self.root))}, "now")
        self.assertIn("Addressed to you", html_page)
        self.assertIn("Reply drafted", html_page)

    def test_named_channels_and_repositories_only(self):
        self._watch("w1", "slack", "channels", "raise", channels=["#leadership"])
        self._slack({"kind": "channel", "channel": "leadership", "count": 3, "at": "2026-11-12T19:00:00Z"},
                    {"kind": "channel", "channel": "random", "count": 9, "at": "2026-11-12T19:00:00Z"})
        self.assertEqual([j["title"] for j in self._tick(self.NOON)], ["3 new messages in #leadership"])


class MirrorTests(unittest.TestCase):
    """The private project is the truth; the local folder is a working copy (front door spec, section 3)."""

    def _pa(self, home):
        env = dict(os.environ, PA_STATE_DIR=str(home))
        return lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "pa.py"), *a], env=env, capture_output=True, text=True)

    def _first_machine(self, tmp):
        import yaml
        a = Path(tmp) / "a"
        prof = Path(tmp) / "p.yaml"; prof.write_text(yaml.safe_dump(PROFILE))
        run = self._pa(a)
        self.assertEqual(run("init", "--profile", str(prof)).returncode, 0)
        wo = wos.create(a, lane="docs", kind="prep-note", title="Prep: lunch", why=[{"ref": "cal:1"}],
                        person="david-olsson", day=TODAY, source="cal:1")
        (a / "delivery.json").write_text(json.dumps({"pa_project": "worksona/pa-david", "artifact_url": "https://claude.ai/artifact/x"}))
        return a, run, wo

    def _upload(self, run, cloud_dir):
        """What the session does with the connector: write each changed file at its project path, then mark it."""
        plan = json.loads(run("sync-plan").stdout)
        for row in plan["changed"]:
            dest = Path(cloud_dir) / row["cloud"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(Path(row["local"]).read_bytes())
        if plan["changed"]:
            self.assertEqual(run("sync-mark", *[r["cloud"] for r in plan["changed"]]).returncode, 0)
        return plan

    def _listing(self, cloud_dir):
        import hashlib
        return [{"path": f.relative_to(cloud_dir).as_posix(), "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
                for f in sorted(Path(cloud_dir).rglob("*")) if f.is_file()]

    def test_a_new_session_restores_the_working_copy_from_the_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, run_a, wo = self._first_machine(tmp)
            cloud = Path(tmp) / "cloud"
            self._upload(run_a, cloud)
            b = Path(tmp) / "b"
            run_b = self._pa(b)
            self.assertEqual(json.loads(run_b("restore-plan").stdout)["working_copy"], "missing")
            # one read tells the new session what the project holds: state/pa.json names every file
            plan = json.loads(run_b("restore-plan", str(cloud / "state" / "pa.json")).stdout)
            self.assertEqual(plan["fetch"][0], "state/pa.json")
            self.assertIn("pa/profile.yaml", plan["fetch"])
            self.assertIn(f"pa/work-orders/{wo['id']}.yaml", plan["fetch"])
            r = run_b("restore", "--from", str(cloud))
            self.assertEqual(r.returncode, 0, r.stderr)
            out = json.loads(r.stdout)
            self.assertEqual(out["problems"], [])
            self.assertEqual(wos.load(b, wo["id"])["title"], "Prep: lunch")
            self.assertEqual(json.loads((b / "delivery.json").read_text())["pa_project"], "worksona/pa-david")
            # nothing to send back, and the next work order does not reuse a number
            self.assertEqual(json.loads(run_b("sync-plan").stdout)["changed"], [])
            nxt = wos.create(b, lane="docs", kind="prep-note", title="Prep: dinner", why=[{"ref": "cal:2"}],
                             person="david-olsson", day=TODAY, source="cal:2")
            self.assertNotEqual(nxt["id"], wo["id"])
            self.assertEqual([r["cloud"] for r in json.loads(run_b("sync-plan").stdout)["changed"]],
                             [f"pa/work-orders/{nxt['id']}.yaml", "state/pa.json"])

    def test_restore_needs_the_profile_and_ignores_paths_it_does_not_keep(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            (src / "pa" / "work-orders").mkdir(parents=True)
            (src / "pa" / "work-orders" / "WO-20261112-001.yaml").write_text("id: WO-20261112-001\n")
            (src / "milestones").mkdir()
            (src / "milestones" / "M01-x.yaml").write_text("id: M01\n")
            b = Path(tmp) / "b"
            r = self._pa(b)("restore", "--from", str(src))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("pa/profile.yaml", r.stderr)
            self.assertFalse((b / "work-orders" / "WO-20261112-001.yaml").exists())
            import mirror
            self.assertIsNone(mirror.local_path(b, "milestones/M01-x.yaml"))
            self.assertIsNone(mirror.local_path(b, "pa/work-orders/../../etc/passwd"))
            self.assertIsNone(mirror.local_path(b, "pa/weekly/2026-W46.html"))
            self.assertEqual(mirror.local_path(b, "pa/weekly/2026-W46.json"), b / "weekly" / "2026-W46.json")

    def test_when_both_sides_changed_the_project_wins_and_the_local_copy_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, run_a, wo = self._first_machine(tmp)
            cloud = Path(tmp) / "cloud"
            self._upload(run_a, cloud)
            rel = f"pa/work-orders/{wo['id']}.yaml"
            # another session moved the project's copy; this one edited its own
            theirs = wos.load(a, wo["id"]); theirs["title"] = "Prep: lunch (theirs)"
            import yaml
            (cloud / rel).write_text(yaml.safe_dump(theirs, sort_keys=False))
            mine = wos.load(a, wo["id"]); mine["title"] = "Prep: lunch (mine)"; wos.save(a, mine)
            listing = Path(tmp) / "listing.json"; listing.write_text(json.dumps(self._listing(cloud)))
            plan = json.loads(run_a("restore-plan", str(listing)).stdout)
            self.assertEqual(plan["conflicts"], [rel])
            out = json.loads(run_a("restore", "--from", str(cloud)).stdout)
            self.assertEqual(wos.load(a, wo["id"])["title"], "Prep: lunch (theirs)")
            self.assertEqual(len(out["kept_aside"]), 1)
            self.assertIn("(mine)", (a / out["kept_aside"][0]).read_text())

    def test_only_one_side_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, run_a, wo = self._first_machine(tmp)
            cloud = Path(tmp) / "cloud"
            self._upload(run_a, cloud)
            rel = f"pa/work-orders/{wo['id']}.yaml"
            mine = wos.load(a, wo["id"]); mine["title"] = "Prep: lunch, edited here"; wos.save(a, mine)
            listing = Path(tmp) / "listing.json"; listing.write_text(json.dumps(self._listing(cloud)))
            plan = json.loads(run_a("restore-plan", str(listing)).stdout)
            self.assertEqual((plan["fetch"], plan["conflicts"], plan["upload"]), ([], [], [rel]))
            # state.json goes up last, because it names the file that changed; then nothing is left
            self.assertEqual([r["cloud"] for r in self._upload(run_a, cloud)["changed"]], [rel, "state/pa.json"])
            self.assertEqual(json.loads(run_a("sync-plan").stdout)["changed"], [])
            # and the project's own state now says so: a session that is up to date fetches nothing
            again = json.loads(run_a("restore-plan", str(cloud / "state" / "pa.json")).stdout)
            self.assertEqual((again["fetch"], again["conflicts"], again["upload"]), ([], [], []))


class WeekMapTests(unittest.TestCase):
    """The week map draws only what was recorded: a slot with no record is not run, never filled in."""

    def setUp(self):
        import weekmap
        self.weekmap = weekmap
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        import yaml
        (self.root / "profile.yaml").write_text(yaml.safe_dump(PROFILE))
        (self.root / "runs").mkdir()
        # the PA starts on Thursday 12 Nov at 14:18Z (07:18 in Vancouver, which tzdata keeps at UTC-7 from 2026): one run, two hourly checks, one with a job
        (self.root / "runs" / "2026-11-12.ndjson").write_text("\n".join(json.dumps(x) for x in [
            {"ts": "2026-11-12T14:18:00Z", "step": "run.start"}, {"ts": "2026-11-12T14:18:05Z", "step": "lookahead", "candidates": 70, "questions": 4},
            {"ts": "2026-11-12T14:18:10Z", "step": "run.end"}, {"ts": "2026-11-12T15:30:00Z", "step": "lesson", "lesson": "basics.approve-a-draft"},
            {"ts": "2026-11-12T17:00:00Z", "step": "tick", "jobs": 0}, {"ts": "2026-11-12T18:00:00Z", "step": "tick", "jobs": 1}]) + "\n")
        (self.root / "routines").mkdir()
        (self.root / "routines" / "r.yaml").write_text(yaml.safe_dump({"id": "r", "title": "Next steps", "enabled": True, "trigger": {"type": "after-meeting"},
                                                                          "runs": [{"at": "2026-11-12T18:00:30Z", "outcome": "failed", "note": "no connector"}]}))
        (self.root / "weekly").mkdir()
        (self.root / "weekly" / "2026-W46.json").write_text(json.dumps({"week": "2026-W46", "title": "W46", "written": "2026-11-12T07:45:00-08:00",
            "meetings": [{"day": 0, "start": 9, "end": 10, "thread": "x", "title": "Monday standup"}], "builds": [], "items": [{"lane": "win", "th": "x", "t": "Shipped", "w": "Tue"}]}))
        (self.root / "themes").mkdir()
        (self.root / "themes" / "2026-W46.json").write_text(json.dumps({"week": "2026-W46", "themes": [{"key": "thread:x", "name": "Shipping things", "weight": "primary",
            "trajectory": "new", "evidence": ["i0", "m0"], "so_what": "Keep going."}], "loops": [],
            "measured": {"units_total": 2, "units": [{"id": "i0", "type": "win", "day": "Tue", "title": "Shipped"}, {"id": "m0", "type": "meeting", "day": 0, "title": "Monday standup"}],
                         "candidates": [{"key": "thread:x", "units": 2, "share": 1.0, "evidence": ["i0", "m0"]}]}}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_slots_before_the_start_are_not_counted_and_records_land_in_local_time(self):
        import datetime as _dt
        now = _dt.datetime(2026, 11, 13, 9, 0, tzinfo=_dt.timezone(_dt.timedelta(hours=-7)))   # Fri 09:00 Vancouver
        d = self.weekmap.compute(self.root, dt.date(2026, 11, 13), now=now)
        runs = {m["d"]: m for m in d["marks"] if m["layer"] == "run"}
        self.assertEqual([runs[i]["state"] for i in range(5)], ["before", "before", "before", "ran", "missed"])
        self.assertAlmostEqual(runs[3]["h"], 7.3, places=1)
        self.assertIn("70 items", runs[3]["label"])
        jobs = [m for m in d["marks"] if m["layer"] == "tick" and m["shape"] == "pip" and m.get("job")]
        self.assertEqual(len(jobs), 1)
        self.assertTrue(any(m["layer"] == "tick" and m["shape"] == "dot" and m["state"] == "missed" for m in d["marks"]), "a failed routine run shows as not done")
        self.assertTrue(all(m["state"] in ("ran", "missed", "before", "next", "yours") for m in d["marks"]))
        sched = {r["title"]: r["pill"] for r in d["resolve"][2]["rows"]}
        self.assertEqual(sched["Morning runs"], "1 of 2")
        self.assertIn("since it started on Thu", "".join(d["verdict_parts"]))

    def test_pages_reads_and_the_safety_net_come_from_the_same_records(self):
        import datetime as _dt
        now = _dt.datetime(2026, 11, 13, 9, 0, tzinfo=_dt.timezone(_dt.timedelta(hours=-7)))
        d = self.weekmap.compute(self.root, dt.date(2026, 11, 13), now=now)
        self.assertEqual([l["id"] for l in d["layers"]], ["you", "work", "pages", "run", "tick", "weekly", "themes", "improve", "reads", "net"])
        self.assertTrue(all(l["detail"]["title"] for l in d["layers"]))
        pages = [m for m in d["marks"] if m["layer"] == "pages"]
        self.assertEqual(sorted(m["label"] for m in pages), ["Flight log", "My day"])   # no themes page: the snapshot has no measured time on file
        net = {(m["d"], m["label"]): m["state"] for m in d["marks"] if m["layer"] == "net"}
        self.assertEqual(net[(0, "run?")], "before")
        self.assertEqual(net[(3, "run on file")], "ran")
        self.assertEqual(net[(4, "no run · raised")], "missed")
        self.assertEqual(net[(4, "routine failed · raised")], "missed")
        self.assertFalse(any(m["layer"] == "reads" for m in d["marks"]), "no intake record, no read mark")

    def test_project_items_land_on_the_day_they_are_due(self):
        import datetime as _dt
        (self.root / "horizon").mkdir()
        item = lambda i, date, **kw: dict({"id": i, "source": "ps-due", "kind": "milestone", "project": "acme/alpha", "title": f"Item {i}", "date": date, "time": None, "score": 50}, **kw)
        (self.root / "horizon" / "2026-11-12.json").write_text(json.dumps({"candidates": [item("a", "2026-11-12"), item("b", "2026-11-12"), item("old", "2026-10-30"),
                                                                                           {"id": "m", "kind": "meeting", "date": "2026-11-12", "title": "Standup"}]}))
        (self.root / "horizon" / "2026-11-13.json").write_text(json.dumps({"candidates": [item("b", "2026-11-12"), item("old", "2026-10-30"), item("c", "2026-11-14")]}))
        now = _dt.datetime(2026, 11, 13, 9, 30, tzinfo=_dt.timezone(_dt.timedelta(hours=-7)))
        d = self.weekmap.compute(self.root, dt.date(2026, 11, 13), now=now)
        work = {m["label"]: m for m in d["marks"] if m["layer"] == "work"}
        self.assertEqual(work["alpha · Item a"]["state"], "ran", "on Thursday's list, gone from Friday's: settled or moved")
        self.assertEqual(work["alpha · Item b"]["state"], "missed", "due Thursday and still on Friday's list: late")
        self.assertEqual(work["alpha · Item b"]["detail"]["pill"], "Late")
        late = work["alpha · Item b"]["detail"]
        self.assertEqual((late["late"]["days"], late["due"]), (1, "due Thu 12 Nov · 1 day late"))
        self.assertEqual([x["t"] for x in late["tags"]], ["late", "milestone", "alpha"])
        self.assertEqual(work["alpha · Item b"]["group"], "acme/alpha", "items of one project connect on the map")
        self.assertEqual(work["alpha · Item c"]["state"], "next")
        self.assertEqual((work["1 late from before"]["d"], work["1 late from before"]["state"]), (0, "missed"))
        self.assertFalse(any("Standup" in k for k in work), "meetings stay in the You layer")
        you = {m["label"]: m for m in d["marks"] if m["layer"] == "you"}
        self.assertEqual(you["09:00 Standup"]["state"], "yours", "a calendar event the run read shows by name")
        self.assertEqual(you["09:00 Standup"]["d"], 3)
        self.assertIn("09:00 Monday standup", you, "days before the PA started come from the flight log")
        self.assertIn("3 due this week · 1 late", next(l["sub"] for l in d["layers"] if l["id"] == "work"))

    def test_a_meeting_carries_its_prep_score_and_what_it_connects_to(self):
        import datetime as _dt
        import yaml
        (self.root / "horizon").mkdir()
        (self.root / "work-orders").mkdir(exist_ok=True)
        meet = {"id": "gcal:1", "source": "gcal", "kind": "meeting", "title": "Regina bid / no-bid", "date": "2026-11-13", "time": "11:00", "attendees": 4, "external_attendees": 2,
                "external": True, "start_at": "2026-11-13T18:00:00Z", "end_at": "2026-11-13T19:00:00Z", "score": 80, "points": [{"label": "On your list", "pts": 40}, {"label": "today", "pts": 25}, {"label": "2 external", "pts": 15}]}
        bare = dict(meet, id="gcal:2", title="Vendor call", start_at="2026-11-13T21:00:00Z", end_at="2026-11-13T21:30:00Z", time="14:00")
        task = {"id": "t1", "source": "ps-due", "kind": "milestone", "project": "acme/alpha", "title": "Confirm the Regina reference letter", "date": "2026-11-13", "score": 70, "ref": "milestones/M03-letter.yaml"}
        (self.root / "horizon" / "2026-11-13.json").write_text(json.dumps({"candidates": [meet, bare, task]}))
        (self.root / "work-orders" / "WO-012.yaml").write_text(yaml.safe_dump({"id": "WO-012", "lane": "docs", "kind": "meeting-prep", "title": "Prep note: Regina bid / no-bid",
                                                                              "created": "2026-11-12T18:00:00Z", "state": "presented", "verdict": None}))
        now = _dt.datetime(2026, 11, 13, 9, 30, tzinfo=_dt.timezone(_dt.timedelta(hours=-7)))
        d = self.weekmap.compute(self.root, dt.date(2026, 11, 13), now=now)
        by_key = {m["key"]: m for m in d["marks"] if m.get("key")}
        self.assertEqual(len(by_key), sum(1 for m in d["marks"] if m.get("key")), "every key is its own")
        you = {m["label"]: m for m in d["marks"] if m["layer"] == "you"}
        m = you["11:00 Regina bid / no-bid"]["detail"]
        self.assertEqual([x["t"] for x in m["tags"]], ["meeting", "outside guests", "1h 00m", "prep ready"])
        self.assertEqual((m["meter"]["title"], m["meter"]["left"], m["meter"]["right"]), ("Prep: drafted, not yet read", "drafted Thu 12", "meeting 11:00"))
        self.assertEqual((m["score"], m["reasons"][1]["pts"], m["when"]), (80, 25, "Fri 11:00 to 12:00 · outside guests"))
        self.assertNotIn("record", m, "the PA's own files open only where they live in the private project")
        self.assertEqual([by_key[k]["detail"]["title"] for k in m["related"]], ["Confirm the Regina reference letter"], "a name few titles carry connects two layers")
        no = you["14:00 Vendor call · no prep"]
        self.assertEqual((no["state"], no["detail"]["act"]["label"], no["detail"]["tags"][-1]), ("missed", "Prepare a prep note", {"t": "no prep", "tone": "bad"}))
        work = next(x for x in d["marks"] if x["layer"] == "work" and "Regina" in x["label"])
        self.assertEqual((work["detail"]["score"], work["detail"]["record"]), (70, {"path": "milestones/M03-letter.yaml", "project": "acme/alpha"}))
        self.assertFalse(any(k.startswith("_") for x in d["marks"] for k in x), "working fields do not leave the engine")

    def test_themes_build_up_through_the_week_from_their_evidence(self):
        d = self.weekmap.compute(self.root, dt.date(2026, 11, 13))
        t = d["themes"][0]
        self.assertEqual(t["cum"], [1, 2, 2, 2, 2, 2, 2])
        self.assertEqual(t["chips"][0]["type"], "meeting")
        self.assertEqual(d["resolve"][0]["rows"][0]["sub"], "Keep going.")
        self.assertTrue(any(m["layer"] == "weekly" and m["state"] == "ran" for m in d["marks"]))
        self.assertTrue(any(m["layer"] == "improve" and m["label"] == "lesson" for m in d["marks"]))

    def test_an_empty_folder_has_no_week(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.weekmap.compute(Path(tmp), dt.date(2026, 11, 13)), {"week": None})


class EndToEndTests(unittest.TestCase):
    def test_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PA_STATE_DIR=tmp)
            prof = Path(tmp) / "p.yaml"
            import yaml
            prof.write_text(yaml.safe_dump(PROFILE))
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "pa.py"), *a],
                                            env=env, capture_output=True, text=True)
            r = run("init", "--profile", str(prof))
            self.assertEqual(r.returncode, 0, r.stderr)
            intake = Path(run("intake-dir", "--date", "2026-11-12").stdout.strip())
            for name, payload in [("ps-today__sales-pipeline", PS_TODAY), ("ps-due__sales-pipeline", PS_DUE_SALES),
                                  ("ps-due__ai-compute", PS_DUE_AI), ("crm-tasks__me", CRM_TASKS),
                                  ("crm-opps__me", CRM_OPPS), ("gcal__primary", GCAL)]:
                (intake / f"{name}.json").write_text(json.dumps(payload))
            (intake / "gcal__broken.json").write_text("{not json")
            r = run("run", "--date", "2026-11-12")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(intake.exists(), "raw intake should be deleted after reading")
            md = (Path(tmp) / "briefs" / "2026-11-12.md").read_text()
            self.assertIn("Could not read gcal__broken.json", md)
            self.assertNotIn("SECRET BODY TEXT", (Path(tmp) / "signals" / "2026-11-12.json").read_text())
            r2 = run("run", "--date", "2026-11-12")   # rerun with no intake reuses saved signals
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(len((Path(tmp) / "runs" / "2026-11-12.ndjson").read_text().splitlines()) > 6, True)
            self.assertTrue((Path(tmp) / "learner.yaml").exists())
            r3 = run("wo", "add", "--lane", "docs", "--kind", "prep-note", "--title", "Prep note",
                     "--why", '{"type":"meeting","ref":"gcal:e2"}', "--artifact", '{"type":"doc","ref":"drive:1"}',
                     "--date", "2026-11-12")
            self.assertEqual(r3.returncode, 0, r3.stderr)
            wo_id = r3.stdout.strip()
            r4 = run("verdict", wo_id, "approved", "--seconds", "45")
            self.assertEqual(r4.returncode, 0, r4.stderr)
            self.assertIn("at prepared", r4.stdout)
            r5 = run("validate")
            self.assertEqual(r5.returncode, 0, r5.stdout + r5.stderr)


if __name__ == "__main__":
    unittest.main()
