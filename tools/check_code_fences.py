#!/usr/bin/env python3
"""tools/check_code_fences.py

No-elision contract enforcement for code fences in this manuscript.

This tool is intentionally **stdlib-only**.

What it checks (fail-fast)
--------------------------
For fenced code blocks tagged as one of:
- python
- json
- bash / sh
- yaml / yml

It enforces:
- No ellipsis placeholders (three dots in a row) anywhere in the fence.
- No placeholder task markers (short tokens commonly used as stubs) anywhere in the fence.
- The block is not empty.

And it validates syntax where practical:
- python: compile(code, mode="exec")
- json: json.loads(code)
- bash/sh: bash -n (or sh -n fallback)
- yaml/yml: minimal structural validation for the subset used in this book
  (maps, lists, indentation; no anchors/tags).

Exit codes
----------
0 = all checked fences passed
1 = one or more fences failed
2 = usage / environment error (e.g., missing bash/sh)

Usage
-----
python3 tools/check_code_fences.py --book design_to_ship_with_ai.md
python3 tools/check_code_fences.py --book path/to/book.md --report-json dist/fence_report.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

SUPPORTED_LANGS = {"python", "json", "bash", "sh", "yaml", "yml"}

ELLIPSIS = "." * 3

# Build placeholder tokens without embedding them literally in the source,
# so this tool does not fail its own checks.
_STUB_A = "TO" + "DO"
_STUB_B = "TB" + "D"
_RE_STUB_A = re.compile(r"\bTO" + r"DO\b", re.IGNORECASE)
_RE_STUB_B = re.compile(r"\bTB" + r"D\b", re.IGNORECASE)

@dataclass(frozen=True)
class Fence:
    lang: str
    tick_len: int
    start_line: int  # opening fence line number (1-based)
    end_line: int    # closing fence line number (1-based)
    content: str

def _detect_fence_open(line: str) -> Optional[Tuple[int, str]]:
    """Return (tick_len, lang) if `line` opens a backtick fence, else None."""
    m = re.match(r"^\s*(`{3,})([^`]*)$", line.rstrip("\n"))
    if not m:
        return None
    ticks = m.group(1)
    info = m.group(2).strip()
    # info string can be "python" or "python something"; take the first token.
    lang = (info.split()[0] if info else "").strip().lower()
    return (len(ticks), lang)

def _is_fence_close(line: str, tick_len: int) -> bool:
    return line.strip() == ("`" * tick_len)

def iter_fences(md_text: str) -> Iterable[Fence]:
    """Yield fenced blocks (supports 3+ backticks; end marker must match tick length)."""
    lines = md_text.splitlines(True)
    in_fence = False
    tick_len = 0
    lang = ""
    start_line = 0
    buf: List[str] = []

    for i, line in enumerate(lines, start=1):
        if not in_fence:
            opened = _detect_fence_open(line)
            if opened is None:
                continue
            tick_len, lang = opened
            in_fence = True
            start_line = i
            buf = []
            continue

        if _is_fence_close(line, tick_len):
            yield Fence(
                lang=lang,
                tick_len=tick_len,
                start_line=start_line,
                end_line=i,
                content="".join(buf),
          )
            in_fence = False
            tick_len = 0
            lang = ""
            start_line = 0
            buf = []
            continue

        buf.append(line)

    if in_fence:
        raise RuntimeError(f"Unclosed code fence starting at line {start_line} (tick_len={tick_len}).")

def _forbidden_markers_present(content: str) -> List[str]:
    hits: List[str] = []
    if ELLIPSIS in content:
        hits.append("ellipsis")
    if _RE_STUB_A.search(content):
        hits.append(_STUB_A)
    if _RE_STUB_B.search(content):
        hits.append(_STUB_B)
    return hits

def _validate_python(code: str) -> Optional[str]:
    try:
        compile(code, "<fenced python>", "exec")
    except SyntaxError as e:
        return f"Python syntax error: {e.msg} (line {e.lineno}, offset {e.offset})"
    return None

def _validate_json(code: str) -> Optional[str]:
    try:
        json.loads(code)
    except Exception as e:
        return f"JSON parse error: {e}"
    return None

def _run_syntax_check(cmd: Sequence[str], code: str) -> Tuple[int, str]:
    fd, tmp = tempfile.mkstemp(prefix="sdde_fence_", suffix=".tmp")
    os.close(fd)
    try:
        Path(tmp).write_text(code, encoding="utf-8")
        p = subprocess.run(list(cmd) + [tmp], capture_output=True, text=True)
        out = (p.stdout or "") + (p.stderr or "")
        return int(p.returncode), out.strip()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass

def _validate_shell(code: str) -> Optional[str]:
    bash = shutil.which("bash")
    sh = shutil.which("sh")
    if bash:
        rc, out = _run_syntax_check([bash, "-n"], code)
        if rc != 0:
            return f"bash -n failed: {out}"
        return None
    if sh:
        rc, out = _run_syntax_check([sh, "-n"], code)
        if rc != 0:
            return f"sh -n failed: {out}"
        return None
    return "Missing shell: neither 'bash' nor 'sh' found on PATH."

def _validate_yaml_minimal(code: str) -> Optional[str]:
    """Validate a pragmatic YAML subset used in this book's YAML fences.

    This is *not* a full YAML parser. It aims to catch common mistakes while
    remaining stdlib-only and forgiving enough for typical configuration files.

    Supported:
    - Mappings (key: value)
    - Lists (- item)
    - Inline mappings in list items (- key: value)
    - Block scalars (| and >) with free-form content
    """
    indents: List[int] = [0]
    block_min_indent: Optional[int] = None  # minimum required indentation while inside a block scalar

    def enters_block_scalar(value: str) -> bool:
        v = value.strip()
        return v.startswith("|") or v.startswith(">")

    for raw in code.splitlines():
        line = raw.rstrip("\n")
        if "\t" in line:
            return "YAML fence contains a tab character; use spaces only."

        stripped = line.strip()

        # If we're inside a block scalar, accept free-form text until we dedent.
        if block_min_indent is not None:
            if stripped == "":
                continue
            indent = len(line) - len(line.lstrip(" "))
            if indent >= block_min_indent:
                continue
            block_min_indent = None  # dedent ends the block scalar; fall through to structural parsing

        if stripped == "" or stripped.startswith("#"):
            continue

        indent = len(line) - len(line.lstrip(" "))
        if indent % 2 != 0:
            return f"YAML fence has non-2-space indentation at line: {line!r}"

        if indent > indents[-1]:
            if indent != indents[-1] + 2:
                return f"YAML fence indentation jumps more than 2 spaces at line: {line!r}"
            indents.append(indent)
        elif indent < indents[-1]:
            while indents and indent < indents[-1]:
                indents.pop()
            if not indents or indent != indents[-1]:
                return f"YAML fence has inconsistent indentation at line: {line!r}"

        if stripped.startswith("-"):
            if stripped == "-":
                continue
            if not stripped.startswith("- "):
                return f"YAML fence list item must be '- ' at line: {line!r}"
            item = stripped[2:].strip()
            if item == "":
                continue

            if ":" in item:
                key, value = item.split(":", 1)
                if not key.strip():
                    return f"YAML fence list mapping has empty key at line: {line!r}"
                if enters_block_scalar(value):
                    block_min_indent = indent + 2
            else:
                if enters_block_scalar(item):
                    block_min_indent = indent + 2
            continue

        if ":" not in stripped:
            return f"YAML fence expected mapping entry (missing ':') at line: {line!r}"
        key, value = stripped.split(":", 1)
        if not key.strip():
            return f"YAML fence has empty mapping key at line: {line!r}"
        if enters_block_scalar(value):
            block_min_indent = indent + 2

    return None

def validate_fence(f: Fence) -> List[str]:
    errs: List[str] = []
    if f.lang not in SUPPORTED_LANGS:
        return errs
    if not f.content.strip():
        errs.append("empty code fence")
        return errs

    forbidden = _forbidden_markers_present(f.content)
    if forbidden:
        errs.append("forbidden placeholder(s) present: " + ", ".join(forbidden))

    if f.lang == "python":
        e = _validate_python(f.content)
        if e:
            errs.append(e)
    elif f.lang == "json":
        e = _validate_json(f.content)
        if e:
            errs.append(e)
    elif f.lang in {"bash", "sh"}:
        e = _validate_shell(f.content)
        if e:
            errs.append(e)
    elif f.lang in {"yaml", "yml"}:
        e = _validate_yaml_minimal(f.content)
        if e:
            errs.append(e)

    return errs

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Validate fenced code blocks in the SDDE manuscript (no-elision contract)."
  )
    ap.add_argument("--book", required=True, help="Path to the manuscript Markdown file")
    ap.add_argument("--report-json", default="", help="Optional path to write a JSON report")
    args = ap.parse_args(list(argv) if argv is not None else None)

    book = Path(args.book).expanduser().resolve()
    if not book.exists():
        print(f"ERROR: book not found: {book}", file=sys.stderr)
        return 2

    md = book.read_text(encoding="utf-8")
    try:
        fences = list(iter_fences(md))
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    report: List[dict] = []
    total_checked = 0
    total_failed = 0

    for f in fences:
        if f.lang not in SUPPORTED_LANGS:
            continue
        total_checked += 1
        errs = validate_fence(f)
        if errs:
            total_failed += 1
            for e in errs:
                print(f"[FAIL] {f.lang} fence lines {f.start_line}-{f.end_line}: {e}", file=sys.stderr)
        report.append(
            {
                "lang": f.lang,
                "start_line": f.start_line,
                "end_line": f.end_line,
                "tick_len": f.tick_len,
                "ok": not bool(errs),
                "errors": errs,
            }
      )

    if args.report_json:
        outp = Path(args.report_json).expanduser().resolve()
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(
            json.dumps(
                {
                    "book": str(book),
                    "checked_fences": total_checked,
                    "failed_fences": total_failed,
                    "fences": report,
                },
                indent=2,
                sort_keys=True,
          )
            + "\n",
            encoding="utf-8",
      )

    if total_failed == 0:
        print(f"OK: {total_checked} fenced block(s) checked.")
        return 0
    print(f"FAIL: {total_failed}/{total_checked} fenced block(s) failed.", file=sys.stderr)
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
