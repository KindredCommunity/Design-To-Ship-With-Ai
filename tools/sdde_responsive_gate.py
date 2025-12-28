#!/usr/bin/env python3
"""tools/sdde_responsive_gate.py

Validate `ui/responsive.json` as a declared responsive strategy.

Why this exists:
- "Responsive" is where many good mockups die when real content arrives.
- SDDE demands the responsive strategy be explicit and reviewable.

This gate is stack-neutral. It does not test your layout. It checks the policy exists.

Usage:
  python3 tools/sdde_responsive_gate.py --responsive ui/responsive.json --report dist/responsive_report.json --allow-unreviewed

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
    parser.add_argument("--responsive", required=True, help="Path to ui/responsive.json")
    parser.add_argument("--report", required=True, help="Write JSON report to this path")
    parser.add_argument("--allow-unreviewed", action="store_true", help="Do not fail if review.reviewed is false (emit warnings instead)")
    args = parser.parse_args(argv)

    resp_path = Path(args.responsive)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    errors: List[str] = []
    warnings: List[str] = []
    facts: Dict[str, Any] = {}

    try:
        resp = load_json(resp_path)
    except FileNotFoundError:
        errors.append(f"Missing responsive file: {resp_path}")
        resp = None
    except Exception as e:
        errors.append(str(e))
        resp = None

    if isinstance(resp, dict):
        if resp.get("schema") != "sdde.ui_responsive.v1":
            errors.append("ui/responsive.json schema must be 'sdde.ui_responsive.v1'")

        bps = resp.get("breakpoints_px")
        if not isinstance(bps, list) or len(bps) < 2 or not all(isinstance(x, int) for x in bps):
            errors.append("ui.breakpoints_px must be a list of at least 2 integers")
        else:
            if sorted(bps) != bps:
                errors.append("ui.breakpoints_px must be sorted ascending")
            facts["breakpoints_px"] = bps

        tmin = resp.get("touch_target_min_px")
        if not isinstance(tmin, int) or tmin < 24:
            warnings.append("ui.touch_target_min_px should be an int (recommended >= 44)")
        else:
            facts["touch_target_min_px"] = tmin

        ty = resp.get("typography")
        if not isinstance(ty, dict):
            warnings.append("ui.typography missing")
        else:
            mb = ty.get("min_body_font_px")
            if not isinstance(mb, int) or mb < 12:
                warnings.append("ui.typography.min_body_font_px should be an int (recommended >= 16)")
            ml = ty.get("max_line_length_chars")
            if ml is not None and (not isinstance(ml, int) or ml < 45 or ml > 120):
                warnings.append("ui.typography.max_line_length_chars should be an int between 45 and 120")

        rules = resp.get("layout_rules")
        if not isinstance(rules, list) or len(rules) == 0 or not all(isinstance(x, str) and x.strip() for x in rules):
            warnings.append("ui.layout_rules should be a non-empty list of strings")

        review = resp.get("review")
        reviewed = None
        if isinstance(review, dict):
            reviewed = review.get("reviewed")
        if reviewed is not True:
            msg = "ui.review.reviewed is not true; treat this responsive strategy as provisional"
            if args.allow_unreviewed:
                warnings.append(msg)
            else:
                errors.append(msg + " (pass --allow-unreviewed to treat as provisional)")

    status = "pass" if not errors else "fail"
    report = {
        "gate": "sdde_responsive_gate.v1",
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
