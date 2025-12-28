#!/usr/bin/env python3
"""tools/book_refcheck.py

Reference gate for *Design to Ship with AI*.

This checks that the book’s “Reference” layer is backed by real artefacts:

- Every `python3 <script>.py <args>` command in the manuscript points at a script that
  is printed as a `### FILE:` block (so it is always repo-extractable).
- Optional: those scripts also exist on disk (useful after `book_bootstrap.py` or in CI).
- Refuses elided commands containing the three-dot marker or Unicode ellipsis (U+2026) on a `python`/`python3` line.

Output
------
Writes a JSON report (default: `./dist/reference_report.json`).

Exit codes
----------
- 0: OK
- 2: A reference check failed
- 3: Usage / environment error
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

FILE_LINE = "### FILE:"

ELISION_ASCII = "." * 3
ELISION_UNICODE = "\u2026"


AUTHOR_BEGIN = "AUTHORING_ONLY_BEGIN"
AUTHOR_END = "AUTHORING_ONLY_END"

def _is_author_begin(stripped: str) -> bool:
    if stripped == AUTHOR_BEGIN:
        return True
    return stripped.startswith("<!--") and (AUTHOR_BEGIN in stripped)

def _is_author_end(stripped: str) -> bool:
    if stripped == AUTHOR_END:
        return True
    return (AUTHOR_END in stripped) and stripped.endswith("-->")

def _iter_scannable_lines(md: str) -> List[Tuple[int, str]]:
    """Return (line_no, line) that should be scanned for runnable command references.

    Scans:
    - prose lines outside fenced code blocks
    - lines inside ```bash / ```sh fenced blocks that are **not** printed file blocks

    Ignores:
    - any line inside AUTHORING_ONLY blocks
    - any fenced block that is part of a printed `### FILE:` artefact
    - fenced blocks whose language is not bash/sh
    """
    out: List[Tuple[int, str]] = []

    in_code = False
    fence_char = ""
    fence_len = 0
    code_lang = ""

    author_depth = 0

    pending_file_block = False
    in_file_block = False

    for idx, raw in enumerate(md.splitlines(), start=1):
        stripped = raw.strip()

        # Track authoring-only blocks (nesting supported).
        if _is_author_begin(stripped):
            author_depth += 1
            continue
        if _is_author_end(stripped):
            author_depth = max(0, author_depth - 1)
            continue
        if author_depth > 0:
            continue

        if stripped.startswith(FILE_LINE):
            pending_file_block = True
            continue

        fm = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
        if fm:
            fence = fm.group(1)
            rest = fm.group(2)
            ch = fence[0]
            n = len(fence)
            info = rest.strip()

            if not in_code:
                in_code = True
                fence_char = ch
                fence_len = n
                code_lang = info.split()[0].lower() if info else ""
                in_file_block = pending_file_block
                pending_file_block = False
            else:
                if ch == fence_char and n >= fence_len and info == "":
                    in_code = False
                    fence_char = ""
                    fence_len = 0
                    code_lang = ""
                    in_file_block = False
            continue

        if not in_code:
            out.append((idx, raw))
            continue

        # In code: scan only bash/sh fences that are not file blocks.
        if (not in_file_block) and (code_lang in ("bash", "sh")):
            out.append((idx, raw))

    return out

# Ignore placeholder script paths used in documentation examples.
PLACEHOLDER_SCRIPT_RE = re.compile(r"<[^>]+>|(^|/)path/to(/|$)", re.IGNORECASE)

def _is_placeholder_script(p: str) -> bool:
    return bool(PLACEHOLDER_SCRIPT_RE.search(p))


def _norm_path(p: str) -> str:
    p = p.strip().strip("'").strip('"')
    p = p.replace("\\", "/")
    if p.startswith("./"):
        p = p[2:]
    return p

def _extract_file_blocks(md: str) -> Set[str]:
    paths: Set[str] = set()
    for m in re.finditer(r"^### FILE:\s*(.+?)\s*$", md, flags=re.M):
        paths.add(_norm_path(m.group(1)))
    return paths

@dataclass
class ScriptRef:
    line_no: int
    script: str
    line: str

def _script_from_tokens(tokens: List[str]) -> Optional[str]:
    for i, t in enumerate(tokens):
        if t in ("python3", "python"):
            if i + 1 >= len(tokens):
                return None
            nxt = tokens[i + 1]
            if nxt == "-m":
                return None
            if nxt.endswith(".py"):
                return nxt
            return None
    return None

def _extract_script_refs(md: str) -> List[ScriptRef]:
    refs: List[ScriptRef] = []
    for idx, line in _iter_scannable_lines(md):
        if "python3" not in line and "python " not in line:
            continue

        # Fast path: ignore mentions in prose like "Use python3 and additional args".
        if "python3" in line and ".py" not in line:
            continue

        # Attempt shell-like tokenization for robust quoting.
        try:
            tokens = shlex.split(line, posix=True)
        except ValueError:
            tokens = []
        script = _script_from_tokens(tokens)

        if script is None:
            # Regex fallback
            m = re.search(r"\bpython3?\s+([^\s]+?\.py)\b", line)
            if m:
                script = m.group(1)

        if script:
            script_n = _norm_path(script)
            if _is_placeholder_script(script_n):
                continue
            refs.append(ScriptRef(line_no=idx, script=script_n, line=line.strip()))
    return refs

@dataclass
class RefcheckReport:
    book: str
    generated_utc: str
    file_blocks_total: int
    python_script_refs_total: int
    missing_in_book: Dict[str, List[int]] = field(default_factory=dict)
    missing_on_disk: Dict[str, List[int]] = field(default_factory=dict)
    elided_command_lines: List[int] = field(default_factory=list)
    ok: bool = True

def _add_line(d: Dict[str, List[int]], key: str, line_no: int) -> None:
    if key not in d:
        d[key] = []
    d[key].append(line_no)

def main() -> int:
    ap = argparse.ArgumentParser(description="Reference gate: verify that book commands map to printed artefacts.")
    ap.add_argument("--book", required=True, help="Path to the manuscript Markdown.")
    ap.add_argument(
        "--report-json",
        default="./dist/reference_report.json",
        help="Where to write the JSON report.",
  )
    ap.add_argument("--check-disk", action="store_true", help="Also require referenced scripts to exist on disk.")
    ap.add_argument("--strict", action="store_true", help="Print errors to stderr when a check fails.")
    args = ap.parse_args()

    book_path = Path(args.book)
    if not book_path.exists():
        print(f"ERROR: book not found: {book_path}", file=sys.stderr)
        return 3

    md = book_path.read_text(encoding="utf-8")
    file_blocks = _extract_file_blocks(md)
    refs = _extract_script_refs(md)

    report = RefcheckReport(
        book=str(book_path),
        generated_utc=datetime.now(timezone.utc).isoformat(),
        file_blocks_total=len(file_blocks),
        python_script_refs_total=len(refs),
  )

    for r in refs:
        # Reject elision on command lines that are meant to be run.
        if ELISION_ASCII in r.line or ELISION_UNICODE in r.line:
            report.ok = False
            report.elided_command_lines.append(r.line_no)

        if r.script not in file_blocks:
            report.ok = False
            _add_line(report.missing_in_book, r.script, r.line_no)

        if args.check_disk:
            if not Path(r.script).exists():
                report.ok = False
                _add_line(report.missing_on_disk, r.script, r.line_no)

    # Normalize report lists
    report.elided_command_lines = sorted(set(report.elided_command_lines))
    for k in list(report.missing_in_book.keys()):
        report.missing_in_book[k] = sorted(set(report.missing_in_book[k]))
    for k in list(report.missing_on_disk.keys()):
        report.missing_on_disk[k] = sorted(set(report.missing_on_disk[k]))

    out_path = Path(args.report_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(asdict(report), indent=2, sort_keys=True), encoding="utf-8")

    if not report.ok and args.strict:
        if report.elided_command_lines:
            print(
                "Elided python command lines (contain elision markers): "
                + ", ".join(map(str, report.elided_command_lines)),
                file=sys.stderr,
          )
        if report.missing_in_book:
            print("Scripts referenced but not printed as ### FILE blocks:", file=sys.stderr)
            for script, lines_ in sorted(report.missing_in_book.items()):
                print(f"  - {script}: lines {', '.join(map(str, lines_))}", file=sys.stderr)
        if args.check_disk and report.missing_on_disk:
            print("Scripts referenced but missing on disk:", file=sys.stderr)
            for script, lines_ in sorted(report.missing_on_disk.items()):
                print(f"  - {script}: lines {', '.join(map(str, lines_))}", file=sys.stderr)

    return 0 if report.ok else 2

if __name__ == "__main__":
    raise SystemExit(main())
