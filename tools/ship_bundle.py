#!/usr/bin/env python3
from __future__ import annotations

"""tools/ship_bundle.py

Create a deterministic "ship bundle" zip from a repo directory.

Deterministic here means:
- Sorted file order
- Fixed per-entry timestamps (so repeated runs on the same tree produce identical bytes)
- A manifest with per-file SHA-256 hashes

This is intended for SDDE's "publish/ship" gates and evidence ledgers, where
you want a verifiable artefact that can be reproduced from the same inputs.

Defaults are conservative:
- Skip common build/cache directories
- Skip .git and node_modules
- Do not include files larger than --max-bytes unless you override it

The bundle contains:
- All included files at their relative paths
- ship_manifest.json at the bundle root

Exit codes:
- 0: success
- 2: usage / filesystem error
"""

import argparse
import hashlib
import json
import os
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

DEFAULT_SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".idea",
    ".vscode",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "dist",
    "build",
    "node_modules",
}

FIXED_ZIP_DT = (1980, 1, 1, 0, 0, 0)  # ZIP epoch minimum


def _iter_files(root: Path, include_hidden: bool, skip_dirs: set[str]) -> Iterator[Path]:
    root = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d
            for d in dirnames
            if d not in skip_dirs and (include_hidden or not d.startswith("."))
        ]
        dirnames.sort()
        filenames.sort()
        for fn in filenames:
            if (not include_hidden) and fn.startswith("."):
                continue
            yield Path(dirpath) / fn


def _sha256_bytes(data: bytes) -> str:
    h = hashlib.sha256()
    h.update(data)
    return h.hexdigest()


def _read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def _zip_write_bytes(zf: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    zi = zipfile.ZipInfo(arcname)
    zi.date_time = FIXED_ZIP_DT
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16  # posix perms
    zf.writestr(zi, data)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Create a deterministic ship bundle zip.")
    ap.add_argument("--root", default=".", help="Repo root directory.")
    ap.add_argument(
        "--out",
        default="dist/ship_bundle.zip",
        help="Output zip path (default: dist/ship_bundle.zip).",
  )
    ap.add_argument(
        "--max-bytes",
        type=int,
        default=5_000_000,
        help="Skip files larger than this many bytes (default: 5,000,000). Use 0 to disable.",
  )
    ap.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include dotfiles and dot-directories.",
  )
    ap.add_argument(
        "--skip-dir",
        action="append",
        default=[],
        help="Additional directory names to skip (repeatable).",
  )
    ns = ap.parse_args(argv)

    root = Path(ns.root)
    if not root.exists() or not root.is_dir():
        print(f"ship_bundle error: root not found: {root}", file=sys.stderr)
        return 2

    out_path = Path(ns.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    skip_dirs = set(DEFAULT_SKIP_DIRS) | set(ns.skip_dir)
    max_bytes = ns.max_bytes

    files: List[Tuple[str, int, str]] = []  # (rel, size, sha256)
    file_bytes: Dict[str, bytes] = {}

    for path in _iter_files(root, ns.include_hidden, skip_dirs):
        try:
            st = path.stat()
        except OSError:
            continue
        if max_bytes and st.st_size > max_bytes:
            continue
        rel = str(path.resolve().relative_to(root.resolve())).replace(os.sep, "/")
        data = _read_bytes(path)
        sha = _sha256_bytes(data)
        files.append((rel, len(data), sha))
        file_bytes[rel] = data

    files.sort(key=lambda t: t[0])

    manifest = {
        "schema": "sdde.ship_bundle_manifest.v1",
        "root": str(root.resolve()).replace(os.sep, "/"),
        "files": [
            {"path": rel, "size": size, "sha256": sha} for rel, size, sha in files
        ],
    }
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, _, _ in files:
            _zip_write_bytes(zf, rel, file_bytes[rel])
        _zip_write_bytes(zf, "ship_manifest.json", manifest_bytes)

    print(str(out_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
