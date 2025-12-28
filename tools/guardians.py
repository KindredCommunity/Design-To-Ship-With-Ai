#!/usr/bin/env python3
# tools/guardians.py — run the kernel guardrails as one command.

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Run kernel guardians.")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--all", action="store_true", help="Run the full verify gate (default).")
    ap.add_argument("--json-out", default="dist/guardians_report.json", help="Write a JSON report.")
    args = ap.parse_args(argv)

    root = Path(args.repo).resolve()
    py = sys.executable

    cmd = [py, str(root / "tools" / "sdde_verify.py"), "--repo", str(root)]
    rc = subprocess.call(cmd)

    report = {
        "schema_version": "sdde.guardians.report.v1",
        "captured_at_utc": utc_now_iso(),
        "repo": str(root),
        "command": cmd,
        "exit_code": rc,
        "verdict": "PASS" if rc == 0 else "FAIL",
    }
    out = Path(args.json_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
