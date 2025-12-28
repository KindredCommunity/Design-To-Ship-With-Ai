#!/usr/bin/env python3
"""
tools/sdde_targets_gate.py

Targets gate: validates `blueprint/targets.json` which captures the user's
intended surfaces (web/mobile/desktop/cli/api/dapp) and the platform targets
per surface.

Why this exists:

- Many beginner failures are implicit targets: you accidentally design for
  a website when you meant a mobile app, or you promise "works everywhere"
  without realizing what that implies.
- SDDE makes targets explicit and gateable, without requiring a user to
  understand stacks.

This gate is intentionally stdlib-only and uses deterministic checks
(instead of a JSON Schema engine).

Report:
- dist/targets_report.json
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


SURFACES = ("web", "mobile", "desktop", "cli", "api", "dapp")

ALLOWED_PLATFORMS = {
    "web": ("browser",),
    "mobile": ("android", "ios"),
    "desktop": ("windows", "macos", "linux"),
    "cli": ("windows", "macos", "linux"),
    "api": ("linux", "windows", "macos"),
    "dapp": ("browser_wallet", "mobile_wallet"),
}

ALLOWED_REACH = ("single_target_first", "multi_target_now", "interoperable_everywhere")


@dataclass(frozen=True)
class Finding:
    level: str  # "error" | "warning"
    code: str
    message: str
    path: str


def _utc_now() -> str:
    return _dt.datetime.now(tz=_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _as_list(x: Any) -> Optional[List[Any]]:
    return x if isinstance(x, list) else None


def _as_dict(x: Any) -> Optional[Dict[str, Any]]:
    return x if isinstance(x, dict) else None


def _bucket_sets(platforms: Dict[str, Any]) -> Tuple[Optional[Set[str]], Optional[Set[str]], Optional[Set[str]]]:
    now = _as_list(platforms.get("now"))
    later = _as_list(platforms.get("later"))
    not_needed = _as_list(platforms.get("not_needed"))
    if now is None or later is None or not_needed is None:
        return None, None, None
    try:
        return set(map(str, now)), set(map(str, later)), set(map(str, not_needed))
    except Exception:
        return None, None, None


def _validate_surface(surface_obj: Dict[str, Any], seen: Set[str]) -> Tuple[Optional[str], List[Finding]]:
    findings: List[Finding] = []

    sid = surface_obj.get("id")
    if sid not in SURFACES:
        findings.append(Finding("error", "SURFACE_ID", "surface id must be one of the canonical surfaces", "/surfaces[].id"))
        return None, findings

    if sid in seen:
        findings.append(Finding("error", "DUP_SURFACE", f"surface '{sid}' appears more than once", "/surfaces"))
        return sid, findings
    seen.add(sid)

    status = surface_obj.get("status")
    if status not in ("now", "later", "not_needed"):
        findings.append(Finding("error", "SURFACE_STATUS", "surface status must be now|later|not_needed", f"/surfaces[{sid}].status"))

    platforms = _as_dict(surface_obj.get("platforms"))
    if platforms is None:
        findings.append(Finding("error", "PLATFORMS_OBJ", "platforms must be an object with {now,later,not_needed}", f"/surfaces[{sid}].platforms"))
        return sid, findings

    now_s, later_s, nn_s = _bucket_sets(platforms)
    if now_s is None or later_s is None or nn_s is None:
        findings.append(Finding("error", "PLATFORM_BUCKETS", "platform buckets must be arrays of strings: {now,later,not_needed}", f"/surfaces[{sid}].platforms"))
        return sid, findings

    allowed = set(ALLOWED_PLATFORMS[sid])

    # No duplicates across buckets
    if (now_s & later_s) or (now_s & nn_s) or (later_s & nn_s):
        findings.append(Finding("error", "PLATFORM_DUP", "a platform may not appear in more than one bucket", f"/surfaces[{sid}].platforms"))

    union = now_s | later_s | nn_s
    extra = union - allowed
    missing = allowed - union

    if extra:
        findings.append(Finding("error", "PLATFORM_UNKNOWN", f"unknown platforms for '{sid}': {sorted(extra)}", f"/surfaces[{sid}].platforms"))
    if missing:
        findings.append(Finding("error", "PLATFORM_MISSING", f"missing platforms for '{sid}': {sorted(missing)}", f"/surfaces[{sid}].platforms"))

    # Status-specific constraints
    if status == "now":
        if len(now_s) == 0:
            findings.append(Finding("error", "NOW_EMPTY", f"surface '{sid}' is now, but platforms.now is empty", f"/surfaces[{sid}].platforms.now"))
    if status == "later":
        if len(later_s) == 0:
            findings.append(Finding("error", "LATER_EMPTY", f"surface '{sid}' is later, but platforms.later is empty", f"/surfaces[{sid}].platforms.later"))
        if len(now_s) != 0:
            findings.append(Finding("error", "LATER_HAS_NOW", f"surface '{sid}' is later; platforms.now must be empty", f"/surfaces[{sid}].platforms.now"))
    if status == "not_needed":
        if len(now_s) != 0 or len(later_s) != 0:
            findings.append(Finding("error", "NN_NOT_EMPTY", f"surface '{sid}' is not_needed; now/later must be empty", f"/surfaces[{sid}].platforms"))
        if nn_s != allowed:
            findings.append(Finding("error", "NN_NOT_ALL", f"surface '{sid}' is not_needed; platforms.not_needed must include all allowed platforms", f"/surfaces[{sid}].platforms.not_needed"))

    return sid, findings


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".", help="repo root")
    ap.add_argument("--targets", default="blueprint/targets.json", help="path to targets json")
    ap.add_argument("--schema", default="blueprint/targets.schema.json", help="path to targets schema json (existence check)")
    ap.add_argument("--out-dir", default="dist", help="output directory for report")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    targets_path = (root / args.targets).resolve()
    schema_path = (root / args.schema).resolve()
    dist = (root / args.out_dir).resolve()
    report_path = dist / "targets_report.json"

    findings: List[Finding] = []

    if not schema_path.exists():
        findings.append(Finding("warning", "SCHEMA_MISSING", f"schema file not found: {schema_path.name}", "/"))

    if not targets_path.exists():
        findings.append(Finding("error", "TARGETS_MISSING", f"targets file not found: {targets_path.as_posix()}", "/"))
        report = {
            "schema_version": "sdde.targets_report.v1",
            "generated_at_utc": _utc_now(),
            "root": str(root).replace(os.sep, "/"),
            "targets_path": str(targets_path).replace(os.sep, "/"),
            "ok": False,
            "status": "fail",
            "errors": [asdict(x) for x in findings if x.level == "error"],
            "warnings": [asdict(x) for x in findings if x.level == "warning"],
        }
        _write_json(report_path, report)
        return 2

    try:
        obj = _read_json(targets_path)
    except Exception as e:
        findings.append(Finding("error", "TARGETS_PARSE", f"failed to parse targets JSON: {e}", "/"))
        report = {
            "schema_version": "sdde.targets_report.v1",
            "generated_at_utc": _utc_now(),
            "root": str(root).replace(os.sep, "/"),
            "targets_path": str(targets_path).replace(os.sep, "/"),
            "ok": False,
            "status": "fail",
            "errors": [asdict(x) for x in findings if x.level == "error"],
            "warnings": [asdict(x) for x in findings if x.level == "warning"],
        }
        _write_json(report_path, report)
        return 2

    if not isinstance(obj, dict):
        findings.append(Finding("error", "TARGETS_TYPE", "targets must be a JSON object", "/"))
        obj = {}

    if obj.get("schema") != "sdde.targets.v1":
        findings.append(Finding("error", "SCHEMA_ID", "targets.schema must be 'sdde.targets.v1'", "/schema"))

    primary = obj.get("primary_surface")
    if primary not in SURFACES:
        findings.append(Finding("error", "PRIMARY_SURFACE", "primary_surface must be one of the canonical surfaces", "/primary_surface"))

    reach = obj.get("reach_strategy")
    if reach not in ALLOWED_REACH:
        findings.append(Finding("error", "REACH_STRATEGY", "reach_strategy must be single_target_first|multi_target_now|interoperable_everywhere", "/reach_strategy"))

    surfaces = _as_list(obj.get("surfaces"))
    if surfaces is None:
        findings.append(Finding("error", "SURFACES_LIST", "surfaces must be an array", "/surfaces"))
        surfaces = []

    seen: Set[str] = set()
    primary_status: Optional[str] = None
    now_surfaces: List[str] = []

    for i, s in enumerate(surfaces):
        sdict = _as_dict(s)
        if sdict is None:
            findings.append(Finding("error", "SURFACE_TYPE", "each surface must be an object", f"/surfaces[{i}]"))
            continue
        sid, f = _validate_surface(sdict, seen)
        findings.extend(f)
        if sid is not None:
            status = sdict.get("status")
            if sid == primary:
                primary_status = status
            if status == "now":
                now_surfaces.append(sid)

    if primary in SURFACES and primary not in seen:
        findings.append(Finding("error", "PRIMARY_MISSING", "primary_surface must appear in surfaces[]", "/primary_surface"))

    if primary in SURFACES and primary_status != "now":
        findings.append(Finding("error", "PRIMARY_NOT_NOW", "primary_surface must have status 'now'", "/primary_surface"))

    # Reach strategy sanity checks (warnings, unless strict)
    if reach == "single_target_first":
        if len(now_surfaces) != 1:
            findings.append(Finding("warning", "REACH_SINGLE", f"reach_strategy=single_target_first expects exactly 1 now surface, found: {now_surfaces}", "/reach_strategy"))

    if reach == "multi_target_now":
        if len(now_surfaces) < 2:
            findings.append(Finding("warning", "REACH_MULTI", f"reach_strategy=multi_target_now expects 2+ now surfaces, found: {now_surfaces}", "/reach_strategy"))

    if reach == "interoperable_everywhere":
        if len(now_surfaces) < 2:
            findings.append(Finding("warning", "REACH_EVERYWHERE", f"interoperable_everywhere usually implies 2+ now surfaces; found: {now_surfaces}", "/reach_strategy"))
        # platform completeness for now surfaces where >1 platform exists
        for sid in now_surfaces:
            allowed = set(ALLOWED_PLATFORMS.get(sid, ()))
            if len(allowed) <= 1:
                continue
            sdict = next((x for x in surfaces if isinstance(x, dict) and x.get("id") == sid), None)
            if not isinstance(sdict, dict):
                continue
            platforms = _as_dict(sdict.get("platforms")) or {}
            now = set(map(str, _as_list(platforms.get("now")) or []))
            missing_now = allowed - now
            if missing_now:
                findings.append(
                    Finding(
                        "warning",
                        "REACH_PLATFORM_GAP",
                        f"interoperable_everywhere: surface '{sid}' is now, but platforms.now does not include all platforms: missing {sorted(missing_now)}",
                        f"/surfaces[{sid}].platforms.now",
                    )
                )

    errors = [asdict(x) for x in findings if x.level == "error"]
    warnings = [asdict(x) for x in findings if x.level == "warning"]
    ok = len(errors) == 0 and (len(warnings) == 0 if args.strict else True)

    report = {
        "schema_version": "sdde.targets_report.v1",
        "generated_at_utc": _utc_now(),
        "root": str(root).replace(os.sep, "/"),
        "targets_path": str(targets_path).replace(os.sep, "/"),
        "ok": ok,
        "status": "pass" if ok else "fail",
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "primary_surface": primary,
            "reach_strategy": reach,
            "now_surfaces": now_surfaces,
            "surface_count": len(seen),
        },
        "notes": "Targets are about surfaces and platforms, not stacks. Stacks live in Kits; targets live in blueprint/targets.json.",
    }

    _write_json(report_path, report)
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
