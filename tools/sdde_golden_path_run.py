#!/usr/bin/env python3
"""tools/sdde_golden_path_run.py

Golden Path run: a deterministic, stdlib-only end-to-end proof run that a committed beginner
can execute after cloning the repo.

This runner:
- runs the Day-0 workflow (workflows/day0.json) via tools/sdde_workflow_run.py
- optionally builds the stdlib HTML book (tools/book_build.py) if a manuscript is available
- runs tools/sdde_golden_path_gate.py and emits a gate report
- writes dist/golden_path_report.json (what ran, outputs, pass/fail)

Stdlib-only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Step:
    id: str
    argv: List[str]
    cwd: str


def _now_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _run(step: Step) -> Tuple[int, str]:
    p = subprocess.run(step.argv, cwd=step.cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = p.stdout if p.stdout is not None else ""
    tail = out[-4000:] if len(out) > 4000 else out
    return int(p.returncode), tail


def _find_book(repo: Path) -> Optional[Path]:
    # Prefer a root-level Markdown manuscript that looks like the main book.
    candidates = sorted(repo.glob("design_to_ship_with_ai__v*.md"))
    if candidates:
        return candidates[-1]
    # Fallback: any top-level .md with the title line.
    for p in sorted(repo.glob("*.md")):
        try:
            head = p.read_text(encoding="utf-8")[:2000]
        except Exception:
            continue
        if "# **Design to Ship with AI**" in head:
            return p
    return None


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Golden Path run (stdlib-only).")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--out-dir", default="dist", help="Output directory (default: dist)")
    ap.add_argument("--skip-html", action="store_true", help="Skip the HTML build step.")
    ap.add_argument("--report", default=None, help="Report path (default: <out-dir>/golden_path_report.json)")
    args = ap.parse_args(argv)

    repo = Path(args.repo).resolve()
    out_dir = (repo / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    report_path = Path(args.report).resolve() if args.report else (out_dir / "golden_path_report.json")

    py = sys.executable
    tools = repo / "tools"

    steps: List[Dict[str, Any]] = []
    ok = True

    # Step 1: run the Day-0 workflow (verification stream) as durable evidence
    day0_run_report = out_dir / f"run_day0_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    wf_run = Step(
        id="workflow_run_day0",
        argv=[
            py,
            str(tools / "sdde_workflow_run.py"),
            "--root",
            str(repo),
            "--workflow",
            "workflows/day0.json",
            "--out",
            str(day0_run_report),
        ],
        cwd=str(repo),
    )
    rc1, tail1 = _run(wf_run)
    steps.append({"id": wf_run.id, "argv": wf_run.argv, "cwd": wf_run.cwd, "exit_code": rc1, "tail": tail1, "run_report": str(day0_run_report).replace("\\", "/")})
    if rc1 != 0:
        ok = False

    # Step 2: stdlib HTML build (optional)
    book_path = _find_book(repo)
    if args.skip_html:
        steps.append({"id": "book_build", "skipped": True, "reason": "--skip-html provided"})
    else:
        if book_path is None:
            steps.append({"id": "book_build", "skipped": True, "reason": "book file not found"})
        else:
            build = Step(
                id="book_build",
                argv=[
                    py,
                    str(tools / "book_build.py"),
                    "--in",
                    str(book_path),
                    "--out-dir",
                    str(out_dir),
                    "--title",
                    "Design to Ship with AI",
                    "--check-fences",
                ],
                cwd=str(repo),
            )
            rc2, tail2 = _run(build)
            steps.append({"id": build.id, "argv": build.argv, "cwd": build.cwd, "exit_code": rc2, "tail": tail2, "book": str(book_path).replace("\\", "/")})
            if rc2 != 0:
                ok = False

    # Step 3: gate the run
    gate = Step(
        id="golden_path_gate",
        argv=[
            py,
            str(tools / "sdde_golden_path_gate.py"),
            "--root",
            str(repo),
            "--dist",
            str(out_dir),
            "--report",
            str(report_path),
            "--out",
            str(out_dir / "golden_path_gate_report.json"),
            "--strict",
        ],
        cwd=str(repo),
    )
    rc3, tail3 = _run(gate)
    steps.append({"id": gate.id, "argv": gate.argv, "cwd": gate.cwd, "exit_code": rc3, "tail": tail3})
    if rc3 != 0:
        ok = False

    report = {
        "schema_version": "sdde.golden_path_report.v1",
        "captured_at_utc": _now_utc(),
        "repo": str(repo).replace("\\", "/"),
        "out_dir": str(out_dir).replace("\\", "/"),
        "ok": ok,
        "day0_workflow_run_report": str(day0_run_report).replace("\\", "/"),
        "steps": steps,
        "outputs_expected": [
            "dist/verify_report.json",
            "dist/contracts_manifest_report.json",
            "dist/repo_atlas_report.json",
            "dist/interop_rules_report.json",
            "dist/workflow_report.json",
            "dist/tradeoffs_report.json",
            "dist/design_plane_report.json",
            "dist/experience_plane_report.json",
            "dist/golden_path_gate_report.json",
        ],
        "outputs_optional": [
            "dist/index.html",
            "dist/toc.json",
            "dist/build.json",
        ],
    }

    report_path.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")

    if ok:
        print(f"PASS: golden path ok -> {report_path}")
        return 0
    print(f"FAIL: golden path failed -> {report_path}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
