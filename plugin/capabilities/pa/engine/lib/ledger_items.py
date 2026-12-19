"""The chief-of-staff ledger, read for the screens: what is owed, promised and asked, and when the routines last ran.

Since 2026-11-21 the ledger is many small files (hosts/routines/pa-sweep.md, "One file per item"):
  signals/items/<assignment|owed|promise>/<id>[_<thread_ts>].json   one item each
  signals/ledger.json                                               the header: cursor, counters, posted, sweeps,
                                                                    scout, morning, evening, meeting_prep
Finished items are not here: they are `pa.item.archived` lines in the project's activity log.

Read-only. The cloud routines are the only writers. Works on both layouts through stats.Files. Nothing is estimated:
a field an item does not carry stays None.
"""
from __future__ import annotations

import datetime as dt
import json
import statistics
from typing import Iterable, Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

FOLDER_KIND = {"assignment": "assignment", "owed": "owed-by-me", "promise": "promise"}
# What each status means for the person reading a screen.
WAITING_ON_OWNER = {"owed-by-me": {"open", "asked"}, "promise": {"open"}, "assignment": {"question", "proposed"}}
PA_WORK = {"assignment": {"waiting-worker", "working", "needs-session"}}
TO_CONFIRM = {"assignment": {"reported"}}
FINISHED = {"closed", "dismissed", "superseded"}


def _norm(raw: dict, folder: str, name: str) -> dict:
    """One item with the field names the screens use. Older items wrote state/what/who/since; both are accepted."""
    it = dict(raw)
    it["kind"] = raw.get("kind") or FOLDER_KIND.get(folder, folder)
    it["title"] = raw.get("title") or raw.get("what")
    it["owner"] = raw.get("owner") or raw.get("who") or raw.get("to")
    it["date"] = raw.get("date") or raw.get("since")
    it["status"] = raw.get("status") or raw.get("state")
    it["id"] = raw.get("id") or name.split("_", 1)[0]
    if not it.get("thread_ts") and "_" in name:
        it["thread_ts"] = name.split("_", 1)[1]
    it["path"] = f"signals/items/{folder}/{name}.json"
    return it


def load(f) -> dict:
    """{"header": {...}, "items": [...]}. `f` is a stats.Files. A missing ledger gives an empty one, never an error."""
    items = []
    for p in f.glob("signals/items", "*/*.json"):
        raw = f.json(f"signals/items/{p.parent.name}/{p.name}")
        if isinstance(raw, dict):
            items.append(_norm(raw, p.parent.name, p.stem))
    items.sort(key=lambda it: (it.get("date") or "", it.get("id") or ""))
    header = f.json("signals/ledger.json", {}) or {}
    return {"header": header if isinstance(header, dict) else {}, "items": items}


def pick(items: Iterable[dict], groups: dict[str, set]) -> list[dict]:
    """The items whose kind and status are in `groups` (one of the tables above), oldest first."""
    return [it for it in items if it.get("status") in groups.get(it.get("kind"), ())]


def waiting_on_owner(items):
    return pick(items, WAITING_ON_OWNER)


def pa_work(items):
    return pick(items, PA_WORK)


def to_confirm(items):
    return pick(items, TO_CONFIRM)


def counts(items: Iterable[dict]) -> dict:
    """{kind: {status: n}} for every item on the list."""
    out: dict[str, dict[str, int]] = {}
    for it in items:
        k = out.setdefault(it.get("kind") or "?", {})
        k[it.get("status") or "?"] = k.get(it.get("status") or "?", 0) + 1
    return out


def when(value) -> Optional[dt.datetime]:
    """An ISO time from the ledger as an aware UTC datetime, or None."""
    if not value:
        return None
    try:
        t = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def age_days(item: dict, now: dt.datetime) -> Optional[float]:
    t = when(item.get("date"))
    return round((now - t).total_seconds() / 86400, 1) if t else None


def runs(header: dict) -> list[dict]:
    """What the header records of the routines' runs, as one list, oldest first: {kind, at, ...}.
    The header keeps only the newest sweep lines and the last scout, morning and evening run; a full history is in
    the activity log. Meeting-prep times are local ("at" has no zone) and are passed through as written."""
    out = []
    for s in header.get("sweeps") or []:
        if s.get("at"):
            out.append({"kind": "sweep", "at": s["at"], "assignments": s.get("assignments") or 0, "replies": s.get("replies") or 0,
                        "added": s.get("added") or 0, "closed": s.get("closed") or 0, "note": s.get("note")})
    sc = header.get("scout") or {}
    if sc.get("last"):
        out.append({"kind": "scout", "at": sc["last"], "found": sc.get("found") or 0, "posted": sc.get("posted") or 0})
    for kind in ("morning", "evening"):
        r = header.get(kind) or {}
        if r.get("last"):
            out.append({"kind": kind, "at": r["last"], "link": r.get("link"),
                        **({k: r.get(k) or 0 for k in ("drafts", "meetings", "decisions")} if kind == "evening" else {})})
    w = header.get("weekly") or {}
    if w.get("last"):   # the weekly routine: the flight log and the themes it wrote
        out.append({"kind": "weekly", "at": w["last"], "week": w.get("week"), "items": w.get("items") or 0, "themes": w.get("themes") or 0})
    for m in (header.get("meeting_prep") or {}).get("done") or []:
        if m.get("at"):
            out.append({"kind": "meeting-prep", "at": m["at"], "local": True, "event": m.get("id"), "start": m.get("start")})
    return sorted(out, key=lambda r: str(r["at"]))


def exists(led: dict) -> bool:
    """True when the project keeps the per-item ledger. The screens keep their older behaviour when it does not."""
    return bool(led.get("items") or led.get("header"))


def tz_of(profile: dict):
    """The person's own time zone (profile person.timezone), or UTC."""
    name = ((profile or {}).get("person") or {}).get("timezone")
    if name and ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return dt.timezone.utc


def age_label(item: dict, now: dt.datetime) -> str:
    """How long an item has been on the list, in words. "–" when it carries no date."""
    d = age_days(item, now)
    if d is None:
        return "–"
    if d < 1:
        h = int(round(d * 24))
        return "under an hour" if h < 1 else f"{h} hour{'s' if h != 1 else ''}"
    return f"{int(d)} day{'s' if int(d) != 1 else ''}"


def link(item: dict) -> Optional[str]:
    """The item's own link when it is one a browser can open. A "slack:" or "gmail:" reference is not."""
    w = str(item.get("where") or "")
    return w if w.startswith("https://") else None


# ── the activity log: every pa.* line the routines wrote ─────────────────────────────────────────

ARCHIVED = ("pa.item.archived", "pa.items.archived")
COUNTED = {"received": ("pa.assignment.received",), "reported": ("pa.assignment.reported",), "closed": ("pa.assignment.closed",),
           "findings": ("pa.finding.posted",), "questions": ("pa.question.asked",)}
_LINE_KEYS = ("ts", "actor", "event", "summary", "at", "happened", "items")
# The day record (docs/PA-DAY-RECORD-SPEC.md section 4): lines only the record writes. A day holding one of them, or
# its pa.day.closed, is drawn from the record; a day without is rebuilt (section 6.3).
RECORD = ("pa.item.status", "pa.meeting.held", "pa.transcript.ready", "pa.conversation", "pa.achievement", "pa.day.closed")
DAY_CLOSED = "pa.day.closed"


def activity(f, since: Optional[dt.datetime] = None) -> list[dict]:
    """The pa.* lines of logs/activity.ndjson, oldest first, each with "at" (when the line was written, an aware UTC
    time) and "happened" (when the thing happened: the line's own `at` field when it carries one, as a transcript found
    an hour late or a backfilled line does, else "at"). The log sits at the project's root on both layouts. A missing
    log or a broken line gives nothing, never an error. Summaries are the routines' own prose and are not passed to a
    screen; a screen shows the event, its id and its time.

    `since` leaves out lines written before it, for a builder that draws only recent days (the log grows about 10 MB a
    year, docs/PA-DAY-RECORD-SPEC.md section 8). The file is still read whole; the cloud hands the builder the log it
    holds."""
    try:
        text = (f.base / "logs" / "activity.ndjson").read_text()
    except OSError:
        return []
    out = []
    for ln in text.splitlines():
        try:
            x = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(x, dict) or not str(x.get("event") or "").startswith("pa."):
            continue
        t = when(x.get("ts"))
        if t is None or (since is not None and t < since):
            continue
        out.append(dict(x, at=t, happened=when(x.get("at")) or t))
    return sorted(out, key=lambda x: x["at"])


def archived(lines: Iterable[dict]) -> list[dict]:
    """Finished items, from the log: one `pa.item.archived` line per item (its fields are the line's own), or a
    `pa.items.archived` line that carries several under "items". Each gets "archived_at"."""
    out = []
    for x in lines:
        if x.get("event") not in ARCHIVED:
            continue
        raws = x["items"] if isinstance(x.get("items"), list) else [{k: v for k, v in x.items() if k not in _LINE_KEYS}]
        for raw in raws:
            if isinstance(raw, dict) and raw.get("id"):
                it = _norm(raw, str(raw.get("kind") or ""), str(raw["id"]))
                it["path"], it["archived_at"] = None, x["at"]
                out.append(it)
    return out


# What a finished item was before it finished, for a day it was still open on.
OPEN_AGAIN = {"owed-by-me": "open", "promise": "open", "assignment": "working"}


def status_history(lines: Iterable[dict]) -> dict:
    """{item id: [(when, status)]}, oldest first: the status an item was added with (`status` on its pa.item.added
    line) and each change after (`to` on a pa.item.status line). Only what the record says; nothing is estimated."""
    out: dict = {}
    for x in lines:
        iid, ev = x.get("id"), x.get("event")
        if not iid:
            continue
        if ev == "pa.item.added" and x.get("status"):
            out.setdefault(iid, []).append((x["happened"] if "happened" in x else x["at"], str(x["status"]), "added"))
        elif ev == "pa.item.status" and (x.get("to") or x.get("from")):
            out.setdefault(iid, []).append((x["happened"] if "happened" in x else x["at"], str(x.get("to") or ""), str(x.get("from") or "")))
    for h in out.values():
        h.sort(key=lambda s: s[0])
    return out


def _status_at(history: list, end: dt.datetime) -> Optional[str]:
    """An item's status at `end` from its history, or None when the record does not reach back that far."""
    before = [s for s in history if s[0] <= end]
    if before:
        return before[-1][1] or None
    first = history[0]
    return first[2] if first[2] and first[2] != "added" else None   # the `from` of the first change after `end`


def as_of(items: Iterable[dict], lines: Iterable[dict], end: dt.datetime) -> tuple[list[dict], list[str]]:
    """The list as it stood at `end`, and what of it the record cannot know.

    An item counts if it began (`date`) at or before `end` and had not finished by then. It finished at its own
    `closed_at` when it carries one, else when the log archived it, else when a pa.item.status line moved it to a
    finished status. Items on the list now and items archived to the log are both read; an item in both is taken from
    the list.

    Each item's status is exact when the day record holds it: its pa.item.added status and every pa.item.status change
    (docs/PA-DAY-RECORD-SPEC.md section 4.2). Such an item carries `status_from` "record". An item the record does not
    cover (it began before the routines wrote status lines) is rebuilt as before, `status_from` "rebuilt": it keeps its
    newest known status, except that one finished after `end` is shown as still open, and an assignment whose
    `reported` line comes after `end` is shown as being worked on. Nothing else is estimated."""
    lines = list(lines)
    hist = status_history(lines)
    now_ids = set()
    pool = []
    for it in items:
        now_ids.add(it.get("id"))
        pool.append(dict(it))
    for it in archived(lines):
        if it.get("id") not in now_ids:
            if not it.get("status"):   # archived without a state: reported work packages carry a result, the rest were open
                it["status"] = "reported" if it.get("result") else OPEN_AGAIN.get(it.get("kind"), "open")
            pool.append(it)
    reported = {}
    for x in lines:
        if x.get("event") == "pa.assignment.reported" and x.get("id"):
            reported.setdefault(x["id"], x["at"])
    out, undated = [], 0
    for it in pool:
        began = when(it.get("date"))
        if began is None:
            undated += 1
            continue
        if began > end:
            continue
        done = when(it.get("closed_at")) or it.get("archived_at")
        if done is not None and done <= end:
            continue
        known = _status_at(hist[it["id"]], end) if it.get("id") in hist else None
        if known in FINISHED:   # finished by `end` on the record (a later reopen shows on later days)
            continue
        it = dict(it, status_now=it.get("status"))
        if known is not None:
            it["status"], it["status_from"] = known, "record"
        else:
            it["status_from"] = "rebuilt"
            if it.get("status") in FINISHED:
                it["status"] = OPEN_AGAIN.get(it.get("kind"), "open")
            rep = reported.get(it.get("wp")) or reported.get(it.get("id"))
            if it.get("status") == "reported" and rep is not None and rep > end:
                it["status"] = "working"
        out.append(it)
    out.sort(key=lambda it: (it.get("date") or "", it.get("id") or ""))
    rebuilt = sum(1 for it in out if it["status_from"] == "rebuilt")
    limits = []
    if rebuilt and rebuilt == len(out):
        limits.append("Rebuilt from each item's own dates: a status is its newest known one, so one item may show further along than it was that day.")
    elif rebuilt:
        limits.append(f"{rebuilt} of {len(out)} items began before the day record, so their status is rebuilt from their own dates and may show further along than it was that day.")
    if undated:
        limits.append(f"{undated} item{'s' if undated != 1 else ''} without a start date left out.")
    return out, limits


def day_lines(lines: Iterable[dict], date: dt.date, tz) -> list[dict]:
    """One day's pa.* lines, in the person's own time zone, by when each thing happened (a backfilled line or a late
    transcript falls on its own day, not the day it was written), oldest first."""
    return sorted((x for x in lines if (x.get("happened") or x["at"]).astimezone(tz).date() == date), key=lambda x: x.get("happened") or x["at"])


def day_state(lines: Iterable[dict], date: dt.date, tz) -> str:
    """How a day can be drawn: "closed" when the evening's pa.day.closed for it is on file (its id is the date, so it
    is found wherever it was written); "recorded" when the day holds day-record lines but no close ("not closed" on
    the screens); "rebuilt" when it holds none, so it is drawn as before the record began (section 6.3)."""
    lines = list(lines)
    if any(x.get("event") == DAY_CLOSED and str(x.get("id") or "") == date.isoformat() for x in lines):
        return "closed"
    return "recorded" if any(x.get("event") in RECORD and x.get("event") != DAY_CLOSED for x in day_lines(lines, date, tz)) else "rebuilt"


def names(v) -> list[str]:
    """A list of names from a line's `with` or `from`: a list of strings or of {name}, or one string. Never raises."""
    if isinstance(v, str):
        return [v] if v.strip() else []
    if not isinstance(v, list):
        return []
    out = []
    for n in v:
        n = n.get("name") or n.get("id") if isinstance(n, dict) else n
        if n not in (None, ""):
            out.append(str(n))
    return out


def completed(day: Iterable[dict]) -> list[dict]:
    """The day's finished work, each piece once: an assignment's reported, closed and archived lines name the same
    work (by `item`, its WP id or the item's `wp`), so only the first is kept. A superseded item is not work done."""
    seen, out = set(), []
    for x in day:
        ev = x.get("event")
        if ev == "pa.item.archived":
            if x.get("how") == "superseded" or x.get("status") == "superseded":
                continue
            keys = {("item", x.get("id")), ("wp", x.get("wp"))}
        elif ev in ("pa.assignment.reported", "pa.assignment.closed"):
            keys = {("item", x.get("item")), ("wp", x.get("id"))}
        else:
            continue
        keys = {k for k in keys if k[1]}
        if keys & seen:
            seen |= keys
            continue
        seen |= keys
        out.append(x)
    return out


def record_start(lines: Iterable[dict]) -> Optional[dt.datetime]:
    """When the routines began writing the day record: the first day-record line written as it happened (backfilled
    lines are not the record starting). None before then."""
    return next((x["at"] for x in lines if x.get("event") in RECORD and not x.get("backfill")), None)


def counted(lines: Iterable[dict], start: dt.datetime, end: dt.datetime) -> dict:
    """{received, reported, closed, findings, questions}: how many of each line the log holds from start up to end."""
    got = [x["event"] for x in lines if start <= x["at"] < end]
    return {k: sum(1 for e in got if e in evs) for k, evs in COUNTED.items()}


def report_hours(lines: Iterable[dict]) -> list[float]:
    """Hours from an assignment's `received` line to its `reported` line, for each id that has both. An assignment
    with only one of the two is left out: nothing is estimated."""
    first: dict = {}
    for x in lines:
        if x.get("id") and x["event"] in ("pa.assignment.received", "pa.assignment.reported"):
            first.setdefault((x["id"], x["event"]), x["at"])
    out = []
    for (wid, ev), t in first.items():
        done = first.get((wid, "pa.assignment.reported")) if ev == "pa.assignment.received" else None
        if done and done >= t:
            out.append(round((done - t).total_seconds() / 3600, 2))
    return out


def median_report_hours(lines: Iterable[dict]) -> Optional[float]:
    h = report_hours(lines)
    return round(statistics.median(h), 1) if h else None


def day_records(header: dict, lines: Iterable[dict], tz) -> dict:
    """{local date: [record]}: every trace on file that the PA ran that day, oldest first. A record is one of
        a run the header holds      {"kind": sweep|scout|morning|evening|meeting-prep, "at", "src": "header", ...}
        a pa.* line in the log      {"kind": "log", "event", "id", "at", "src": "log"}
        packages numbered that day  {"kind": "packages", "n", "at": None, "src": "header"}   (counters.wp, the newest 5 days)
    A day that is not a key has no record. That is not the same as a day the PA did not run: the header keeps only
    its newest sweep lines, and the routines began writing to the log on 2026-11-21."""
    out: dict = {}
    for r in runs(header):
        t = when(r["at"])
        if t is None:
            continue
        if r.get("local"):   # written in the person's own time, without a zone
            t = t.replace(tzinfo=tz)
        out.setdefault(t.astimezone(tz).date(), []).append(dict(r, at=t, src="header"))
    for x in lines:
        out.setdefault(x["at"].astimezone(tz).date(), []).append({"kind": "log", "event": x["event"], "id": x.get("id"), "at": x["at"], "src": "log"})
    for day, n in ((header.get("counters") or {}).get("wp") or {}).items():
        try:
            d = dt.datetime.strptime(str(day), "%Y%m%d").date()
        except ValueError:
            continue
        if isinstance(n, int) and n > 0:
            out.setdefault(d, []).append({"kind": "packages", "n": n, "at": None, "src": "header"})
    far = dt.datetime.max.replace(tzinfo=dt.timezone.utc)
    return {d: sorted(rs, key=lambda r: r["at"] or far) for d, rs in out.items()}


RUN_LABEL = {"sweep": "Sweep", "scout": "Scout", "morning": "Morning brief", "evening": "Evening prep", "meeting-prep": "Meeting prep", "weekly": "Flight log"}


def summary(records: list[dict]) -> str:
    """One day's records in a few words: "3 sweeps · morning brief · 2 meeting preps · 6 packages · 4 logged"."""
    n = lambda k: sum(1 for r in records if r["kind"] == k)
    parts = [f"{n('sweep')} sweep{'s' if n('sweep') != 1 else ''}" if n("sweep") else None,
             "morning brief" if n("morning") else None, "evening prep" if n("evening") else None, "scout" if n("scout") else None,
             "flight log" if n("weekly") else None,
             f"{n('meeting-prep')} meeting prep{'s' if n('meeting-prep') != 1 else ''}" if n("meeting-prep") else None]
    pk = sum(r["n"] for r in records if r["kind"] == "packages")
    parts += [f"{pk} package{'s' if pk != 1 else ''}" if pk else None, f"{n('log')} logged" if n("log") else None]
    return " · ".join(p for p in parts if p)
