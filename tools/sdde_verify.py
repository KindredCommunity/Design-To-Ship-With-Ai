#!/usr/bin/env python3
"""
SDDE Verify — run the required SDDE gate suite and emit a composite report.

This script is intentionally stdlib-only.

Default behavior is beginner-friendly:
- Runs the required gates needed to establish "repo integrity" and "contract integrity".
- Treats "unreviewed" signals as warnings (where supported) by passing --allow-unreviewed.

Release-oriented behavior is opt-in:
- Use --include-phase-exit to also run the Phase Exit gate (may require additional acknowledgements).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Gate:
    gate_id: str
    argv: List[str]
    report_path: Optional[Path] = None


def _read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _run(argv: List[str], cwd: Path, timeout_s: int) -> Tuple[int, str, str, float]:
    t0 = time.time()
    p = subprocess.run(
        argv,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    dt = time.time() - t0
    return p.returncode, p.stdout or "", p.stderr or "", dt


def _excerpt(s: str, max_chars: int = 1200) -> str:
    s = (s or "").strip()
    if len(s) <= max_chars:
        return s
    return s[: max_chars - 20] + "\n[TRUNCATED]\n" + s[-200:]


def _require_tools(repo: Path, tool_files: List[str]) -> List[str]:
    missing: List[str] = []
    tools_dir = repo / "tools"
    for tf in tool_files:
        if not (tools_dir / tf).exists():
            missing.append(f"tools/{tf}")
    return missing


def _default_gates(repo: Path, dist: Path, include_phase_exit: bool, include_fixtures: bool) -> List[Gate]:
    tools = repo / "tools"
    py = sys.executable

    gates: List[Gate] = [
        Gate(
            gate_id="doctor",
            argv=[
                py,
                str(tools / "sdde_doctor.py"),
                "--repo",
                ".",
                "--out-dir",
                str(dist),
            ],
            report_path=dist / "doctor_report.json",
        ),
        Gate(
            gate_id="contracts_manifest",
            argv=[
                py,
                str(tools / "sdde_contracts_manifest_gate.py"),
                "--root",
                ".",
                "--manifest",
                "contracts/manifest.json",
                "--policy",
                "contracts/manifest.policy.json",
                "--out-dir",
                str(dist),
            ],
            report_path=dist / "contracts_manifest_report.json",
        ),
        Gate(
            gate_id="milestones",
            argv=[
                py,
                str(tools / "sdde_milestones_gate.py"),
                "--milestones",
                "contracts/milestones.json",
                "--out-dir",
                str(dist),
            ],
            report_path=dist / "milestones_report.json",
        ),
        Gate(
            gate_id="schema_lock",
            argv=[
                py,
                str(tools / "sdde_schema_lock_gate.py"),
                "--root",
                ".",
                "--out-dir",
                str(dist),
                "--strict",
            ],
            report_path=dist / "schema_lock_report.json",
        ),
        Gate(
            gate_id="ai_connection",
            argv=[
                py,
                str(repo / "tools" / "sdde_ai_connection_gate.py"),
                "--root",
                ".",
                "--out-dir",
                "dist",
            ],
            report_path=dist / "ai_connection_report.json",
        ),
        Gate(
            gate_id="targets",
            argv=[
                py,
                str(tools / "sdde_targets_gate.py"),
                "--root",
                ".",
                "--targets",
                "blueprint/targets.json",
                "--schema",
                "blueprint/targets.schema.json",
                "--out-dir",
                str(dist),
            ],
            report_path=dist / "targets_report.json",
        ),
                Gate(
            gate_id="deploy_plan",
            argv=[
                py,
                str(tools / "sdde_deploy_plan_gate.py"),
                "--root",
                ".",
                "--deploy-plan",
                "contracts/deploy.plan.json",
                "--schema",
                "contracts/deploy.plan.schema.json",
                "--targets",
                "blueprint/targets.json",
                "--out-dir",
                str(dist),
            ],
            report_path=dist / "deploy_plan_report.json",
        ),
        Gate(
            gate_id="observability_plan",
            argv=[
                py,
                str(tools / "sdde_observability_plan_gate.py"),
                "--root",
                ".",
                "--plan",
                "contracts/observability.plan.json",
                "--schema",
                "contracts/observability.plan.schema.json",
                "--out-dir",
                str(dist),
            ],
            report_path=dist / "observability_plan_report.json",
        ),
Gate(
            gate_id="interop_rules",
            argv=[
                py,
                str(tools / "sdde_interop_rules_gate.py"),
                "--root",
                ".",
                "--out-dir",
                str(dist),
                "--strict",
            ],
            report_path=dist / "interop_rules_report.json",
        ),
        Gate(
            gate_id="workflow_substrate",
            argv=[
                py,
                str(tools / "sdde_workflow_gate.py"),
                "--root",
                ".",
                "--out-dir",
                str(dist),
                "--strict",
            ],
            report_path=dist / "workflow_report.json",
        ),
        Gate(
            gate_id="repo_atlas",
            argv=[
                py,
                str(tools / "sdde_repo_atlas_gate.py"),
                "--root",
                ".",
                "--policy",
                "contracts/repo_atlas.policy.json",
                "--atlas",
                "atlas.json",
                "--out-dir",
                str(dist),
                "--strict",
            ],
            report_path=dist / "repo_atlas_report.json",
        ),
        Gate(
            gate_id="tradeoffs_profile",
            argv=[
                py,
                str(tools / "sdde_tradeoffs_gate.py"),
                "--root",
                ".",
                "--intake",
                "blueprint/intake.json",
                "--policy",
                "contracts/tradeoffs.policy.json",
                "--out-dir",
                str(dist),
            ],
            report_path=dist / "tradeoffs_report.json",
        ),
        Gate(
            gate_id="design_plane",
            argv=[
                py,
                str(tools / "sdde_design_plane_gate.py"),
                "--out-dir",
                str(dist),
                "--allow-unreviewed",
            ],
            report_path=dist / "design_plane_report.json",
        ),
        Gate(
            gate_id="experience_plane",
            argv=[
                py,
                str(tools / "sdde_experience_plane_gate.py"),
                "--root",
                ".",
                "--out-dir",
                str(dist),
                "--allow-unreviewed",
            ],
            report_path=dist / "experience_plane_report.json",
        ),
        Gate(
            gate_id="capstones",
            argv=[
                py,
                str(tools / "sdde_capstones_gate.py"),
                "--root",
                ".",
                "--capstones",
                "capstones",
                "--out-dir",
                str(dist),
            ],
            report_path=dist / "capstones_report.json",
        ),
        Gate(
            gate_id="golden_path",
            argv=[
                py,
                str(tools / "sdde_golden_path_gate.py"),
                "--root",
                ".",
                "--dist",
                str(dist),
            ],
            report_path=dist / "golden_path_gate_report.json",
        ),
    ]

    if include_fixtures:
        gates.append(
            Gate(
                gate_id="repo_atlas_fixtures",
                argv=[
                    py,
                    str(tools / "sdde_repo_atlas_fixture_gate.py"),
                    "--root",
                    ".",
                    "--policy",
                    "tests/fixtures/repo_atlas_fixture.policy.json",
                    "--out-dir",
                    str(dist),
                ],
                report_path=dist / "repo_atlas_fixture_report.json",
            )
        )

    if include_phase_exit:
        gates.append(
            Gate(
                gate_id="competition_parity",
                argv=[
                    py,
                    str(tools / "sdde_competition_gate.py"),
                    "--root",
                    ".",
                    "--policy",
                    "competition/policy.json",
                    "--out-dir",
                    str(dist),
                    "--strict",
                ],
                report_path=dist / "competition_report.json",
            )
        )
        gates.append(
            Gate(
                gate_id="conformance",
                argv=[
                    py,
                    str(tools / "sdde_conformance_gate.py"),
                    "--root",
                    ".",
                    "--policy",
                    "conformance/policy.json",
                    "--out-dir",
                    str(dist),
                    "--strict",
                ],
                report_path=dist / "conformance_report.json",
            )
        )

        gates.append(
            Gate(
                gate_id="phase_exit",
                argv=[
                    py,
                    str(tools / "sdde_phase_exit_gate.py"),
                    "--root",
                    ".",
                    "--checklist",
                    "docs/phase_exit_checklist.json",
                    "--dist",
                    str(dist),
                ],
                report_path=dist / "phase_exit_report.json",
            )
        )

    return gates


def main() -> int:
    ap = argparse.ArgumentParser(description="Run SDDE gate suite and emit a composite verify report.")
    ap.add_argument("--repo", default=".", help="Repo root (default: current directory)." )
    ap.add_argument("--out-dir", default="dist", help="Output directory for reports (default: dist)." )
    ap.add_argument("--include-phase-exit", action="store_true", help="Also run the Phase Exit gate (release-oriented)." )
    ap.add_argument("--include-fixtures", action="store_true", help="Also run fixture gates (maintainer-oriented)." )
    ap.add_argument("--timeout-s", type=int, default=120, help="Per-gate timeout in seconds (default: 120)." )
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    dist = (repo / args.out_dir).resolve()
    dist.mkdir(parents=True, exist_ok=True)

    required_tools = [
        "sdde_contracts_manifest_gate.py",
        "sdde_schema_lock_gate.py",
        "sdde_ai_connection_gate.py",
        "sdde_interop_rules_gate.py",
        "sdde_workflow_gate.py",
        "sdde_repo_atlas_gate.py",
        "sdde_tradeoffs_gate.py",
        "sdde_design_plane_gate.py",
        "sdde_experience_plane_gate.py",
        "sdde_capstones_gate.py",
        "sdde_golden_path_gate.py",
    ]
    if args.include_phase_exit:
        required_tools.extend(["sdde_competition_gate.py", "sdde_conformance_gate.py", "sdde_phase_exit_gate.py"])
    if args.include_fixtures:
        required_tools.append("sdde_repo_atlas_fixture_gate.py")

    missing_tools = _require_tools(repo, required_tools)
    if missing_tools:
        composite = {
            "schema_version": "sdde.verify_report.v1",
            "repo": str(repo).replace("\\", "/"),
            "out_dir": str(dist).replace("\\", "/"),
            "status": "error",
            "ok": False,
            "error": "missing_required_tools",
            "missing": missing_tools,
            "gates": [],
        }
        _write_json(dist / "verify_report.json", composite)
        return 1

    gates = _default_gates(repo=repo, dist=dist, include_phase_exit=args.include_phase_exit, include_fixtures=args.include_fixtures)

    gate_rows: List[Dict[str, Any]] = []
    ok = True

    for g in gates:
        rc, out, err, dt = _run(g.argv, cwd=repo, timeout_s=int(args.timeout_s))
        ok = ok and (rc == 0)

        report_exists = False
        report_obj: Optional[Dict[str, Any]] = None
        if g.report_path is not None and g.report_path.exists():
            report_exists = True
            try:
                report_obj = _read_json(g.report_path)
            except Exception:
                report_obj = None

        gate_rows.append(
            {
                "gate_id": g.gate_id,
                "exit_code": rc,
                "seconds": round(dt, 3),
                "stdout_excerpt": _excerpt(out),
                "stderr_excerpt": _excerpt(err),
                "report_path": str(g.report_path).replace("\\", "/") if g.report_path else None,
                "report_read_ok": report_exists and (report_obj is not None),
                "report_status": (report_obj.get("status") if report_obj else None),
            }
        )

    composite = {
        "schema_version": "sdde.verify_report.v1",
        "repo": str(repo).replace("\\", "/"),
        "out_dir": str(dist).replace("\\", "/"),
        "status": "pass" if ok else "fail",
        "ok": ok,
        "gates": gate_rows,
    }
    _write_json(dist / "verify_report.json", composite)
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
