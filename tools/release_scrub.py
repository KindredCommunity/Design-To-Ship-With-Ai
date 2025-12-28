#!/usr/bin/env python3
"""tools/release_scrub.py

Create a public-release manuscript by removing AUTHORING_ONLY blocks
and (optionally) stripping authoring counters, internal benchmarks, and build metadata.

Profiles:
- authoring: remove AUTHORING_ONLY blocks only.
- public:    remove AUTHORING_ONLY blocks, strip internal counters, and normalize the public header.

Safety rule: markers are matched only when they appear on their own lines
outside fenced code blocks (both plain and HTML-comment marker forms are supported).

This tool is stdlib-only by design.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

AUTHOR_BEGIN = "AUTHORING_ONLY_BEGIN"
AUTHOR_END = "AUTHORING_ONLY_END"


def _is_author_begin(stripped: str) -> bool:
    """Return True if the line opens an AUTHORING_ONLY block.

    Supported forms:
    - AUTHORING_ONLY_BEGIN
    - <!-- AUTHORING_ONLY_BEGIN
    """
    if stripped == AUTHOR_BEGIN:
        return True
    return stripped.startswith("<!--") and (AUTHOR_BEGIN in stripped)


def _is_author_end(stripped: str) -> bool:
    """Return True if the line closes an AUTHORING_ONLY block.

    Supported forms:
    - AUTHORING_ONLY_END
    - AUTHORING_ONLY_END -->
    """
    if stripped == AUTHOR_END:
        return True
    return (AUTHOR_END in stripped) and stripped.endswith("-->")


# Lines that should not appear in the public manuscript.
PUBLIC_STRIP_RE = re.compile(
    r"^(Version:|Manuscript build:|Build stamp \(UTC\):|Transitional baseline note:)\b"
)

TITLE_RE = re.compile(r"^#\s+\*\*Design to Ship with AI\*\*\s*$")

class ReleaseScrubError(Exception):
    pass

def _iter_non_code_lines(text: str) -> Iterable[str]:
    """Yield lines outside fenced code blocks (CommonMark-compatible).

    Closing fences must not include an info string.
    """
    in_code = False
    fence_char = ""
    fence_len = 0

    for raw in text.splitlines(keepends=False):
        line = raw.rstrip("\n")
        stripped = line.strip()

        fm = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
        if fm:
            fence = fm.group(1)
            rest = fm.group(2)
            ch = fence[0]
            n = len(fence)

            if not in_code:
                in_code = True
                fence_char = ch
                fence_len = n
            else:
                if ch == fence_char and n >= fence_len and rest.strip() == "":
                    in_code = False
                    fence_char = ""
                    fence_len = 0
            continue

        if not in_code:
            yield line


def scrub_authoring_blocks(text: str) -> str:
    out_lines: List[str] = []
    in_block = False
    in_code = False
    fence_char = ""
    fence_len = 0

    for raw_line in text.splitlines(keepends=True):
        stripped = raw_line.strip()

        fm = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
        if fm:
            fence = fm.group(1)
            rest = fm.group(2)
            ch = fence[0]
            n = len(fence)

            if not in_code:
                in_code = True
                fence_char = ch
                fence_len = n
            else:
                if ch == fence_char and n >= fence_len and rest.strip() == "":
                    in_code = False
                    fence_char = ""
                    fence_len = 0

        if (not in_code) and _is_author_begin(stripped):
            if in_block:
                raise ReleaseScrubError("Nested AUTHORING_ONLY_BEGIN detected.")
            in_block = True
            continue

        if (not in_code) and _is_author_end(stripped):
            if not in_block:
                raise ReleaseScrubError("AUTHORING_ONLY_END without a matching BEGIN.")
            in_block = False
            continue

        if not in_block:
            out_lines.append(raw_line)

    if in_block:
        raise ReleaseScrubError("AUTHORING_ONLY_BEGIN without a matching AUTHORING_ONLY_END.")

    return "".join(out_lines)

def strip_public_metadata(text: str) -> str:
    """Remove authoring counters and build metadata lines."""
    out: List[str] = []
    in_code = False
    fence_char = ""
    fence_len = 0
    for raw_line in text.splitlines(keepends=True):
        line = raw_line.rstrip("\n")
        stripped = line.strip()

        fm = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
        if fm:
            fence = fm.group(1)
            rest = fm.group(2)
            ch = fence[0]
            n = len(fence)

            if not in_code:
                in_code = True
                fence_char = ch
                fence_len = n
            else:
                if ch == fence_char and n >= fence_len and rest.strip() == "":
                    in_code = False
                    fence_char = ""
                    fence_len = 0
            out.append(raw_line)
            continue

        if not in_code and PUBLIC_STRIP_RE.match(stripped):
            continue

        out.append(raw_line)

    return "".join(out)

def normalize_public_header(text: str) -> str:
    """Ensure the public manuscript starts with the public title header."""
    lines = text.splitlines(keepends=True)

    # Find first non-empty line.
    first_idx = 0
    while first_idx < len(lines) and lines[first_idx].strip() == "":
        first_idx += 1

    if first_idx >= len(lines):
        return text

    # If the title is already present, keep as-is.
    if TITLE_RE.match(lines[first_idx].rstrip("\n")):
        return text

    # Otherwise, prepend a minimal public title block.
    header = [
        "# **Design to Ship with AI**\n",
        "\n",
        "**The Operating System for the One-Person Enterprise**\n",
        "\n",
    ]
    return "".join(header + lines[first_idx:])

def scrub(text: str, profile: str) -> str:
    s = scrub_authoring_blocks(text)
    if profile == "authoring":
        return s
    if profile == "public":
        s = strip_public_metadata(s)
        s = normalize_public_header(s)
        return s
    raise ReleaseScrubError(f"Unknown profile: {profile}")

def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog="release_scrub.py",
        description="Create a public manuscript by removing authoring-only material.",
  )
    p.add_argument("book", help="Input manuscript .md")
    p.add_argument("--out", required=True, help="Output manuscript .md")
    p.add_argument(
        "--profile",
        choices=["authoring", "public"],
        default="public",
        help="Scrub profile (default: public)",
  )

    args = p.parse_args(argv)
    src = Path(args.book)
    out = Path(args.out)

    if not src.exists():
        print(f"ERROR: input not found: {src}", file=sys.stderr)
        return 2

    try:
        cleaned = scrub(src.read_text(encoding="utf-8"), profile=args.profile)
    except ReleaseScrubError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(cleaned, encoding="utf-8")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
