#!/usr/bin/env python3
"""tools/sdde_design_doctrine_gate.py

A stdlib-only gate that turns "design theory" into checkable artefacts.

This gate does NOT try to judge whether something is "beautiful".
It checks whether your project has:
- Declared its non-negotiables (accessibility, usability, perception constraints)
- Declared its intended feelings (explicitly, not inferred)
- Time-scoped its inspiration sources (trend window / freshness)
- Kept the artefacts schema-locked and diffable

Outputs a machine-readable report JSON for publishing gates.

Usage (example):
  python3 tools/sdde_design_doctrine_gate.py \
    --profile design/profile.json \
    --tokens design/tokens.json \
    --references design/references.json \
    --standards design/standards.json \
    --emotions design/emotions.json \
    --report dist/design_doctrine_report.json \
    --strict

Exit codes:
  0 = pass (no failures)
  2 = fail (one or more failures)
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


NORMAN_LEVELS = {"visceral", "behavioral", "reflective"}

# A compact, intentionally conservative vocabulary.
# Projects can extend this later, but beginners start with a bounded set.
EMOTION_VOCAB = {
    "calm",
    "energetic",
    "confident",
    "trustworthy",
    "friendly",
    "playful",
    "serious",
    "luxurious",
    "minimal",
    "expressive",
    "warm",
    "cool",
    "bold",
    "gentle",
    "mysterious",
    "technical",
}

PROFILE_MOTION_BUDGET = {"none", "subtle", "moderate"}
PROFILE_DENSITY = {"compact", "balanced", "airy"}


def _load_json(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except Exception as e:
        raise ValueError(f"Invalid JSON: {path} ({e})") from e


def _iso_to_dt(s: str) -> Optional[datetime]:
    # Accept a small subset: YYYY-MM-DD or full ISO with Z/offset.
    s = s.strip()
    try:
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            return datetime(int(s[0:4]), int(s[5:7]), int(s[8:10]), tzinfo=timezone.utc)
        # Replace trailing Z with +00:00 for fromisoformat
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


@dataclass
class Finding:
    level: str  # "fail" | "warn"
    code: str
    message: str
    file: str


def _fail(findings: List[Finding], code: str, message: str, file: str) -> None:
    findings.append(Finding(level="fail", code=code, message=message, file=file))


def _warn(findings: List[Finding], code: str, message: str, file: str) -> None:
    findings.append(Finding(level="warn", code=code, message=message, file=file))


def _get(obj: Any, path: List[str]) -> Any:
    cur: Any = obj
    for p in path:
        if not isinstance(cur, dict) or p not in cur:
            return None
        cur = cur[p]
    return cur


def _as_number(x: Any) -> Optional[float]:
    if isinstance(x, (int, float)):
        return float(x)
    return None


def check_profile(profile: Dict[str, Any], findings: List[Finding], strict: bool) -> None:
    f = "design/profile.json"
    schema = profile.get("schema")
    if schema != "sdde.design_profile.v1":
        if strict:
            _fail(findings, "profile.schema", f"Expected schema sdde.design_profile.v1, got {schema!r}", f)
        else:
            _warn(findings, "profile.schema", f"Expected schema sdde.design_profile.v1, got {schema!r}", f)

    density = profile.get("density")
    if density is not None and density not in PROFILE_DENSITY:
        _fail(findings, "profile.density", f"Invalid density {density!r}", f)

    motion = profile.get("motion_budget")
    if motion is not None and motion not in PROFILE_MOTION_BUDGET:
        _fail(findings, "profile.motion_budget", f"Invalid motion_budget {motion!r}", f)

    # Accessibility checks: contrast thresholds should exist.
    cmin = _as_number(_get(profile, ["accessibility", "contrast", "text_min_ratio"]))
    if cmin is None:
        if strict:
            _fail(findings, "profile.contrast.text_min_ratio", "Missing accessibility.contrast.text_min_ratio", f)
        else:
            _warn(findings, "profile.contrast.text_min_ratio", "Missing accessibility.contrast.text_min_ratio", f)


def check_standards(standards: Dict[str, Any], findings: List[Finding], strict: bool) -> None:
    f = "design/standards.json"
    schema = standards.get("schema")
    if schema != "sdde.design_standards.v1":
        if strict:
            _fail(findings, "standards.schema", f"Expected schema sdde.design_standards.v1, got {schema!r}", f)
        else:
            _warn(findings, "standards.schema", f"Expected schema sdde.design_standards.v1, got {schema!r}", f)

    wcag_target = _get(standards, ["wcag", "target"])
    if wcag_target is None and strict:
        _fail(findings, "standards.wcag.target", "Missing wcag.target (AA/AAA)", f)

    horizon = _as_number(_get(standards, ["trend", "horizon_days"]))
    if horizon is not None and horizon <= 0:
        _fail(findings, "standards.trend.horizon_days", "trend.horizon_days must be > 0", f)


def check_emotions(emotions: Dict[str, Any], findings: List[Finding], strict: bool) -> None:
    f = "design/emotions.json"
    schema = emotions.get("schema")
    if schema != "sdde.design_emotions.v1":
        if strict:
            _fail(findings, "emotions.schema", f"Expected schema sdde.design_emotions.v1, got {schema!r}", f)
        else:
            _warn(findings, "emotions.schema", f"Expected schema sdde.design_emotions.v1, got {schema!r}", f)

    targets = emotions.get("targets")
    if targets is None:
        if strict:
            _fail(findings, "emotions.targets", "Missing targets list", f)
        return
    if not isinstance(targets, list):
        _fail(findings, "emotions.targets", "targets must be a list", f)
        return

    for i, t in enumerate(targets):
        if not isinstance(t, dict):
            _fail(findings, "emotions.targets.item", f"targets[{i}] must be an object", f)
            continue
        adj = t.get("adjective")
        if not isinstance(adj, str) or not adj.strip():
            _fail(findings, "emotions.targets.adjective", f"targets[{i}].adjective must be a non-empty string", f)
        else:
            if adj.strip().lower() not in EMOTION_VOCAB:
                _warn(findings, "emotions.targets.vocab", f"targets[{i}].adjective {adj!r} not in starter vocab", f)

        lvl = t.get("norman_level")
        if lvl is None:
            if strict:
                _fail(findings, "emotions.targets.norman_level", f"targets[{i}].norman_level is required", f)
        else:
            if not isinstance(lvl, str) or lvl.strip().lower() not in NORMAN_LEVELS:
                _fail(findings, "emotions.targets.norman_level", f"targets[{i}].norman_level must be one of {sorted(NORMAN_LEVELS)}", f)

        intensity = t.get("intensity")
        if intensity is not None:
            n = _as_number(intensity)
            if n is None or n < 0.0 or n > 1.0:
                _fail(findings, "emotions.targets.intensity", f"targets[{i}].intensity must be 0..1", f)


def check_reference_freshness(
    references: Dict[str, Any],
    standards: Optional[Dict[str, Any]],
    findings: List[Finding],
    strict: bool,
) -> None:
    f = "design/references.json"
    refs = references.get("references")
    if refs is None:
        if strict:
            _fail(findings, "references.missing", "Missing references list", f)
        return
    if not isinstance(refs, list):
        _fail(findings, "references.type", "references must be a list", f)
        return

    horizon_days: Optional[float] = None
    if standards is not None:
        horizon_days = _as_number(_get(standards, ["trend", "horizon_days"]))

    now = datetime.now(timezone.utc)

    for i, r in enumerate(refs):
        if not isinstance(r, dict):
            _fail(findings, "references.item", f"references[{i}] must be an object", f)
            continue
        captured = r.get("captured_at_utc")
        if captured is None:
            if strict:
                _fail(findings, "references.captured_at_utc", f"references[{i}].captured_at_utc is required in strict mode", f)
            continue
        if not isinstance(captured, str):
            _fail(findings, "references.captured_at_utc", f"references[{i}].captured_at_utc must be a string", f)
            continue
        dt = _iso_to_dt(captured)
        if dt is None:
            _fail(findings, "references.captured_at_utc", f"references[{i}].captured_at_utc invalid ISO date: {captured!r}", f)
            continue
        if dt > now:
            _warn(findings, "references.future", f"references[{i}] captured_at_utc is in the future", f)

        if horizon_days is not None:
            age_days = (now - dt).total_seconds() / 86400.0
            if age_days > horizon_days:
                _warn(findings, "references.stale", f"references[{i}] older than trend horizon ({int(horizon_days)} days)", f)


def cross_checks(
    profile: Optional[Dict[str, Any]],
    emotions: Optional[Dict[str, Any]],
    findings: List[Finding],
) -> None:
    if profile is None or emotions is None:
        return

    motion = profile.get("motion_budget")
    density = profile.get("density")
    targets = emotions.get("targets") or []
    adjectives = {t.get("adjective", "").strip().lower() for t in targets if isinstance(t, dict)}

    # A few deterministic nudges.
    if "calm" in adjectives and motion is not None and motion != "subtle":
        _warn(findings, "cross.calm_motion", "Emotion target calm usually pairs with motion_budget subtle", "design/profile.json")

    if "minimal" in adjectives and density is not None and density == "compact":
        _warn(findings, "cross.minimal_density", "Emotion target minimal often needs whitespace; consider density airy or balanced", "design/profile.json")


def build_report(findings: List[Finding]) -> Dict[str, Any]:
    fails = [f for f in findings if f.level == "fail"]
    warns = [f for f in findings if f.level == "warn"]
    return {
        "summary": {
            "passed": len(fails) == 0,
            "failures": len(fails),
            "warnings": len(warns),
        },
        "findings": [
            {"level": f.level, "code": f.code, "message": f.message, "file": f.file}
            for f in findings
        ],
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="SDDE design doctrine gate (stdlib-only)")
    ap.add_argument("--profile", default="design/profile.json")
    ap.add_argument("--tokens", default="design/tokens.json")
    ap.add_argument("--references", default="design/references.json")
    ap.add_argument("--standards", default="design/standards.json")
    ap.add_argument("--emotions", default="design/emotions.json")
    ap.add_argument("--report", default="dist/design_doctrine_report.json")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)

    findings: List[Finding] = []
    strict: bool = bool(args.strict)

    profile: Optional[Dict[str, Any]] = None
    standards: Optional[Dict[str, Any]] = None
    emotions: Optional[Dict[str, Any]] = None
    references: Optional[Dict[str, Any]] = None

    # Load files (missing files are failures only in strict mode).
    def _maybe_load(path_str: str, label: str) -> Optional[Dict[str, Any]]:
        p = Path(path_str)
        try:
            return _load_json(p)
        except FileNotFoundError:
            if strict:
                _fail(findings, f"missing.{label}", f"Missing required file {path_str}", path_str)
            else:
                _warn(findings, f"missing.{label}", f"Missing file {path_str} (recommended)", path_str)
            return None
        except ValueError as e:
            _fail(findings, f"invalid.{label}", str(e), path_str)
            return None

    profile = _maybe_load(args.profile, "profile")
    standards = _maybe_load(args.standards, "standards")
    emotions = _maybe_load(args.emotions, "emotions")
    references = _maybe_load(args.references, "references")

    if profile is not None:
        check_profile(profile, findings, strict)
    if standards is not None:
        check_standards(standards, findings, strict)
    if emotions is not None:
        check_emotions(emotions, findings, strict)
    if references is not None:
        check_reference_freshness(references, standards, findings, strict)

    cross_checks(profile, emotions, findings)

    report = build_report(findings)

    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return 0 if report["summary"]["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
