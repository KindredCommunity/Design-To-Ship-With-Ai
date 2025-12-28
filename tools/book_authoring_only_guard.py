#!/usr/bin/env python3
"""tools/book_authoring_only_guard.py

Authoring-only guard for *Design to Ship with AI*.

Purpose
-------
Enforce the contract:

- Maintainer / authoring workflow instructions belong inside AUTHORING_ONLY blocks.
- The public prose (outside AUTHORING_ONLY blocks) must not contain “machine-room”
  authoring protocol language.

This tool scans **prose only**:
- It ignores code fences (```<fenced code>```) to avoid flagging tool source code that mentions markers.
- It ignores lines inside AUTHORING_ONLY blocks.

If a forbidden pattern is found in public prose, the tool exits non-zero.

Usage
-----
python3 tools/book_authoring_only_guard.py --book design_to_ship_with_ai.md --out dist/authoring_only_guard_report.json

Exit codes
----------
- 0: OK (no forbidden patterns found in public prose)
- 2: Forbidden patterns found
- 3: Usage / environment error
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple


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


@dataclass(frozen=True)
class Finding:
    line: int
    pattern_id: str
    excerpt: str


def _iter_prose_lines(book_text: str) -> List[Tuple[int, str]]:
    """Return (line_no, line) for reader-facing prose lines.

    Excludes:
    - fenced code blocks (CommonMark: closing fence must not include an info string)
    - AUTHORING_ONLY blocks (nesting supported)

    This keeps "prose checks" from scanning printed repo artefacts and maintainer-only notes.
    """
    out: List[Tuple[int, str]] = []

    in_code = False
    fence_char = ""
    fence_len = 0

    authoring_depth = 0

    for idx, raw in enumerate(book_text.splitlines(), start=1):
        stripped = raw.strip()

        if _is_author_begin(stripped):
            authoring_depth += 1
            continue
        if _is_author_end(stripped):
            authoring_depth = max(0, authoring_depth - 1)
            continue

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

        if in_code or authoring_depth > 0:
            continue

        out.append((idx, raw))

    return out

def _default_patterns() -> List[Tuple[str, re.Pattern[str]]]:
    """Patterns that should never appear in reader-facing prose."""
    specs = [
        ("authoring_marker_begin", r"\bAUTHORING_ONLY_BEGIN\b"),
        ("authoring_marker_end", r"\bAUTHORING_ONLY_END\b"),
        ("window_rotation_rule", r"\bWINDOW_ROTATION_RULE_V\d+\b"),
        ("window_card", r"\bWINDOW_CARD_V\d+\b"),
        ("window_bootstrap_prompt", r"\bWINDOW_BOOTSTRAP_PROMPT\b"),
        ("prompt_cycles", r"\bprompt\s+cycles?\b"),
        ("new_chat_window", r"\bnew\s+chat\s+window\b"),
        ("upload_and_continue", r"\bupload\b.*\bcontinue\b"),
        ("window_exit_note", r"\bWINDOW_EXIT_NOTE\b"),
        ("placeholder_big_rock", r"<ONE_BOUNDED_BIG_ROCK>"),
        ("placeholder_ship_target", r"<STABLE_FILENAME_TO_SHIP>"),
        ("book_production_disclaimer", r"how\s+this\s+book\s+was\s+(produced|written)"),
        ("not_asked_build_book", r"not\s+asked\s+to\s+build\s+(this\s+)?book"),
        ("no_authoring_loop_required", r"no\s+authoring\s+loop\s+required"),
        ("chat_scrollback", r"\bchat\s+scrollback\b"),
        ("explicit_off_ramp", r"\bexplicit\s+off-?ramp\b"),
        ("negative_reassurance_you_can_ignore", r"\byou\s+can\s+ignore\b"),
        ("negative_reassurance_you_can_skip", r"\byou\s+can\s+skip\b"),
        ("negative_reassurance_skip_this", r"\bskip\s+this\b"),
        ("negative_reassurance_you_dont_need_to", r"\byou\s+don'?t\s+need\s+to\b"),
        ("negative_reassurance_you_do_not_need_to", r"\byou\s+do\s+not\s+need\s+to\b"),
        ("negative_reassurance_not_required_to", r"\bnot\s+required\s+to\b"),
        ("negative_reassurance_skip_thinking", r"\bskip\s+thinking\b"),
        ("slang_no_cap", r"\bno\s+cap\b"),

        ("zenflow_class", r"\bzenflow\b"),
        ("repo_grokking", r"\bgrokking\b"),
        ("parity_pack", r"\bparity\s+pack\b"),
        ("superiority_strategy", r"\bsuperiority\s+strategy\b"),
        ("pitch_deck", r"\bpitch\s+deck\b"),
        ("prompt_roulette", r"\bprompt\s+roulette\b"),
        ("prompt_fodder", r"\bprompt\s+fodder\b"),

    ]
    return [(pid, re.compile(rx, re.IGNORECASE)) for pid, rx in specs]


def scan(book_text: str) -> Tuple[bool, List[Finding]]:
    patterns = _default_patterns()
    findings: List[Finding] = []

    for line_no, line in _iter_prose_lines(book_text):
        for pid, rx in patterns:
            if rx.search(line):
                excerpt = line.strip()
                if len(excerpt) > 200:
                    excerpt = excerpt[:190] + " [truncated]"
                findings.append(Finding(line=line_no, pattern_id=pid, excerpt=excerpt))

    ok = len(findings) == 0
    return ok, findings


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Guard against authoring-protocol leaks into public prose.")
    ap.add_argument("--book", required=True, help="Path to manuscript Markdown.")
    ap.add_argument("--out", required=True, help="Write JSON report to this path.")
    args = ap.parse_args(argv)

    book = Path(args.book)
    out = Path(args.out)

    if not book.exists():
        print(f"ERROR: book not found: {book}", file=sys.stderr)
        return 3

    ok, findings = scan(book.read_text(encoding="utf-8", errors="replace"))

    out.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "schema_version": "sdde.book.authoring_only_guard_report.v1",
        "book": str(book).replace("\\", "/"),
        "ok": ok,
        "finding_count": len(findings),
        "findings": [f.__dict__ for f in findings],
    }
    out.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")

    if ok:
        return 0

    print("ERROR: authoring-only leak(s) found in public prose:", file=sys.stderr)
    for f in findings[:20]:
        print(f"  line {f.line}: {f.pattern_id}: {f.excerpt}", file=sys.stderr)
    if len(findings) > 20:
        print(f"  and {len(findings) - 20} more (output truncated)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
