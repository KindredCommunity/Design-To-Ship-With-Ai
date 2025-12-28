#!/usr/bin/env python3
"""tools/sdde_states_gate.py

Validate `ui/states.json` as a declared UI state model.

Why this exists:
- A beginner (and many seniors) can forget states: loading, empty, error, focus, disabled.
- SDDE demands the state model be declared and reviewable.

This gate is stack-neutral. It does not check your UI implementation.

Usage:
  python3 tools/sdde_states_gate.py --states ui/states.json --report dist/ui_states_report.json --allow-unreviewed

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
    parser.add_argument("--states", required=True, help="Path to ui/states.json")
    parser.add_argument("--report", required=True, help="Write JSON report to this path")
    parser.add_argument("--allow-unreviewed", action="store_true", help="Reserved for future (ui/states currently has no review block)")
    args = parser.parse_args(argv)

    states_path = Path(args.states)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    errors: List[str] = []
    warnings: List[str] = []
    facts: Dict[str, Any] = {}

    try:
        states = load_json(states_path)
    except FileNotFoundError:
        errors.append(f"Missing states file: {states_path}")
        states = None
    except Exception as e:
        errors.append(str(e))
        states = None

    if isinstance(states, dict):
        if states.get("schema") != "sdde.ui_states.v1":
            errors.append("ui/states.json schema must be 'sdde.ui_states.v1'")

        req = states.get("required_global_states")
        if not isinstance(req, list) or not all(is_nonempty_str(x) for x in req):
            errors.append("ui.required_global_states must be a list of non-empty strings")
        else:
            # Minimum expectation: focus/error/loading exist.
            for must in ("focus", "error", "loading", "disabled"):
                if must not in req:
                    errors.append(f"ui.required_global_states must include '{must}'")
            facts["required_global_states_count"] = len(req)

        rec = states.get("recommended_states")
        if rec is not None and (not isinstance(rec, list) or not all(is_nonempty_str(x) for x in rec)):
            warnings.append("ui.recommended_states should be a list of non-empty strings")

    status = "pass" if not errors else "fail"
    report = {
        "gate": "sdde_states_gate.v1",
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
