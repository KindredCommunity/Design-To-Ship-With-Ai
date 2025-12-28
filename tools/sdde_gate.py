#!/usr/bin/env python3
"""tools/sdde_gate.py

One command to extract the repo printed in the manuscript and verify the result.

This stays stdlib-only by relying on:
- tools/check_code_fences.py (no-elision + syntax checks on the book)
- tools/sdde_extract_repo_from_book.py (book → repo extraction)
- tools/sdde_verify_repo.py (repo verification)
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

def run(cmd: Sequence[str]) -> int:
    p = subprocess.run(list(cmd))
    return int(p.returncode)

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Extract + verify the SDDE OS repo printed in the book (stdlib-only).")
    ap.add_argument("--book", required=True, help="Path to manuscript Markdown.")
    ap.add_argument("--out", required=True, help="Output directory for extracted repo.")
    ap.add_argument("--force", action="store_true", help="Overwrite extracted files.")
    ap.add_argument("--write-manifest", action="store_true", help="Write a SHA-256 manifest after extraction.")
    args = ap.parse_args(list(argv) if argv is not None else None)

    tools_dir = Path(__file__).resolve().parent

    checker = tools_dir / "check_code_fences.py"
    if not checker.exists():
        print(f"ERROR: missing required tool: {checker}", file=sys.stderr)
        return 2

    rc = run([sys.executable, str(checker), "--book", str(Path(args.book))])
    if rc != 0:
        return rc

    extractor = tools_dir / "sdde_extract_repo_from_book.py"
    if not extractor.exists():
        print(f"ERROR: missing required tool: {extractor}", file=sys.stderr)
        return 2

    cmd = [
        sys.executable,
        str(extractor),
        "--book",
        args.book,
        "--out",
        args.out,
    ]
    if args.force:
        cmd.append("--force")
    if args.write_manifest:
        cmd.append("--write-manifest")

    rc = run(cmd)
    if rc != 0:
        return rc

    verifier = tools_dir / "sdde_verify_repo.py"
    if not verifier.exists():
        print(f"ERROR: missing required tool: {verifier}", file=sys.stderr)
        return 2

    return run([sys.executable, str(verifier), "--repo", args.out])

if __name__ == "__main__":
    raise SystemExit(main())
