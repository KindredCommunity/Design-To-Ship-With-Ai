#!/usr/bin/env python3
"""Validate the SDDE competition parity pack.

This gate exists to prevent blind spots. It turns positioning into an auditable claim:

- `competition/matrix.json` — a machine-readable capability matrix
- `competition/countermeasures.md` — SDDE's explicit answers (Kernel / Kit / Boundary)
- `competition/landscape.md` — a dated narrative snapshot (context only)
- `competition/policy.json` — freshness policy for the snapshot

The gate emits `dist/competition_report.json` and fails in strict mode if:
- required files are missing,
- the matrix is malformed,
- SDDE OS is missing from the matrix,
- any non-negotiable dimension is not "yes" for SDDE OS,
- the snapshot is stale by policy.

Stdlib-only. Safe to run anywhere with Python 3.10+.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


REPORT_SCHEMA = "sdde.competition.report.v1"
POLICY_SCHEMA = "sdde.competition.policy.v1"


@dataclass
class Issue:
    code: str
    message: str
    path: str


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_utc(s: str) -> Optional[datetime]:
    try:
        s = str(s).strip()
        if s.endswith("Z"):
            return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _read_json(p: Path) -> Any:
    return json.loads(_read_text(p))


def _write_json(p: Path, obj: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _load_policy(root: Path, policy_rel: str, issues: List[Issue]) -> Dict[str, Any]:
    policy_path = (root / policy_rel).resolve()
    if not policy_path.exists():
        # Safe default if the policy is absent (keeps the gate usable).
        return {
            "schema": POLICY_SCHEMA,
            "max_age_days": 180,
            "matrix_path": "competition/matrix.json",
            "countermeasures_path": "competition/countermeasures.md",
            "landscape_path": "competition/landscape.md",
            "allow_future_captured_at": False,
            "_path": str(policy_path),
            "_present": False,
        }

    try:
        obj = _read_json(policy_path)
    except Exception as e:
        issues.append(Issue("POLICY_PARSE", f"failed to parse policy JSON: {e}", str(policy_path)))
        return {
            "schema": POLICY_SCHEMA,
            "max_age_days": 180,
            "matrix_path": "competition/matrix.json",
            "countermeasures_path": "competition/countermeasures.md",
            "landscape_path": "competition/landscape.md",
            "allow_future_captured_at": False,
            "_path": str(policy_path),
            "_present": True,
        }

    if not isinstance(obj, dict) or obj.get("schema") != POLICY_SCHEMA:
        issues.append(Issue("POLICY_SCHEMA", "policy missing/invalid schema", str(policy_path) + "#/schema"))
        obj = dict(obj) if isinstance(obj, dict) else {}

    max_age = obj.get("max_age_days", 180)
    try:
        max_age = int(max_age)
    except Exception:
        max_age = 180

    allow_future = bool(obj.get("allow_future_captured_at", False))
    return {
        **obj,
        "schema": POLICY_SCHEMA,
        "max_age_days": max_age,
        "matrix_path": str(obj.get("matrix_path", "competition/matrix.json")),
        "countermeasures_path": str(obj.get("countermeasures_path", "competition/countermeasures.md")),
        "landscape_path": str(obj.get("landscape_path", "competition/landscape.md")),
        "allow_future_captured_at": allow_future,
        "_path": str(policy_path),
        "_present": True,
    }


def _require_file(p: Path, issues: List[Issue], code: str) -> bool:
    if p.exists():
        return True
    issues.append(Issue(code, "required file missing", str(p)))
    return False


def _validate_matrix(matrix: Any, issues: List[Issue]) -> Optional[Dict[str, Any]]:
    if not isinstance(matrix, dict):
        issues.append(Issue("MATRIX_TYPE", "matrix root must be an object", "competition/matrix.json"))
        return None

    if matrix.get("schema") != "sdde.competition.matrix.v1":
        issues.append(Issue("MATRIX_SCHEMA", "matrix missing/invalid schema", "competition/matrix.json#/schema"))

    captured = matrix.get("captured_at_utc")
    if _parse_utc(str(captured)) is None:
        issues.append(Issue("MATRIX_TIME", "matrix captured_at_utc missing/invalid", "competition/matrix.json#/captured_at_utc"))

    dims = matrix.get("dimensions")
    if not isinstance(dims, list) or not dims:
        issues.append(Issue("MATRIX_DIMS", "matrix dimensions missing/invalid", "competition/matrix.json#/dimensions"))
        return None

    dim_ids: List[str] = []
    for i, d in enumerate(dims):
        if not isinstance(d, dict):
            issues.append(Issue("DIM_TYPE", "dimension must be an object", f"competition/matrix.json#/dimensions/{i}"))
            continue
        did = str(d.get("id", "")).strip()
        if not did:
            issues.append(Issue("DIM_ID", "dimension id missing", f"competition/matrix.json#/dimensions/{i}/id"))
            continue
        dim_ids.append(did)

    non_neg = matrix.get("non_negotiable_dimensions")
    if not isinstance(non_neg, list) or not non_neg:
        issues.append(Issue("MATRIX_NONNEG", "non_negotiable_dimensions missing/invalid", "competition/matrix.json#/non_negotiable_dimensions"))
        non_neg = []
    for did in non_neg:
        if str(did) not in dim_ids:
            issues.append(Issue("NONNEG_UNKNOWN", f"non-negotiable dimension not found in dimensions: {did}", "competition/matrix.json#/non_negotiable_dimensions"))

    tools = matrix.get("tools")
    if not isinstance(tools, list) or not tools:
        issues.append(Issue("MATRIX_TOOLS", "tools list missing/invalid", "competition/matrix.json#/tools"))
        return None

    return matrix  # validated enough for downstream checks


def _find_tool(matrix: Dict[str, Any], tool_id: str) -> Optional[Dict[str, Any]]:
    for t in matrix.get("tools", []):
        if isinstance(t, dict) and str(t.get("id")) == tool_id:
            return t
    return None


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Validate the SDDE competition parity pack.")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--out-dir", default="dist", help="Output dir for report (default: dist)")
    ap.add_argument("--policy", default="competition/policy.json", help="Policy path (default: competition/policy.json)")
    ap.add_argument("--strict", action="store_true", help="Fail (exit 1) on any issues.")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    out_dir = (root / args.out_dir).resolve()
    issues: List[Issue] = []

    policy = _load_policy(root, str(args.policy), issues)
    matrix_path = (root / policy["matrix_path"]).resolve()
    cm_path = (root / policy["countermeasures_path"]).resolve()
    landscape_path = (root / policy["landscape_path"]).resolve()

    _require_file(matrix_path, issues, "MATRIX_MISSING")
    _require_file(cm_path, issues, "COUNTERMEASURES_MISSING")
    _require_file(landscape_path, issues, "LANDSCAPE_MISSING")

    matrix_obj: Optional[Dict[str, Any]] = None
    if matrix_path.exists():
        try:
            raw = _read_json(matrix_path)
        except Exception as e:
            issues.append(Issue("MATRIX_PARSE", f"failed to parse matrix JSON: {e}", str(matrix_path)))
            raw = None
        matrix_obj = _validate_matrix(raw, issues) if raw is not None else None

    now = datetime.now(timezone.utc)
    captured_dt: Optional[datetime] = None
    if matrix_obj is not None:
        captured_dt = _parse_utc(str(matrix_obj.get("captured_at_utc", "")))

        if captured_dt is not None:
            if (captured_dt > now) and not bool(policy.get("allow_future_captured_at", False)):
                issues.append(Issue("MATRIX_FUTURE", f"matrix captured_at_utc is in the future: {captured_dt.isoformat()}", str(matrix_path)))
            else:
                age = now - captured_dt
                max_age_days = int(policy.get("max_age_days", 180))
                if age > timedelta(days=max_age_days):
                    issues.append(Issue("MATRIX_STALE", f"matrix is stale: age_days={age.days} > max_age_days={max_age_days}", str(matrix_path)))

        # SDDE OS must exist
        sdde = _find_tool(matrix_obj, "sdde_os")
        if sdde is None:
            issues.append(Issue("SDDE_MISSING", "matrix must include tool id 'sdde_os'", str(matrix_path) + "#/tools"))
        else:
            caps = sdde.get("capabilities", {})
            if not isinstance(caps, dict):
                issues.append(Issue("SDDE_CAPS", "sdde_os.capabilities must be an object", str(matrix_path) + "#/tools[sdde_os]/capabilities"))
                caps = {}

            # Non-negotiables must be yes
            for did in matrix_obj.get("non_negotiable_dimensions", []):
                val = str(caps.get(str(did), "unknown")).strip().lower()
                if val != "yes":
                    issues.append(Issue("NONNEG_FAIL", f"sdde_os must be 'yes' for non-negotiable dimension: {did} (got {val})", str(matrix_path) + f"#/tools[sdde_os]/capabilities/{did}"))

    # Countermeasures should mention each non-negotiable id at least once.
    if cm_path.exists() and matrix_obj is not None:
        try:
            cm_txt = _read_text(cm_path)
        except Exception as e:
            issues.append(Issue("COUNTERMEASURES_READ", f"failed to read countermeasures: {e}", str(cm_path)))
            cm_txt = ""
        for did in matrix_obj.get("non_negotiable_dimensions", []):
            if str(did) not in cm_txt:
                issues.append(Issue("COUNTERMEASURES_GAP", f"countermeasures missing dimension id: {did}", str(cm_path)))

    ok = len(issues) == 0
    report = {
        "schema": REPORT_SCHEMA,
        "captured_at_utc": _utc_now(),
        "root": str(root).replace("\\", "/"),
        "ok": ok,
        "policy": {
            "path": policy.get("_path", str((root / args.policy).resolve())),
            "present": bool(policy.get("_present", True)),
            "schema": POLICY_SCHEMA,
            "max_age_days": int(policy.get("max_age_days", 180)),
            "allow_future_captured_at": bool(policy.get("allow_future_captured_at", False)),
            "matrix_path": str(policy.get("matrix_path")),
            "countermeasures_path": str(policy.get("countermeasures_path")),
            "landscape_path": str(policy.get("landscape_path")),
        },
        "matrix": {
            "path": str(matrix_path).replace("\\", "/"),
            "captured_at_utc": str(matrix_obj.get("captured_at_utc")) if matrix_obj else None,
        },
        "issue_count": len(issues),
        "issues": [asdict(i) for i in issues],
    }

    out_path = out_dir / "competition_report.json"
    _write_json(out_path, report)

    if ok:
        print(f"OK: competition parity pack -> {out_path}")
        return 0

    print(f"FAIL: competition parity pack -> {out_path}")
    for i in issues[:50]:
        print(f"- {i.code}: {i.message} ({i.path})")
    if len(issues) > 50:
        print(f"and {len(issues)-50} more")

    return 1 if args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
