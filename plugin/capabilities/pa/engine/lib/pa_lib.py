"""Shared helpers for the atomic-pa scripts.

Provenance: adapted from work-state v1.9.2 `scripts/ws_lib.py` (Atomic 47 Labs).
Kept: facility lookup by env var, UTC time helpers, atomic tmp+rename writes,
single-line O_APPEND logs, the advisory lock with a self-healing TTL, short ids.
Dropped: the events/attribution readers (the PA keeps signals, not raw events).
Added: profile loading, local-date handling, the run log.

Ground rules, same as the donor:
  * files are written tmp + rename, never in place
  * append-only logs are single-line O_APPEND writes
  * anything two runs could write at once goes under a Lock

Only stdlib + PyYAML. Python 3.9+.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Optional

import yaml

try:  # Python 3.9+
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LOCK_TTL_S = 300


# ─── Facility location ────────────────────────────────────────────────────────

def pa_state_dir() -> Path:
    """`$PA_STATE_DIR` if set (with ~ expanded), else `~/pa-state`."""
    override = os.environ.get("PA_STATE_DIR", "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    return Path.home() / "pa-state"


def require_facility() -> Path:
    root = pa_state_dir()
    if not (root / "profile.yaml").exists():
        sys.exit(f"pa-state not found at {root} (set PA_STATE_DIR or run: pa_state.py init --profile <file>)")
    return root


# ─── Time ─────────────────────────────────────────────────────────────────────

def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s: Optional[str]) -> Optional[dt.datetime]:
    """ISO timestamp → aware UTC datetime. A bare date is midnight UTC. None on failure."""
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc)
    except ValueError:
        return None


def parse_date(s: Optional[str]) -> Optional[dt.date]:
    if not s:
        return None
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def local_today(tz_name: Optional[str]) -> dt.date:
    """Today's date where the person is, so 'due today' means their today."""
    if tz_name and ZoneInfo is not None:
        try:
            return dt.datetime.now(ZoneInfo(tz_name)).date()
        except Exception:
            pass
    return dt.datetime.now().date()


def local_date_of(ts: Optional[str], tz_name: Optional[str]) -> Optional[dt.date]:
    """The local calendar date of a timestamp (a meeting at 01:00 UTC is 'yesterday' in Vancouver)."""
    if ts and DATE_RE.match(str(ts)):
        return parse_date(ts)
    d = parse_ts(ts)
    if d is None:
        return None
    if tz_name and ZoneInfo is not None:
        try:
            return d.astimezone(ZoneInfo(tz_name)).date()
        except Exception:
            pass
    return d.date()


def local_clock(ts: Optional[str], tz_name: Optional[str]) -> str:
    d = parse_ts(ts)
    if d is None:
        return ""
    if tz_name and ZoneInfo is not None:
        try:
            d = d.astimezone(ZoneInfo(tz_name))
        except Exception:
            pass
    return d.strftime("%H:%M")


# ─── Profile ──────────────────────────────────────────────────────────────────

def load_profile(root: Optional[Path] = None) -> dict:
    root = root or require_facility()
    with open(root / "profile.yaml") as f:
        return yaml.safe_load(f) or {}


# ─── Writes ───────────────────────────────────────────────────────────────────

def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def atomic_write_json(path: Path, obj: Any) -> None:
    atomic_write_text(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return default


def append_line(path: Path, obj: Any) -> None:
    """Single-line O_APPEND write (< 4 KB is atomic per POSIX)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line.encode())
    finally:
        os.close(fd)


def log_run(root: Path, run_date: str, step: str, **fields: Any) -> None:
    """One line per step of a run: what ran, on what, what it produced, what it cost."""
    append_line(root / "runs" / f"{run_date}.ndjson", {"ts": now_iso(), "step": step, **fields})


class Lock:
    """Advisory lockfile: O_EXCL create, 5-minute TTL, self-healing. From work-state."""

    def __init__(self, root: Path, target: str, actor: str, wait_s: int = 30):
        self.path = root / "locks" / f"{target}.lock"
        self.actor = actor
        self.wait_s = wait_s

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.time() + self.wait_s
        while True:
            try:
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                os.write(fd, json.dumps({"actor": self.actor, "acquired": now_iso(), "ttl_seconds": LOCK_TTL_S}).encode())
                os.close(fd)
                return self
            except FileExistsError:
                held: dict = {}
                try:
                    with open(self.path) as fh:
                        held = json.load(fh)
                    acquired = parse_ts(held.get("acquired"))
                    age = (dt.datetime.now(dt.timezone.utc) - acquired).total_seconds() if acquired else None
                    if age is not None and age > held.get("ttl_seconds", LOCK_TTL_S):
                        os.unlink(self.path)  # expired — self-heal
                        continue
                except (OSError, json.JSONDecodeError):
                    try:
                        os.unlink(self.path)
                    except FileNotFoundError:
                        pass
                    continue
                if time.time() > deadline:
                    sys.exit(f"could not acquire {self.path} (held by {held.get('actor')})")
                time.sleep(1)

    def __exit__(self, *exc):
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass


# ─── Ids ──────────────────────────────────────────────────────────────────────

def short_hash(*parts: str, n: int = 10) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:n]


def slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")
    return s or "x"
