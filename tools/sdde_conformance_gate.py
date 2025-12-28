#!/usr/bin/env python3
"""tools/sdde_conformance_gate.py

Community governance: conformance harness.

This is a stdlib-only gate that produces a machine-readable report asserting that a repo
still satisfies the SDDE OS Kernel invariants required for safe community ownership.

Inputs:
- conformance/policy.json (schema: sdde.conformance.policy.v1)
- Gate reports (or gate runners defined by policy)

Outputs:
- <out-dir>/conformance_report.json (schema: sdde.conformance_report.v1)

Exit codes:
- 0: conformant (or non-strict mode)
- 2: nonconformant (strict mode)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


REPORT_SCHEMA = "sdde.conformance_report.v1"
POLICY_SCHEMA = "sdde.conformance.policy.v1"


@dataclass
class Issue:
    code: str
    message: str
    path: str


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _norm_rel(path: str) -> str:
    return str(Path(path)).replace("\\", "/") if path else ""


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _substitute_runner(argv: List[str], py: str) -> List[str]:
    out: List[str] = []
    for tok in argv:
        if tok == "{PY}":
            out.append(py)
        else:
            out.append(tok)
    return out


def _run(argv: List[str], cwd: Path, timeout_s: int) -> Tuple[int, str, str, float]:
    start = time.time()
    try:
        p = subprocess.run(
            argv,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        dur = time.time() - start
        return int(p.returncode), p.stdout, p.stderr, dur
    except subprocess.TimeoutExpired as e:
        dur = time.time() - start
        stdout = e.stdout or ""
        stderr = (e.stderr or "") + f"\n[TIMEOUT] after {timeout_s}s"
        return 124, stdout, stderr, dur
    except Exception as e:
        dur = time.time() - start
        return 125, "", f"[EXCEPTION] {e}", dur


def _report_ok(report_obj: Any) -> Optional[bool]:
    if isinstance(report_obj, dict):
        if "ok" in report_obj and isinstance(report_obj["ok"], bool):
            return report_obj["ok"]
        status = report_obj.get("status")
        if isinstance(status, str):
            sl = status.lower()
            if sl in {"ok", "pass", "passed", "success"}:
                return True
            if sl in {"fail", "failed", "error"}:
                return False
    return None


def _expand_surface(root: Path, surface: Dict[str, Any], issues: List[Issue]) -> List[Path]:
    files: List[Path] = []
    seen: set[str] = set()

    for p in surface.get("paths", []) or []:
        rel = str(p)
        abs_path = (root / rel).resolve()
        key = _norm_rel(str(abs_path))
        if key in seen:
            continue
        seen.add(key)
        files.append(abs_path)

    for g in surface.get("globs", []) or []:
        for p in sorted(root.glob(str(g))):
            abs_path = p.resolve()
            key = _norm_rel(str(abs_path))
            if key in seen:
                continue
            seen.add(key)
            files.append(abs_path)

    for p in surface.get("paths", []) or []:
        abs_path = (root / str(p)).resolve()
        if not abs_path.exists():
            issues.append(Issue("SURFACE_MISSING", f"surface file missing: {p}", _norm_rel(str(p))))

    return files


def main() -> int:
    ap = argparse.ArgumentParser(description="SDDE conformance harness (community governance).")
    ap.add_argument("--root", default=".", help="Repo root (default: current directory).")
    ap.add_argument("--policy", default="conformance/policy.json", help="Conformance policy JSON path.")
    ap.add_argument("--out-dir", default="dist", help="Output directory (relative to root).")
    ap.add_argument("--timeout-s", type=int, default=120, help="Per-gate timeout seconds (default: 120).")
    ap.add_argument("--strict", action="store_true", help="Fail (exit 2) if any conformance issue is detected.")
    ap.add_argument("--no-run", action="store_true", help="Do not run gates; require existing reports.")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    out_dir = (root / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    policy_path = (root / args.policy).resolve()
    issues: List[Issue] = []
    policy: Dict[str, Any] = {}

    if not policy_path.exists():
        issues.append(Issue("POLICY_MISSING", "policy file does not exist", _norm_rel(str(policy_path))))
    else:
        try:
            policy = _read_json(policy_path)
        except Exception as e:
            issues.append(Issue("POLICY_PARSE", f"failed to parse policy JSON: {e}", _norm_rel(str(policy_path))))

    if policy:
        schema = policy.get("schema")
        if schema != POLICY_SCHEMA:
            issues.append(Issue("POLICY_SCHEMA", f"unexpected policy schema: {schema}", _norm_rel(str(policy_path))))

    py = sys.executable
    required_reports = policy.get("required_reports", []) if isinstance(policy, dict) else []
    report_results: List[Dict[str, Any]] = []

    for entry in required_reports:
        if not isinstance(entry, dict):
            continue

        rid = str(entry.get("id", ""))
        rel_report_path = str(entry.get("path", ""))
        report_path = (root / rel_report_path).resolve() if rel_report_path else None
        runner = entry.get("runner")

        ran = False
        rc: Optional[int] = None
        dur_s: Optional[float] = None
        stdout = ""
        stderr = ""

        if report_path is None:
            issues.append(Issue("REPORT_PATH_MISSING", f"required report has no path: id={rid}", _norm_rel(str(policy_path))))
            report_results.append({"id": rid, "path": "", "present": False, "ok": False, "ran": False})
            continue

        if not report_path.exists():
            if args.no_run:
                issues.append(Issue("REPORT_MISSING", f"required report missing and --no-run set: {rel_report_path}", _norm_rel(rel_report_path)))
            elif isinstance(runner, list) and runner:
                argv = _substitute_runner([str(x) for x in runner], py=py)
                rc, stdout, stderr, dur_s = _run(argv, cwd=root, timeout_s=int(args.timeout_s))
                ran = True
            else:
                issues.append(Issue("RUNNER_MISSING", f"required report missing and no runner defined: {rel_report_path}", _norm_rel(rel_report_path)))

        present = report_path.exists()
        ok: Optional[bool] = None
        if present:
            try:
                obj = _read_json(report_path)
                ok = _report_ok(obj)
            except Exception as e:
                issues.append(Issue("REPORT_PARSE", f"failed to parse report JSON ({rid}): {e}", _norm_rel(rel_report_path)))
                ok = False

        if ok is None:
            ok = False
            if present:
                issues.append(Issue("REPORT_OK_UNKNOWN", f"report missing 'ok' field ({rid})", _norm_rel(rel_report_path)))

        if not ok:
            issues.append(Issue("REPORT_NOT_OK", f"required report not ok: {rid}", _norm_rel(rel_report_path)))

        rr: Dict[str, Any] = {
            "id": rid,
            "path": _norm_rel(rel_report_path),
            "present": bool(present),
            "ok": bool(ok),
            "ran": ran,
            "runner_rc": rc,
            "runner_duration_s": dur_s,
        }

        if ran:
            rr["runner_stdout_excerpt"] = (stdout or "")[:2000]
            rr["runner_stderr_excerpt"] = (stderr or "")[:2000]

        report_results.append(rr)

    surface_spec = policy.get("surface", {}) if isinstance(policy, dict) else {}
    surface_files = _expand_surface(root, surface_spec if isinstance(surface_spec, dict) else {}, issues)

    digests: List[Dict[str, str]] = []
    for p in surface_files:
        if p.is_file():
            try:
                rel = _norm_rel(str(p.relative_to(root)))
            except Exception:
                rel = _norm_rel(str(p))
            try:
                digests.append({"path": rel, "sha256": _sha256_file(p)})
            except Exception as e:
                issues.append(Issue("HASH_FAIL", f"failed to hash file: {e}", rel))

    digests_sorted = sorted(digests, key=lambda x: x.get("path", ""))
    h = hashlib.sha256()
    for d in digests_sorted:
        h.update((d["sha256"] + "  " + d["path"] + "\n").encode("utf-8"))
    surface_sha256 = h.hexdigest()

    ok_overall = len(issues) == 0

    report = {
        "schema": REPORT_SCHEMA,
        "captured_at_utc": _utc_now(),
        "repo": _norm_rel(str(root)),
        "policy_path": _norm_rel(str(policy_path.relative_to(root)) if policy_path.exists() else str(policy_path)),
        "out_dir": _norm_rel(str(out_dir.relative_to(root))),
        "ok": bool(ok_overall),
        "required_reports": report_results,
        "surface": {
            "file_count": len(digests_sorted),
            "sha256": surface_sha256,
            "files": digests_sorted,
        },
        "issues": [{"code": i.code, "message": i.message, "path": i.path} for i in issues],
    }

    _write_json(out_dir / "conformance_report.json", report)

    if args.strict and not ok_overall:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
