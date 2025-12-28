#!/usr/bin/env python3
"""tools/sdde_schema_lock_gate.py

Gate: schema lock validation for core intent/contract artefacts.

Stdlib-only.

Validates (minimal JSON Schema subset):
- blueprint/intake.json against blueprint/intake.schema.json
- contracts/stack.plan.json against contracts/stack.plan.schema.json

Outputs a JSON report to <out-dir>/schema_lock_report.json.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


CHECKS: List[Tuple[str, str]] = [
    ("blueprint/intake.json", "blueprint/intake.schema.json"),
    ("contracts/stack.plan.json", "contracts/stack.plan.schema.json"),
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _type_name(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int) and not isinstance(v, bool):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def _match_type(expected: str, value: Any) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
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

    # enum
    if "enum" in schema and value not in schema.get("enum", []):
        errors.append(f"{path}: expected one of {schema.get('enum')} got {value!r}")
        return

    # type
    expected_type = schema.get("type")
    if isinstance(expected_type, str):
        if not _match_type(expected_type, value):
            errors.append(f"{path}: expected type {expected_type} got {_type_name(value)}")
            return

    # string constraints
    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            errors.append(f"{path}: minLength {schema['minLength']} violated")
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            errors.append(f"{path}: maxLength {schema['maxLength']} violated")
        if "pattern" in schema:
            try:
                if re.search(schema["pattern"], value) is None:
                    errors.append(f"{path}: pattern {schema['pattern']!r} not matched")
            except re.error:
                errors.append(f"{path}: invalid regex pattern in schema")

    # numeric constraints
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: minimum {schema['minimum']} violated")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: maximum {schema['maximum']} violated")

    # array
    if isinstance(value, list):
        if schema.get("uniqueItems") is True:
            seen: set = set()
            for idx, item in enumerate(value):
                key = json.dumps(item, sort_keys=True, ensure_ascii=False)
                if key in seen:
                    errors.append(f"{path}[{idx}]: duplicate item (uniqueItems=true)")
                    break
                seen.add(key)
        items_schema = schema.get("items")
        if isinstance(items_schema, dict):
            for idx, item in enumerate(value):
                _validate(items_schema, item, f"{path}[{idx}]", errors)

    # object
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        required = schema.get("required") or []
        if isinstance(required, list):
            for k in required:
                if isinstance(k, str) and k not in value:
                    errors.append(f"{path}: missing required property {k!r}")
        addl = schema.get("additionalProperties", True)
        if addl is False:
            for k in value.keys():
                if k not in props:
                    errors.append(f"{path}: additional property not allowed: {k!r}")
        # validate known properties
        for k, s in props.items():
            if k in value and isinstance(s, dict):
                _validate(s, value[k], f"{path}.{k}" if path else k, errors)


@dataclass
class GateReport:
    ok: bool
    status: str
    errors: List[str]
    warnings: List[str]
    checked: List[Dict[str, Any]]
    captured_at_utc: str


def run(root: Path, out_dir: Path, strict: bool) -> GateReport:
    errors: List[str] = []
    warnings: List[str] = []
    checked: List[Dict[str, Any]] = []

    for inst_rel, schema_rel in CHECKS:
        inst_path = root / inst_rel
        schema_path = root / schema_rel

        row: Dict[str, Any] = {
            "instance": inst_rel,
            "schema": schema_rel,
            "instance_exists": inst_path.exists(),
            "schema_exists": schema_path.exists(),
            "errors": [],
        }

        if not schema_path.exists():
            msg = f"missing schema file: {schema_rel}"
            (errors if strict else warnings).append(msg)
            checked.append(row)
            continue
        if not inst_path.exists():
            msg = f"missing instance file: {inst_rel}"
            (errors if strict else warnings).append(msg)
            checked.append(row)
            continue

        try:
            schema_obj = _read_json(schema_path)
            inst_obj = _read_json(inst_path)
        except Exception as e:
            errors.append(f"failed to parse JSON ({inst_rel} or {schema_rel}): {e}")
            checked.append(row)
            continue

        if not isinstance(schema_obj, dict):
            errors.append(f"schema is not an object: {schema_rel}")
            checked.append(row)
            continue

        local_errors: List[str] = []
        _validate(schema_obj, inst_obj, path=inst_rel, errors=local_errors)
        row["errors"] = local_errors
        if local_errors:
            errors.extend(local_errors)

        checked.append(row)

    ok = not errors
    status = "pass" if ok else "fail"
    report = GateReport(
        ok=ok,
        status=status,
        errors=errors,
        warnings=warnings,
        checked=checked,
        captured_at_utc=_utc_now(),
    )
    _write_json(out_dir / "schema_lock_report.json", asdict(report))
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate schema-locked artefacts.")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--out-dir", default="dist", help="Output directory (default: dist)")
    ap.add_argument("--strict", action="store_true", help="Treat missing files as errors.")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    out_dir = (root / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    report = run(root=root, out_dir=out_dir, strict=bool(args.strict))
    return 0 if report.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
