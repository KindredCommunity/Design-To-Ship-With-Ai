#!/usr/bin/env python3
"""tools/sdde_a11y_gate.py

Validate `a11y/requirements.json` as an explicit, reviewable accessibility baseline.

This is stack-neutral: it does not test your DOM. It ensures that:
- targets are explicit (WCAG version + level)
- non-negotiables are stated
- ARIA/APG policy exists (and can be referenced by other gates)
- manual review obligations are listed and review discipline is present

Usage:
  python3 tools/sdde_a11y_gate.py --requirements a11y/requirements.json --report dist/a11y_report.json --allow-unreviewed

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


def is_nonempty_str(x: Any) -> bool:
    return isinstance(x, str) and x.strip() != ""


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--requirements", required=True, help="Path to a11y/requirements.json")
    parser.add_argument("--report", required=True, help="Write JSON report to this path")
    parser.add_argument("--allow-unreviewed", action="store_true", help="Do not fail if review.reviewed is false (emit warnings instead)")
    args = parser.parse_args(argv)

    req_path = Path(args.requirements)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    errors: List[str] = []
    warnings: List[str] = []
    facts: Dict[str, Any] = {}

    try:
        req = load_json(req_path)
    except FileNotFoundError:
        errors.append(f"Missing requirements file: {req_path}")
        req = None
    except Exception as e:
        errors.append(str(e))
        req = None

    if isinstance(req, dict):
        if req.get("schema") != "sdde.a11y_requirements.v1":
            errors.append("a11y/requirements.json schema must be 'sdde.a11y_requirements.v1'")

        targets = req.get("targets")
        if not isinstance(targets, dict):
            errors.append("a11y.targets must be an object")
            targets = {}

        wcag_version = targets.get("wcag_version")
        level = targets.get("conformance_level")

        if wcag_version not in {"2.0", "2.1", "2.2"}:
            errors.append("a11y.targets.wcag_version must be one of: '2.0', '2.1', '2.2'")
        if level not in {"A", "AA", "AAA"}:
            errors.append("a11y.targets.conformance_level must be one of: 'A', 'AA', 'AAA'")

        non_neg = req.get("non_negotiables")
        if not isinstance(non_neg, list) or not all(is_nonempty_str(x) for x in non_neg):
            errors.append("a11y.non_negotiables must be a list of non-empty strings")
        else:
            facts["non_negotiables_count"] = len(non_neg)

        apg_policy = req.get("aria_apg_policy")
        if not isinstance(apg_policy, dict):
            warnings.append("a11y.aria_apg_policy missing; interactive component pattern discipline cannot be enforced")
        else:
            rapg = apg_policy.get("requires_apg_pattern_for_interactive_components")
            if rapg is not True:
                warnings.append("a11y.aria_apg_policy.requires_apg_pattern_for_interactive_components is not true")
            facts["requires_apg_patterns"] = bool(rapg)

        manual = req.get("manual_reviews_required")
        if not isinstance(manual, list) or not all(is_nonempty_str(x) for x in manual):
            warnings.append("a11y.manual_reviews_required should be a list of non-empty strings")
        else:
            facts["manual_reviews_required_count"] = len(manual)

        review = req.get("review")
        reviewed = None
        if isinstance(review, dict):
            reviewed = review.get("reviewed")
        if reviewed is not True:
            msg = "a11y.review.reviewed is not true; treat this baseline as provisional"
            if args.allow_unreviewed:
                warnings.append(msg)
            else:
                errors.append(msg + " (pass --allow-unreviewed to treat as provisional)")

        facts["wcag_version"] = wcag_version
        facts["conformance_level"] = level

    status = "pass" if not errors else "fail"
    report = {
        "gate": "sdde_a11y_gate.v1",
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
