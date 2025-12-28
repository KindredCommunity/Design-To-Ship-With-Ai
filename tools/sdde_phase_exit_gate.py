#!/usr/bin/env python3
"""
tools/sdde_phase_exit_gate.py

Phase exit gate: validates that a release (or a local run) has produced the minimum
evidence reports for each phase, per docs/phase_exit_checklist.json.

Key principle:
- A phase is "exited" only when its required gate reports exist and meet expectations.

Optional requirements:
- If a requirement has `optional: true`, the gate will treat it as satisfied when:
  - the report file is missing, OR
  - the report exists and has `status: "skipped"`
  unless `--strict` is provided (then optional is treated as required).

Stdlib-only.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class ReqResult:
    phase_id: str
    requirement_id: str
    gate_id: str
    report: str
    optional: bool
    status: str  # pass|fail|skipped|error
    message: str
    expect: Dict[str, Any]


def _now_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _read_json(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def _get_nested(obj: Any, dotted: str) -> Tuple[bool, Any]:
    """Fetch nested field by dotted path (e.g. 'a.b.c')."""
    cur = obj
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def _expect_matches(report: Any, expect: Dict[str, Any]) -> Tuple[bool, str]:
    for k, v in expect.items():
        ok, got = _get_nested(report, k)
        if not ok:
            return False, f"missing field {k!r}"
        if got != v:
            return False, f"expected {k}={v!r} but got {got!r}"
    return True, ""


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="sdde_phase_exit_gate.py")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--checklist", default="docs/phase_exit_checklist.json", help="Checklist JSON path")
    ap.add_argument("--dist", default="dist", help="Reports directory (default: dist)")
    ap.add_argument("--out", default=None, help="Output report path (default: <dist>/phase_exit_report.json)")
    ap.add_argument("--strict", action="store_true", help="Treat optional requirements as required (release mode).")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    checklist_path = (root / args.checklist).resolve()
    dist_dir = (root / args.dist).resolve()
    dist_dir.mkdir(parents=True, exist_ok=True)

    out_path = Path(args.out).resolve() if args.out else (dist_dir / "phase_exit_report.json")

    results: List[ReqResult] = []
    errors: List[str] = []

    if not checklist_path.exists():
        errors.append(f"missing checklist: {checklist_path.relative_to(root)}")
    else:
        try:
            checklist = _read_json(checklist_path)
        except Exception as e:
            errors.append(f"failed to parse checklist JSON: {e}")
            checklist = None

        if checklist is not None:
            phases = checklist.get("phases")
            if not isinstance(phases, list) or not phases:
                errors.append("checklist.phases must be a non-empty list")
            else:
                for ph in phases:
                    if not isinstance(ph, dict):
                        errors.append("phase entry must be an object")
                        continue
                    phase_id = str(ph.get("id", "")).strip()
                    if not phase_id:
                        errors.append("phase.id missing/invalid")
                        continue
                    reqs = ph.get("requirements")
                    if not isinstance(reqs, list) or not reqs:
                        errors.append(f"phase {phase_id!r} has no requirements")
                        continue

                    for req in reqs:
                        if not isinstance(req, dict):
                            results.append(ReqResult(
                                phase_id=phase_id,
                                requirement_id="(invalid)",
                                gate_id="(invalid)",
                                report="(invalid)",
                                optional=False,
                                status="error",
                                message="requirement entry must be an object",
                                expect={},
                          ))
                            continue

                        rid = str(req.get("id", "")).strip() or "(missing)"
                        gid = str(req.get("gate_id", "")).strip() or "(missing)"
                        report_rel = str(req.get("report", "")).strip()
                        optional = bool(req.get("optional", False))
                        expect = req.get("expect", {})
                        if not isinstance(expect, dict):
                            expect = {}

                        if not report_rel:
                            results.append(ReqResult(
                                phase_id=phase_id,
                                requirement_id=rid,
                                gate_id=gid,
                                report="",
                                optional=optional,
                                status="error",
                                message="requirement.report missing/invalid",
                                expect=expect,
                          ))
                            continue

                        report_path = (root / report_rel).resolve() if not Path(report_rel).is_absolute() else Path(report_rel).resolve()

                        # Missing report
                        if not report_path.exists():
                            if optional and not args.strict:
                                results.append(ReqResult(
                                    phase_id=phase_id,
                                    requirement_id=rid,
                                    gate_id=gid,
                                    report=report_rel,
                                    optional=optional,
                                    status="skipped",
                                    message="optional report missing (treated as satisfied)",
                                    expect=expect,
                              ))
                            else:
                                results.append(ReqResult(
                                    phase_id=phase_id,
                                    requirement_id=rid,
                                    gate_id=gid,
                                    report=report_rel,
                                    optional=optional,
                                    status="fail",
                                    message="report missing",
                                    expect=expect,
                              ))
                            continue

                        # Report exists → parse
                        try:
                            rep = _read_json(report_path)
                        except Exception as e:
                            results.append(ReqResult(
                                phase_id=phase_id,
                                requirement_id=rid,
                                gate_id=gid,
                                report=report_rel,
                                optional=optional,
                                status="error",
                                message=f"failed to parse report JSON: {e}",
                                expect=expect,
                          ))
                            continue

                        # Optional skip semantics
                        if optional and not args.strict:
                            ok_status, got_status = _get_nested(rep, "status")
                            if ok_status and got_status == "skipped":
                                results.append(ReqResult(
                                    phase_id=phase_id,
                                    requirement_id=rid,
                                    gate_id=gid,
                                    report=report_rel,
                                    optional=optional,
                                    status="skipped",
                                    message="optional requirement skipped (treated as satisfied)",
                                    expect=expect,
                              ))
                                continue

                        ok, msg = _expect_matches(rep, expect)
                        results.append(ReqResult(
                            phase_id=phase_id,
                            requirement_id=rid,
                            gate_id=gid,
                            report=report_rel,
                            optional=optional,
                            status="pass" if ok else "fail",
                            message="ok" if ok else msg,
                            expect=expect,
                      ))

    any_fail = any(r.status in {"fail", "error"} for r in results) or bool(errors)
    report = {
        "schema_version": "sdde.phase_exit_report.v2",
        "captured_at_utc": _now_utc(),
        "root": str(root).replace("\\", "/"),
        "checklist": str(checklist_path).replace("\\", "/"),
        "dist": str(dist_dir).replace("\\", "/"),
        "strict": bool(args.strict),
        "ok": (not any_fail),
        "errors": errors,
        "results": [
            {
                "phase_id": r.phase_id,
                "requirement_id": r.requirement_id,
                "gate_id": r.gate_id,
                "report": r.report,
                "optional": r.optional,
                "status": r.status,
                "message": r.message,
                "expect": r.expect,
            }
            for r in results
        ],
    }

    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if report["ok"]:
        print(f"OK: phase exit satisfied -> {out_path}")
        return 0

    print(f"FAIL: phase exit not satisfied -> {out_path}")
    for e in errors:
        print(f"- error: {e}")
    for r in report["results"]:
        if r["status"] in ("fail", "error"):
            print(f"- {r['phase_id']}:{r['requirement_id']} {r['status']}: {r['message']} ({r['report']})")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
