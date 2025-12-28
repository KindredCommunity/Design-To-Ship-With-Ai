#!/usr/bin/env python3
"""tools/sdde_design_plane_gate.py

One-command wrapper for the Design Plane.

This exists for beginners: you should be able to run ONE command and get back
a set of deterministic reports that make "professional-grade design" auditable.

It runs (stdlib-only) gates that validate the existence and coherence of:
- brand positioning
- content + voice policy
- design doctrine (standards/tokens/references/emotions)
- layout inventory (surfaces/components/states)
- accessibility baseline
- ui states / responsive strategy / motion policy
- token checks and ux checklist review

Usage:
  python3 tools/sdde_design_plane_gate.py --out-dir dist --allow-unreviewed

Exit codes:
- 0: all gates passed
- 2: one or more gates failed
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class GateRun:
    name: str
    argv: List[str]
    report_path: Path


def run_gate(g: GateRun) -> Tuple[int, str]:
    """Run a gate and return (exit_code, stdout+stderr excerpt)."""
    try:
        proc = subprocess.run(
            g.argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
      )
        out = proc.stdout or ""
        # Keep reports readable even if a child gate is verbose.
        excerpt = out[-5000:]
        return proc.returncode, excerpt
    except Exception as e:
        return 2, f"Failed to run gate {g.name}: {e}"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True, help="Directory to write reports into (e.g., dist)")
    parser.add_argument("--allow-unreviewed", action="store_true", help="Treat review.reviewed=false as warnings where supported")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    py = sys.executable

    # Reports (in a stable, grep-friendly naming scheme)
    brand_report = out_dir / "brand_report.json"
    content_report = out_dir / "content_voice_report.json"
    doctrine_report = out_dir / "design_doctrine_report.json"
    ref_report = out_dir / "reference_board_report.json"
    layout_report = out_dir / "layout_report.json"
    a11y_report = out_dir / "a11y_report.json"
    states_report = out_dir / "ui_states_report.json"
    responsive_report = out_dir / "responsive_report.json"
    motion_report = out_dir / "motion_report.json"
    design_report = out_dir / "design_report.json"
    ux_report = out_dir / "ux_report.json"
    combined_report = out_dir / "design_plane_report.json"

    allow_unreviewed_flag = ["--allow-unreviewed"] if args.allow_unreviewed else []

    gates: List[GateRun] = [
        GateRun(
            name="brand",
            argv=[py, "tools/sdde_brand_gate.py", "--brand", "design/brand.json", "--report", str(brand_report)],
            report_path=brand_report,
      ),
        GateRun(
            name="content_voice",
            argv=[py, "tools/sdde_content_gate.py", "--voice", "content/voice.json", "--brand", "design/brand.json", "--report", str(content_report)] + allow_unreviewed_flag,
            report_path=content_report,
      ),
        GateRun(
            name="reference_board",
            argv=[py, "tools/sdde_reference_gate.py", "--in", "design/references.json", "--report", str(ref_report)],
            report_path=ref_report,
      ),
        GateRun(
            name="design_doctrine",
            argv=[
                py,
                "tools/sdde_design_doctrine_gate.py",
                "--standards",
                "design/standards.json",
                "--profile",
                "design/profile.json",
                "--tokens",
                "design/tokens.json",
                "--references",
                "design/references.json",
                "--emotions",
                "design/emotions.json",
                "--report",
                str(doctrine_report),
                "--strict",
            ],
            report_path=doctrine_report,
      ),
        GateRun(
            name="a11y_requirements",
            argv=[py, "tools/sdde_a11y_gate.py", "--requirements", "a11y/requirements.json", "--report", str(a11y_report)] + allow_unreviewed_flag,
            report_path=a11y_report,
      ),
        GateRun(
            name="ui_states",
            argv=[py, "tools/sdde_states_gate.py", "--states", "ui/states.json", "--report", str(states_report)] + allow_unreviewed_flag,
            report_path=states_report,
      ),
        GateRun(
            name="responsive",
            argv=[py, "tools/sdde_responsive_gate.py", "--responsive", "ui/responsive.json", "--report", str(responsive_report)] + allow_unreviewed_flag,
            report_path=responsive_report,
      ),
        GateRun(
            name="motion",
            argv=[py, "tools/sdde_motion_gate.py", "--motion", "ui/motion.json", "--report", str(motion_report)] + allow_unreviewed_flag,
            report_path=motion_report,
      ),
        GateRun(
            name="layout_inventory",
            argv=[
                py,
                "tools/sdde_layout_gate.py",
                "--layout",
                "design/layout_inventory.json",
                "--states",
                "ui/states.json",
                "--a11y",
                "a11y/requirements.json",
                "--report",
                str(layout_report),
            ]
            + allow_unreviewed_flag,
            report_path=layout_report,
      ),
        GateRun(
            name="design_tokens",
            argv=[py, "tools/sdde_design_gate.py", "--tokens", "design/tokens.json", "--report", str(design_report)],
            report_path=design_report,
      ),
        GateRun(
            name="ux_checklist",
            argv=[py, "tools/sdde_ux_gate.py", "--checklist", "ux/checklist.json", "--report", str(ux_report)] + allow_unreviewed_flag,
            report_path=ux_report,
      ),
    ]

    summary: Dict[str, Dict[str, str]] = {}
    overall_fail = False

    for g in gates:
        code, out = run_gate(g)
        status = "pass" if code == 0 else "fail"
        summary[g.name] = {
            "status": status,
            "report": str(g.report_path),
            "exit_code": str(code),
            "output_excerpt": out,
        }
        if code != 0:
            overall_fail = True

    combined = {
        "gate": "sdde_design_plane_gate.v1",
        "checked_at_utc": utc_now_iso(),
        "status": "fail" if overall_fail else "pass",
        "out_dir": str(out_dir),
        "gates": summary,
    }
    combined_report.write_text(json.dumps(combined, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 2 if overall_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
