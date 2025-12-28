#!/usr/bin/env python3
"""tools/evolution_review.py — Review & Apply Evolution Proposals (stdlib-only).

Wizard-friendly tool:
- Read dist/proposal.json (schema-locked).
- Display proposal (read-only by default).
- Optionally apply ONLY to an allowlisted target with validation.

Current allowlist (deliberately narrow):
- contracts/rigor.json
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Tuple


ALLOWED_TARGETS = {"contracts/rigor.json"}
ALLOWED_RIGOR_PRESETS = {"quick": 1, "power": 3, "pinnacle": 8}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def safe_relpath(p: str) -> str:
    p = p.strip().replace("\\", "/")
    if p.startswith("/") or p.startswith("~"):
        raise ValueError("absolute paths are forbidden")
    parts = [x for x in p.split("/") if x not in {"", "."}]
    if any(x == ".." for x in parts):
        raise ValueError("path traversal is forbidden")
    return "/".join(parts)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def default_rigor() -> Dict[str, Any]:
    return {"schema": "sdde.rigor.v1", "preset": "quick", "max_rounds": 1, "stop_on_pass": True}


def validate_proposal(p: Any) -> Dict[str, Any]:
    if not isinstance(p, dict):
        raise ValueError("proposal must be a JSON object")
    if p.get("schema_version") != "sdde.evolution_proposal.v1":
        raise ValueError("unexpected schema_version")
    target = p.get("target")
    change = p.get("change")
    if not isinstance(target, str) or not target:
        raise ValueError("missing target")
    if not isinstance(change, dict):
        raise ValueError("change must be an object")
    target = safe_relpath(target)
    if target not in ALLOWED_TARGETS:
        raise ValueError(f"target not allowlisted: {target!r}")
    p["target"] = target
    return p


def apply_rigor_change(root: Path, change: Dict[str, Any]) -> Tuple[Path, Dict[str, Any]]:
    target_path = root / "contracts" / "rigor.json"
    current: Any = default_rigor()
    if target_path.exists():
        try:
            cur = read_json(target_path)
            if isinstance(cur, dict):
                current = cur
        except Exception:
            current = default_rigor()

    updated = dict(current)
    for k, v in change.items():
        if k not in {"preset", "max_rounds", "stop_on_pass", "schema"}:
            raise ValueError(f"rigor change contains forbidden key: {k!r}")
        updated[k] = v

    # Normalize + validate
    if updated.get("schema") != "sdde.rigor.v1":
        updated["schema"] = "sdde.rigor.v1"

    preset = str(updated.get("preset", "quick")).strip().lower()
    if preset not in ALLOWED_RIGOR_PRESETS:
        raise ValueError(f"invalid preset: {preset!r} (allowed: {sorted(ALLOWED_RIGOR_PRESETS)})")

    try:
        max_rounds = int(updated.get("max_rounds", ALLOWED_RIGOR_PRESETS[preset]))
    except Exception:
        raise ValueError("max_rounds must be an integer")

    if max_rounds < 1 or max_rounds > 12:
        raise ValueError("max_rounds out of range (1..12)")

    stop_on_pass = updated.get("stop_on_pass", True)
    if not isinstance(stop_on_pass, bool):
        raise ValueError("stop_on_pass must be boolean")

    updated["preset"] = preset
    updated["max_rounds"] = max_rounds
    updated["stop_on_pass"] = stop_on_pass

    write_json(target_path, updated)
    return target_path, updated


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Review/apply evolution proposals (stdlib-only).")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--proposal", default="dist/proposal.json", help="Proposal path relative to repo root.")
    ap.add_argument("--apply", action="store_true", help="Apply proposal without prompting (requires --yes).")
    ap.add_argument("--yes", action="store_true", help="Confirm non-interactive apply.")
    args = ap.parse_args(argv)

    root = Path(args.repo).resolve()
    proposal_path = root / args.proposal

    if not proposal_path.exists():
        print("[evolution_review] No pending proposal found.")
        print(f"                 (Generate one with: python3 tools/evolution_propose.py --repo {root})")
        return 0

    try:
        proposal = validate_proposal(read_json(proposal_path))
    except Exception as e:
        print(f"[evolution_review] ERROR: invalid proposal: {e}")
        return 2

    print("=== Evolution Proposal (read-only) ===\n")
    print(f"Created: {proposal.get('created_at_utc', '(unknown)')}")
    print(f"Reason:  {proposal.get('reason', '(none)')}")
    print(f"Target:  {proposal.get('target')}")
    print("Change:")
    print(json.dumps(proposal.get("change", {}), indent=2))
    print("\nLimits:")
    print(json.dumps(proposal.get("limits", {}), indent=2))

    do_apply = False
    if args.apply:
        if not args.yes:
            print("\n[evolution_review] Refusing non-interactive apply without --yes.")
            return 3
        do_apply = True
    else:
        ans = input("\nApply this proposal? [y/N] > ").strip().lower()
        do_apply = ans == "y"

    if not do_apply:
        print("\n[evolution_review] Not applied.")
        return 0

    try:
        target = proposal["target"]
        change = proposal.get("change", {})
        if target == "contracts/rigor.json":
            target_path, updated = apply_rigor_change(root, change)
        else:
            raise ValueError("unsupported target")
    except Exception as e:
        print(f"[evolution_review] ERROR: apply failed: {e}")
        return 4

    # Archive proposal deterministically
    created = str(proposal.get("created_at_utc") or utc_now_iso()).replace(":", "-")
    applied_dir = root / "dist" / "proposals_applied"
    applied_dir.mkdir(parents=True, exist_ok=True)
    archive_path = applied_dir / f"proposal__{created}.json"
    try:
        archive_path.write_text(json.dumps(proposal, indent=2) + "\n", encoding="utf-8")
        proposal_path.unlink()
    except Exception:
        pass

    print(f"\n[evolution_review] Applied to {target_path}")
    print(f"[evolution_review] Archived proposal to {archive_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(__import__('sys').argv[1:]))
