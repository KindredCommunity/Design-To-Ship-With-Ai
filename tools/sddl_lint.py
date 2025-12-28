#!/usr/bin/env python3
"""tools/sddl_lint.py

Stdlib-only semantic lint for SDDL, inspired by the idea that a DSL should be analyzable
before it is executed.

This tool does NOT replace compilation. It adds *graph checks* that help you keep SDDL
deterministic and unambiguous:

- orphan detection (actors/data/policies never referenced)
- scene reachability (when you model scene navigation with `next`/`next_scenes`)
- flow coverage (when you define structured flows with `scenes:\n  - start\n  - capture\n  - confirm`)
- reports as JSON for gates/CI

Usage:
  python3 tools/sddl_lint.py blueprint/ --strict --emit-primitives --json-out dist/sddl_lint.json
  python3 tools/sddl_lint.py blueprint/ --strict --emit-primitives --fail-on-warn
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

@dataclass
class Finding:
    level: str  # "error" | "warning"
    code: str
    message: str
    source: str

    def as_json(self) -> Dict[str, Any]:
        return {"level": self.level, "code": self.code, "message": self.message, "source": self.source}

def _load_sddl_compile_module() -> Any:
    compile_path = Path(__file__).resolve().parent / "sddl_compile.py"
    if not compile_path.is_file():
        raise FileNotFoundError(f"Expected sibling compiler at: {compile_path}")
    spec = importlib.util.spec_from_file_location("sddl_compile", str(compile_path))
    if spec is None or spec.loader is None:
        raise RuntimeError("Failed to load sddl_compile module spec")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)  # type: ignore[attr-defined]
    return module

def _iter_sddl_files(path: Path) -> List[Path]:
    if path.is_file():
        return [path]
    out: List[Path] = []
    for p in sorted(path.rglob("*.sddl")):
        if p.is_file():
            out.append(p)
    return out

def _id(prefix: str, raw: Any) -> str:
    raw_norm = str(raw).strip()
    if not raw_norm:
        raise ValueError(f"Empty id for ref prefix={prefix}")
    return f"{prefix}:{raw_norm}"

def _collect_ids(primitives: List[Dict[str, Any]]) -> Set[str]:
    ids: Set[str] = set()
    for p in primitives:
        pid = p.get("id")
        if isinstance(pid, str):
            ids.add(pid)
    return ids

def _collect_ref_targets(primitives: List[Dict[str, Any]]) -> Set[str]:
    targets: Set[str] = set()
    for p in primitives:
        refs = p.get("refs")
        if isinstance(refs, list):
            for r in refs:
                if isinstance(r, str):
                    targets.add(r)
    return targets

def _extract_scene_edges(scene_prim: Dict[str, Any]) -> List[str]:
    """Return a list of scene IDs this scene points to (scene:<id> ids)."""
    refs = scene_prim.get("refs")
    if not isinstance(refs, list):
        return []
    return [r for r in refs if isinstance(r, str) and r.startswith("scene:")]

def _reachable_scenes(primitives: List[Dict[str, Any]]) -> Tuple[Set[str], Optional[str]]:
    """Compute reachable scenes using `next` / `next_scenes` derived refs.

    Entry scenes:
      - any scene where spec.entry == true
      - else the first scene by sorted primitive id (deterministic fallback)

    If there are no scenes, returns (empty_set, None).
    """
    scenes = [p for p in primitives if p.get("kind") == "scene" and isinstance(p.get("id"), str)]
    if not scenes:
        return set(), None

    scenes_sorted = sorted(scenes, key=lambda p: str(p.get("id")))
    entry_ids: List[str] = []
    for s in scenes_sorted:
        spec = s.get("spec")
        if isinstance(spec, dict) and spec.get("entry") is True:
            entry_ids.append(str(s["id"]))

    start = entry_ids[0] if entry_ids else str(scenes_sorted[0]["id"])
    edges: Dict[str, List[str]] = {str(s["id"]): _extract_scene_edges(s) for s in scenes_sorted}

    seen: Set[str] = set()
    stack: List[str] = [start]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        for nxt in edges.get(cur, []):
            if nxt not in seen:
                stack.append(nxt)
    return seen, start

def lint_compiled(compiled: Dict[str, Any], *, fail_on_warn: bool) -> Tuple[int, Dict[str, Any]]:
    findings: List[Finding] = []
    source = str(compiled.get("meta", {}).get("source", "<unknown>"))

    primitives = compiled.get("primitives")
    if not isinstance(primitives, list):
        findings.append(Finding("error", "NO_PRIMITIVES", "Compiled output missing 'primitives'. Re-run with --emit-primitives.", source))
        report = {"source": source, "findings": [f.as_json() for f in findings]}
        return 2, report

    ids = _collect_ids(primitives)
    targets = _collect_ref_targets(primitives)

    # Orphans: actors/data/policies never referenced anywhere
    for p in primitives:
        kind = p.get("kind")
        pid = p.get("id")
        if not isinstance(pid, str):
            continue
        if kind in ("actor", "data_entity", "policy") and pid not in targets:
            findings.append(Finding("warning", "ORPHAN", f"{pid} is never referenced by any other primitive.", source))

    # Flow coverage: if you use structured flows, ensure referenced scenes exist (compile already checks refs integrity)
    # Here we warn if there are scenes and no flow references at all.
    has_scene = any(p.get("kind") == "scene" for p in primitives)
    flow_refs_any = any(p.get("kind") == "flow" and isinstance(p.get("refs"), list) and any(str(r).startswith("scene:") for r in p.get("refs")) for p in primitives)
    if has_scene and not flow_refs_any:
        findings.append(Finding("warning", "NO_FLOW_SCENE_REFS", "No flows reference scenes. Consider structured flows with `scenes:\n  - start\n  - capture\n  - confirm` for deterministic navigation.", source))

    # Reachability: based on scene->scene refs derived from next/next_scenes
    reachable, start = _reachable_scenes(primitives)
    if start is not None:
        for p in primitives:
            if p.get("kind") != "scene":
                continue
            pid = p.get("id")
            if isinstance(pid, str) and pid not in reachable:
                findings.append(Finding("warning", "UNREACHABLE_SCENE", f"{pid} is unreachable from entry scene {start}.", source))

    errors = [f for f in findings if f.level == "error"]
    warns = [f for f in findings if f.level == "warning"]

    exit_code = 0
    if errors:
        exit_code = 2
    elif warns and fail_on_warn:
        exit_code = 3

    report = {
        "source": source,
        "counts": {"errors": len(errors), "warnings": len(warns)},
        "findings": [f.as_json() for f in findings],
    }
    return exit_code, report

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Semantic lint for SDDL (stdlib-only).")
    parser.add_argument("path", help="A .sddl file or a directory containing .sddl files.")
    parser.add_argument("--strict", action="store_true", help="Reject unknown top-level keys during compilation.")
    parser.add_argument("--allow-x", action="store_true", help="Allow extension keys with 'x_' prefix at top level during compilation.")
    parser.add_argument("--emit-primitives", action="store_true", help="Compile with primitive derivation (required for lint).")
    parser.add_argument("--json-out", default="", help="Write a JSON report to this path.")
    parser.add_argument("--fail-on-warn", action="store_true", help="Exit non-zero if warnings are present.")

    args = parser.parse_args(argv)
    input_path = Path(args.path).resolve()
    compile_mod = _load_sddl_compile_module()

    # Require primitives for lint; allow caller to omit for quick help but fail deterministically.
    emit = bool(args.emit_primitives)

    all_reports: List[Dict[str, Any]] = []
    worst = 0

    for f in _iter_sddl_files(input_path):
        try:
            compiled = compile_mod.compile_file(f, strict=bool(args.strict), allow_x=bool(args.allow_x), emit_primitives=emit)
            code, report = lint_compiled(compiled, fail_on_warn=bool(args.fail_on_warn))
            all_reports.append(report)
            worst = max(worst, code)
        except Exception as e:
            all_reports.append({"source": str(f), "counts": {"errors": 1, "warnings": 0}, "findings": [{"level": "error", "code": "EXCEPTION", "message": str(e), "source": str(f)}]})
            worst = max(worst, 2)

    out = {
        "linted_count": len(all_reports),
        "root": str(input_path),
        "reports": all_reports,
    }

    if args.json_out:
        out_path = Path(args.json_out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # Always print a compact human summary
    errs = sum(r.get("counts", {}).get("errors", 0) for r in all_reports if isinstance(r, dict))
    warns = sum(r.get("counts", {}).get("warnings", 0) for r in all_reports if isinstance(r, dict))
    print(f"SDDL Lint: files={len(all_reports)} errors={errs} warnings={warns}")
    return worst

if __name__ == "__main__":
    raise SystemExit(main())
