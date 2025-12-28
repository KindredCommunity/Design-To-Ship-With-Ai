#!/usr/bin/env python3
"""tools/sdde_extract_repo_from_book.py

Extract a repo-shaped tree from a Design to Ship with AI manuscript.

This tool is stdlib-only and intentionally conservative.

Extraction forms supported:

A) File blocks:

- A line starting with: FILE: relative/path.ext (optionally prefixed by markdown heading hashes, e.g. '### FILE:')
- Followed (after optional blank lines) by a fenced block such as ```python, ```json,
  ```yaml, ```bash, or ```text (3+ backticks are allowed)
- Optionally followed by: END_FILE (optionally prefixed by markdown heading hashes)

B) Save-as blocks:

- A line containing: Save this file into it as `relative/path.ext`
  (and a few other common variants)
- Followed (after optional blank lines) by a fenced block as above

Fence rules:

- Fence open is 3+ backticks, optionally followed by a language token.
- Fence close must use the same number of backticks as the open fence.
- The language token must be empty or within a safe allowlist.

Authoring-only blocks:

- By default, this tool ignores content between:
    
- Pass --include-authoring to include those blocks (rare).

Why this exists:

- The book is a source of truth.
- The extractor rebuilds a repo-shaped tree from the book so gates can run
  deterministically in Codespaces, CI, and local terminals.

It does not execute extracted files. It only writes them to disk.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

SUPPORTED_FENCE_LANGS = {
    "",  # allow empty language fences
    "text",
    "txt",
    "md",
    "markdown",
    "json",
    "yaml",
    "yml",
    "toml",
    "bash",
    "sh",
    "python",
    "py",
    "js",
    "javascript",
}

_FILE_RE = re.compile(r"^\s*(?:#+\s*)?FILE:\s*(.+?)\s*$")
_END_FILE_RE = re.compile(r"^\s*(?:#+\s*)?END_FILE\s*$")
# Markdown fences sometimes appear as "```python" and sometimes as "``` python".
# Be permissive about whitespace between ticks and language.
_FENCE_OPEN_RE = re.compile(r"^(`{3,})\s*([A-Za-z0-9_+\-]*)\s*$")

# Common prose variants for save-as blocks
_SAVE_AS_RES = [
    re.compile(r"Save the following (?:script|file) as `([^`]+)`", re.IGNORECASE),
    re.compile(r"save the following (?:script|file) as `([^`]+)`", re.IGNORECASE),
    re.compile(r"save this file into it as `([^`]+)`", re.IGNORECASE),
    re.compile(r"save this script into it as `([^`]+)`", re.IGNORECASE),
]

@dataclass(frozen=True)
class ExtractedFile:
    rel_path: str
    start_line: int
    lang: str
    content: str

def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()

def _safe_rel_path(rel: str) -> str:
    rel = rel.strip().replace("\\", "/")
    if not rel:
        raise ValueError("empty path")
    if rel.startswith("/") or re.match(r"^[A-Za-z]:/", rel):
        raise ValueError(f"absolute path not allowed: {rel}")
    if ".." in rel.split("/"):
        raise ValueError(f"path traversal not allowed: {rel}")
    if rel.startswith("./"):
        rel = rel[2:]
    if rel.startswith("."):
        # allow dotfiles like .devcontainer/devcontainer.json
        pass
    # Normalize consecutive slashes
    rel = re.sub(r"/{2,}", "/", rel)
    return rel

def _is_authoring_marker(line: str) -> Optional[str]:
    """Detect AUTHORING_ONLY markers in the manuscript.

    These markers are used to keep maintainer-only content out of:
      - reader-facing releases (via tools/release_scrub.py)
      - default repo extraction (via tools/sdde_extract_repo_from_book.py)

    The parser keeps a depth counter so blocks can nest safely if needed.
    """
    s = line.strip()
    if s == "AUTHORING_ONLY_BEGIN":
        return "begin"
    if s == "AUTHORING_ONLY_END":
        return "end"
    return None

def _match_save_as(line: str) -> Optional[str]:
    for rx in _SAVE_AS_RES:
        m = rx.search(line)
        if m:
            return m.group(1)
    return None

def parse_book(book_text: str, include_authoring: bool) -> List[ExtractedFile]:
    lines = book_text.splitlines(True)

    extracted: List[ExtractedFile] = []
    i = 0
    authoring_depth = 0

    while i < len(lines):
        line = lines[i]

        mk = _is_authoring_marker(line)
        if mk == "begin":
            authoring_depth += 1
            i += 1
            continue
        if mk == "end":
            authoring_depth = max(0, authoring_depth - 1)
            i += 1
            continue

        if (not include_authoring) and authoring_depth > 0:
            i += 1
            continue

        # Detect a file start (FILE block or Save-as block)
        rel: Optional[str] = None
        m = _FILE_RE.match(line)
        if m:
            rel = m.group(1).strip()
        else:
            rel = _match_save_as(line)

        if not rel:
            i += 1
            continue

        start_line_no = i + 1  # 1-based line numbers
        try:
            rel = _safe_rel_path(rel)
        except ValueError:
            # Ignore invalid / example paths in prose
            i += 1
            continue

        # Advance over optional blank lines
        j = i + 1
        while j < len(lines) and lines[j].strip() == "":
            j += 1
        if j >= len(lines):
            i += 1
            continue

        fm = _FENCE_OPEN_RE.match(lines[j].rstrip("\n"))
        if not fm:
            # Not a real file block (often a prose example); ignore safely.
            i += 1
            continue

        fence_ticks = fm.group(1)
        lang = (fm.group(2) or "").strip().lower()
        if lang not in SUPPORTED_FENCE_LANGS:
            raise ValueError(
                f"Unsupported fence language '{lang}' for {rel} at line {j+1}. "
                f"Allowed: {sorted(SUPPORTED_FENCE_LANGS)}"
          )

        # Collect fence content until close
        k = j + 1
        buf: List[str] = []
        while k < len(lines):
            if lines[k].rstrip("\n") == fence_ticks:
                break
            buf.append(lines[k])
            k += 1
        if k >= len(lines):
            raise ValueError(f"Unclosed fence for {rel} starting at line {j+1}")

        content = "".join(buf)
        extracted.append(
            ExtractedFile(rel_path=rel, start_line=start_line_no, lang=lang, content=content)
      )

        # Move i to after close fence (and optional END_FILE)
        i = k + 1
        if i < len(lines) and _END_FILE_RE.match(lines[i].rstrip("\n")):
            i += 1
        continue

    return extracted

def write_repo(out_dir: Path, files: List[ExtractedFile], force: bool) -> List[ExtractedFile]:
    out_dir = out_dir.resolve()
    if out_dir.exists() and any(out_dir.iterdir()) and not force:
        raise RuntimeError(f"Output directory not empty: {out_dir} (use --force to overwrite)")
    out_dir.mkdir(parents=True, exist_ok=True)

    # During transitional builds the same file may be printed more than once in the book.
    # This is allowed only when the content is identical; otherwise we fail fast.
    seen: Dict[str, ExtractedFile] = {}
    for f in files:
        prev = seen.get(f.rel_path)
        if prev is not None:
            if prev.content == f.content:
                continue
            raise RuntimeError(
                "duplicate extracted file path with different content: "
                f"{f.rel_path} (lines {prev.start_line} and {f.start_line})"
          )
        seen[f.rel_path] = f

        dst = out_dir / f.rel_path
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(f.content, encoding="utf-8")

    return list(seen.values())

def write_manifest(out_dir: Path, book_bytes: bytes, files: List[ExtractedFile]) -> Path:
    manifest_path = out_dir / "meta" / "parity_manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    # Ensure the manifest is unique and deterministic.
    uniq: Dict[str, ExtractedFile] = {}
    for f in files:
        prev = uniq.get(f.rel_path)
        if prev is not None:
            if prev.content == f.content:
                continue
            raise RuntimeError(
                "duplicate extracted file path with different content (manifest): "
                f"{f.rel_path} (lines {prev.start_line} and {f.start_line})"
          )
        uniq[f.rel_path] = f

    entries = []
    for f in sorted(uniq.values(), key=lambda x: x.rel_path):
        b = f.content.encode("utf-8")
        entries.append(
            {
                "path": f.rel_path,
                "bytes": len(b),
                "sha256": sha256_bytes(b),
                "book_line": f.start_line,
                "lang": f.lang,
            }
      )

    payload = {
        "schema_version": 1,
        "generated_utc": __import__("datetime").datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "source_book_sha256": sha256_bytes(book_bytes),
        "file_count": len(entries),
        "files": entries,
    }

    manifest_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest_path

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Extract a repo tree from a manuscript (stdlib-only).")
    ap.add_argument("--book", required=True, help="Path to the manuscript Markdown file.")
    ap.add_argument("--out", required=True, help="Directory to write extracted files into.")
    ap.add_argument("--force", action="store_true", help="Overwrite existing files in the output directory.")
    ap.add_argument("--write-manifest", action="store_true", help="Write meta/parity_manifest.json in the extracted repo.")
    ap.add_argument("--include-authoring", action="store_true", help="Include AUTHORING_ONLY blocks (not recommended).")
    args = ap.parse_args(argv)

    book_path = Path(args.book)
    if not book_path.exists():
        print(f"ERROR: book not found: {book_path}", file=sys.stderr)
        return 2

    book_bytes = book_path.read_bytes()
    book_text = book_bytes.decode("utf-8")

    try:
        files = parse_book(book_text, include_authoring=bool(args.include_authoring))
        out_dir = Path(args.out)
        files_written = write_repo(out_dir, files, force=bool(args.force))
        if args.write_manifest:
            write_manifest(out_dir, book_bytes=book_bytes, files=files_written)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 3

    print(f"PASS: extracted {len(files)} files into {Path(args.out).as_posix()}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
