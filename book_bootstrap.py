#!/usr/bin/env python3
"""book_bootstrap.py — bootstrap minimal SDDE tools from the manuscript (stdlib-only).

Why this exists
---------------
Some readers will start with *only* the manuscript file (no repo checkout).
The Golden Path’s repo-in-book gate (`tools/sdde_gate.py`) requires `tools/` to exist.
This script solves the bootstrap problem by extracting a minimal `tools/` set from
the manuscript’s printed `### FILE:` blocks and then running the gate.

Design constraints
------------------
- stdlib-only
- extracts only paths under `tools/`
- expects a fenced code block (``` or longer) immediately after each `### FILE:` line
- allows duplicates only if the content is identical (exact match)
- refuses unsafe paths (absolute paths, drive prefixes, or traversal)
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


FILE_RE = re.compile(r"^\s*(?:#{1,6}\s*)?FILE\s*:\s*(.+?)\s*$", re.IGNORECASE)
END_RE = re.compile(r"^\s*(?:#{1,6}\s*)?END_FILE\s*$", re.IGNORECASE)

# Opening fence: 3+ backticks, optional language token (e.g., ```python or ````json)
FENCE_OPEN_RE = re.compile(r"^(`{3,})([A-Za-z0-9_+\-]*)\s*$")


@dataclass(frozen=True)
class Extracted:
    rel_path: str
    content: str
    start_line: int


def _read_lines(p: Path) -> List[str]:
    return p.read_text(encoding="utf-8").splitlines(True)


def _parse_fence_open(line: str) -> Optional[Tuple[str, str]]:
    """Return (fence, lang) for an opening fence line, else None."""
    m = FENCE_OPEN_RE.match(line.rstrip("\n"))
    if not m:
        return None
    fence = m.group(1)
    lang = m.group(2) or ""
    return fence, lang


def _is_safe_rel_path(rel: str) -> bool:
    # Normalize separators, then check for traversal / absolute.
    rel = rel.replace("\\", "/").lstrip("/")
    if not rel:
        return False
    if ":" in rel.split("/")[0]:
        return False  # Windows drive prefix
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return False
    return True


def parse_file_blocks(book: Path) -> List[Extracted]:
    lines = _read_lines(book)
    out: List[Extracted] = []
    i = 0

    while i < len(lines):
        line = lines[i].rstrip("\n")
        m = FILE_RE.match(line)
        if not m:
            i += 1
            continue

        rel = m.group(1).strip()
        start_line = i + 1
        i += 1

        if not _is_safe_rel_path(rel):
            raise RuntimeError(f"Unsafe FILE path: {rel!r} (line {start_line})")

        # Skip blank lines between FILE header and fence.
        while i < len(lines) and lines[i].strip() == "":
            i += 1

        if i >= len(lines):
            raise RuntimeError(f"Expected fenced block after FILE header for {rel} (line {start_line})")

        opened = _parse_fence_open(lines[i])
        if not opened:
            raise RuntimeError(f"Expected fenced block after FILE header for {rel} (line {start_line})")
        fence, _lang = opened
        i += 1  # past fence opener

        buf: List[str] = []
        while i < len(lines) and lines[i].strip() != fence:
            buf.append(lines[i])
            i += 1

        if i >= len(lines):
            raise RuntimeError(f"Unclosed fence for {rel} (started at line {start_line})")

        i += 1  # past fence closer

        # Optional END_FILE marker (rare; supported for legacy manuscripts).
        while i < len(lines) and lines[i].strip() == "":
            i += 1
        if i < len(lines) and END_RE.match(lines[i].rstrip("\n")):
            i += 1

        out.append(Extracted(rel_path=rel.replace("\\", "/"), content="".join(buf), start_line=start_line))

    return out


def write_tools(files: List[Extracted], out_root: Path) -> List[Path]:
    out_root.mkdir(parents=True, exist_ok=True)
    seen: Dict[str, Extracted] = {}
    written: List[Path] = []

    for f in files:
        if not f.rel_path.startswith("tools/"):
            continue

        prev = seen.get(f.rel_path)
        if prev is not None:
            if prev.content == f.content:
                continue
            raise RuntimeError(
                "duplicate extracted file path with different content: "
                f"{f.rel_path} (lines {prev.start_line} and {f.start_line})"
            )

        seen[f.rel_path] = f

        dst = out_root / f.rel_path
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(f.content, encoding="utf-8")
        written.append(dst)

    return written


def _run(cmd: List[str]) -> int:
    print("$ " + " ".join(cmd))
    return subprocess.call(cmd)


def run_gate(out_root: Path, book: Path, extract_out: Path, force: bool, write_manifest: bool) -> int:
    gate = out_root / "tools" / "sdde_gate.py"
    if not gate.exists():
        raise RuntimeError(f"Expected gate tool not found after bootstrap: {gate}")

    cmd: List[str] = [
        sys.executable,
        str(gate),
        "--book",
        str(book),
        "--out",
        str(extract_out),
    ]
    if force:
        cmd.append("--force")
    if write_manifest:
        cmd.append("--write-manifest")

    return _run(cmd)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True, help="Path to the manuscript .md")
    ap.add_argument("--out", default=".", help="Output root (tools/* will be written here)")
    ap.add_argument("--extract-out", default="dist/extracted_repo", help="Repo extraction output (for sdde_gate)")
    ap.add_argument("--force", action="store_true", help="Allow overwriting existing extracted files")
    ap.add_argument("--write-manifest", action="store_true", help="Write a provenance manifest (if supported)")
    ap.add_argument("--no-run", action="store_true", help="Only bootstrap tools; do not run the gate")
    args = ap.parse_args(argv)

    book = Path(args.book).expanduser().resolve()
    out_root = Path(args.out).expanduser().resolve()
    extract_out = Path(args.extract_out).expanduser().resolve()

    files = parse_file_blocks(book)
    written = write_tools(files, out_root)
    if not written:
        raise RuntimeError("No tools/* files were found as extractable file blocks in the manuscript.")

    print(f"[book_bootstrap] wrote {len(written)} files under {out_root / 'tools'}")
    if args.no_run:
        print("[book_bootstrap] --no-run set; stopping after tool bootstrap.")
        return 0

    return run_gate(out_root, book, extract_out, force=args.force, write_manifest=args.write_manifest)


if __name__ == "__main__":
    raise SystemExit(main())
