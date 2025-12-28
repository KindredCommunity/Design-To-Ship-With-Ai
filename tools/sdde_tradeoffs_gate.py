#!/usr/bin/env python3
"""
SDDE Tradeoffs Gate — validate the Tradeoff Vector profile (psychometrics-resolved).

This gate is intentionally stdlib-only.

Purpose:
- Keep "tradeoffs" deterministic, auditable, and usable by Kits/pattern selection.
- Allow beginners to play (quick mode) without forcing a full interview.
- Require certainty thresholds for serious shipping (power/pinnacle).

Inputs:
- blueprint/intake.json (to read dials.rigor_preset)
- contracts/tradeoffs.policy.json (thresholds + canonical vector IDs)
- blueprint/tradeoffs.resolved.json (optional in quick; required in power/pinnacle)

Outputs:
- dist/tradeoffs_report.json (machine-readable verdict)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple


CANONICAL_RESOLVED_SCHEMA = "sdde.tradeoffs.resolved.v1"
CANONICAL_POLICY_SCHEMA = "sdde.tradeoffs.policy.v1"
REPORT_SCHEMA = "sdde.tradeoffs_report.v1"


def _read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _fail(report: Dict[str, Any], msg: str) -> Tuple[int, Dict[str, Any]]:
    report.setdefault("errors", []).append(msg)
    report["ok"] = False
    report["status"] = "fail"
    return 1, report


def _is_score(v: Any) -> bool:
    if not isinstance(v, int):
        return False
    if v == 0:
        return False
    if v < -5 or v > 5:
        return False
    return True


def _in_0_1(x: Any) -> bool:
    if not isinstance(x, (int, float)):
        return False
    return 0.0 <= float(x) <= 1.0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate SDDE Tradeoff Vectors profile (resolved).")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--intake", default="blueprint/intake.json", help="Path to intake.json")
    ap.add_argument("--policy", default="contracts/tradeoffs.policy.json", help="Path to tradeoffs policy JSON")
    ap.add_argument("--resolved", default="blueprint/tradeoffs.resolved.json", help="Path to resolved tradeoffs JSON")
    ap.add_argument("--out-dir", default="dist", help="Directory to write reports into")
    ap.add_argument("--report", default="", help="Optional explicit report path (overrides --out-dir)")
    ns = ap.parse_args(argv)

    root = Path(ns.root)
    policy_path = root / ns.policy
    intake_path = root / ns.intake
    resolved_path = root / ns.resolved
    out_dir = root / ns.out_dir

    report_path = Path(ns.report) if ns.report else (out_dir / "tradeoffs_report.json")

    report: Dict[str, Any] = {
        "schema_version": REPORT_SCHEMA,
        "root": str(root).replace("\\", "/"),
        "policy_path": str(policy_path).replace("\\", "/"),
        "intake_path": str(intake_path).replace("\\", "/"),
        "resolved_path": str(resolved_path).replace("\\", "/"),
        "preset": "quick",
        "require_resolved": False,
        "resolved_present": resolved_path.exists(),
        "ok": True,
        "status": "pass",
        "vectors": [],
        "warnings": [],
        "errors": [],
    }

    if not policy_path.exists():
        code, report = _fail(report, f"policy not found: {policy_path}")
        _write_json(report_path, report)
        return code

    try:
        policy = _read_json(policy_path)
    except Exception as e:
        code, report = _fail(report, f"failed to parse policy: {policy_path}: {e}")
        _write_json(report_path, report)
        return code

    if policy.get("schema") != CANONICAL_POLICY_SCHEMA:
        report["warnings"].append(
            f"unexpected policy schema: expected {CANONICAL_POLICY_SCHEMA}, got {policy.get('schema')!r}"
        )

    vectors = policy.get("vectors")
    if not isinstance(vectors, list) or not vectors:
        code, report = _fail(report, "policy.vectors missing or not a non-empty list")
        _write_json(report_path, report)
        return code

    canonical_ids: List[str] = []
    for i, v in enumerate(vectors):
        if not isinstance(v, dict):
            code, report = _fail(report, f"policy.vectors[{i}] must be an object")
            _write_json(report_path, report)
            return code
        vid = v.get("id")
        if not isinstance(vid, str) or not vid:
            code, report = _fail(report, f"policy.vectors[{i}].id must be a non-empty string")
            _write_json(report_path, report)
            return code
        canonical_ids.append(vid)

    presets = policy.get("presets", {})
    if not isinstance(presets, dict):
        code, report = _fail(report, "policy.presets must be an object")
        _write_json(report_path, report)
        return code

    preset_name = "quick"
    if intake_path.exists():
        try:
            intake = _read_json(intake_path)
            preset_name = (
                intake.get("dials", {}).get("rigor_preset")
                or intake.get("rigor_preset")
                or "quick"
            )
        except Exception as e:
            report["warnings"].append(f"failed to parse intake (defaulting preset to quick): {e}")
            preset_name = "quick"
    else:
        report["warnings"].append("intake not found; defaulting preset to quick")

    if not isinstance(preset_name, str) or not preset_name:
        preset_name = "quick"

    preset = presets.get(preset_name) or presets.get("quick") or {}
    if not isinstance(preset, dict):
        preset = {}

    require_resolved = bool(preset.get("require_resolved", False))
    min_samples = int(preset.get("min_samples", 0) or 0)
    threshold = float(preset.get("certainty_threshold", 0.0) or 0.0)

    report["preset"] = preset_name
    report["require_resolved"] = require_resolved
    report["min_samples"] = min_samples
    report["certainty_threshold"] = threshold

    if not resolved_path.exists():
        if require_resolved:
            code, report = _fail(report, f"resolved profile required by preset '{preset_name}', but not found: {resolved_path}")
            _write_json(report_path, report)
            return code

        # Quick path: allow play without resolved profile.
        report["status"] = "pass"
        report["ok"] = True
        report["warnings"].append("resolved tradeoffs profile not present; proceeding in assumed/experimental posture")
        _write_json(report_path, report)
        return 0

    # Validate resolved profile
    try:
        resolved = _read_json(resolved_path)
    except Exception as e:
        code, report = _fail(report, f"failed to parse resolved profile: {resolved_path}: {e}")
        _write_json(report_path, report)
        return code

    if resolved.get("schema") != CANONICAL_RESOLVED_SCHEMA:
        report["warnings"].append(
            f"unexpected resolved schema: expected {CANONICAL_RESOLVED_SCHEMA}, got {resolved.get('schema')!r}"
        )

    rows = resolved.get("vectors")
    if not isinstance(rows, list):
        code, report = _fail(report, "resolved.vectors must be an array")
        _write_json(report_path, report)
        return code

    by_id: Dict[str, Dict[str, Any]] = {}
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            code, report = _fail(report, f"resolved.vectors[{i}] must be an object")
            _write_json(report_path, report)
            return code
        vid = row.get("id")
        if not isinstance(vid, str) or not vid:
            code, report = _fail(report, f"resolved.vectors[{i}].id must be a non-empty string")
            _write_json(report_path, report)
            return code
        if vid in by_id:
            code, report = _fail(report, f"duplicate vector id in resolved profile: {vid}")
            _write_json(report_path, report)
            return code
        by_id[vid] = row

    ok = True
    for vid in canonical_ids:
        row = by_id.get(vid)
        if row is None:
            ok = False
            report["vectors"].append(
                {"id": vid, "ok": False, "errors": [f"missing vector '{vid}' in resolved profile"]}
            )
            continue

        row_errors: List[str] = []
        score = row.get("score")
        p_plus = row.get("p_plus")
        certainty = row.get("certainty")
        samples = row.get("samples")

        if not _is_score(score):
            row_errors.append(f"score must be an integer in {{-5..-1, +1..+5}} (no 0); got {score!r}")
        if not _in_0_1(p_plus):
            row_errors.append(f"p_plus must be in [0,1]; got {p_plus!r}")
        if not _in_0_1(certainty):
            row_errors.append(f"certainty must be in [0,1]; got {certainty!r}")
        if not isinstance(samples, int) or samples < 1:
            row_errors.append(f"samples must be an integer >= 1; got {samples!r}")

        if require_resolved:
            if isinstance(samples, int) and samples < min_samples:
                row_errors.append(f"samples {samples} below min_samples {min_samples} for preset '{preset_name}'")
            if isinstance(certainty, (int, float)) and float(certainty) < threshold:
                row_errors.append(f"certainty {float(certainty):.3f} below threshold {threshold:.3f} for preset '{preset_name}'")

        row_ok = len(row_errors) == 0
        if not row_ok:
            ok = False

        report["vectors"].append(
            {
                "id": vid,
                "ok": row_ok,
                "score": score,
                "p_plus": p_plus,
                "certainty": certainty,
                "samples": samples,
                "errors": row_errors,
            }
        )

    report["ok"] = ok
    report["status"] = "pass" if ok else "fail"

    _write_json(report_path, report)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
