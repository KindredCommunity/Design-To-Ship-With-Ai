#!/usr/bin/env python3
# tools/janitor.py — deterministic cleanup (stdlib-only).

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


JSON_TARGETS = [
    "blueprint/intake.json",
    "contracts/manifest.json",
    ".llm-shield.json",
    ".sdde/state.json",
    "evidence/ledger.json",
    "docs/phase_exit_checklist.json",
]


def normalize_json(path: Path) -> None:
    if not path.exists():
        return
    obj = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Deterministic cleanup for SDDE OS.")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--remove-temp", action="store_true", help="Remove known temp folders (safe list).")
    args = ap.parse_args(argv)

    root = Path(args.repo).resolve()

    for rel in JSON_TARGETS:
        normalize_json(root / rel)

    (root / "artifacts" / "reports").mkdir(parents=True, exist_ok=True)
    (root / "dist").mkdir(parents=True, exist_ok=True)

    if args.remove_temp:
        for rel in ["artifacts/tmp", "dist/tmp"]:
            p = root / rel
            if p.exists():
                shutil.rmtree(p)

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
