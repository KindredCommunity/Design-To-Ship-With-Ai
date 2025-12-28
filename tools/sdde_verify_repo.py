#!/usr/bin/env python3
from __future__ import annotations

"""tools/sdde_verify_repo.py

Compatibility wrapper around tools/sdde_verify.py.

Older drafts of the book referenced this filename and sometimes used --out or --out-dir.
The canonical runner is:
- tools/sdde_verify.py

The canonical verifier writes reports into an output *directory* (not a single file).
This wrapper forwards arguments to sdde_verify.py and keeps common historical flags working.
"""

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Compatibility wrapper for tools/sdde_verify.py")
    ap.add_argument("--repo", default=".", help="Repo root to verify (default: current directory).")
    ap.add_argument("--out-dir", default="dist", help="Output directory for reports (default: dist).")
    ap.add_argument(
        "--out",
        default="",
        help="DEPRECATED alias for --out-dir. If a file path is provided, its parent directory is used.",
    )
    ns, extra = ap.parse_known_args(list(argv) if argv is not None else None)

    out_dir = ns.out_dir
    if ns.out:
        p = Path(ns.out)
        out_dir = str(p.parent if p.suffix else p)

    here = Path(__file__).resolve().parent
    verifier = here / "sdde_verify.py"
    if not verifier.exists():
        print(f"sdde_verify_repo error: missing verifier: {verifier}", file=sys.stderr)
        return 2

    cmd = [sys.executable, str(verifier), "--repo", ns.repo, "--out-dir", out_dir] + list(extra)
    proc = subprocess.run(cmd)
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
