#!/usr/bin/env python3
"""tools/sdde_reference_gate.py

Reference Board gate for SDDE OS (stdlib-only).

Validates `design/references.json` (schema: sdde.design_references.v1) and enforces:

- Inspiration-only posture (no copying assets)
- Declared license confidence when policy requires it
- A constrained vocabulary for aspects and confidence levels
- Machine-readable reporting for audits

Exit codes:
- 0: pass
- 2: gate failed (validation errors)
- 3: IO/parse error
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


ALLOWED_KINDS: Set[str] = {"url", "image", "file", "doc"}
ALLOWED_USAGE: Set[str] = {"inspiration_only"}
ALLOWED_COPY_ASSETS: Set[str] = {"forbidden"}
ALLOWED_LICENSE_CONFIDENCE: Set[str] = {"unknown", "likely", "confirmed"}

# Keep this intentionally small. Extend via Kits if you want richer taxonomies.
ALLOWED_ASPECTS: Set[str] = {
    "accessibility",
    "components",
    "content_design",
    "forms",
    "information_architecture",
    "layout",
    "motion",
    "navigation",
    "typography",
    "visual_style",
    "copy_tone",
    "design_system_structure",
    "component_hierarchy",
}


@dataclass
class GateReport:
    schema: str
    ok: bool
    errors: List[str]
    warnings: List[str]
    counts: Dict[str, int]


def _load_json(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def _write_report(p: Path, report: GateReport) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "schema": report.schema,
        "ok": report.ok,
        "errors": report.errors,
        "warnings": report.warnings,
        "counts": report.counts,
    }
    p.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _is_http_url(s: str) -> bool:
    return s.startswith("https://") or s.startswith("http://")


def _is_safe_rel_path(s: str) -> bool:
    if s.startswith("/") or s.startswith("\\"):
        return False
    # reject windows drive paths and traversal
    if ":" in s.split("/", 1)[0]:
        return False
    parts = s.replace("\\", "/").split("/")
    if any(part in ("..", "") for part in parts):
        return False
    return True


def _validate_policy(obj: Dict[str, Any], *, errors: List[str], warnings: List[str]) -> Dict[str, Any]:
    pol = obj.get("policy")
    if not isinstance(pol, dict):
        errors.append("missing or invalid policy object")
        return {}

    copy_assets = pol.get("copy_assets")
    if copy_assets not in ALLOWED_COPY_ASSETS:
        errors.append(f"policy.copy_assets must be one of {sorted(ALLOWED_COPY_ASSETS)}; got {copy_assets!r}")

    usage = pol.get("usage")
    if usage not in ALLOWED_USAGE:
        errors.append(f"policy.usage must be one of {sorted(ALLOWED_USAGE)}; got {usage!r}")

    lcr = pol.get("license_confidence_required")
    if not isinstance(lcr, bool):
        errors.append("policy.license_confidence_required must be boolean")

    # Extra keys are allowed; we just enforce the safety-critical ones.
    return pol


def _validate_ref_item(
    item: Dict[str, Any],
    *,
    require_license_confidence: bool,
    allow_unknown_license: bool,
    errors: List[str],
    warnings: List[str],
    ids: Set[str],
) -> None:
    rid = item.get("id")
    if not isinstance(rid, str) or not rid.strip():
        errors.append("reference item missing non-empty 'id'")
        return
    if rid in ids:
        errors.append(f"duplicate reference id: {rid}")
        return
    ids.add(rid)

    kind = item.get("kind")
    if kind not in ALLOWED_KINDS:
        errors.append(f"{rid}: kind must be one of {sorted(ALLOWED_KINDS)}; got {kind!r}")

    usage = item.get("usage")
    if usage not in ALLOWED_USAGE:
        errors.append(f"{rid}: usage must be 'inspiration_only'; got {usage!r}")

    src = item.get("source")
    if not isinstance(src, str) or not src.strip():
        errors.append(f"{rid}: missing non-empty source")
    else:
        if kind == "url":
            if not _is_http_url(src):
                errors.append(f"{rid}: url source must start with http(s)://; got {src!r}")
        else:
            if not _is_safe_rel_path(src):
                errors.append(f"{rid}: non-url source must be a safe relative path; got {src!r}")

    aspects = item.get("aspects")
    if not isinstance(aspects, list) or not aspects:
        errors.append(f"{rid}: aspects must be a non-empty list")
    else:
        for a in aspects:
            if a not in ALLOWED_ASPECTS:
                errors.append(f"{rid}: unknown aspect: {a!r} (extend in a Kit if needed)")

    tags = item.get("tags")
    if tags is not None:
        if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
            errors.append(f"{rid}: tags must be a list of strings if present")

    rating = item.get("rating_1_to_5")
    if not isinstance(rating, int) or not (1 <= rating <= 5):
        errors.append(f"{rid}: rating_1_to_5 must be integer 1..5")

    lc = item.get("license_confidence")
    if lc not in ALLOWED_LICENSE_CONFIDENCE:
        errors.append(
            f"{rid}: license_confidence must be one of {sorted(ALLOWED_LICENSE_CONFIDENCE)}; got {lc!r}"
      )
    else:
        if require_license_confidence and lc == "unknown":
            msg = f"{rid}: license_confidence is 'unknown' but policy requires confidence"
            if allow_unknown_license:
                warnings.append(msg + " (allowed by flag)")
            else:
                errors.append(msg)


def validate_references(
    obj: Dict[str, Any],
    *,
    allow_unknown_license: bool,
) -> Tuple[bool, List[str], List[str], Dict[str, int]]:
    errors: List[str] = []
    warnings: List[str] = []
    counts: Dict[str, int] = {"references": 0}

    schema = obj.get("schema")
    if schema != "sdde.design_references.v1":
        errors.append("schema must be sdde.design_references.v1")

    pol = _validate_policy(obj, errors=errors, warnings=warnings)
    require_license_confidence = bool(pol.get("license_confidence_required", False))

    refs = obj.get("references")
    if not isinstance(refs, list):
        errors.append("references must be a list")
        refs = []

    ids: Set[str] = set()
    for item in refs:
        if not isinstance(item, dict):
            errors.append("references list contains a non-object item")
            continue
        counts["references"] += 1
        _validate_ref_item(
            item,
            require_license_confidence=require_license_confidence,
            allow_unknown_license=allow_unknown_license,
            errors=errors,
            warnings=warnings,
            ids=ids,
      )

    ok = len(errors) == 0
    return ok, errors, warnings, counts


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Gate: validate design/references.json (Reference Board).")
    ap.add_argument("--in", dest="inp", required=True, help="Path to design/references.json")
    ap.add_argument("--report", required=True, help="Path to write JSON report")
    ap.add_argument(
        "--allow-unknown-license",
        action="store_true",
        help="Allow license_confidence='unknown' even when policy requires confidence (records a warning).",
  )
    args = ap.parse_args(argv)

    inp = Path(args.inp)
    report_path = Path(args.report)

    if not inp.is_file():
        sys.stderr.write(f"ERROR: input not found: {inp}\n")
        return 3

    try:
        obj = _load_json(inp)
    except Exception as e:
        sys.stderr.write(f"ERROR: failed to parse JSON: {inp}: {e}\n")
        return 3

    if not isinstance(obj, dict):
        sys.stderr.write("ERROR: top-level JSON must be an object\n")
        return 3

    ok, errors, warnings, counts = validate_references(obj, allow_unknown_license=bool(args.allow_unknown_license))
    rep = GateReport(schema="sdde.reference_gate_report.v1", ok=ok, errors=errors, warnings=warnings, counts=counts)
    _write_report(report_path, rep)

    if ok:
        print(f"PASS: reference board ok ({counts.get('references', 0)} references)")
        return 0

    for e in errors[:50]:
        sys.stderr.write(f"FAIL: {e}\n")
    if len(errors) > 50:
        sys.stderr.write(f"FAIL: (+{len(errors) - 50} more)\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
