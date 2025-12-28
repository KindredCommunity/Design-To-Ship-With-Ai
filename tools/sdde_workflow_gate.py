#!/usr/bin/env python3
"""tools/sdde_workflow_gate.py

Gate: validate the workflow substrate (tasks, workflows, policy).

Stdlib-only.

Validates:
- contracts/workflow.policy.json
- schemas/*.schema.json (presence + $id matches expected schema ids)
- workflows/*.json (schema + step discipline)
- tasks/*/task.json (schema + minimal structure)

Outputs a JSON report to <out-dir>/workflow_report.json.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


POLICY_SCHEMA = "sdde.workflow.policy.v1"
WORKFLOW_SCHEMA = "sdde.workflow.v1"
TASK_SCHEMA = "sdde.task.v1"

SCHEMA_FILES = {
    TASK_SCHEMA: "schemas/task.schema.json",
    WORKFLOW_SCHEMA: "schemas/workflow.schema.json",
    POLICY_SCHEMA: "schemas/workflow_policy.schema.json",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _as_int(v: Any, default: int) -> int:
    try:
        return int(v)
    except Exception:
        return default


def _load_policy(root: Path, errors: List[str]) -> Optional[Dict[str, Any]]:
    p = root / "contracts" / "workflow.policy.json"
    if not p.exists():
        errors.append("missing contracts/workflow.policy.json")
        return None
    try:
        obj = _read_json(p)
    except Exception as e:
        errors.append(f"failed to parse contracts/workflow.policy.json: {e}")
        return None
    if not isinstance(obj, dict) or obj.get("schema") != POLICY_SCHEMA:
        errors.append("contracts/workflow.policy.json has wrong schema")
        return None

    # Basic required fields
    if not isinstance(obj.get("required_workflow_ids"), list):
        errors.append("workflow policy: required_workflow_ids must be a list")
    if not isinstance(obj.get("allowed_argv0"), list) or not obj.get("allowed_argv0"):
        errors.append("workflow policy: allowed_argv0 must be a non-empty list")
    return obj


def _validate_schema_files(root: Path, errors: List[str], warnings: List[str]) -> None:
    for schema_id, rel in SCHEMA_FILES.items():
        p = root / rel
        if not p.exists():
            errors.append(f"missing schema file: {rel}")
            continue
        try:
            obj = _read_json(p)
        except Exception as e:
            errors.append(f"failed to parse schema file {rel}: {e}")
            continue
        if not isinstance(obj, dict):
            errors.append(f"schema file {rel} is not an object")
            continue
        if obj.get("$id") != schema_id:
            warnings.append(f"schema $id mismatch in {rel}: expected {schema_id} got {obj.get('$id')}")


def _is_step_allowed(argv: List[str], pol: Dict[str, Any]) -> Tuple[bool, str]:
    allowed0 = pol.get("allowed_argv0", [])
    blocked = set(pol.get("blocked_tokens", []))
    if not argv:
        return False, "argv empty"
    if argv[0] not in allowed0:
        return False, f"argv0 not allowed: {argv[0]}"
    for tok in argv:
        if tok in blocked:
            return False, f"blocked token present: {tok}"
    max_argv_len = _as_int(pol.get("max_argv_len"), 30)
    if len(argv) > max_argv_len:
        return False, f"argv too long ({len(argv)} > {max_argv_len})"
    return True, ""


def _validate_workflow(path: Path, pol: Dict[str, Any], errors: List[str], warnings: List[str]) -> Optional[str]:
    try:
        obj = _read_json(path)
    except Exception as e:
        errors.append(f"workflow parse failed: {path}: {e}")
        return None
    if not isinstance(obj, dict) or obj.get("schema") != WORKFLOW_SCHEMA:
        errors.append(f"workflow has wrong schema: {path}")
        return None
    wf_id = obj.get("id")
    if not isinstance(wf_id, str) or not wf_id.strip():
        errors.append(f"workflow missing id: {path}")
        return None
    steps = obj.get("steps")
    if not isinstance(steps, list) or not steps:
        errors.append(f"workflow steps missing/empty: {path}")
        return wf_id
    max_steps = _as_int(pol.get("max_steps"), 25)
    if len(steps) > max_steps:
        errors.append(f"workflow too many steps ({len(steps)} > {max_steps}): {wf_id}")
    for s in steps:
        if not isinstance(s, dict):
            errors.append(f"workflow step is not an object: {wf_id}")
            continue
        sid = s.get("id")
        argv = s.get("argv")
        if not isinstance(sid, str) or not sid.strip():
            errors.append(f"workflow step missing id: {wf_id}")
            continue
        if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
            errors.append(f"workflow step {sid} has invalid argv: {wf_id}")
            continue
        allowed, why = _is_step_allowed(argv, pol)
        if not allowed:
            errors.append(f"workflow step {sid} not allowed ({why}): {wf_id}")
        if "must_pass" in s and not isinstance(s.get("must_pass"), bool):
            warnings.append(f"workflow step {sid} must_pass should be boolean: {wf_id}")
    # outputs list is optional but recommended
    if "outputs" in obj and not isinstance(obj.get("outputs"), list):
        warnings.append(f"workflow.outputs should be a list: {wf_id}")
    return wf_id


def _validate_task(path: Path, errors: List[str], warnings: List[str]) -> Optional[str]:
    try:
        obj = _read_json(path)
    except Exception as e:
        errors.append(f"task parse failed: {path}: {e}")
        return None
    if not isinstance(obj, dict) or obj.get("schema") != TASK_SCHEMA:
        errors.append(f"task has wrong schema: {path}")
        return None
    tid = obj.get("id")
    if not isinstance(tid, str) or not tid.strip():
        errors.append(f"task missing id: {path}")
        return None
    status = obj.get("status")
    if status not in {"open", "in_progress", "blocked", "done", "canceled"}:
        warnings.append(f"task has unusual status: {tid}")
    for k in ["palette_refs", "intent_refs", "workflow_refs", "evidence_refs"]:
        if not isinstance(obj.get(k), list):
            errors.append(f"task field must be a list ({k}): {tid}")
    return tid


@dataclass
class GateReport:
    ok: bool
    status: str
    errors: List[str]
    warnings: List[str]
    counts: Dict[str, int]
    captured_at_utc: str
    workflows_present: List[str]
    required_workflows_missing: List[str]


def validate(root: Path, strict: bool) -> GateReport:
    errors: List[str] = []
    warnings: List[str] = []
    workflows_present: List[str] = []
    required_missing: List[str] = []

    pol = _load_policy(root, errors)
    if pol is None:
        return GateReport(
            ok=False,
            status="fail",
            errors=errors,
            warnings=warnings,
            counts={"workflows": 0, "tasks": 0},
            captured_at_utc=_utc_now(),
            workflows_present=[],
            required_workflows_missing=[],
        )

    _validate_schema_files(root, errors, warnings)

    # Workflows
    wdir = root / "workflows"
    if not wdir.exists():
        errors.append("missing workflows/ directory")
    else:
        for wf in sorted(wdir.glob("*.json")):
            wf_id = _validate_workflow(wf, pol, errors, warnings)
            if wf_id:
                workflows_present.append(wf_id)

    req_ids = pol.get("required_workflow_ids", [])
    if isinstance(req_ids, list):
        for rid in req_ids:
            if isinstance(rid, str) and rid and rid not in workflows_present:
                required_missing.append(rid)
    if required_missing:
        errors.append(f"required workflows missing: {required_missing}")

    min_workflows = _as_int(pol.get("min_workflows"), 0)
    if len(workflows_present) < min_workflows:
        errors.append(f"not enough workflows present ({len(workflows_present)} < {min_workflows})")

    # Tasks
    tdir = root / "tasks"
    task_count = 0
    if tdir.exists():
        for tj in sorted(tdir.glob("*/task.json")):
            tid = _validate_task(tj, errors, warnings)
            if tid:
                task_count += 1
    else:
        if strict and not bool(pol.get("allow_empty_tasks", True)):
            errors.append("missing tasks/ directory (policy disallows empty tasks)")
        else:
            warnings.append("tasks/ directory not present")

    ok = (len(errors) == 0)
    status = "pass" if ok else "fail"
    if strict and (not ok):
        status = "fail"

    return GateReport(
        ok=ok,
        status=status,
        errors=errors,
        warnings=warnings,
        counts={"workflows": len(workflows_present), "tasks": task_count},
        captured_at_utc=_utc_now(),
        workflows_present=workflows_present,
        required_workflows_missing=required_missing,
    )


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Gate: validate workflow substrate (tasks/workflows/policy).")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--out-dir", default="dist", help="Output directory for report (default: dist)")
    ap.add_argument("--strict", action="store_true", help="Fail on missing/empty substrate (recommended for kernel)")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    out_dir = (root / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "workflow_report.json"

    rep = validate(root=root, strict=bool(args.strict))
    _write_json(report_path, asdict(rep))

    if rep.ok:
        print(f"PASS: workflow substrate ok (workflows={rep.counts.get('workflows',0)} tasks={rep.counts.get('tasks',0)})")
        return 0

    for e in rep.errors[:50]:
        print(f"ERROR: {e}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
