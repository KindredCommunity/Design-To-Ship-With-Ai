#!/usr/bin/env python3
"""\
SDDE Book Fileblock Audit (stdlib-only).

Purpose
- Compare the set of printed "repo-shaped" file blocks across multiple manuscript builds.
- Detect when a newer build accidentally drops a required file block.

How it works
- Parses markdown for headings like:

    #### FILE_EXAMPLE: path/to/file.ext

- Produces a JSON report listing:
  - files in baseline
  - files in each comparison file
  - missing and extra entries

Usage
    python3 tools/sdde_book_fileblock_audit.py \
      --baseline design_to_ship_with_ai__vX.md \
      --other design_to_ship_with_ai__vY.md \
      --out dist/book_fileblock_audit_report.json

Exit codes
- 0: no missing blocks in any comparison file
- 2: at least one comparison file is missing blocks present in baseline
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Dict, List, Set, Tuple


FILE_RE = re.compile(r"^\s*(?:#+\s*)?FILE:\s*(.+?)\s*$")


def _extract_file_blocks(md_path: Path) -> List[str]:
    text = md_path.read_text(encoding="utf-8", errors="replace")
    seen: Set[str] = set()
    ordered: List[str] = []

    for line in text.splitlines():
        m = FILE_RE.match(line)
        if not m:
            continue
        raw = m.group(1).strip()
        if not raw:
            continue
        # normalize slashes
        norm = raw.replace("\\", "/")
        if norm not in seen:
            seen.add(norm)
            ordered.append(norm)

    return ordered


def _diff(a: List[str], b: List[str]) -> Tuple[List[str], List[str]]:
    aset = set(a)
    bset = set(b)
    missing = sorted(aset - bset)
    extra = sorted(bset - aset)
    return missing, extra


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True, help="Baseline manuscript (.md)")
    ap.add_argument("--other", action="append", default=[], help="Other manuscript(s) to compare; repeatable")
    ap.add_argument("--out", default="dist/book_fileblock_audit_report.json", help="Output report path")
    args = ap.parse_args()

    baseline = Path(args.baseline)
    others = [Path(p) for p in args.other]
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    base_blocks = _extract_file_blocks(baseline)

    comparisons: List[Dict[str, object]] = []
    any_missing = False

    for o in others:
        blocks = _extract_file_blocks(o)
        missing, extra = _diff(base_blocks, blocks)
        if missing:
            any_missing = True
        comparisons.append(
            {
                "file": str(o).replace("\\", "/"),
                "count": len(blocks),
                "missing_from_other": missing,
                "extra_in_other": extra,
            }
      )

    report = {
        "schema_version": "sdde.book_fileblock_audit_report.v1",
        "baseline": str(baseline).replace("\\", "/"),
        "baseline_count": len(base_blocks),
        "baseline_blocks": base_blocks,
        "comparisons": comparisons,
        "ok": not any_missing,
    }

    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
