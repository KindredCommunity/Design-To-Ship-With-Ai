#!/usr/bin/env python3
"""tools/sdde_ai_connection_gate.py

Gate: AI connection contract validity + secret hygiene.

Why this exists
- Day-0 should be runnable without AI (offline mode).
- When AI is enabled, beginners must not be pushed into manual config fragility.
- Secrets must never be written into contracts, reports, or committed surfaces.

This gate validates:
- contracts/ai.connection.json conforms to contracts/ai.connection.schema.json (minimal schema subset)
- cross-field invariants (offline implies provider=none, no_cap implies budget_cap=null, etc.)
- selected storage method is usable (env/.env/.sdde store) without leaking secrets
- .gitignore protects common secret files

Stdlib-only.
"""

from __future__ import annotations

import argparse
import json
import sys
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


AI_CONTRACT = "contracts/ai.connection.json"
AI_SCHEMA = "contracts/ai.connection.schema.json"
SECRETS_FILE = ".sdde/secrets.json"
GITIGNORE_FILE = ".gitignore"


def _utc_now_iso() -> str:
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
    elif isinstance(expected_type, list):
        ok = any(_match_type(t, value) for t in expected_type if isinstance(t, str))
        if not ok:
            errors.append(f"{path}: expected type in {expected_type} got {_type_name(value)}")
            return

    # string constraints
    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            errors.append(f"{path}: minLength {schema['minLength']} violated")
            return
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            errors.append(f"{path}: maxLength {schema['maxLength']} violated")
            return
        if "pattern" in schema:
            try:
                if re.search(schema["pattern"], value) is None:
                    errors.append(f"{path}: pattern {schema['pattern']!r} violated")
                    return
            except re.error:
                # ignore invalid patterns in schema
                pass

    # numeric constraints
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: minimum {schema['minimum']} violated")
            return
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: maximum {schema['maximum']} violated")
            return

    # object
    if isinstance(value, dict):
        props = schema.get("properties", {})
        required = schema.get("required", [])
        additional = schema.get("additionalProperties", True)

        for req in required:
            if req not in value:
                errors.append(f"{path}: missing required property {req!r}")
                return

        if additional is False:
            for k in value.keys():
                if k not in props:
                    errors.append(f"{path}: unexpected property {k!r}")
                    return

        for k, subschema in props.items():
            if k in value and isinstance(subschema, dict):
                _validate(subschema, value[k], f"{path}.{k}", errors)

    # array
    if isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, dict):
            for i, it in enumerate(value):
                _validate(items, it, f"{path}[{i}]", errors)
        if schema.get("uniqueItems") is True:
            seen = set()
            for it in value:
                try:
                    s = json.dumps(it, sort_keys=True)
                except Exception:
                    s = str(it)
                if s in seen:
                    errors.append(f"{path}: uniqueItems violated")
                    return
                seen.add(s)


def _key_name_for_provider(provider: str) -> Optional[str]:
    if provider in ("openai", "openai_compatible", "azure_openai"):
        return "OPENAI_API_KEY"
    if provider == "anthropic":
        return "ANTHROPIC_API_KEY"
    if provider == "google":
        return "GOOGLE_API_KEY"
    return None


def _has_env_key(key_name: str) -> bool:
    v = (os.environ.get(key_name) or "").strip()
    return bool(v)


def _dotenv_has_key(dotenv_path: Path, key_name: str) -> bool:
    if not dotenv_path.exists():
        return False
    for ln in dotenv_path.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith(key_name + "="):
            return True
    return False


def _sdde_store_has_key(secrets_path: Path, key_name: str) -> bool:
    if not secrets_path.exists():
        return False
    try:
        obj = _read_json(secrets_path)
    except Exception:
        return False
    secrets = obj.get("secrets")
    if not isinstance(secrets, dict):
        return False
    v = (secrets.get(key_name) or "").strip()
    return bool(v)


def _gitignore_protects(root: Path) -> Tuple[bool, List[str]]:
    path = root / GITIGNORE_FILE
    if not path.exists():
        return False, ["missing .gitignore"]
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    missing: List[str] = []
    for needed in [".env", ".sdde/secrets.json", "dist/"]:
        if needed not in lines:
            missing.append(f"missing gitignore entry: {needed}")
    return len(missing) == 0, missing


def run_gate(root: Path, out_dir: Path, strict: bool) -> int:
    errors: List[str] = []
    warnings: List[str] = []
    checked: List[str] = []

    contract_path = root / AI_CONTRACT
    schema_path = root / AI_SCHEMA

    if not schema_path.exists():
        errors.append(f"missing schema: {AI_SCHEMA}")
    if not contract_path.exists():
        errors.append(f"missing contract: {AI_CONTRACT}")

    contract: Dict[str, Any] = {}
    schema: Dict[str, Any] = {}

    if not errors:
        try:
            schema = _read_json(schema_path)
            contract = _read_json(contract_path)
        except Exception as e:
            errors.append(f"failed to parse JSON: {e}")

    if not errors:
        _validate(schema, contract, "ai", errors)
        checked.append("schema_validate")

    # Cross-field invariants
    if not errors:
        mode = contract.get("mode")
        provider = contract.get("provider")
        storage = contract.get("storage")
        spend_profile = contract.get("spend_profile")
        budget_cap = contract.get("budget_cap_gbp")
        base_url = contract.get("base_url")

        if mode == "offline":
            if provider != "none":
                errors.append("offline mode requires provider=none")
            checked.append("offline_provider_invariant")

        if spend_profile == "no_cap":
            if budget_cap is not None:
                errors.append("spend_profile=no_cap requires budget_cap_gbp=null")
            checked.append("no_cap_budget_invariant")
        else:
            if not isinstance(budget_cap, int) or budget_cap < 1:
                errors.append("spend_profile != no_cap requires budget_cap_gbp as positive integer")
            checked.append("budget_positive_invariant")

        if provider == "openai_compatible":
            if not isinstance(base_url, str) or not base_url.strip():
                errors.append("provider=openai_compatible requires non-empty base_url")
            checked.append("base_url_required_for_openai_compatible")
        else:
            checked.append("base_url_optional_for_provider")

        # Secret availability (redacted)
        key_name = _key_name_for_provider(provider) if isinstance(provider, str) else None
        if mode in ("hosted", "local") and key_name:
            ok = True
            if storage == "env_only":
                ok = _has_env_key(key_name)
            elif storage == "dotenv":
                ok = _dotenv_has_key(root / ".env", key_name)
            elif storage == "sdde_store":
                ok = _sdde_store_has_key(root / SECRETS_FILE, key_name)
            elif storage == "secret_manager":
                ok = True  # Kernel can validate presence only at runtime in the integrating Kit.
                warnings.append("secret_manager selected: runtime validation is delegated to your deployment Kit")
            else:
                ok = False

            if not ok:
                msg = f"missing key for provider ({key_name}) under storage={storage}"
                (errors if strict else warnings).append(msg)
            checked.append("secret_presence_check")

    # gitignore hygiene
    ok_gitignore, gi_issues = _gitignore_protects(root)
    if not ok_gitignore:
        (errors if strict else warnings).extend(gi_issues)
    checked.append("gitignore_hygiene")

    verdict = "PASS"
    if errors:
        verdict = "FAIL"
    elif warnings:
        verdict = "WARN"

    report = {
        "schema": "sdde.ai_connection_report.v1",
        "captured_at_utc": _utc_now_iso(),
        "verdict": verdict,
        "errors": errors,
        "warnings": warnings,
        "checked": checked,
        "contract_redacted": {
            "mode": contract.get("mode"),
            "provider": contract.get("provider"),
            "storage": contract.get("storage"),
            "spend_profile": contract.get("spend_profile"),
            "budget_cap_gbp": contract.get("budget_cap_gbp"),
            "speed_policy": contract.get("speed_policy"),
            "base_url": contract.get("base_url"),
            "key_fingerprint": contract.get("key_fingerprint"),
            "last_tested_at_utc": contract.get("last_tested_at_utc"),
        },
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "ai_connection_report.json"
    _write_json(out_path, report)
    print(f"[ai_connection_gate] verdict={verdict} report={out_path.as_posix()}")

    return 0 if verdict in ("PASS", "WARN") else 1


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".", help="Repo root")
    ap.add_argument("--out-dir", default="dist", help="Report output directory")
    ap.add_argument("--strict", action="store_true", help="Fail instead of warn for missing secrets / hygiene issues")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    out_dir = (root / args.out_dir).resolve()
    return run_gate(root=root, out_dir=out_dir, strict=bool(args.strict))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
