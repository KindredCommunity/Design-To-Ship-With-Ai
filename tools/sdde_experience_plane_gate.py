#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


def _read_json(path: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f), None
    except FileNotFoundError:
        return None, f"missing file: {path}"
    except json.JSONDecodeError as e:
        return None, f"invalid json: {path}: {e}"


def _parse_rfc3339_utc(ts: str) -> bool:
    # Expecting format: 2025-12-20T00:00:00Z
    try:
        if not ts.endswith("Z"):
            return False
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.tzinfo is not None
    except Exception:
        return False


@dataclass
class Issue:
    severity: str  # "error" | "warn"
    code: str
    message: str
    file: Optional[str] = None


def _require(obj: Dict[str, Any], key: str, issues: List[Issue], file: str) -> Any:
    if key not in obj:
        issues.append(Issue("error", "missing_key", f"missing required key '{key}'", file))
        return None
    return obj[key]


def _is_non_empty_str(x: Any) -> bool:
    return isinstance(x, str) and len(x.strip()) > 0


def _validate_promise(promise: Dict[str, Any], issues: List[Issue], file: str) -> None:
    if not _is_non_empty_str(promise.get("version")):
        issues.append(Issue("error", "promise_version", "promise.version must be a non-empty string", file))
    ts = promise.get("captured_at_utc")
    if not (_is_non_empty_str(ts) and _parse_rfc3339_utc(ts)):
        issues.append(Issue("error", "promise_timestamp", "promise.captured_at_utc must be RFC3339 UTC like '2025-12-20T00:00:00Z'", file))
    product = _require(promise, "product", issues, file)
    if isinstance(product, dict):
        if not _is_non_empty_str(product.get("name")):
            issues.append(Issue("error", "product_name", "product.name must be a non-empty string", file))
    sp = _require(promise, "service_promise", issues, file)
    if isinstance(sp, dict):
        guarantees = sp.get("guarantees", [])
        refusals = sp.get("refusals", [])
        non_goals = sp.get("non_goals", [])
        if not (isinstance(guarantees, list) and len(guarantees) >= 1):
            issues.append(Issue("error", "promise_guarantees", "service_promise.guarantees must be a non-empty list", file))
        if not (isinstance(refusals, list) and len(refusals) >= 1):
            issues.append(Issue("error", "promise_refusals", "service_promise.refusals must be a non-empty list", file))
        if not (isinstance(non_goals, list) and len(non_goals) >= 1):
            issues.append(Issue("warn", "promise_non_goals", "service_promise.non_goals should be a non-empty list", file))


def _validate_journey(journey: Dict[str, Any], issues: List[Issue], file: str) -> List[str]:
    if not _is_non_empty_str(journey.get("version")):
        issues.append(Issue("error", "journey_version", "journey.version must be a non-empty string", file))
    ts = journey.get("captured_at_utc")
    if not (_is_non_empty_str(ts) and _parse_rfc3339_utc(ts)):
        issues.append(Issue("error", "journey_timestamp", "journey.captured_at_utc must be RFC3339 UTC", file))

    personas = _require(journey, "personas", issues, file)
    scenarios = _require(journey, "scenarios", issues, file)
    stages = _require(journey, "stages", issues, file)
    state_catalog = _require(journey, "state_catalog", issues, file)

    persona_ids: List[str] = []
    if isinstance(personas, list):
        for p in personas:
            if not isinstance(p, dict):
                issues.append(Issue("error", "persona_shape", "each persona must be an object", file))
                continue
            pid = p.get("id")
            if not _is_non_empty_str(pid):
                issues.append(Issue("error", "persona_id", "persona.id must be a non-empty string", file))
                continue
            persona_ids.append(pid)

    scenario_ids: List[str] = []
    if isinstance(scenarios, list):
        for s in scenarios:
            if not isinstance(s, dict):
                issues.append(Issue("error", "scenario_shape", "each scenario must be an object", file))
                continue
            sid = s.get("id")
            if not _is_non_empty_str(sid):
                issues.append(Issue("error", "scenario_id", "scenario.id must be a non-empty string", file))
                continue
            scenario_ids.append(sid)
            pid = s.get("persona_id")
            if not (_is_non_empty_str(pid) and pid in persona_ids):
                issues.append(Issue("error", "scenario_persona", f"scenario.persona_id must reference a persona id: got {pid!r}", file))

    required_states: List[str] = []
    if isinstance(state_catalog, dict):
        rs = state_catalog.get("required_states")
        if isinstance(rs, list) and all(_is_non_empty_str(x) for x in rs):
            required_states = list(rs)
        else:
            issues.append(Issue("error", "state_catalog_required_states", "state_catalog.required_states must be a list of strings", file))

    stage_ids: List[str] = []
    if isinstance(stages, list):
        for st in stages:
            if not isinstance(st, dict):
                issues.append(Issue("error", "stage_shape", "each stage must be an object", file))
                continue
            sid = st.get("id")
            if not _is_non_empty_str(sid):
                issues.append(Issue("error", "stage_id", "stage.id must be a non-empty string", file))
                continue
            stage_ids.append(sid)
            # Required “journey map” fields
            for k in ["actions", "thoughts", "emotions", "pain_points", "opportunities", "metrics"]:
                v = st.get(k)
                if not isinstance(v, list) or len(v) == 0:
                    issues.append(Issue("warn", "stage_field_empty", f"stage.{k} should be a non-empty list for stage {sid}", file))
            # State completeness
            rs = st.get("required_states")
            if isinstance(rs, list) and len(required_states) > 0:
                missing = [x for x in required_states if x not in rs]
                if missing:
                    issues.append(Issue("error", "stage_missing_states", f"stage {sid} missing required states: {missing}", file))
            # Scenario references
            sids = st.get("scenario_ids", [])
            if isinstance(sids, list):
                bad = [x for x in sids if x not in scenario_ids]
                if bad:
                    issues.append(Issue("error", "stage_bad_scenarios", f"stage {sid} references unknown scenario ids: {bad}", file))

    # Core tasks should reference stage ids
    tasks = journey.get("core_tasks", [])
    if isinstance(tasks, list):
        for t in tasks:
            if not isinstance(t, dict):
                continue
            stid = t.get("stage_id")
            if _is_non_empty_str(stid) and stid not in stage_ids:
                issues.append(Issue("error", "task_bad_stage", f"core_task.stage_id {stid!r} not found in stages", file))

    return stage_ids


def _validate_service_blueprint(sb: Dict[str, Any], stage_ids: List[str], issues: List[Issue], file: str) -> None:
    if not _is_non_empty_str(sb.get("version")):
        issues.append(Issue("error", "sb_version", "service_blueprint.version must be a non-empty string", file))
    ts = sb.get("captured_at_utc")
    if not (_is_non_empty_str(ts) and _parse_rfc3339_utc(ts)):
        issues.append(Issue("error", "sb_timestamp", "service_blueprint.captured_at_utc must be RFC3339 UTC", file))

    steps = _require(sb, "steps", issues, file)
    if isinstance(steps, list):
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                issues.append(Issue("error", "sb_step_shape", f"service blueprint step {i} must be an object", file))
                continue
            stid = step.get("stage_id")
            if not (_is_non_empty_str(stid) and stid in stage_ids):
                issues.append(Issue("error", "sb_step_stage", f"service blueprint step {i} stage_id must reference a known journey stage", file))
            ev = step.get("evidence_artifacts", [])
            if not isinstance(ev, list) or len(ev) == 0:
                issues.append(Issue("warn", "sb_evidence", f"service blueprint step {i} should declare evidence_artifacts", file))


def _validate_metrics(metrics: Dict[str, Any], issues: List[Issue], file: str) -> None:
    if not _is_non_empty_str(metrics.get("version")):
        issues.append(Issue("error", "metrics_version", "metrics.version must be a non-empty string", file))
    ts = metrics.get("captured_at_utc")
    if not (_is_non_empty_str(ts) and _parse_rfc3339_utc(ts)):
        issues.append(Issue("error", "metrics_timestamp", "metrics.captured_at_utc must be RFC3339 UTC", file))

    heart = _require(metrics, "heart", issues, file)
    required = ["happiness", "engagement", "adoption", "retention", "task_success"]
    if isinstance(heart, dict):
        missing = [k for k in required if k not in heart]
        if missing:
            issues.append(Issue("error", "heart_missing", f"metrics.heart missing categories: {missing}", file))
    else:
        issues.append(Issue("error", "heart_shape", "metrics.heart must be an object", file))

    sus = metrics.get("sus")
    if isinstance(sus, dict):
        enabled = bool(sus.get("enabled", False))
        if enabled:
            items = sus.get("items", [])
            if not isinstance(items, list) or len(items) != 10:
                issues.append(Issue("error", "sus_items", "SUS enabled but sus.items must contain exactly 10 items", file))


def _validate_support(support: Dict[str, Any], issues: List[Issue], file: str) -> None:
    if not _is_non_empty_str(support.get("version")):
        issues.append(Issue("error", "support_version", "support.version must be a non-empty string", file))
    ts = support.get("captured_at_utc")
    if not (_is_non_empty_str(ts) and _parse_rfc3339_utc(ts)):
        issues.append(Issue("error", "support_timestamp", "support.captured_at_utc must be RFC3339 UTC", file))
    channels = support.get("channels", [])
    if not isinstance(channels, list) or len(channels) == 0:
        issues.append(Issue("warn", "support_channels", "support.channels should be a non-empty list", file))


def _validate_policies(policies: Dict[str, Any], issues: List[Issue], file: str) -> None:
    if not _is_non_empty_str(policies.get("version")):
        issues.append(Issue("error", "policies_version", "policies.version must be a non-empty string", file))
    ts = policies.get("captured_at_utc")
    if not (_is_non_empty_str(ts) and _parse_rfc3339_utc(ts)):
        issues.append(Issue("error", "policies_timestamp", "policies.captured_at_utc must be RFC3339 UTC", file))
    it = policies.get("iteration", {})
    if isinstance(it, dict):
        if not _is_non_empty_str(it.get("cadence")):
            issues.append(Issue("warn", "iteration_cadence", "policies.iteration.cadence should be set (e.g., weekly)", file))
    stops = policies.get("release_stop_conditions", [])
    if not isinstance(stops, list) or len(stops) == 0:
        issues.append(Issue("warn", "stop_conditions", "policies.release_stop_conditions should be a non-empty list", file))


def main() -> int:
    ap = argparse.ArgumentParser(description="SDDE Experience Plane gate (stdlib-only).")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--out-dir", default="dist", help="Output directory for reports (default: dist)")
    ap.add_argument("--allow-unreviewed", action="store_true", help="Allow warnings without failing (Day-0 mode)")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    out_dir = os.path.join(root, args.out_dir)
    os.makedirs(out_dir, exist_ok=True)

    files = {
        "promise": os.path.join(root, "experience", "promise.json"),
        "journey": os.path.join(root, "experience", "journey.json"),
        "service_blueprint": os.path.join(root, "experience", "service_blueprint.json"),
        "metrics": os.path.join(root, "experience", "metrics.json"),
        "support": os.path.join(root, "experience", "support.json"),
        "policies": os.path.join(root, "experience", "policies.json"),
    }

    issues: List[Issue] = []
    loaded: Dict[str, Dict[str, Any]] = {}

    for k, path in files.items():
        obj, err = _read_json(path)
        if err is not None:
            issues.append(Issue("error", "missing_or_invalid", err, path))
            continue
        if obj is None or not isinstance(obj, dict):
            issues.append(Issue("error", "bad_shape", f"{path} must be a JSON object", path))
            continue
        loaded[k] = obj

    stage_ids: List[str] = []
    if "promise" in loaded:
        _validate_promise(loaded["promise"], issues, files["promise"])
    if "journey" in loaded:
        stage_ids = _validate_journey(loaded["journey"], issues, files["journey"])
    if "service_blueprint" in loaded and stage_ids:
        _validate_service_blueprint(loaded["service_blueprint"], stage_ids, issues, files["service_blueprint"])
    if "metrics" in loaded:
        _validate_metrics(loaded["metrics"], issues, files["metrics"])
    if "support" in loaded:
        _validate_support(loaded["support"], issues, files["support"])
    if "policies" in loaded:
        _validate_policies(loaded["policies"], issues, files["policies"])

    errors = [i for i in issues if i.severity == "error"]
    warns = [i for i in issues if i.severity == "warn"]

    ok = len(errors) == 0 and (args.allow_unreviewed or len(warns) == 0)

    report = {
        "gate": "sdde_experience_plane_gate",
        "version": "1.1.0",
        "ok": ok,
        "root": root,
        "allow_unreviewed": bool(args.allow_unreviewed),
        "counts": {"errors": len(errors), "warnings": len(warns)},
        "issues": [
            {"severity": i.severity, "code": i.code, "message": i.message, "file": i.file}
            for i in issues
        ],
        "checked_files": files,
    }

    report_path = os.path.join(out_dir, "experience_plane_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, sort_keys=True)

    if ok:
        print(f"[OK] Experience Plane gate passed. Report: {report_path}")
        return 0

    print(f"[FAIL] Experience Plane gate failed. Report: {report_path}")
    for i in errors:
        print(f"  - ERROR {i.code}: {i.message} ({i.file})")
    if not args.allow_unreviewed:
        for i in warns:
            print(f"  - WARN {i.code}: {i.message} ({i.file})")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
