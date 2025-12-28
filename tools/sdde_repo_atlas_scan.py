#!/usr/bin/env python3
"""tools/sdde_repo_atlas_scan.py

Generate a deterministic "repo atlas" for the current workspace.

Why:
- Serious systems span repos.
- SDDE needs a portable, auditable map of what repos exist, where they live, and what state they are in.

This tool is stdlib-only. It prefers git metadata when available (fast and stable),
and falls back to a deterministic content hash when git is not available.

Outputs:
- atlas.json (default) in the repo root (or --out path)

Contract:
- The atlas validates against schemas/repo_atlas.schema.json ($id: sdde.repo_atlas.v1)

Usage:
  python3 tools/sdde_repo_atlas_scan.py --root . --policy contracts/repo_atlas.policy.json --out atlas.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


ATLAS_SCHEMA = "sdde.repo_atlas.v1"
POLICY_SCHEMA = "sdde.repo_atlas.policy.v1"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _sha256_bytes(b: bytes) -> str:
    h = hashlib.sha256()
    h.update(b)
    return h.hexdigest()


def _safe_relpath(p: Path, root: Path) -> str:
    try:
        return str(p.resolve().relative_to(root.resolve()))
    except Exception:
        return str(p)


def _run_git(repo_root: Path, args: List[str]) -> Tuple[int, str, str]:
    try:
        p = subprocess.run(
            ["git"] + args,
            cwd=str(repo_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "git not found"
    except Exception as e:
        return 1, "", str(e)


def _is_git_repo(repo_root: Path) -> bool:
    if (repo_root / ".git").exists():
        return True
    rc, out, _ = _run_git(repo_root, ["rev-parse", "--is-inside-work-tree"])
    return rc == 0 and out.strip() == "true"


def _git_meta(repo_root: Path, *, include_untracked: bool) -> Dict[str, Any]:
    rc, head, _ = _run_git(repo_root, ["rev-parse", "HEAD"])
    head = head.strip() if rc == 0 else ""
    rc, origin, _ = _run_git(repo_root, ["config", "--get", "remote.origin.url"])
    origin = origin.strip() if rc == 0 else ""

    rc, status, _ = _run_git(repo_root, ["status", "--porcelain"])
    status = status if rc == 0 else ""
    dirty = bool(status.strip())
    if not include_untracked:
        status_lines = [ln for ln in status.splitlines() if not ln.startswith("?? ")]
        status = "\n".join(status_lines) + ("\n" if status_lines else "")
        dirty = bool(status.strip())

    # Counts
    modified = 0
    untracked = 0
    for ln in status.splitlines():
        if ln.startswith("?? "):
            untracked += 1
        else:
            modified += 1

    rc, tracked_out, _ = _run_git(repo_root, ["ls-files"])
    tracked_files = len([ln for ln in tracked_out.splitlines() if ln.strip()]) if rc == 0 else 0

    # State hash: stable across machines for same commit + same status (when untracked excluded)
    state_hash = _sha256_bytes((head + "\n" + status).encode("utf-8"))

    return {
        "kind": "git",
        "head": head,
        "dirty": dirty,
        "remote_origin": origin,
        "tracked_files": tracked_files,
        "untracked_files": untracked,
        "modified_files": modified,
        "state_hash_sha256": state_hash,
    }


def _iter_files(repo_root: Path, ignore_prefixes: List[str]) -> Iterable[Path]:
    for p in repo_root.rglob("*"):
        if not p.is_file():
            continue
        rel = _safe_relpath(p, repo_root).replace(os.sep, "/")
        if any(rel.startswith(pref) for pref in ignore_prefixes):
            continue
        yield p


def _dir_meta(repo_root: Path, ignore_prefixes: List[str], max_file_bytes: int, max_files: int) -> Dict[str, Any]:
    entries: List[Tuple[str, str]] = []
    file_count = 0

    for p in _iter_files(repo_root, ignore_prefixes):
        if file_count >= max_files:
            break
        try:
            b = p.read_bytes()
        except Exception:
            continue
        if len(b) > max_file_bytes:
            continue
        rel = _safe_relpath(p, repo_root).replace(os.sep, "/")
        entries.append((rel, _sha256_bytes(b)))
        file_count += 1

    # Deterministic overall hash
    h = hashlib.sha256()
    for rel, sha in sorted(entries, key=lambda t: t[0]):
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(sha.encode("utf-8"))
        h.update(b"\n")

    return {
        "kind": "dir",
        "file_count": file_count,
        "state_hash_sha256": h.hexdigest(),
    }


def _load_policy(policy_path: Path) -> Dict[str, Any]:
    obj = _read_json(policy_path)
    if not isinstance(obj, dict):
        raise ValueError("policy is not an object")
    if obj.get("schema") != POLICY_SCHEMA:
        raise ValueError(f"unexpected policy schema: {obj.get('schema')!r}")
    return obj


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="sdde_repo_atlas_scan.py")
    ap.add_argument("--root", default=".", help="repo root (default: .)")
    ap.add_argument("--policy", default="contracts/repo_atlas.policy.json", help="repo atlas policy path")
    ap.add_argument("--out", default="atlas.json", help="atlas output path (relative to root)")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    policy_path = (root / args.policy).resolve()
    policy = _load_policy(policy_path)

    ignore_prefixes = list(policy.get("scan", {}).get("ignore_path_prefixes", []))
    max_file_bytes = int(policy.get("scan", {}).get("max_file_bytes", 5242880))
    max_files = int(policy.get("scan", {}).get("max_files", 25000))
    prefer_git = bool(policy.get("scan", {}).get("prefer_git", True))
    include_untracked = bool(policy.get("scan", {}).get("include_untracked", False))

    repo_roots = [root]
    for extra in policy.get("extra_repo_roots", []):
        if not isinstance(extra, str) or not extra.strip():
            continue
        extra_p = Path(extra)
        if not extra_p.is_absolute():
            extra_p = (root / extra_p).resolve()
        if extra_p.exists():
            repo_roots.append(extra_p)

    repositories: List[Dict[str, Any]] = []
    now = _utc_now()

    # Stable IDs
    used_ids: set[str] = set()

    for rr in repo_roots:
        rid = "root" if rr == root else rr.name
        base = rid
        i = 2
        while rid in used_ids:
            rid = f"{base}_{i}"
            i += 1
        used_ids.add(rid)

        rel_path = "." if rr == root else str(rr.relative_to(root)) if rr.is_relative_to(root) else str(rr)

        meta: Dict[str, Any]
        if prefer_git and _is_git_repo(rr):
            meta = _git_meta(rr, include_untracked=include_untracked)
        else:
            meta = _dir_meta(rr, ignore_prefixes, max_file_bytes, max_files)

        repositories.append(
            {
                "id": rid,
                "path": rel_path,
                "captured_at_utc": now,
                **meta,
            }
        )

    atlas = {
        "schema": ATLAS_SCHEMA,
        "captured_at_utc": now,
        "root": ".",
        "repositories": repositories,
        "relations": [],
        "notes": [],
    }

    out_path = (root / args.out).resolve()
    _write_json(out_path, atlas)
    print(f"OK: wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
