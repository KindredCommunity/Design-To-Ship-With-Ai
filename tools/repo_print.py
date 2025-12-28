#!/usr/bin/env python3
from __future__ import annotations

"""tools/repo_print.py

Print repo files as markdown "FILE blocks".

Output format (one block per file):

- A header line: "### FILE: <relative/path>"
- A fenced code block containing the file contents
- A terminator line: "### END_FILE"

Design goals:
- Deterministic ordering (stable across runs on the same tree).
- Safe defaults (skip binary files, skip obvious build/cache directories).
- Beginner-friendly (single command, clear output, minimal flags).

For a deterministic zip artefact (rather than markdown), see tools/ship_bundle.py.
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Iterator, Optional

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

EXT_TO_LANG = {
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".sh": "bash",
    ".md": "markdown",
    ".txt": "text",
    ".sddl": "text",
}


def _is_probably_binary(path: Path, sniff_bytes: int = 4096) -> bool:
    try:
        data = path.read_bytes()[:sniff_bytes]
    except Exception:
        return True
    if not data:
        return False
    if b"\x00" in data:
        return True
    text_like = sum(1 for b in data if 9 <= b <= 13 or 32 <= b <= 126)
    return (text_like / len(data)) < 0.70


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


def _guess_lang(path: Path, explicit_lang: Optional[str]) -> str:
    if explicit_lang:
        return explicit_lang
    return EXT_TO_LANG.get(path.suffix.lower(), "text")


def _render_file_block(rel_path: str, lang: str, contents: str) -> str:
    header = f"### FILE: {rel_path}\n"
    fence_open = f"```{lang}\n"
    fence_close = "```\n"
    end = "### END_FILE\n"
    body = contents.replace("\r\n", "\n").replace("\r", "\n")
    if not body.endswith("\n"):
        body += "\n"
    return header + fence_open + body + fence_close + end


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Print repo files as markdown FILE blocks.")
    ap.add_argument("--root", default=".", help="Repo root to print from.")
    ap.add_argument(
        "--max-bytes",
        type=int,
        default=400_000,
        help="Skip files larger than this many bytes (default: 400k). Use 0 to disable.",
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
    ap.add_argument(
        "--force-lang",
        default="",
        help="Force the same fence language for all files (e.g. 'text').",
  )
    ns = ap.parse_args(argv)

    root = Path(ns.root)
    if not root.exists() or not root.is_dir():
        print(f"repo_print error: root not found: {root}", file=sys.stderr)
        return 2

    skip_dirs = set(DEFAULT_SKIP_DIRS) | set(ns.skip_dir)
    max_bytes = ns.max_bytes
    forced_lang = ns.force_lang.strip() or None

    out_chunks: list[str] = []
    for path in _iter_files(root, ns.include_hidden, skip_dirs):
        try:
            st = path.stat()
        except OSError:
            continue
        if max_bytes and st.st_size > max_bytes:
            continue
        if _is_probably_binary(path):
            continue

        try:
            contents = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            contents = path.read_text(encoding="utf-8", errors="replace")

        rel = str(path.resolve().relative_to(root.resolve())).replace(os.sep, "/")
        lang = _guess_lang(path, forced_lang)
        out_chunks.append(_render_file_block(rel, lang, contents))

    sys.stdout.write("\n".join(out_chunks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
