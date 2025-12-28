#!/usr/bin/env python3
"""    SDDE Contracts Manifest Gate (stdlib-only).

Purpose
- Prevent silent drift across manuscript builds by enforcing a required set of
  contract files and gate scripts.
- Optionally enforce a *policy floor* that prevents weakening the manifest by accident
  (for example: removing the interop rules contract or plane gates from the required set).

Typical usage
- After extracting the printed repo tree from the manuscript, run:

    python3 tools/sdde_contracts_manifest_gate.py \
      --root extracted_repo \
      --manifest contracts/manifest.json \
      --policy contracts/manifest.policy.json \
      --out-dir dist

Outputs
- dist/contracts_manifest_report.json

Exit codes
- 0: pass
- 2: fail (missing required items or policy violations)
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def _utc_now_iso() -> str:
    return (
        _dt.datetime.now(tz=_dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


@dataclass(frozen=True)
class MissingItem:
    kind: str
    path: str


@dataclass(frozen=True)
class WarningItem:
    code: str
    message: str
    path: Optional[str] = None


def _load_json(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def _norm_rel(rel: str) -> str:
    return str(Path(rel)).replace(os.sep, "/")


def _as_str_list(x: Any) -> Tuple[List[str], List[WarningItem]]:
    warns: List[WarningItem] = []
    if not isinstance(x, list):
        warns.append(WarningItem(code="bad_type", message="expected a list"))
        return [], warns
    out: List[str] = []
    for item in x:
        if not isinstance(item, str) or not item.strip():
            warns.append(WarningItem(code="bad_item", message="list contains a non-string or empty item"))
            continue
        out.append(item.strip())
    return out, warns


def _dedupe(items: List[str]) -> Tuple[List[str], List[str]]:
    seen: Set[str] = set()
    dups: List[str] = []
    out: List[str] = []
    for s in items:
        if s in seen:
            dups.append(s)
            continue
        seen.add(s)
        out.append(s)
    return out, dups


def _write_report(path: Path, report: Dict[str, Any]) -> None:
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".", help="Root of extracted repo (default: .)")
    ap.add_argument("--manifest", default="contracts/manifest.json", help="Manifest path relative to root")
    ap.add_argument("--policy", default="", help="Optional policy path relative to root (enforces a required floor)")
    ap.add_argument("--out-dir", default="dist", help="Directory to write reports")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    manifest_path = (root / args.manifest).resolve()
    policy_path = (root / args.policy).resolve() if str(args.policy).strip() else None
    out_dir = (root / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    missing: List[MissingItem] = []
    warnings: List[WarningItem] = []

    report: Dict[str, Any] = {
        "schema_version": "sdde.contracts_manifest_report.v1",
        "generated_at_utc": _utc_now_iso(),
        "root": _norm_rel(str(root)),
        "manifest": _norm_rel(str(Path(args.manifest))),
        "policy": _norm_rel(str(Path(args.policy))) if str(args.policy).strip() else "",
        "ok": False,
        "missing": [],
        "warnings": [],
        "counts": {},
        "checks": {
            "manifest_schema": {"ok": False, "expected": "sdde.contracts_manifest.v1", "actual": None},
            "policy_schema": {"ok": True, "expected": "sdde.contracts_manifest_policy.v1", "actual": None},
            "policy_floor": {"ok": True, "missing_from_manifest": {"paths": [], "tools": []}},
        },
    }

    if not manifest_path.exists():
        missing.append(MissingItem(kind="manifest", path=_norm_rel(str(Path(args.manifest)))))
        report["missing"] = [asdict(m) for m in missing]
        report["warnings"] = [asdict(w) for w in warnings]
        report["counts"] = {"required_paths": 0, "required_tools": 0, "missing": len(missing)}
        report["note"] = "Manifest file not found; cannot validate required paths/tools."
        _write_report(out_dir / "contracts_manifest_report.json", report)
        return 2

    manifest = _load_json(manifest_path)
    if not isinstance(manifest, dict):
        missing.append(MissingItem(kind="manifest", path=_norm_rel(str(Path(args.manifest)))))
        report["missing"] = [asdict(m) for m in missing]
        report["warnings"] = [asdict(w) for w in warnings]
        report["counts"] = {"required_paths": 0, "required_tools": 0, "missing": len(missing)}
        report["note"] = "Manifest JSON is not an object."
        _write_report(out_dir / "contracts_manifest_report.json", report)
        return 2

    schema = manifest.get("schema_version")
    report["checks"]["manifest_schema"]["actual"] = schema
    report["checks"]["manifest_schema"]["ok"] = schema == "sdde.contracts_manifest.v1"

    if not report["checks"]["manifest_schema"]["ok"]:
        missing.append(MissingItem(kind="manifest_schema", path=_norm_rel(str(Path(args.manifest)))))

    required_paths_raw = manifest.get("required_paths", [])
    required_tools_raw = manifest.get("required_tools", [])

    required_paths, warns1 = _as_str_list(required_paths_raw)
    required_tools, warns2 = _as_str_list(required_tools_raw)
    warnings.extend(warns1)
    warnings.extend(warns2)

    required_paths, dup_paths = _dedupe(required_paths)
    required_tools, dup_tools = _dedupe(required_tools)

    for d in dup_paths:
        warnings.append(WarningItem(code="duplicate_required_path", message="duplicate entry in required_paths", path=d))
    for d in dup_tools:
        warnings.append(WarningItem(code="duplicate_required_tool", message="duplicate entry in required_tools", path=d))

    # Existence checks
    for rel in required_paths:
        p = root / rel
        if not p.exists():
            missing.append(MissingItem(kind="path", path=_norm_rel(rel)))

    for rel in required_tools:
        p = root / rel
        if not p.exists():
            missing.append(MissingItem(kind="tool", path=_norm_rel(rel)))

    # Optional policy floor
    if policy_path is not None:
        if not policy_path.exists():
            missing.append(MissingItem(kind="policy_missing", path=_norm_rel(str(Path(args.policy)))))
            report["checks"]["policy_schema"]["ok"] = False
        else:
            policy = _load_json(policy_path)
            if not isinstance(policy, dict):
                missing.append(MissingItem(kind="policy_bad_json", path=_norm_rel(str(Path(args.policy)))))
                report["checks"]["policy_schema"]["ok"] = False
            else:
                ps = policy.get("schema_version")
                report["checks"]["policy_schema"]["actual"] = ps
                report["checks"]["policy_schema"]["ok"] = ps == "sdde.contracts_manifest_policy.v1"
                if not report["checks"]["policy_schema"]["ok"]:
                    missing.append(MissingItem(kind="policy_schema", path=_norm_rel(str(Path(args.policy)))))

                must_paths, wp = _as_str_list(policy.get("must_include_paths", []))
                must_tools, wt = _as_str_list(policy.get("must_include_tools", []))
                warnings.extend([WarningItem(code="policy_" + w.code, message=w.message) for w in (wp + wt)])

                missing_from_manifest_paths = [p for p in must_paths if p not in required_paths]
                missing_from_manifest_tools = [t for t in must_tools if t not in required_tools]

                if missing_from_manifest_paths or missing_from_manifest_tools:
                    report["checks"]["policy_floor"]["ok"] = False
                    report["checks"]["policy_floor"]["missing_from_manifest"]["paths"] = [_norm_rel(p) for p in missing_from_manifest_paths]
                    report["checks"]["policy_floor"]["missing_from_manifest"]["tools"] = [_norm_rel(t) for t in missing_from_manifest_tools]
                    for p in missing_from_manifest_paths:
                        missing.append(MissingItem(kind="policy_floor_path", path=_norm_rel(p)))
                    for t in missing_from_manifest_tools:
                        missing.append(MissingItem(kind="policy_floor_tool", path=_norm_rel(t)))

    report["missing"] = [asdict(m) for m in missing]
    report["warnings"] = [asdict(w) for w in warnings]
    report["counts"] = {
        "required_paths": len(required_paths),
        "required_tools": len(required_tools),
        "missing": len(missing),
        "warnings": len(warnings),
    }
    report["ok"] = len(missing) == 0

    _write_report(out_dir / "contracts_manifest_report.json", report)
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
