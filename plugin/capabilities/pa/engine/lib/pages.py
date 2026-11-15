"""The PA's pages, as a series: a new page each week beside the weeks before, and one index that lists them all.

`pages.json` in the PA folder is the register. Each entry is one published page:

    {"kind": "weekly" | "themes" | "my-day" | "other", "week": "2026-W46" or null, "url": "https://claude.ai/artifact/…",
     "title": "Week 46 Flight Log", "by": "you" | "pa", "added": ISO}

A week can hold more than one page of a kind (the person's own flight log and the one the PA drew). Adding a page
with a URL already on file updates that entry; nothing is ever dropped, so last week's page stays listed when this
week's arrives. The index (`to_html`) is the one page whose link never changes; `pa.py pages add` redraws it each time.
"""
from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path
from typing import Optional

KINDS = ("weekly", "themes", "my-day", "other")
LABEL = {"weekly": "Flight log", "themes": "Themes", "my-day": "My day", "other": "Page"}


def load(root: Path) -> list[dict]:
    try:
        return json.loads((root / "pages.json").read_text()).get("pages", [])
    except (OSError, ValueError):
        return []


def add(root: Path, *, kind: str, url: str, title: str, week: Optional[str] = None, by: str = "pa") -> list[dict]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if not url.startswith("https://claude.ai/"):
        raise ValueError("url must be a claude.ai artifact link")
    pages = load(root)
    hit = next((p for p in pages if p["url"] == url), None)
    entry = {"kind": kind, "week": week, "url": url, "title": title, "by": by,
             "added": (hit or {}).get("added") or dt.datetime.now().isoformat(timespec="seconds")}
    if hit:
        hit.update(entry)
    else:
        pages.append(entry)
    f = root / "pages.json"
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"schema": 1, "pages": pages}, indent=2, ensure_ascii=False))
    tmp.replace(f)
    return pages


def for_week(root: Path, kind: str, week: str, by: str = "pa") -> Optional[str]:
    """This week's page of a kind, if one was published: a rerun updates it instead of adding a second."""
    return next((p["url"] for p in load(root) if p["kind"] == kind and p.get("week") == week and p.get("by") == by), None)


def _monday(week: str) -> Optional[dt.date]:
    try:
        y, w = week.split("-W")
        return dt.date.fromisocalendar(int(y), int(w), 1)
    except (ValueError, AttributeError):
        return None


def to_html(pages: list[dict], *, person: str = "", today: Optional[dt.date] = None, generated: str = "") -> str:
    """The PA's index: today, this week, and every earlier week, newest first. In the Console look of My day."""
    import page as _page
    e = lambda x: html.escape(str(x if x is not None else ""), quote=True)
    today = today or dt.date.today()
    this_week = "%d-W%02d" % today.isocalendar()[:2]
    first = (person or "").split()[0] if person else ""
    owner = f"{first}'s" if first else "Your"

    my_day = next((p for p in reversed(pages) if p["kind"] == "my-day"), None)
    weeks: dict[str, list[dict]] = {}
    for p in pages:
        if p.get("week") and p["kind"] != "my-day":
            weeks.setdefault(p["week"], []).append(p)
    others = [p for p in pages if p["kind"] != "my-day" and not p.get("week")]
    order = {"weekly": 0, "themes": 1, "other": 2}

    def link(p: dict, big: bool = False) -> str:
        who = "yours" if p.get("by") == "you" else "by your PA"
        kind = LABEL.get(p["kind"], "Page")
        return (f'<a class="pg{" big" if big else ""}" href="{e(p["url"])}" target="_blank" rel="noopener">'
                f'<span class="k">{e(kind)} · {e(who)}</span><b>{e(p["title"])}</b></a>')

    def week_block(w: str, items: list[dict], current: bool) -> str:
        mon = _monday(w)
        span = f'{mon.day} {mon.strftime("%b")} – {(mon + dt.timedelta(days=4)).day} {(mon + dt.timedelta(days=4)).strftime("%b %Y")}' if mon else ""
        items = sorted(items, key=lambda p: (order.get(p["kind"], 9), p.get("by") != "you"))
        missing = [] if not current else [k for k in ("weekly", "themes") if not any(p["kind"] == k for p in items)]
        gaps = "".join(f'<span class="pg gap"><span class="k">{e(LABEL[k])}</span><b>Not built yet</b></span>' for k in missing)
        return (f'<section class="section wk"><div class="section-head"><h2>{"This week · " if current else ""}Week {int(w[-2:])}</h2>'
                f'<span class="sub">{e(span)}</span></div><div class="pgs">{"".join(link(p, current) for p in items)}{gaps}</div></section>')

    ordered = sorted(weeks, reverse=True)
    current = week_block(this_week, weeks.get(this_week, []), True)
    past = "".join(week_block(w, weeks[w], False) for w in ordered if w != this_week)
    n_weeks = len([w for w in ordered if w != this_week])
    css = """
.pgs{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px;padding:14px 18px 16px}
.pg{display:grid;gap:3px;padding:11px 13px;border:1px solid var(--rule);border-left:3px solid var(--terra);border-radius:6px;background:var(--raised-2);color:var(--ink);text-decoration:none;min-height:44px}
.pg:hover{background:var(--terra-wash)}
.pg .k{font:700 10.5px var(--f-head);letter-spacing:.08em;text-transform:uppercase;color:var(--mid)}
.pg b{font:600 15px/1.3 var(--f-head)}
.pg.big b{font-size:17px}
.pg.gap{border-left-color:var(--rule);background:transparent;color:var(--mid)}
.pg.gap b{font-weight:500;font-style:italic}
.today .pg{border-left-color:var(--green)}
"""
    return f"""<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{html.escape(owner, quote=False)} PA Pages</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Montserrat:wght@400;500;600;700&family=Carlito:wght@400;700&display=swap">
<style>{_page.CSS}{css}</style>
<nav class="topnav" aria-label="PA" id="top"><span class="wordmark"><span class="diamond"></span>PROJECT·STATE</span><span class="vdiv"></span>
<span class="ctx">{e(owner)} PA · private</span><span class="vdiv"></span>
<a class="nitem" href="#top" aria-current="page">Pages</a><a class="nitem" href="#past">Earlier weeks</a></nav>
<main class="page">
<div style="display:grid;gap:6px"><span class="kicker">{e(owner)} PA / {e(today.strftime("%A %-d %B %Y"))}</span>
<span class="eyebrow">Your PA pages</span><h1>Today, this week, and <em>every week before it</em>.</h1>
<p class="lede">Each week gets new pages beside the earlier ones. Nothing is replaced: last week's log and themes stay here.</p></div>
<section class="section today"><div class="section-head"><h2>Today</h2><span class="sub">Updated every weekday morning</span></div>
<div class="pgs">{link(my_day, True) if my_day else '<span class="pg gap"><span class="k">My day</span><b>Not published yet</b></span>'}</div></section>
{current}
<div id="past" style="display:grid;gap:16px">{past or '<p class="empty">No earlier weeks yet.</p>'}</div>
{f'<section class="section"><div class="section-head"><h2>Other pages</h2><span class="sub">Kept with your PA</span></div><div class="pgs">{"".join(link(p) for p in others)}</div></section>' if others else ""}
</main>
<div class="statusbar"><span>{len(pages)} pages · {n_weeks} earlier week{"s" if n_weeks != 1 else ""}</span><span>Built {e(generated)}</span></div>
"""
