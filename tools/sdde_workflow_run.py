#!/usr/bin/env python3
"""tools/sdde_workflow_run.py

Run an SDDE workflow and emit a durable run report.

A workflow is a JSON file (see workflows/*.json) with:
- schema: "sdde.workflow.v1"
- id, title
- steps: an array of step objects with keys {id, argv, must_pass}
- outputs: an array of output paths the workflow is expected to produce

This runner is stdlib-only. It executes steps sequentially and writes a run report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


RUN_SCHEMA = "sdde.workflow_run_report.v1"
WORKFLOW_SCHEMA = "sdde.workflow.v1"
POLICY_SCHEMA = "sdde.workflow.policy.v1"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _default_run_id() -> str:
    return "R" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def _read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _truncate(s: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(s) <= limit:
        return s
    return s[-limit:]


def _load_policy(root: Path) -> Dict[str, Any]:
    p = root / "contracts" / "workflow.policy.json"
    if not p.exists():
        return {
            "schema": POLICY_SCHEMA,
            "allowed_argv0": ["py"],
            "blocked_tokens": [],
            "max_steps": 25,
            "max_argv_len": 30,
            "max_output_chars": 4000,
        }
    obj = _read_json(p)
    if not isinstance(obj, dict) or obj.get("schema") != POLICY_SCHEMA:
        raise ValueError("workflow.policy.json is invalid or has wrong schema")
    return obj


def _argv_for_exec(argv: List[str]) -> List[str]:
    if not argv:
        return argv
    if argv[0] == "py":
        return [sys.executable] + argv[1:]
    return argv


def _is_step_allowed(argv: List[str], pol: Dict[str, Any]) -> Tuple[bool, str]:
    allowed0 = pol.get("allowed_argv0", ["py"])
    blocked = set(pol.get("blocked_tokens", []))
    if not argv:
        return False, "argv is empty"
    if argv[0] not in allowed0:
        return False, f"argv0 not allowed: {argv[0]}"
    for tok in argv:
        if tok in blocked:
            return False, f"blocked token present: {tok}"
    max_argv_len = int(pol.get("max_argv_len", 30))
    if len(argv) > max_argv_len:
        return False, f"argv too long ({len(argv)} > {max_argv_len})"
    return True, ""


@dataclass
class StepResult:
    id: str
    argv: List[str]
    cwd: str
    started_at_utc: str
    ended_at_utc: str
    returncode: int
    ok: bool
    stdout: str
    stderr: str


def _update_task_evidence(root: Path, task_id: str, evidence_ref: str) -> bool:
    tasks_dir = root / "tasks" / task_id
    task_json = tasks_dir / "task.json"
    if not task_json.exists():
        return False
    try:
        obj = _read_json(task_json)
    except Exception:
        return False
    if not isinstance(obj, dict) or obj.get("schema") != "sdde.task.v1":
        return False
    ev = obj.get("evidence_refs")
    if not isinstance(ev, list):
        ev = []
    if evidence_ref not in ev:
        ev.append(evidence_ref)
    obj["evidence_refs"] = ev
    obj["updated_at_utc"] = _utc_now()
    _write_json(task_json, obj)
    return True


def run_workflow(
    root: Path,
    workflow_path: Path,
    out_path: Path,
    run_id: str,
    task_id: str = "",
) -> Tuple[bool, Dict[str, Any]]:
    wf = _read_json(workflow_path)
    if not isinstance(wf, dict) or wf.get("schema") != WORKFLOW_SCHEMA:
        raise ValueError("workflow JSON is invalid or has wrong schema")

    wf_id = str(wf.get("id", "")).strip()
    if not wf_id:
        raise ValueError("workflow.id is required")

    steps = wf.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("workflow.steps must be a non-empty list")

    pol = _load_policy(root)
    max_steps = int(pol.get("max_steps", 25))
    if len(steps) > max_steps:
        raise ValueError(f"workflow has too many steps ({len(steps)} > {max_steps})")

    max_out = int(pol.get("max_output_chars", 4000))

    started = _utc_now()
    step_results: List[StepResult] = []
    ok = True

    for s in steps:
        sid = str(s.get("id", "")).strip() if isinstance(s, dict) else ""
        argv = s.get("argv") if isinstance(s, dict) else None
        must_pass = bool(s.get("must_pass", True)) if isinstance(s, dict) else True

        if not sid:
            raise ValueError("workflow step missing id")
        if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
            raise ValueError(f"workflow step {sid} has invalid argv")

        allowed, why = _is_step_allowed(argv, pol)
        if not allowed:
            raise ValueError(f"workflow step {sid} not allowed: {why}")

        exec_argv = _argv_for_exec(argv)
        step_start = _utc_now()
        p = subprocess.run(
            exec_argv,
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        step_end = _utc_now()

        out = p.stdout if p.stdout is not None else ""
        err = p.stderr if p.stderr is not None else ""

        out = _truncate(out, max_out)
        err = _truncate(err, max_out)

        rc = int(p.returncode)
        step_ok = (rc == 0)
        step_results.append(
            StepResult(
                id=sid,
                argv=argv,
                cwd=str(root).replace("\\", "/"),
                started_at_utc=step_start,
                ended_at_utc=step_end,
                returncode=rc,
                ok=step_ok,
                stdout=out,
                stderr=err,
            )
        )

        if (not step_ok) and must_pass:
            ok = False
            break

    ended = _utc_now()

    outputs_declared: List[str] = []
    outputs_obj = wf.get("outputs", [])
    if isinstance(outputs_obj, list):
        for o in outputs_obj:
            if isinstance(o, str) and o.strip():
                outputs_declared.append(o.strip())

    outputs_present: List[str] = []
    outputs_sha256: Dict[str, Optional[str]] = {}
    for rel in outputs_declared:
        pth = (root / rel).resolve()
        if pth.is_file():
            outputs_present.append(rel)
            try:
                outputs_sha256[rel] = _sha256_file(pth)
            except Exception:
                outputs_sha256[rel] = None
        else:
            outputs_sha256[rel] = None

    task_linked = False
    if task_id:
        try:
            evidence_ref = str(out_path.relative_to(root)).replace("\\", "/")
        except Exception:
            evidence_ref = str(out_path).replace("\\", "/")
        task_linked = _update_task_evidence(root=root, task_id=task_id, evidence_ref=evidence_ref)

    report = {
        "schema": RUN_SCHEMA,
        "run_id": run_id,
        "workflow": {
            "id": wf_id,
            "title": str(wf.get("title", "")),
            "path": str(workflow_path.relative_to(root)).replace("\\", "/") if workflow_path.is_absolute() and str(workflow_path).startswith(str(root)) else workflow_path.as_posix(),
        },
        "policy": {
            "schema": str(pol.get("schema", "")),
            "allowed_argv0": list(pol.get("allowed_argv0", [])),
            "blocked_tokens": list(pol.get("blocked_tokens", [])),
            "max_steps": int(pol.get("max_steps", 25)),
            "max_argv_len": int(pol.get("max_argv_len", 30)),
            "max_output_chars": int(pol.get("max_output_chars", 4000)),
        },
        "started_at_utc": started,
        "ended_at_utc": ended,
        "ok": bool(ok),
        "steps": [asdict(r) for r in step_results],
        "outputs_declared": outputs_declared,
        "outputs_present": outputs_present,
        "outputs_sha256": outputs_sha256,
        "task_link": {
            "task_id": task_id or None,
            "updated": bool(task_linked) if task_id else None,
        },
    }
    _write_json(out_path, report)
    return bool(ok), report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Run an SDDE workflow and emit a run report (stdlib-only).")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--workflow", required=True, help="Workflow JSON path (e.g., workflows/day0.json)")
    ap.add_argument("--out", default="", help="Output report JSON path (default: dist/run_<workflow_id>_<run_id>.json)")
    ap.add_argument("--run-id", default="", help="Optional run id (default: timestamp-based).")
    ap.add_argument("--task-id", default="", help="Optional task id to attach this run report to.")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    wf = (root / args.workflow).resolve() if not Path(args.workflow).is_absolute() else Path(args.workflow)

    if not wf.is_file():
        sys.stderr.write(f"ERROR: workflow not found: {wf}\n")
        return 3

    try:
        wf_obj = _read_json(wf)
    except Exception as e:
        sys.stderr.write(f"ERROR: failed to parse workflow: {e}\n")
        return 3

    wf_id = str(wf_obj.get("id", "workflow")).strip() if isinstance(wf_obj, dict) else "workflow"
    run_id = str(args.run_id).strip() or _default_run_id()

    if args.out:
        out = (root / args.out).resolve() if not Path(args.out).is_absolute() else Path(args.out)
    else:
        out = (root / "dist" / f"run_{wf_id}_{run_id}.json").resolve()

    try:
        ok, _ = run_workflow(root=root, workflow_path=wf, out_path=out, run_id=run_id, task_id=str(args.task_id).strip())
    except Exception as e:
        sys.stderr.write(f"ERROR: failed to run workflow: {e}\n")
        return 3

    if ok:
        print(f"PASS: workflow ran ok -> {out}")
        return 0
    print(f"FAIL: workflow failed -> {out}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
