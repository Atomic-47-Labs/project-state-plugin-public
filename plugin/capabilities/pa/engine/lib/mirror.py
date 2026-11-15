"""The working copy and the private project: what goes up, what comes down, and which side wins.

The private project's `pa/` tree is the PA's source of truth (docs/PA-FRONT-DOOR-SPEC.md section 3).
The local folder is a working copy for one session. The engine cannot reach the Project State
connector, so the session does the fetching and the writing and this module does the deciding:

  plan_restore   given the project's file listing, which files the session must fetch
  apply_restore  given a folder of fetched files at their project paths, write the working copy
  changed        the files that differ from what was last uploaded (sync-plan)
  mark           record an upload (sync-mark)

A local file edited since the last upload, whose project copy also moved, is a conflict. The
project wins; the local version is kept under conflicts/<stamp>/ so nothing is lost silently.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Iterable, Optional

from pa_lib import atomic_write_json, now_iso, read_json

# Local pa-state → the private project. Only changed files are listed, so an unchanged file never
# adds a stored version (docs/PRIVATE-PROJECTS-SPEC.md section 5 watches versions per record).
SYNC_MAP = [("profile.yaml", "pa/profile.yaml"), ("learner.yaml", "pa/learner.yaml"), ("state.json", "state/pa.json"),
            ("work-orders", "pa/work-orders"), ("decisions", "pa/decisions"), ("patterns", "pa/patterns"), ("routines", "pa/routines"),
            ("briefs/latest.json", "pa/briefs/latest.json"), ("weekly", "pa/weekly"), ("drafts", "pa/drafts"),
            ("signals", "pa/signals"), ("runs/summary.json", "pa/runs/summary.json"), ("themes", "pa/themes"),
            ("pages.json", "pa/pages.json"), ("horizon", "pa/horizon"), ("housekeeping", "pa/housekeeping")]
SYNC_SKIP_SUFFIX = (".html", ".tmp")
STATE_CLOUD = "state/pa.json"
PROFILE_CLOUD = "pa/profile.yaml"
# Keys of state.json that record the sync itself. They change on every upload, so they are left out
# when deciding whether state.json changed; otherwise every sync would store a new version of it.
VOLATILE = ("synced", "last_sync", "last_restore")
DIRS = ("intake", "signals", "horizon", "housekeeping", "briefs", "runs", "locks", "work-orders", "decisions", "patterns",
        "weekly", "routines", "tick", "drafts")
WO_ID = re.compile(r"^WO-\d{8}-(\d+)$")


def _skipped(name: str) -> bool:
    return name.endswith(SYNC_SKIP_SUFFIX) or name == "draft.json"


def files(root: Path) -> list[tuple[Path, str]]:
    """Every local file that has a place in the project, with that place."""
    out = []
    for local, cloud in SYNC_MAP:
        src = root / local
        if src.is_file():
            out.append((src, cloud))
        elif src.is_dir():
            for f in sorted(src.rglob("*")):
                if f.is_file() and not _skipped(f.name):
                    out.append((f, f"{cloud}/{f.relative_to(src).as_posix()}"))
    return out


def local_path(root: Path, cloud: str) -> Optional[Path]:
    """Where a project path lives in the working copy. None for a path the PA does not keep locally."""
    cloud = str(cloud).strip().lstrip("/")
    if not cloud or ".." in cloud.split("/") or _skipped(cloud.rsplit("/", 1)[-1]):
        return None
    for local, base in SYNC_MAP:
        if cloud == base and "." in base.rsplit("/", 1)[-1]:
            return root / local
        if cloud.startswith(base + "/") and "." not in base.rsplit("/", 1)[-1]:
            return root / local / cloud[len(base) + 1:]
    return None


def _state_body(raw: bytes) -> bytes:
    try:
        d = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return raw
    if not isinstance(d, dict):
        return raw
    return json.dumps({k: v for k, v in d.items() if k not in VOLATILE}, sort_keys=True, ensure_ascii=False).encode()


def sha_of(raw: bytes, cloud: str) -> str:
    return hashlib.sha256(_state_body(raw) if cloud == STATE_CLOUD else raw).hexdigest()


def _synced(root: Path) -> dict:
    return (read_json(root / "state.json", {}) or {}).get("synced") or {}


def fold_delivery(root: Path) -> None:
    """delivery.json (page links, the project's name) rides inside state.json, which the project keeps."""
    d = read_json(root / "delivery.json", None)
    if not isinstance(d, dict):
        return
    st = read_json(root / "state.json", {}) or {}
    if st.get("delivery") != d:
        st["delivery"] = d
        atomic_write_json(root / "state.json", st)


def write_manifest(root: Path) -> None:
    """state.json carries `manifest`: every kept file's project path and sha256, as the working copy
    has them now. The connector's listing gives paths without hashes, so this is how the next session
    learns what the project holds from one read. It changes exactly when a kept file changes."""
    st = read_json(root / "state.json", {}) or {}
    manifest = {cloud: sha_of(f.read_bytes(), cloud) for f, cloud in files(root) if cloud != STATE_CLOUD}
    if st.get("manifest") != manifest:
        st["manifest"] = manifest
        atomic_write_json(root / "state.json", st)


def changed(root: Path, everything: bool = False) -> dict:
    """The files to upload, state.json last: it names the others, so it goes up after them."""
    fold_delivery(root)
    write_manifest(root)
    done = _synced(root)
    all_files = files(root)
    plan = []
    for f, cloud in sorted(all_files, key=lambda fc: fc[1] == STATE_CLOUD):
        sha = sha_of(f.read_bytes(), cloud)
        if everything or done.get(cloud) != sha:
            plan.append({"local": str(f), "cloud": cloud, "sha256": sha, "bytes": f.stat().st_size})
    return {"changed": plan, "unchanged": len(all_files) - len(plan)}


def mark(root: Path, clouds: Iterable[str]) -> int:
    by_cloud = {cloud: f for f, cloud in files(root)}
    st = read_json(root / "state.json", {}) or {}
    synced = st.setdefault("synced", {})
    n = 0
    for cloud in clouds:
        f = by_cloud.get(cloud)
        if f is None:
            raise KeyError(f"no local file for {cloud}")
        synced[cloud] = sha_of(f.read_bytes(), cloud)
        n += 1
    st["last_sync"] = now_iso()
    atomic_write_json(root / "state.json", st)
    return n


def plan_restore(root: Path, listing: Optional[list]) -> dict:
    """Which project files the session must fetch before the working copy can be trusted.

    `listing` is either the project's `state/pa.json` as fetched (its `manifest` names every kept
    file and its sha256), or a plain list [{"path": "pa/…", "sha256": "…"}]. A missing sha256 means
    fetch it. With no listing at all the answer is only whether a working copy exists.
    """
    present = (root / "profile.yaml").exists()
    out = {"working_copy": "present" if present else "missing",
           "last_sync": (read_json(root / "state.json", {}) or {}).get("last_sync"),
           "fetch": [], "conflicts": [], "upload": [], "same": 0, "not_kept_locally": 0}
    if listing is None:
        return out
    has_state = False
    if isinstance(listing, dict):
        has_state = True
        named = listing.get("manifest") or listing.get("synced")   # `synced`: a project last written by PA 0.3.0
        if not isinstance(named, dict):
            raise ValueError("this state/pa.json names no files; list the project's pa/ folder instead")
        listing = [{"path": k, "sha256": v} for k, v in sorted(named.items())]
    done = _synced(root)
    seen = set()
    for row in listing:
        cloud = str((row or {}).get("path") or "").strip().lstrip("/")
        csha = (row or {}).get("sha256")
        lp = local_path(root, cloud)
        if lp is None:
            out["not_kept_locally"] += 1
            continue
        seen.add(cloud)
        if cloud == STATE_CLOUD:
            continue                      # decided below: it travels with anything else that is fetched
        if not lp.exists() or not csha:
            out["fetch"].append(cloud)
            continue
        lsha = sha_of(lp.read_bytes(), cloud)
        if lsha == csha:
            out["same"] += 1
        elif done.get(cloud) == csha:
            out["upload"].append(cloud)   # only the working copy moved: sync-plan will send it
        elif done.get(cloud) == lsha:
            out["fetch"].append(cloud)    # only the project moved
        else:
            out["conflicts"].append(cloud)
            out["fetch"].append(cloud)
    if (has_state or STATE_CLOUD in seen) and (out["fetch"] or not present):
        out["fetch"].insert(0, STATE_CLOUD)
    for f, cloud in files(root):
        if cloud not in seen and cloud not in out["upload"] and cloud != STATE_CLOUD:
            out["upload"].append(cloud)
    return out


def _highest_work_order(root: Path) -> int:
    top = 0
    for p in (root / "work-orders").glob("WO-*.yaml"):
        m = WO_ID.match(p.stem)
        if m:
            top = max(top, int(m.group(1)))
    return top


def apply_restore(root: Path, src: Path) -> dict:
    """Write the working copy from a folder of fetched files laid out at their project paths."""
    src = Path(src)
    if not src.is_dir():
        raise ValueError(f"{src} is not a folder")
    incoming = []
    for f in sorted(src.rglob("*")):
        if f.is_file():
            cloud = f.relative_to(src).as_posix()
            lp = local_path(root, cloud)
            if lp is not None:
                incoming.append((f, cloud, lp))
    present = (root / "profile.yaml").exists()
    if not present and not any(c == PROFILE_CLOUD for _, c, _ in incoming):
        raise ValueError(f"no working copy here and the restore has no {PROFILE_CLOUD}; fetch it first")

    for d in DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    local_state = read_json(root / "state.json", {}) or {}
    done = dict(local_state.get("synced") or {})
    stamp = now_iso().replace(":", "").replace("-", "")
    restored, kept_aside = [], []
    new_state = None
    for f, cloud, lp in incoming:
        raw = f.read_bytes()
        if cloud == STATE_CLOUD:
            try:
                new_state = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise ValueError(f"{cloud} in the restore is not JSON")
            continue
        sha = sha_of(raw, cloud)
        if lp.exists():
            lsha = sha_of(lp.read_bytes(), cloud)
            if lsha == sha:
                done[cloud] = sha
                continue
            if done.get(cloud) != lsha:          # edited here since the last upload: keep it aside
                aside = root / "conflicts" / stamp / lp.relative_to(root)
                aside.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(lp, aside)
                kept_aside.append(str(aside.relative_to(root)))
        lp.parent.mkdir(parents=True, exist_ok=True)
        tmp = lp.with_suffix(lp.suffix + ".tmp")
        tmp.write_bytes(raw)
        tmp.replace(lp)
        done[cloud] = sha
        restored.append(cloud)

    st = new_state if isinstance(new_state, dict) else local_state
    st.setdefault("schema_version", 1)
    counters = st.setdefault("counters", {})
    counters["work_order"] = max(int(counters.get("work_order") or 0),
                                 int((local_state.get("counters") or {}).get("work_order") or 0),
                                 _highest_work_order(root))
    st["synced"] = done
    st["last_restore"] = now_iso()
    if new_state is not None:
        restored.insert(0, STATE_CLOUD)
        if isinstance(st.get("delivery"), dict):
            atomic_write_json(root / "delivery.json", st["delivery"])
    atomic_write_json(root / "state.json", st)
    if new_state is not None:
        st["synced"][STATE_CLOUD] = sha_of((root / "state.json").read_bytes(), STATE_CLOUD)
        atomic_write_json(root / "state.json", st)
    return {"restored": restored, "kept_aside": kept_aside, "work_order_counter": counters["work_order"]}
