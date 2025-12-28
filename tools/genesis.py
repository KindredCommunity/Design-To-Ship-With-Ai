#!/usr/bin/env python3
# tools/genesis.py — initialize a fresh SDDE OS workspace (stdlib-only)

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from datetime import datetime, timezone


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def ensure_dir(p: pathlib.Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def write_text(path: pathlib.Path, content: str, *, force: bool) -> None:
    if path.exists() and not force:
        return
    ensure_dir(path.parent)
    path.write_text(content, encoding="utf-8")


def write_json(path: pathlib.Path, obj: object, *, force: bool) -> None:
    content = json.dumps(obj, indent=2, sort_keys=False) + "\n"
    write_text(path, content, force=force)


def default_intake(project_name: str, tagline: str, ai_mode: str) -> dict:
    return {
        "schema": "sdde.intake.v1",
        "project": {"name": project_name, "tagline": tagline},
        "modes": {"ai_mode": ai_mode, "expert_mode": False},
        "palettes": ["Infrastructure/Data/Files"],
        "dials": {"rigor_preset": "quick", "risk_tolerance": -1, "data_sensitivity": "internal"},
        "policy_packs": [],
        "pattern_selections": [],
        "forbids": ["ship_without_gates", "ungoverned_ai_changes"],
        "notes": {"label": "seed", "non_normative": "Seed intake. Use the Wizard to tailor it deterministically."},
    }


def default_ledger() -> dict:
    return {"schema_version": "sdde.evidence.ledger.v1", "created_at_utc": utc_now_iso(), "cards": []}


def default_state() -> dict:
    return {
        "schema_version": "sdde.state.v1",
        "created_at_utc": utc_now_iso(),
        "last_run": None,
        "last_run_id": None,
        "last_verdict": None,
    }




def default_rigor() -> dict:
    """Default rigor contract for deterministic round limits."""
    return {
        "schema": "sdde.rigor.v1",
        "preset": "quick",
        "max_rounds": 1,
        "stop_on_pass": True,
    }


def default_llm_shield() -> dict:
    return {
        "schema_version": "sdde.llm_shield.v1",
        "purpose": "Constrain AI-assisted file changes to contract-allowed surfaces.",
        "write_allowlist_prefixes": [
            "blueprint/",
            "contracts/",
            "design/",
            "ux/",
            "interop/",
            "docs/",
            "library/",
            "tools/",
            "evidence/",
            "analytics/",
            "notes/",
            "artifacts/",
            "dist/",
        ],
        "write_denylist_prefixes": [".git/", "_sdde_extracted/", "_sdde_book_tools/"],
        "deny_globs": [
            "**/*.pem",
            "**/*.key",
            "**/*.p12",
            "**/*.pfx",
            "**/.env",
            "**/.env.*",
            "**/secrets*",
            "**/*token*",
        ],
        "max_file_bytes": 750000,
        "offline_mode_forbids_network": True,
        "notes": "This file is a safety rail. Gates should treat it as mandatory policy for kernel work.",
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Initialize a stdlib-only SDDE OS workspace.")
    ap.add_argument("--root", default=".", help="Repository root (default: .)")
    ap.add_argument("--name", default="Hello SDDE Enterprise", help="Project name for the seed intake.")
    ap.add_argument("--tagline", default="A tiny seed project to prove the SDDE kernel.", help="Optional project tagline.")
    ap.add_argument(
        "--ai-mode",
        default=os.environ.get("AI_MODE", "offline"),
        choices=["offline", "hosted", "local"],
        help="AI mode (default: $AI_MODE or offline).",
  )
    ap.add_argument("--force", action="store_true", help="Overwrite seed files if they already exist.")
    ap.add_argument("--launch-wizard", action="store_true", help="Launch tools/os_wizard.py after initialization.")
    args = ap.parse_args(argv)

    root = pathlib.Path(args.root).resolve()

    dirs = [
        root / "blueprint",
        root / "contracts",
        root / "design",
        root / "ux",
        root / "interop",
        root / "docs",
        root / "tools",
        root / "library" / "prompts",
        root / "library" / "patterns",
        root / "evidence",
        root / "analytics",
        root / "notes",
        root / "artifacts" / "reports",
        root / "dist",
        root / ".sdde",
    ]
    for d in dirs:
        ensure_dir(d)

    write_json(root / "blueprint" / "intake.json", default_intake(args.name, args.tagline, args.ai_mode), force=args.force)
    write_json(root / "evidence" / "ledger.json", default_ledger(), force=args.force)
    write_json(root / ".sdde" / "state.json", default_state(), force=args.force)
    write_json(root / "contracts" / "rigor.json", default_rigor(), force=args.force)
    write_json(root / ".llm-shield.json", default_llm_shield(), force=args.force)

    events = root / "analytics" / "events.jsonl"
    if (not events.exists()) or args.force:
        ensure_dir(events.parent)
        if args.force or events.stat().st_size == 0:
            events.write_text("", encoding="utf-8")

    print(f"[genesis] root: {root}")
    print(f"[genesis] ai_mode: {args.ai_mode}")
    print("[genesis] seeded: blueprint/intake.json, evidence/ledger.json, .sdde/state.json, .llm-shield.json, contracts/rigor.json")

    if args.launch_wizard:
        import subprocess

        cmd = [sys.executable, str(root / "tools" / "os_wizard.py")]
        return subprocess.call(cmd, cwd=str(root))

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
