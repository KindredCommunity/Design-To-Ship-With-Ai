#!/usr/bin/env python3
"""tools/copy_tree.py

Stdlib-only directory copy helper for workflows.

This intentionally avoids rsync/pip dependencies. It copies a source tree to a destination
tree, applying conservative ignores.

Notes:
- Ignores are matched against *path segments* (directory or file names).
- Copy order is deterministic (sorted traversal).
"""

from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path
from typing import Iterable, List, Set


DEFAULT_IGNORES = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".venv",
    "venv",
    ".sdde",
    "dist",
    "node_modules",
}


def _should_ignore(rel_parts: List[str], ignore: Set[str]) -> bool:
    for part in rel_parts:
        if part in ignore:
            return True
    return False


def copy_tree(src: Path, dst: Path, *, ignore: Set[str], max_files: int) -> int:
    if not src.exists() or not src.is_dir():
        raise FileNotFoundError(f"Source directory not found: {src}")
    dst.mkdir(parents=True, exist_ok=True)

    copied = 0
    for root, dirs, files in os.walk(src):
        root_p = Path(root)
        rel = root_p.relative_to(src)
        rel_parts = list(rel.parts)

        # prune ignored dirs in-place (os.walk uses dirs for traversal)
        pruned = []
        for d in sorted(dirs):
            if _should_ignore(rel_parts + [d], ignore):
                continue
            pruned.append(d)
        dirs[:] = pruned

        # create destination directory
        out_dir = dst / rel
        out_dir.mkdir(parents=True, exist_ok=True)

        for f in sorted(files):
            if _should_ignore(rel_parts + [f], ignore):
                continue
            in_path = root_p / f
            out_path = out_dir / f
            out_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(in_path, out_path)
            copied += 1
            if copied >= max_files:
                return copied
    return copied


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Copy a directory tree (stdlib-only).")
    ap.add_argument("--src", required=True, help="Source directory")
    ap.add_argument("--dst", required=True, help="Destination directory")
    ap.add_argument(
        "--ignore",
        action="append",
        default=[],
        help="Ignore path segment (may be repeated). Defaults include .git, dist, __pycache__, node_modules.",
    )
    ap.add_argument("--max-files", type=int, default=20000, help="Stop after copying this many files (default: 20000)")
    args = ap.parse_args(argv)

    src = Path(args.src).resolve()
    dst = Path(args.dst).resolve()
    ignore = set(DEFAULT_IGNORES)
    ignore.update({s.strip() for s in args.ignore if s and s.strip()})

    copied = copy_tree(src, dst, ignore=ignore, max_files=int(args.max_files))
    print(f"copied={copied}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
