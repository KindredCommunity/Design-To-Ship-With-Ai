#!/usr/bin/env python3
"""scripts/op.py

Convenience wrapper for common SDDE OS actions.

This is optional sugar. It remains stdlib-only and simply forwards to tools.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

def main(argv: List[str]) -> int:
    if not argv:
        print("usage: python scripts/op.py <gate|day0|extract|verify> [args]")
        return 2

    cmd = argv[0]
    rest = argv[1:]
    here = Path(__file__).resolve().parent.parent

    if cmd == "gate":
        return _run([sys.executable, str(here / "tools" / "sdde_gate.py")] + rest)
    if cmd == "day0":
        return _run([sys.executable, str(here / "tools" / "sdde_day0.py")] + rest)
    if cmd == "extract":
        return _run([sys.executable, str(here / "tools" / "sdde_extract_repo_from_book.py")] + rest)
    if cmd == "verify":
        return _run([sys.executable, str(here / "tools" / "sdde_verify_repo.py")] + rest)

    print(f"unknown command: {cmd}")
    return 2

def _run(cmd: List[str]) -> int:
    import subprocess

    p = subprocess.run(cmd)
    return int(p.returncode)

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
