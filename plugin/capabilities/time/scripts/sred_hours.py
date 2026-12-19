#!/usr/bin/env python3
"""sred_hours — attested hours for the SR&ED capability (docs/TIMEKEEPING-SPEC.md §8, "SR&ED hours"; W-325).

    python3 sred_hours.py <project-state> [--from D] [--to D | --fy YYYY]

On a project with both `time` and `sred` enabled: attested hours by person against each technological uncertainty
(TU-NN) and experiment (EX-NN), with the evidence pointers behind them, and the inferred and reconstructed hours
flagged for the reviewer. Read only: it never writes a time entry or an SR&ED record.

An entry's tags are the ones frozen on it at attestation from the event's `sred:` field (timecore.sred_tags); an entry tagged with several uncertainties
counts in full against each (the claim apportions, this reader does not). Tags that name no record under sred/ are
listed as unknown. Hours tagged nowhere are reported as a total per person, never attributed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timecore as tc  # noqa: E402


def enabled(ps: Path) -> bool:
    caps = (tc.yload(ps / "manifest.yaml") or {}).get("capabilities") or {}
    on = lambda c: isinstance(caps.get(c), dict) and caps[c].get("enabled") is not False  # noqa: E731
    return on("time") and on("sred")


def fy_window(ps: Path, fy: int) -> tuple[str, str]:
    """The fiscal year ending in `fy`, from the sred block's recurring fiscal_year_end (--MM-DD)."""
    fye = str((((tc.yload(ps / "manifest.yaml") or {}).get("capabilities") or {}).get("sred") or {}).get("fiscal_year_end") or "--12-31")
    mm, dd = int(fye[2:4]), int(fye[5:7])
    end = dt.date(fy, mm, dd)
    start = dt.date(fy - 1, mm, dd) + dt.timedelta(days=1)
    return start.isoformat(), end.isoformat()


def records(ps: Path) -> dict[str, str]:
    out = {}
    for sub, pre in (("uncertainties", "TU"), ("experiments", "EX")):
        for f in sorted((ps / "sred" / sub).glob(f"{pre}-*.yaml")):
            d = tc.yload(f) or {}
            rid = str(d.get("id") or "-".join(f.stem.split("-")[:2])).upper()
            out[rid] = d.get("title") or f.stem
    return out


def hours(ps: Path, frm: str | None = None, to: str | None = None) -> dict:
    if not enabled(ps):
        raise SystemExit("sred_hours: this project does not have both the time and sred capabilities enabled")
    known = records(ps)
    live = [x for x in tc.live_entries(tc.worklog(ps)) if (not frm or x["start"][:10] >= frm) and (not to or x["start"][:10] <= to)]
    cells: dict[tuple, dict] = defaultdict(lambda: {"seconds": 0, "inferred_seconds": 0, "reconstructed_seconds": 0,
                                                    "entries": 0, "evidence": set(), "events": set()})
    untagged: dict[str, int] = defaultdict(int)
    unknown: set[str] = set()
    flagged = 0
    for x in live:
        tags = x.get("sred") or {}
        ids = [*tags.get("tu", []), *tags.get("ex", [])]
        if not ids:
            untagged[x["person"]] += int(x["seconds"])
            continue
        if x.get("confidence") == "inferred" or x.get("source") == "reconstructed":
            flagged += int(x["seconds"])  # once per entry, however many records it is tagged with
        for rid in ids:
            if rid not in known:
                unknown.add(rid)
            c = cells[(x["person"], rid)]
            c["seconds"] += int(x["seconds"]); c["entries"] += 1
            if x.get("confidence") == "inferred":
                c["inferred_seconds"] += int(x["seconds"])
            if x.get("source") == "reconstructed":
                c["reconstructed_seconds"] += int(x["seconds"])
            c["evidence"].update(map(str, x.get("evidence") or []))
            c["events"].add(x.get("event"))
    h = lambda s: round(s / 3600, 2)  # noqa: E731
    rows = [{"person": p, "record": rid, "title": known.get(rid), "kind": rid[:2], "hours": h(c["seconds"]),
             "inferred_hours": h(c["inferred_seconds"]), "reconstructed_hours": h(c["reconstructed_seconds"]),
             "flag": bool(c["inferred_seconds"] or c["reconstructed_seconds"]), "entries": c["entries"],
             "events": sorted(e for e in c["events"] if e), "evidence": sorted(c["evidence"])}
            for (p, rid), c in sorted(cells.items())]
    return {"from": frm, "to": to, "rows": rows,
            "by_record": {rid: h(sum(cells[k]["seconds"] for k in cells if k[1] == rid)) for rid in sorted({k[1] for k in cells})},
            "flagged_hours": h(flagged),
            "untagged_hours": {p: h(s) for p, s in sorted(untagged.items())},
            "unknown_records": sorted(unknown)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ps")
    ap.add_argument("--from", dest="frm")
    ap.add_argument("--to")
    ap.add_argument("--fy", type=int, help="the fiscal year ending in this year, from sred.fiscal_year_end")
    a = ap.parse_args(argv)
    frm, to = fy_window(Path(a.ps), a.fy) if a.fy else (a.frm, a.to)
    print(json.dumps(hours(Path(a.ps), frm, to), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
