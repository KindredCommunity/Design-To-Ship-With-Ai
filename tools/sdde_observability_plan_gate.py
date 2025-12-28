#!/usr/bin/env python3
"""tools/sdde_observability_plan_gate.py

Gate: validate the observability plan contract.

Why:
- Observability decisions are easy to postpone forever; SDDE makes the choice explicit.
- Beginners should be protected from surprise cost and complexity: "later" is valid, but it is recorded.
- When observability is "now", the plan must specify a provider/stack from an allowed starter set.

Stdlib-only.

Inputs:
- contracts/observability.plan.json
- contracts/observability.plan.schema.json

Outputs:
- dist/observability_plan_report.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    path: str


ERROR_PROVIDERS = ("sentry", "rollbar", "bugsnag", "honeycomb", "self_hosted")
TELEMETRY_STACKS = ("opentelemetry", "self_hosted")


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
    if "const" in schema and value != schema.get("const"):
        errors.append(f"{path}: expected const {schema.get('const')!r} got {value!r}")
        return
    if "type" in schema:
        expected = schema.get("type")
        if isinstance(expected, str):
            expected = [expected]
        if isinstance(expected, list) and expected:
            if not any(_match_type(t, value) for t in expected):
                errors.append(f"{path}: expected type {expected} got {_type_name(value)}")
                return
    if "enum" in schema:
        if value not in schema.get("enum", []):
            errors.append(f"{path}: value {value!r} not in enum")
            return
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
    if isinstance(value, list) and "items" in schema:
        subschema = schema.get("items") or {}
        for i, item in enumerate(value):
            _validate(subschema, item, f"{path}/{i}", errors)
    for clause in schema.get("allOf", []) or []:
        if not isinstance(clause, dict):
            continue
        _if = clause.get("if")
        _then = clause.get("then")
        if isinstance(_if, dict) and isinstance(_then, dict):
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


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="sdde_observability_plan_gate.py")
    ap.add_argument("--root", default=".", help="repo root (default: .)")
    ap.add_argument("--plan", default="contracts/observability.plan.json", help="observability plan path")
    ap.add_argument("--schema", default="contracts/observability.plan.schema.json", help="schema path")
    ap.add_argument("--out-dir", default="dist", help="output directory")
    ns = ap.parse_args(argv)

    root = Path(ns.root).resolve()
    out_dir = (root / ns.out_dir).resolve()
    out_path = out_dir / "observability_plan_report.json"

    issues: List[Issue] = []
    warnings: List[Issue] = []

    plan_path = root / ns.plan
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
        issues.append(Issue("MISSING_PLAN", f"missing plan: {ns.plan}", str(plan_path)))
    else:
        try:
            obj = _read_json(plan_path)
            if isinstance(obj, dict):
                plan = obj
            else:
                issues.append(Issue("PLAN_NOT_OBJECT", "plan must be a JSON object", str(plan_path)))
        except Exception as e:
            issues.append(Issue("PLAN_READ", f"failed to read plan: {e}", str(plan_path)))

    schema_errors: List[str] = []
    if schema and plan:
        _validate(schema, plan, str(plan_path), schema_errors)
        for e in schema_errors:
            issues.append(Issue("SCHEMA_VALIDATION", e, str(plan_path)))

    et = plan.get("error_tracking")
    tel = plan.get("telemetry")

    if et == "now":
        prov = plan.get("error_tracking_provider")
        if prov not in ERROR_PROVIDERS:
            issues.append(Issue("ERROR_PROVIDER", f"invalid error_tracking_provider: {prov!r}", str(plan_path) + "#/error_tracking_provider"))
    elif et in ("later", "not_needed"):
        if plan.get("error_tracking_provider") is not None:
            warnings.append(Issue("ERROR_PROVIDER_IGNORED", "error_tracking_provider ignored unless error_tracking=now", str(plan_path) + "#/error_tracking_provider"))

    if tel == "now":
        stack = plan.get("telemetry_stack")
        if stack not in TELEMETRY_STACKS:
            issues.append(Issue("TELEMETRY_STACK", f"invalid telemetry_stack: {stack!r}", str(plan_path) + "#/telemetry_stack"))
    elif tel in ("later", "not_needed"):
        if plan.get("telemetry_stack") is not None:
            warnings.append(Issue("TELEMETRY_STACK_IGNORED", "telemetry_stack ignored unless telemetry=now", str(plan_path) + "#/telemetry_stack"))

    ok = (len(issues) == 0)

    report = {
        "schema": "sdde.observability_plan_report.v1",
        "captured_at_utc": _utc_now(),
        "ok": ok,
        "issues": [asdict(i) for i in issues],
        "warnings": [asdict(w) for w in warnings],
        "inputs": {
            "plan": ns.plan,
            "schema": ns.schema,
        },
    }

    _write_json(out_path, report)
    if not ok:
        print(f"[observability_plan_gate] FAIL: {len(issues)} issues (report: {out_path})")
        return 2
    print(f"[observability_plan_gate] OK (report: {out_path})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
