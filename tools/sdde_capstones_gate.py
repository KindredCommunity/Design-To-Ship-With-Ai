#!/usr/bin/env python3
"""tools/sdde_capstones_gate.py

Capstones are the book's "worked proofs": small, reproducible projects that exercise
the SDDE kernel end-to-end.

This gate prevents the capstones from silently drifting or disappearing.

What it validates:
- A capstones root exists (default: capstones/)
- At least one capstone directory exists
- Each capstone contains:
  - README.md
  - intake.json (deterministic intake, beginner-safe)
  - feature.sddl (a small SDDL spec)
  - feature.json (compiled output, kept in sync)
  - workflows/capstone_<capstone_id>.json (a runnable, reproducible workflow)

- intake.json passes a strict, stdlib-only structural validator (subset of the intake schema).
- feature.sddl compiles deterministically and matches feature.json (object equality).
- tools/sddl_lint.py succeeds across the capstones root (semantic graph checks).

Output:
- Writes dist/capstones_report.json (or chosen out-dir).
- Exit 0 when ok; exit 2 when issues are present.

Usage:
  python3 tools/sdde_capstones_gate.py --root . --capstones capstones --out-dir dist
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


REPORT_SCHEMA = "sdde.capstones_report.v1"

CANONICAL_PALETTES = [
    "Identity & Access",
    "Communication & Social Surfaces",
    "Content & Media",
    "Knowledge & Learning",
    "Search/Navigation & Discovery",
    "Matching & Recommendation",
    "Collaboration & Work",
    "Commerce & Value Exchange",
    "Governance/Rules & Policy",
    "Reputation/Trust & Safety",
    "Game & Incentive Mechanics",
    "Automation/Agents/Workflows",
    "Infrastructure/Data/Files",
    "Connection/Integration",
]

AI_MODES = {"offline", "hosted", "local"}
RIGOR_PRESETS = {"quick", "power", "pinnacle"}
DATA_SENSITIVITY = {"public", "internal", "confidential", "restricted"}


@dataclass
class Issue:
    code: str
    message: str
    path: str


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _load_compiler(root: Path) -> Any:
    compile_path = (root / "tools" / "sddl_compile.py").resolve()
    if not compile_path.is_file():
        raise FileNotFoundError(f"Expected compiler at: {compile_path}")
    spec = importlib.util.spec_from_file_location("sddl_compile", str(compile_path))
    if spec is None or spec.loader is None:
        raise RuntimeError("Failed to load sddl_compile module spec")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)  # type: ignore[attr-defined]
    return module


def _validate_intake(obj: Any, path: Path, issues: List[Issue]) -> None:
    if not isinstance(obj, dict):
        issues.append(Issue("INTAKE_NOT_OBJECT", "intake.json must be a JSON object", str(path)))
        return

    allowed_keys = {
        "schema",
        "project",
        "modes",
        "palettes",
        "dials",
        "policy_packs",
        "pattern_selections",
        "forbids",
        "notes",
    }
    extra = sorted([k for k in obj.keys() if k not in allowed_keys])
    if extra:
        issues.append(Issue("INTAKE_EXTRA_KEYS", f"unexpected keys: {extra}", str(path)))

    if obj.get("schema") != "sdde.intake.v1":
        issues.append(Issue("INTAKE_SCHEMA", f"schema must be 'sdde.intake.v1' (got {obj.get('schema')!r})", str(path)))

    project = obj.get("project")
    if not isinstance(project, dict) or not isinstance(project.get("name"), str) or not project.get("name").strip():
        issues.append(Issue("INTAKE_PROJECT", "project.name must be a non-empty string", str(path)))
    if isinstance(project, dict):
        bad = [k for k in project.keys() if k not in {"name", "tagline"}]
        if bad:
            issues.append(Issue("INTAKE_PROJECT_KEYS", f"unexpected project keys: {sorted(bad)}", str(path)))

    modes = obj.get("modes")
    if not isinstance(modes, dict):
        issues.append(Issue("INTAKE_MODES", "modes must be an object", str(path)))
    else:
        ai_mode = modes.get("ai_mode")
        if ai_mode not in AI_MODES:
            issues.append(Issue("INTAKE_AI_MODE", f"modes.ai_mode must be one of {sorted(AI_MODES)}", str(path)))
        expert_mode = modes.get("expert_mode", False)
        if not isinstance(expert_mode, bool):
            issues.append(Issue("INTAKE_EXPERT_MODE", "modes.expert_mode must be boolean", str(path)))
        bad = [k for k in modes.keys() if k not in {"ai_mode", "expert_mode"}]
        if bad:
            issues.append(Issue("INTAKE_MODES_KEYS", f"unexpected modes keys: {sorted(bad)}", str(path)))

    palettes = obj.get("palettes")
    if not isinstance(palettes, list) or not palettes:
        issues.append(Issue("INTAKE_PALETTES", "palettes must be a non-empty array", str(path)))
    else:
        seen: set[str] = set()
        for p in palettes:
            if not isinstance(p, str):
                issues.append(Issue("INTAKE_PALETTE_TYPE", "palette entries must be strings", str(path)))
                continue
            if p not in CANONICAL_PALETTES:
                issues.append(Issue("INTAKE_PALETTE_ENUM", f"unknown palette: {p!r}", str(path)))
            if p in seen:
                issues.append(Issue("INTAKE_PALETTE_DUP", f"duplicate palette: {p!r}", str(path)))
            seen.add(p)

    dials = obj.get("dials")
    if not isinstance(dials, dict):
        issues.append(Issue("INTAKE_DIALS", "dials must be an object", str(path)))
    else:
        rp = dials.get("rigor_preset")
        if rp not in RIGOR_PRESETS:
            issues.append(Issue("INTAKE_RIGOR", f"dials.rigor_preset must be one of {sorted(RIGOR_PRESETS)}", str(path)))
        rt = dials.get("risk_tolerance")
        if (not isinstance(rt, int)) or rt == 0 or rt < -5 or rt > 5:
            issues.append(Issue("INTAKE_RISK", "dials.risk_tolerance must be an integer in [-5..-1] or [1..5] (0 forbidden)", str(path)))
        ds = dials.get("data_sensitivity")
        if ds not in DATA_SENSITIVITY:
            issues.append(Issue("INTAKE_DATA_SENS", f"dials.data_sensitivity must be one of {sorted(DATA_SENSITIVITY)}", str(path)))
        bad = [k for k in dials.keys() if k not in {"rigor_preset", "risk_tolerance", "data_sensitivity"}]
        if bad:
            issues.append(Issue("INTAKE_DIALS_KEYS", f"unexpected dials keys: {sorted(bad)}", str(path)))




def _validate_design_ux_slices(cap_dir: Path, fail: Any, entry: Dict[str, Any]) -> None:
    """Validate the design_ux capstone's slice bindings.

    This keeps the design/UX capstone bounded: the slice files are the contracts that tie
    Experience -> Design -> Interop to reviewer-visible artefacts.
    """
    exp_path = cap_dir / "experience_slice.json"
    des_path = cap_dir / "design_slice.json"
    int_path = cap_dir / "interop_slice.json"

    required = [exp_path, des_path, int_path]
    missing = [p for p in required if not p.exists()]
    if missing:
        entry["checks"]["design_ux_slices"] = "missing"
        for p in missing:
            fail("MISSING_SLICE", f"missing required slice file: {p.name}", p)
        return

    slice_ok = True

    def _fail(code: str, msg: str, p: Path) -> None:
        nonlocal slice_ok
        slice_ok = False
        fail(code, msg, p)

    def _is_str(x: Any) -> bool:
        return isinstance(x, str) and bool(x.strip())

    def _must(cond: bool, code: str, msg: str, p: Path) -> None:
        if not cond:
            _fail(code, msg, p)

    def _must_keys(obj: Any, keys: List[str], p: Path) -> None:
        if not isinstance(obj, dict):
            _fail("SLICE_NOT_OBJECT", "slice file must be a JSON object", p)
            return
        for k in keys:
            if k not in obj:
                _fail("SLICE_MISSING_KEY", f"missing key {k!r}", p)

    try:
        exp = _read_json(exp_path)
        des = _read_json(des_path)
        inter = _read_json(int_path)
    except Exception as e:
        entry["checks"]["design_ux_slices"] = "error"
        _fail("SLICE_READ", f"failed to read slice JSON: {e}", cap_dir)
        return

    # Experience slice
    _must_keys(exp, ["schema", "version", "captured_at_utc", "capstone_id", "persona_id", "scenario_id", "binds", "reviewer_checks"], exp_path)
    _must(exp.get("schema") == "sdde.capstone_experience_slice.v1", "SLICE_SCHEMA", "experience_slice.schema must be 'sdde.capstone_experience_slice.v1'", exp_path)
    _must(exp.get("capstone_id") == "design_ux", "SLICE_CAPSTONE_ID", "experience_slice.capstone_id must be 'design_ux'", exp_path)
    _must(_is_str(exp.get("persona_id", "")), "SLICE_PERSONA", "experience_slice.persona_id must be a non-empty string", exp_path)
    _must(_is_str(exp.get("scenario_id", "")), "SLICE_SCENARIO", "experience_slice.scenario_id must be a non-empty string", exp_path)
    binds = exp.get("binds")
    _must(isinstance(binds, dict), "SLICE_BINDS_TYPE", "experience_slice.binds must be an object", exp_path)
    if isinstance(binds, dict):
        for k in ["promise", "journey", "service_blueprint", "metrics", "support_posture"]:
            _must(k in binds, "SLICE_BINDS_KEY", f"experience_slice.binds must include {k!r}", exp_path)
    reviewer_checks = exp.get("reviewer_checks")
    _must(isinstance(reviewer_checks, list) and len(reviewer_checks) >= 1, "SLICE_REVIEWER_CHECKS", "experience_slice.reviewer_checks must be a non-empty list", exp_path)
    exp_outcomes = exp.get("experience_outcomes")
    _must(isinstance(exp_outcomes, list) and len(exp_outcomes) >= 1, "SLICE_OUTCOMES", "experience_slice.experience_outcomes must be a non-empty list", exp_path)
    if isinstance(exp_outcomes, list):
        for i, o in enumerate(exp_outcomes[:8]):
            if not isinstance(o, dict):
                _fail("SLICE_OUTCOME_TYPE", f"experience_outcome[{i}] must be an object", exp_path)
                continue
            _must(_is_str(o.get("id", "")), "SLICE_OUTCOME_ID", f"experience_outcome[{i}].id must be a non-empty string", exp_path)
            _must(_is_str(o.get("outcome", "")), "SLICE_OUTCOME_TEXT", f"experience_outcome[{i}].outcome must be a non-empty string", exp_path)
            ev = o.get("evidence")
            _must(isinstance(ev, list) and len(ev) >= 1, "SLICE_OUTCOME_EVIDENCE", f"experience_outcome[{i}].evidence must be a non-empty list", exp_path)


    # Design slice
    _must_keys(des, ["schema", "version", "captured_at_utc", "capstone_id", "scenario_id", "intent", "binds", "design_outcomes", "reviewer_checks"], des_path)
    _must(des.get("schema") == "sdde.capstone_design_slice.v1", "SLICE_SCHEMA", "design_slice.schema must be 'sdde.capstone_design_slice.v1'", des_path)
    _must(des.get("capstone_id") == "design_ux", "SLICE_CAPSTONE_ID", "design_slice.capstone_id must be 'design_ux'", des_path)
    _must(_is_str(des.get("scenario_id", "")), "SLICE_SCENARIO", "design_slice.scenario_id must be a non-empty string", des_path)
    _must(_is_str(des.get("intent", "")), "SLICE_INTENT", "design_slice.intent must be a non-empty string", des_path)
    d_binds = des.get("binds")
    _must(isinstance(d_binds, dict), "SLICE_BINDS_TYPE", "design_slice.binds must be an object", des_path)
    if isinstance(d_binds, dict):
        for k in ["design_standards", "layout_inventory", "ui_states", "ux_checklist"]:
            _must(k in d_binds, "SLICE_BINDS_KEY", f"design_slice.binds must include {k!r}", des_path)
    outcomes = des.get("design_outcomes")
    _must(isinstance(outcomes, list) and len(outcomes) >= 1, "SLICE_OUTCOMES", "design_slice.design_outcomes must be a non-empty list", des_path)
    if isinstance(outcomes, list):
        for i, o in enumerate(outcomes[:5]):
            if not isinstance(o, dict):
                _fail("SLICE_OUTCOME_TYPE", f"design_outcome[{i}] must be an object", des_path)
                continue
            _must(_is_str(o.get("id", "")), "SLICE_OUTCOME_ID", f"design_outcome[{i}].id must be a non-empty string", des_path)
            _must(_is_str(o.get("outcome", "")), "SLICE_OUTCOME_TEXT", f"design_outcome[{i}].outcome must be a non-empty string", des_path)
            ev = o.get("evidence")
            _must(isinstance(ev, list) and len(ev) >= 1, "SLICE_OUTCOME_EVIDENCE", f"design_outcome[{i}].evidence must be a non-empty list", des_path)

    # Interop slice
    _must_keys(inter, ["schema", "version", "captured_at_utc", "capstone_id", "scenario_id", "targets", "surface_map", "interop_rule_sources", "interop_constraints", "reviewer_checks"], int_path)
    _must(inter.get("schema") == "sdde.capstone_interop_slice.v1", "SLICE_SCHEMA", "interop_slice.schema must be 'sdde.capstone_interop_slice.v1'", int_path)
    _must(inter.get("capstone_id") == "design_ux", "SLICE_CAPSTONE_ID", "interop_slice.capstone_id must be 'design_ux'", int_path)
    _must(_is_str(inter.get("scenario_id", "")), "SLICE_SCENARIO", "interop_slice.scenario_id must be a non-empty string", int_path)
    targets = inter.get("targets")
    _must(isinstance(targets, list) and len(targets) >= 1, "SLICE_TARGETS", "interop_slice.targets must be a non-empty list", int_path)
    target_ids: List[str] = []
    if isinstance(targets, list):
        for i, t in enumerate(targets):
            if isinstance(t, str):
                tid = t.strip()
                _must(_is_str(tid), "SLICE_TARGET_ID", f"interop_slice.targets[{i}] must be a non-empty string", int_path)
                target_ids.append(tid)
                continue
            if not isinstance(t, dict):
                _fail("SLICE_TARGET_TYPE", f"interop_slice.targets[{i}] must be a string or object", int_path)
                continue
            tid = str(t.get("id", "")).strip()
            _must(_is_str(tid), "SLICE_TARGET_ID", f"interop_slice.targets[{i}].id must be a non-empty string", int_path)
            target_ids.append(tid)
        for req in ["web_desktop", "web_mobile"]:
            _must(req in target_ids, "SLICE_TARGETS", f"interop_slice.targets must include {req!r}", int_path)
    surface_map = inter.get("surface_map")
    _must(isinstance(surface_map, list) and len(surface_map) >= 1, "SLICE_SURFACES", "interop_slice.surface_map must be a non-empty list", int_path)
    if isinstance(surface_map, list):
        for i, s in enumerate(surface_map[:12]):
            if not isinstance(s, dict):
                _fail("SLICE_SURFACE_TYPE", f"interop_slice.surface_map[{i}] must be an object", int_path)
                continue
            _must(_is_str(s.get("surface_id", "")), "SLICE_SURFACE_ID", f"interop_slice.surface_map[{i}].surface_id must be a non-empty string", int_path)
            roles = s.get("roles")
            _must(isinstance(roles, list) and len(roles) >= 1, "SLICE_SURFACE_ROLES", f"interop_slice.surface_map[{i}].roles must be a non-empty list", int_path)
            tgs = s.get("targets")
            _must(isinstance(tgs, list) and len(tgs) >= 1, "SLICE_SURFACE_TARGETS", f"interop_slice.surface_map[{i}].targets must be a non-empty list", int_path)
            lir = s.get("layout_inventory_ref")
            _must(_is_str(lir if isinstance(lir, str) else ""), "SLICE_SURFACE_LAYOUT_REF", f"interop_slice.surface_map[{i}].layout_inventory_ref must be a non-empty string", int_path)
    rule_sources = inter.get("interop_rule_sources")
    _must(isinstance(rule_sources, dict) and len(rule_sources) >= 1, "SLICE_RULE_SOURCES", "interop_slice.interop_rule_sources must be an object with at least one entry", int_path)
    constraints = inter.get("interop_constraints")
    _must(isinstance(constraints, list) and len(constraints) >= 1, "SLICE_CONSTRAINTS", "interop_slice.interop_constraints must be a non-empty list", int_path)

    i_reviewer_checks = inter.get("reviewer_checks")
    _must(isinstance(i_reviewer_checks, list) and len(i_reviewer_checks) >= 1, "SLICE_REVIEW_CHECKS", "interop_slice.reviewer_checks must be a non-empty list", int_path)

    if slice_ok:
        exp_binds_files: Dict[str, str] = {}
        if isinstance(binds, dict):
            for k, v in binds.items():
                if isinstance(v, dict) and isinstance(v.get("file"), str):
                    exp_binds_files[str(k)] = str(v.get("file"))

        des_binds_files: Dict[str, str] = {}
        if isinstance(d_binds, dict):
            for k, v in d_binds.items():
                if isinstance(v, dict) and isinstance(v.get("file"), str):
                    des_binds_files[str(k)] = str(v.get("file"))

        inter_rules_files: Dict[str, str] = {}
        if isinstance(rule_sources, dict):
            for k, v in rule_sources.items():
                if isinstance(v, dict) and isinstance(v.get("file"), str):
                    inter_rules_files[str(k)] = str(v.get("file"))

        reviewer_signals: Dict[str, Any] = {
            "persona_id": exp.get("persona_id"),
            "scenario_id": exp.get("scenario_id"),
            "targets": targets,
            "target_ids": target_ids,
            "surfaces": surface_map,
            "experience_outcomes": exp.get("experience_outcomes", []),
            "design_outcomes": des.get("design_outcomes", []),
            "interop_constraints": inter.get("interop_constraints", []),
            "artefact_bindings": {
                "experience": exp_binds_files,
                "design": des_binds_files,
                "interop_rule_sources": inter_rules_files,
            },
            "reviewer_checks": {
                "experience": exp.get("reviewer_checks", []),
                "design": des.get("reviewer_checks", []),
                "interop": inter.get("reviewer_checks", []),
            },
        }
        entry["reviewer_signals"] = reviewer_signals

        outcomes_all: List[Dict[str, Any]] = []
        exp_outs = exp.get("experience_outcomes")
        if isinstance(exp_outs, list):
            for o in exp_outs:
                if isinstance(o, dict):
                    oo = dict(o)
                    oo["plane"] = "experience"
                    outcomes_all.append(oo)
        des_outs = des.get("design_outcomes")
        if isinstance(des_outs, list):
            for o in des_outs:
                if isinstance(o, dict):
                    oo = dict(o)
                    oo["plane"] = "design"
                    outcomes_all.append(oo)
        outcomes_all.append({
            "plane": "interop",
            "id": "io_targets_surfaces_rules",
            "outcome": "Targets, surface mappings, and rule sources are declared and bound to reviewer checks.",
            "evidence": ["dist/capstones_report.json: design_ux ok == true", "dist/verify_report.json: ok == true"],
        })
        entry["outcomes"] = outcomes_all

    entry["checks"]["design_ux_slices"] = "ok" if slice_ok else "fail"

def _capstone_workflow_errors(
    wf: Any,
    cap_id: str,
    capstones_rel: str,
    expected_ship_zip: str,
    expected_verify_report: str,
) -> List[Tuple[str, str]]:
    """Return workflow validation errors for a capstone."""
    errs: List[Tuple[str, str]] = []
    if not isinstance(wf, dict):
        return [("WORKFLOW_TYPE", "workflow must be a JSON object")]
    if wf.get("schema") != "sdde.workflow.v1":
        errs.append(("WORKFLOW_SCHEMA", "workflow.schema must be 'sdde.workflow.v1'"))
    wf_id = wf.get("id")
    if not isinstance(wf_id, str) or not wf_id:
        errs.append(("WORKFLOW_ID", "workflow.id must be a non-empty string"))
    else:
        expected_ids = {f"capstone_{cap_id}", f"capstone.{cap_id}"}
        if wf_id not in expected_ids:
            errs.append(("WORKFLOW_ID_MISMATCH", f"workflow.id must be one of {sorted(expected_ids)}"))

    steps = wf.get("steps")
    if not isinstance(steps, list) or not steps:
        errs.append(("WORKFLOW_STEPS", "workflow.steps must be a non-empty list"))
        steps = []
    outputs = wf.get("outputs")
    if not isinstance(outputs, list):
        errs.append(("WORKFLOW_OUTPUTS", "workflow.outputs must be a list"))
        outputs = []
    else:
        if expected_ship_zip not in outputs:
            errs.append(("WORKFLOW_OUTPUT_SHIP", f"workflow.outputs must include {expected_ship_zip!r}"))
        if expected_verify_report not in outputs:
            errs.append(("WORKFLOW_OUTPUT_VERIFY", f"workflow.outputs must include {expected_verify_report!r}"))

        if cap_id == "design_ux":
            out_dir = expected_verify_report.rsplit("/", 1)[0]
            required = [
                f"{out_dir}/design_plane_report.json",
                f"{out_dir}/experience_plane_report.json",
                f"{out_dir}/interop_rules_report.json",
                f"{out_dir}/capstones_report.json",
            ]
            missing = [p for p in required if p not in outputs]
            for p in missing:
                errs.append(("WORKFLOW_OUTPUT_MISSING", f"workflow.outputs must include {p!r}"))

    capstones_rel = capstones_rel.strip("/")
    expected_sddl = f"{capstones_rel}/{cap_id}/feature.sddl"
    expected_root = f"{capstones_rel}/{cap_id}"

    def _argv(step: Any) -> List[str]:
        if not isinstance(step, dict):
            return []
        argv = step.get("argv")
        if not isinstance(argv, list) or not all(isinstance(x, str) for x in argv):
            return []
        return argv

    def _has_step(*needles: str) -> bool:
        for st in steps:
            argv = _argv(st)
            if argv and all(n in argv for n in needles):
                return True
        return False

    if not _has_step("tools/sddl_compile.py", expected_sddl):
        errs.append(("WORKFLOW_COMPILE_STEP", "workflow must compile the capstone SDDL (tools/sddl_compile.py)"))
    if not _has_step("tools/sdde_verify.py"):
        errs.append(("WORKFLOW_VERIFY_STEP", "workflow must run tools/sdde_verify.py"))
    if not _has_step("tools/ship_bundle.py", "--root", expected_root, "--out", expected_ship_zip):
        errs.append(("WORKFLOW_SHIP_STEP", "workflow must ship a bundle with tools/ship_bundle.py"))

    return errs
def _run_sddl_lint(root: Path, capstones_rel: str, out_dir: Path) -> Tuple[int, str]:
    py = sys.executable
    cmd = [
        py,
        str(root / "tools" / "sddl_lint.py"),
        capstones_rel,
        "--strict",
        "--emit-primitives",
        "--json-out",
        str(out_dir / "capstones_sddl_lint.json"),
    ]
    try:
        p = subprocess.run(cmd, cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
        return p.returncode, p.stdout
    except Exception as e:
        return 99, f"Failed to run sddl_lint: {e}"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Validate SDDE capstones pack.")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--capstones", default="capstones", help="Capstones root relative to repo root.")
    ap.add_argument("--out-dir", default="dist", help="Output directory for reports (default: dist)")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    capstones_root = (root / args.capstones).resolve()
    out_dir = (root / args.out_dir).resolve()

    issues: List[Issue] = []
    capstones: List[Dict[str, Any]] = []
    compiler = None
    try:
        compiler = _load_compiler(root)
    except Exception as e:
        issues.append(Issue("COMPILER_LOAD", f"failed to load compiler: {e}", str(root / "tools" / "sddl_compile.py")))

    if not capstones_root.exists():
        issues.append(Issue("MISSING_CAPSTONES_ROOT", f"missing capstones root: {args.capstones}", str(capstones_root)))

    # discover capstone dirs
    dirs: List[Path] = []
    if capstones_root.exists():
        for p in sorted(capstones_root.iterdir()):
            if not p.is_dir():
                continue
            name = p.name
            if name.startswith(".") or name.startswith("_"):
                continue
            dirs.append(p)

        if not dirs:
            issues.append(Issue("NO_CAPSTONES", "no capstone directories found", str(capstones_root)))

    for d in dirs:
        rel = d.relative_to(root).as_posix()
        entry: Dict[str, Any] = {
            "id": d.name,
            "path": rel,
            "ok": True,
            "checks": {},
            "issues": [],
        }

        def _fail(code: str, msg: str, p: Path) -> None:
            entry["ok"] = False
            entry["issues"].append(asdict(Issue(code, msg, p.relative_to(root).as_posix() if p.is_absolute() else str(p))))

        readme = d / "README.md"
        intake = d / "intake.json"
        sddl = d / "feature.sddl"
        compiled_json = d / "feature.json"

        for req in [readme, intake, sddl, compiled_json]:
            if not req.exists():
                _fail("MISSING_FILE", f"missing required file: {req.name}", req)

        # Capstone-specific structure checks
        if d.name == "design_ux":
            try:
                _validate_design_ux_slices(d, _fail, entry)
            except Exception as e:
                entry["checks"]["design_ux_slices"] = "error"
                _fail("SLICE_VALIDATE", f"failed to validate design_ux slices: {e}", d)


        # Capstone workflow validation (prevents silent loss of ship/run proof)
        wf_path = root / "workflows" / f"capstone_{d.name}.json"
        out_dir_rel = Path(args.out_dir)
        if out_dir_rel.is_absolute():
            try:
                out_dir_rel = out_dir_rel.relative_to(root)
            except ValueError:
                out_dir_rel = Path(out_dir_rel.name)
        out_dir_str = out_dir_rel.as_posix().strip('/')
        expected_ship_zip = f"{out_dir_str}/ship_bundles/{d.name}.zip"
        expected_verify_report = f"{out_dir_str}/verify_report.json"
        if not wf_path.exists():
            entry["checks"]["workflow"] = "missing"
            _fail("MISSING_WORKFLOW", f"missing capstone workflow: {wf_path.relative_to(root).as_posix()}", wf_path)
        else:
            try:
                wf_obj = _read_json(wf_path)
                errs = _capstone_workflow_errors(
                    wf_obj,
                    d.name,
                    args.capstones,
                    expected_ship_zip,
                    expected_verify_report,
                )
                if errs:
                    entry["ok"] = False
                    entry["checks"]["workflow"] = "fail"
                    for code, msg in errs:
                        _fail(code, msg, wf_path)
                else:
                    entry["checks"]["workflow"] = "ok"
            except Exception as e:
                entry["checks"]["workflow"] = "error"
                _fail("WORKFLOW_READ", f"failed to read/validate capstone workflow: {e}", wf_path)
        # Intake validation
        if intake.exists():
            try:
                intake_obj = _read_json(intake)
                before = len(issues)
                _validate_intake(intake_obj, intake, issues)
                if len(issues) > before:
                    entry["ok"] = False
                    entry["checks"]["intake"] = "fail"
                else:
                    entry["checks"]["intake"] = "ok"
            except Exception as e:
                _fail("INTAKE_READ", f"failed to read/validate intake.json: {e}", intake)

        # Compile + compare
        if compiler is not None and sddl.exists() and compiled_json.exists():
            try:
                compiled_obj = compiler.compile_file(sddl.resolve(), strict=True, allow_x=False, emit_primitives=True)
                expected_obj = _read_json(compiled_json)
                if compiled_obj != expected_obj:
                    entry["ok"] = False
                    entry["checks"]["compile_match"] = "mismatch"
                    _fail("COMPILED_MISMATCH", "feature.json does not match compiled output", compiled_json)
                else:
                    entry["checks"]["compile_match"] = "ok"
            except Exception as e:
                _fail("COMPILE_FAIL", f"failed to compile/compare feature.sddl: {e}", sddl)

        entry["checked"] = sorted(list(entry.get("checks", {}).keys()))
        entry["passed_checks"] = sorted([k for k, v in entry.get("checks", {}).items() if v == "ok"])
        entry["failed_checks"] = sorted([k for k, v in entry.get("checks", {}).items() if v != "ok"])

        capstones.append(entry)

    lint_rc, lint_out = _run_sddl_lint(root, args.capstones, out_dir)
    lint_tail = lint_out[-400:] if len(lint_out) > 400 else lint_out
    if lint_rc != 0:
        issues.append(Issue("SDDL_LINT_FAIL", f"sddl_lint failed (rc={lint_rc})", str(out_dir / "capstones_sddl_lint.json")))

    ok = (len(issues) == 0) and all(bool(c.get("ok")) for c in capstones)

    report: Dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "generated_at_utc": _utc_now(),
        "root": str(root),
        "capstones_root": args.capstones,
        "checks_legend": {
            "intake": "intake.json is deterministic and passes the intake structural validator.",
            "compile_match": "feature.sddl compiles deterministically and matches feature.json.",
            "workflow": "workflow exists and declares the expected ship bundle and verify report outputs.",
            "design_ux_slices": "design_ux slice bindings exist and include reviewer signals + outcomes.",
        },
        "reviewer_facing": {
            "how_to_read": [
                "For each capstone, ok==true means all checks passed.",
                "Use checked/passed_checks/failed_checks to see what was run and what passed.",
                "For design_ux, reviewer_signals + outcomes provide scenario/targets/surfaces and evidence references.",
            ]
        },
        "ok": bool(ok),
        "capstones": capstones,
        "lint": {"rc": lint_rc, "stdout_tail": lint_tail.strip()},
        "issues": [asdict(i) for i in issues],
    }

    _write_json(out_dir / "capstones_report.json", report)

    if ok:
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
