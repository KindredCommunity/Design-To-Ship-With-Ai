#!/usr/bin/env python3
"""tools/sdde_motion_gate.py

Validate `ui/motion.json` as a declared motion policy.

Why this exists:
- Motion is part of "polish", but it can harm (vestibular issues, distraction) if unmanaged.
- SDDE demands an explicit policy, including prefers-reduced-motion discipline.

This gate is stack-neutral. It does not render animations.

Usage:
  python3 tools/sdde_motion_gate.py --motion ui/motion.json --report dist/motion_report.json --allow-unreviewed

Exit codes:
- 0: pass
- 2: fail
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise ValueError(f"Failed to parse JSON at {path}: {e}") from e


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--motion", required=True, help="Path to ui/motion.json")
    parser.add_argument("--report", required=True, help="Write JSON report to this path")
    parser.add_argument("--allow-unreviewed", action="store_true", help="Do not fail if review.reviewed is false (emit warnings instead)")
    args = parser.parse_args(argv)

    motion_path = Path(args.motion)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    errors: List[str] = []
    warnings: List[str] = []
    facts: Dict[str, Any] = {}

    try:
        motion = load_json(motion_path)
    except FileNotFoundError:
        errors.append(f"Missing motion file: {motion_path}")
        motion = None
    except Exception as e:
        errors.append(str(e))
        motion = None

    if isinstance(motion, dict):
        if motion.get("schema") != "sdde.ui_motion.v1":
            errors.append("ui/motion.json schema must be 'sdde.ui_motion.v1'")

        d = motion.get("durations_ms")
        if not isinstance(d, dict):
            errors.append("ui.durations_ms must be an object")
        else:
            for k in ("fast", "normal", "slow"):
                v = d.get(k)
                if not isinstance(v, int) or v <= 0:
                    errors.append(f"ui.durations_ms.{k} must be a positive integer (milliseconds)")
            facts["durations_ms"] = d

        prm = motion.get("prefers_reduced_motion")
        if not isinstance(prm, dict):
            errors.append("ui.prefers_reduced_motion must be an object")
        else:
            required = prm.get("required")
            if required is not True:
                errors.append("ui.prefers_reduced_motion.required must be true")
            policy = prm.get("policy")
            if not isinstance(policy, str) or not policy.strip():
                errors.append("ui.prefers_reduced_motion.policy must be a non-empty string")

        review = motion.get("review")
        reviewed = None
        if isinstance(review, dict):
            reviewed = review.get("reviewed")
        if reviewed is not True:
            msg = "ui.motion.review.reviewed is not true; treat this motion policy as provisional"
            if args.allow_unreviewed:
                warnings.append(msg)
            else:
                errors.append(msg + " (pass --allow-unreviewed to treat as provisional)")

    status = "pass" if not errors else "fail"
    report = {
        "gate": "sdde_motion_gate.v1",
        "checked_at_utc": utc_now_iso(),
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "facts": facts,
    }
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if status == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
