#!/usr/bin/env python3
"""tools/sdde_layout_gate.py

Validate `design/layout_inventory.json` as a diffable, reviewable source of truth
for:
- screens/surfaces (routes + purpose)
- the component inventory
- the declared state requirements per component
- accessibility pattern discipline for interactive components

This gate is intentionally stack-neutral:
it does NOT inspect HTML/CSS/JS. It enforces that the *contracts* exist and are coherent.

Usage:
  python3 tools/sdde_layout_gate.py \
    --layout design/layout_inventory.json \
    --states ui/states.json \
    --a11y a11y/requirements.json \
    --report dist/layout_report.json \
    --allow-unreviewed

Exit codes:
- 0: pass
- 2: fail
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except Exception as e:
        raise ValueError(f"Failed to parse JSON at {path}: {e}") from e


def is_nonempty_str(x: Any) -> bool:
    return isinstance(x, str) and x.strip() != ""


@dataclass(frozen=True)
class Finding:
    kind: str  # "error" | "warning"
    message: str


def validate_layout(layout: Dict[str, Any], states: Optional[Dict[str, Any]], a11y: Optional[Dict[str, Any]]) -> Tuple[List[Finding], Dict[str, Any]]:
    findings: List[Finding] = []

    if layout.get("schema") != "sdde.layout_inventory.v1":
        findings.append(Finding("error", "layout_inventory.schema must be 'sdde.layout_inventory.v1'"))

    palettes = layout.get("palettes")
    if not isinstance(palettes, list) or not all(is_nonempty_str(p) for p in palettes):
        findings.append(Finding("error", "layout_inventory.palettes must be a list of non-empty strings"))

    surfaces = layout.get("surfaces")
    if not isinstance(surfaces, list) or len(surfaces) == 0:
        findings.append(Finding("error", "layout_inventory.surfaces must be a non-empty list"))

    components = layout.get("components")
    if not isinstance(components, list) or len(components) == 0:
        findings.append(Finding("error", "layout_inventory.components must be a non-empty list"))

    # States catalog (optional but recommended).
    allowed_states: Set[str] = set()
    if states:
        req = states.get("required_global_states")
        if isinstance(req, list):
            allowed_states.update(s for s in req if is_nonempty_str(s))
    if not allowed_states:
        findings.append(Finding("warning", "ui/states.json not provided or invalid; state names cannot be validated"))

    # A11y policy (optional).
    requires_apg = None
    if a11y:
        apg_policy = a11y.get("aria_apg_policy")
        if isinstance(apg_policy, dict):
            requires_apg = apg_policy.get("requires_apg_pattern_for_interactive_components")

    surface_ids: Set[str] = set()
    component_ids: Set[str] = set()

    # Index components.
    component_by_id: Dict[str, Dict[str, Any]] = {}
    if isinstance(components, list):
        for c in components:
            if not isinstance(c, dict):
                findings.append(Finding("error", "Each entry in layout_inventory.components must be an object"))
                continue
            cid = c.get("id")
            if not is_nonempty_str(cid):
                findings.append(Finding("error", "Each component must have a non-empty string id"))
                continue
            if cid in component_ids:
                findings.append(Finding("error", f"Duplicate component id: {cid}"))
                continue
            component_ids.add(cid)
            component_by_id[cid] = c

            kind = c.get("kind")
            if not is_nonempty_str(kind):
                findings.append(Finding("error", f"Component {cid} must have a non-empty kind"))

            interactive = c.get("interactive")
            if not isinstance(interactive, bool):
                findings.append(Finding("error", f"Component {cid} interactive must be boolean"))

            apg_pattern = c.get("apg_pattern")
            if interactive is True:
                if requires_apg is True and not is_nonempty_str(apg_pattern):
                    findings.append(Finding("error", f"Interactive component {cid} must declare apg_pattern (ARIA APG pattern URL)"))
                elif apg_pattern is not None and apg_pattern != "" and not is_nonempty_str(apg_pattern):
                    findings.append(Finding("error", f"Component {cid} apg_pattern must be a string URL or null"))

            required_states = c.get("required_states")
            if not isinstance(required_states, list) or len(required_states) == 0:
                findings.append(Finding("warning", f"Component {cid} required_states should be a non-empty list"))
            else:
                for st in required_states:
                    if not is_nonempty_str(st):
                        findings.append(Finding("error", f"Component {cid} has an invalid state name (must be non-empty string)"))
                    if allowed_states and st not in allowed_states:
                        findings.append(Finding("error", f"Component {cid} declares unknown state '{st}' (not in ui/states.json required_global_states)"))

    # Validate surfaces and their component references.
    if isinstance(surfaces, list):
        for s in surfaces:
            if not isinstance(s, dict):
                findings.append(Finding("error", "Each entry in layout_inventory.surfaces must be an object"))
                continue
            sid = s.get("id")
            if not is_nonempty_str(sid):
                findings.append(Finding("error", "Each surface must have a non-empty string id"))
                continue
            if sid in surface_ids:
                findings.append(Finding("error", f"Duplicate surface id: {sid}"))
                continue
            surface_ids.add(sid)

            stype = s.get("type")
            if stype not in {"page", "dialog", "sheet", "drawer", "wizard", "email", "modal"}:
                findings.append(Finding("warning", f"Surface {sid} has an unusual type '{stype}' (allowed: page/dialog/sheet/drawer/wizard/email/modal)"))

            routes = s.get("routes")
            if not isinstance(routes, list) or not all(is_nonempty_str(r) for r in routes):
                findings.append(Finding("error", f"Surface {sid} routes must be a list of non-empty strings"))

            comps = s.get("components")
            if not isinstance(comps, list) or not all(is_nonempty_str(c) for c in comps):
                findings.append(Finding("error", f"Surface {sid} components must be a list of component ids (non-empty strings)"))
            else:
                for cid in comps:
                    if cid not in component_ids:
                        findings.append(Finding("error", f"Surface {sid} references unknown component id '{cid}'"))

    # Review discipline.
    review = layout.get("review")
    reviewed = None
    if isinstance(review, dict):
        reviewed = review.get("reviewed")
    if reviewed is not True:
        findings.append(Finding("warning", "layout_inventory.review.reviewed is not true; treat this inventory as provisional"))

    facts = {
        "surface_count": len(surface_ids),
        "component_count": len(component_ids),
        "palettes_count": len(palettes) if isinstance(palettes, list) else 0,
        "requires_apg_patterns": requires_apg,
        "states_catalog_present": bool(allowed_states),
    }
    return findings, facts


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--layout", required=True, help="Path to design/layout_inventory.json")
    parser.add_argument("--states", default="", help="Path to ui/states.json (optional but recommended)")
    parser.add_argument("--a11y", default="", help="Path to a11y/requirements.json (optional)")
    parser.add_argument("--report", required=True, help="Write JSON report to this path")
    parser.add_argument("--allow-unreviewed", action="store_true", help="Do not fail if review.reviewed is false (emit warnings instead)")

    args = parser.parse_args(argv)
    layout_path = Path(args.layout)
    states_path = Path(args.states) if args.states else None
    a11y_path = Path(args.a11y) if args.a11y else None
    report_path = Path(args.report)

    report_path.parent.mkdir(parents=True, exist_ok=True)

    errors: List[str] = []
    warnings: List[str] = []

    try:
        layout = load_json(layout_path)
    except FileNotFoundError:
        errors.append(f"Missing layout file: {layout_path}")
        layout = None
    except Exception as e:
        errors.append(str(e))
        layout = None

    states = None
    if states_path:
        try:
            states = load_json(states_path)
        except FileNotFoundError:
            warnings.append(f"Optional states file not found: {states_path}")
        except Exception as e:
            warnings.append(str(e))

    a11y = None
    if a11y_path:
        try:
            a11y = load_json(a11y_path)
        except FileNotFoundError:
            warnings.append(f"Optional a11y requirements file not found: {a11y_path}")
        except Exception as e:
            warnings.append(str(e))

    facts: Dict[str, Any] = {}
    if isinstance(layout, dict):
        findings, facts = validate_layout(layout, states, a11y)
        for f in findings:
            if f.kind == "error":
                errors.append(f.message)
            else:
                warnings.append(f.message)
        # Upgrade warning to error if not allowed.
        reviewed = None
        review = layout.get("review")
        if isinstance(review, dict):
            reviewed = review.get("reviewed")
        if reviewed is not True and not args.allow_unreviewed:
            errors.append("layout_inventory.review.reviewed is not true (pass --allow-unreviewed to treat as provisional)")

    status = "pass" if not errors else "fail"
    report = {
        "gate": "sdde_layout_gate.v1",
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
