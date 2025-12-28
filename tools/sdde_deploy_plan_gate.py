#!/usr/bin/env python3
"""tools/sdde_deploy_plan_gate.py

Gate: validate the deploy plan contract.

What this gate protects:
- Beginners shouldn't silently drift into "deployment later" with no plan recorded.
- If deployment is marked as "now", the plan must be coherent with the user's targets.
- The kernel stays stack-neutral: we record intent (triage + surface + provider class), not
  a provider-specific implementation.

Stdlib-only.

Inputs:
- contracts/deploy.plan.json
- contracts/deploy.plan.schema.json
- blueprint/targets.json (for primary surface alignment)

Outputs:
- dist/deploy_plan_report.json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


CANONICAL_SURFACES = ("web", "mobile", "desktop", "cli", "api", "dapp")

# Provider choices are presented as optional Kits in the book.
# This list is intentionally short and starter-friendly.
PROVIDERS_BY_SURFACE: Dict[str, List[str]] = {
    "web": ["vercel", "netlify", "cloudflare_pages", "github_pages", "self_hosted"],
    "api": ["render", "fly_io", "railway", "self_hosted"],
    # For mobile/desktop/cli/dapp, the kernel records intent; the actual packaging/shipping
    # is handled by Kits. We keep a conservative default here.
    "mobile": ["self_hosted"],
    "desktop": ["self_hosted"],
    "cli": ["self_hosted"],
    "dapp": ["self_hosted"],
}


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    path: str


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _read_json(path: Path) -> Any:
    return json.loads(_read_text(path))


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _type_name(v: Any) -> str:
    return type(v).__name__


def _match_type(expected: str, value: Any) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return (isinstance(value, int) and not isinstance(value, bool))
    if expected == "number":
        return (isinstance(value, (int, float)) and not isinstance(value, bool))
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def _validate(schema: Dict[str, Any], value: Any, path: str, errors: List[str]) -> None:
    # const
    if "const" in schema and value != schema.get("const"):
        errors.append(f"{path}: expected const {schema.get('const')!r} got {value!r}")
        return

    # type
    if "type" in schema:
        expected = schema.get("type")
        if isinstance(expected, str):
            expected = [expected]
        if isinstance(expected, list) and expected:
            if not any(_match_type(t, value) for t in expected):
                errors.append(f"{path}: expected type {expected} got {_type_name(value)}")
                return

    # enum
    if "enum" in schema:
        if value not in schema.get("enum", []):
            errors.append(f"{path}: value {value!r} not in enum")
            return

    # object properties
    if isinstance(value, dict):
        if schema.get("additionalProperties") is False:
            allowed = set((schema.get("properties") or {}).keys())
            for k in value.keys():
                if k not in allowed:
                    errors.append(f"{path}: unexpected property {k!r}")
        props = schema.get("properties") or {}
        for k, subschema in props.items():
            if k in value:
                _validate(subschema, value[k], path + "/" + k, errors)
        req = schema.get("required") or []
        for k in req:
            if k not in value:
                errors.append(f"{path}: missing required property {k!r}")

    # array items
    if isinstance(value, list) and "items" in schema:
        subschema = schema.get("items") or {}
        for i, item in enumerate(value):
            _validate(subschema, item, f"{path}/{i}", errors)

    # allOf with minimal if/then support
    for clause in schema.get("allOf", []) or []:
        if not isinstance(clause, dict):
            continue
        _if = clause.get("if")
        _then = clause.get("then")
        if isinstance(_if, dict) and isinstance(_then, dict):
            # Very small condition evaluator: only supports const on properties + required
            cond_ok = True
            if isinstance(value, dict):
                req = _if.get("required") or []
                for k in req:
                    if k not in value:
                        cond_ok = False
                props = (_if.get("properties") or {})
                for k, s in props.items():
                    if "const" in s:
                        if k not in value or value.get(k) != s.get("const"):
                            cond_ok = False
            else:
                cond_ok = False
            if cond_ok:
                _validate(_then, value, path, errors)


def _load_targets_primary_surface(root: Path, targets_path: str, issues: List[Issue]) -> Optional[str]:
    tp = root / targets_path
    if not tp.exists():
        issues.append(Issue("MISSING_TARGETS", f"missing targets file: {targets_path}", str(tp)))
        return None
    try:
        obj = _read_json(tp)
    except Exception as e:
        issues.append(Issue("TARGETS_READ", f"failed to read targets: {e}", str(tp)))
        return None
    ps = obj.get("primary_surface")
    if ps not in CANONICAL_SURFACES:
        issues.append(Issue("TARGETS_PRIMARY", f"invalid primary_surface: {ps!r}", str(tp) + "#/primary_surface"))
        return None
    return ps


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="sdde_deploy_plan_gate.py")
    ap.add_argument("--root", default=".", help="repo root (default: .)")
    ap.add_argument("--deploy-plan", default="contracts/deploy.plan.json", help="deploy plan path")
    ap.add_argument("--schema", default="contracts/deploy.plan.schema.json", help="schema path")
    ap.add_argument("--targets", default="blueprint/targets.json", help="targets path")
    ap.add_argument("--out-dir", default="dist", help="output directory")
    ns = ap.parse_args(argv)

    root = Path(ns.root).resolve()
    out_dir = (root / ns.out_dir).resolve()
    out_path = out_dir / "deploy_plan_report.json"

    issues: List[Issue] = []
    warnings: List[Issue] = []

    plan_path = root / ns.deploy_plan
    schema_path = root / ns.schema

    plan: Dict[str, Any] = {}
    schema: Dict[str, Any] = {}

    if not schema_path.exists():
        issues.append(Issue("MISSING_SCHEMA", f"missing schema: {ns.schema}", str(schema_path)))
    else:
        try:
            schema = _read_json(schema_path)
        except Exception as e:
            issues.append(Issue("SCHEMA_READ", f"failed to read schema: {e}", str(schema_path)))

    if not plan_path.exists():
        issues.append(Issue("MISSING_PLAN", f"missing deploy plan: {ns.deploy_plan}", str(plan_path)))
    else:
        try:
            obj = _read_json(plan_path)
            if isinstance(obj, dict):
                plan = obj
            else:
                issues.append(Issue("PLAN_NOT_OBJECT", "deploy plan must be a JSON object", str(plan_path)))
        except Exception as e:
            issues.append(Issue("PLAN_READ", f"failed to read deploy plan: {e}", str(plan_path)))

    schema_errors: List[str] = []
    if schema and plan:
        _validate(schema, plan, str(plan_path), schema_errors)
        for e in schema_errors:
            issues.append(Issue("SCHEMA_VALIDATION", e, str(plan_path)))

    triage = plan.get("triage")
    if triage not in ("now", "later", "not_needed"):
        # If schema validation already failed, keep this as a helpful extra.
        warnings.append(Issue("TRIAGE", f"unexpected triage: {triage!r}", str(plan_path) + "#/triage"))

    primary_surface = _load_targets_primary_surface(root, ns.targets, issues)

    if triage == "now":
        surface = plan.get("surface")
        if surface not in CANONICAL_SURFACES:
            issues.append(Issue("SURFACE", f"invalid surface: {surface!r}", str(plan_path) + "#/surface"))
        else:
            if primary_surface is not None and surface != primary_surface:
                issues.append(
                    Issue(
                        "SURFACE_MISMATCH",
                        f"deploy surface {surface!r} must match targets.primary_surface {primary_surface!r} in beginner mode",
                        str(plan_path) + "#/surface",
                    )
                )

            deployment = plan.get("deployment")
            if not isinstance(deployment, dict):
                issues.append(Issue("DEPLOYMENT", "deployment object required when triage=now", str(plan_path) + "#/deployment"))
            else:
                provider = deployment.get("provider")
                allowed = PROVIDERS_BY_SURFACE.get(surface or "", [])
                if provider not in allowed:
                    issues.append(
                        Issue(
                            "PROVIDER",
                            f"provider {provider!r} not allowed for surface {surface!r} (allowed: {allowed})",
                            str(plan_path) + "#/deployment/provider",
                        )
                    )
    else:
        # If not deploying now, we still record that a plan exists.
        if plan.get("deployment") is not None:
            warnings.append(Issue("DEPLOYMENT_IGNORED", "deployment is ignored unless triage=now", str(plan_path) + "#/deployment"))

    ok = (len(issues) == 0)

    report = {
        "schema": "sdde.deploy_plan_report.v1",
        "captured_at_utc": _utc_now(),
        "ok": ok,
        "issues": [asdict(i) for i in issues],
        "warnings": [asdict(w) for w in warnings],
        "inputs": {
            "deploy_plan": ns.deploy_plan,
            "schema": ns.schema,
            "targets": ns.targets,
        },
    }

    _write_json(out_path, report)
    if not ok:
        print(f"[deploy_plan_gate] FAIL: {len(issues)} issues (report: {out_path})")
        return 2
    print(f"[deploy_plan_gate] OK (report: {out_path})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
