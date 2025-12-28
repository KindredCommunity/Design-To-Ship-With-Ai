#!/usr/bin/env python3
"""tools/workbench_local.py — Convenience launcher for the local web Workbench.

Run:
  python3 tools/workbench_local.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER = REPO_ROOT / "apps" / "workbench_local_web" / "server.py"

def main() -> int:
    env = os.environ.copy()
    cmd = [sys.executable, str(SERVER)]
    return subprocess.call(cmd, cwd=str(REPO_ROOT), env=env)

if __name__ == "__main__":
    raise SystemExit(main())
