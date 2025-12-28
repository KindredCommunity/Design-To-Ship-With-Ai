#!/usr/bin/env python3
"""tools/sdde_repo_atlas_gate.py

Gate: validate the repo atlas and its freshness.

Why:
- A serious workbench may contain multiple repos (or a monorepo with multiple roots).
- SDDE needs a deterministic, auditable map of repo state so downstream tools can reason safely.

Stdlib-only.

Validates:
- contracts/repo_atlas.policy.json (schema=sdde.repo_atlas.policy.v1)
- schemas/repo_atlas.schema.json ($id=sdde.repo_atlas.v1) presence
- schemas/repo_atlas_policy.schema.json ($id=sdde.repo_atlas.policy.v1) presence
- atlas.json exists and is fresh (or auto-scanned when allowed)

Outputs:
- <out-dir>/repo_atlas_report.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


ATLAS_SCHEMA = "sdde.repo_atlas.v1"
POLICY_SCHEMA = "sdde.repo_atlas.policy.v1"

SCHEMA_FILES = {
    ATLAS_SCHEMA: "schemas/repo_atlas.schema.json",
    POLICY_SCHEMA: "schemas/repo_atlas_policy.schema.json",
}


@dataclass
class Issue:
    code: str
    message: str
    path: str


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso(ts: str) -> Optional[datetime]:
    try:
        if ts.endswith("Z"):
            return datetime.fromisoformat(ts[:-1] + "+00:00")
        return datetime.fromisoformat(ts)
    except Exception:
        return None


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _read_schema_id(path: Path) -> str:
    obj = _read_json(path)
    if isinstance(obj, dict) and isinstance(obj.get("$id"), str):
        return obj["$id"]
    return ""


def _run_autoscan(repo_root: Path, policy_path: str, atlas_path: str) -> Tuple[int, str]:
    py = sys.executable
    cmd = [
        py,
        str(repo_root / "tools" / "sdde_repo_atlas_scan.py"),
        "--root",
        ".",
        "--policy",
        policy_path,
        "--out",
        atlas_path,
    ]
    try:
        p = subprocess.run(cmd, cwd=str(repo_root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
        return p.returncode, p.stdout
    except Exception as e:
        return 1, str(e)


def _validate_policy(obj: Any, path: str, issues: List[Issue]) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        issues.append(Issue("POLICY_NOT_OBJECT", "policy must be a JSON object", path))
        return {}
    if obj.get("schema") != POLICY_SCHEMA:
        issues.append(Issue("POLICY_SCHEMA", f"unexpected policy schema: {obj.get('schema')!r}", path))
        return {}
    return obj


def _validate_atlas(obj: Any, path: str, issues: List[Issue]) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        issues.append(Issue("ATLAS_NOT_OBJECT", "atlas must be a JSON object", path))
        return {}
    if obj.get("schema") != ATLAS_SCHEMA:
        issues.append(Issue("ATLAS_SCHEMA", f"unexpected atlas schema: {obj.get('schema')!r}", path))
        return {}
    repos = obj.get("repositories")
    if not isinstance(repos, list) or not repos:
        issues.append(Issue("ATLAS_REPOS", "repositories must be a non-empty array", path + "#/repositories"))
        return {}
    for i, r in enumerate(repos):
        rp = f"{path}#/repositories/{i}"
        if not isinstance(r, dict):
            issues.append(Issue("REPO_NOT_OBJECT", "repository entry must be an object", rp))
            continue
        for k in ["id", "path", "kind", "state_hash_sha256", "captured_at_utc"]:
            v = r.get(k)
            if not isinstance(v, str) or not v.strip():
                issues.append(Issue("REPO_FIELD", f"missing/invalid {k}", rp + f"/{k}"))
        kind = r.get("kind")
        if kind not in ("git", "dir"):
            issues.append(Issue("REPO_KIND", f"invalid kind: {kind!r}", rp + "/kind"))
    return obj


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="sdde_repo_atlas_gate.py")
    ap.add_argument("--root", default=".", help="repo root (default: .)")
    ap.add_argument("--policy", default="contracts/repo_atlas.policy.json", help="policy path")
    ap.add_argument("--atlas", default="atlas.json", help="atlas path")
    ap.add_argument("--out-dir", default="dist", help="output directory for report")
    ap.add_argument("--strict", action="store_true", help="fail on any issue")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    out_dir = (root / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    issues: List[Issue] = []

    # schema file presence + $id sanity
    for sid, rel in SCHEMA_FILES.items():
        sp = root / rel
        if not sp.exists():
            issues.append(Issue("MISSING_SCHEMA_FILE", f"missing schema file: {rel}", str(sp)))
            continue
        got = _read_schema_id(sp)
        if got != sid:
            issues.append(Issue("SCHEMA_ID", f"schema $id mismatch: expected {sid}, got {got!r}", str(sp)))

    policy_path = root / args.policy
    if not policy_path.exists():
        issues.append(Issue("MISSING_POLICY", f"missing policy: {args.policy}", str(policy_path)))
        policy: Dict[str, Any] = {}
    else:
        try:
            policy = _validate_policy(_read_json(policy_path), str(policy_path), issues)
        except Exception as e:
            issues.append(Issue("POLICY_READ", f"failed to read policy: {e}", str(policy_path)))
            policy = {}

    atlas_path = root / args.atlas
    allow_autoscan = bool(policy.get("allow_autoscan", False))
    max_age_days = int(policy.get("max_age_days", 7)) if policy else 7

    autoscan: Dict[str, Any] = {
        "performed": False,
        "reason": None,
        "rc": None,
        "stdout_tail": None,
    }

    def _maybe_autoscan(reason: str) -> None:
        nonlocal autoscan
        if not allow_autoscan or autoscan["performed"]:
            return
        rc, out = _run_autoscan(root, args.policy, args.atlas)
        tail = out[-400:] if len(out) > 400 else out
        autoscan = {
            "performed": True,
            "reason": reason,
            "rc": rc,
            "stdout_tail": tail.strip(),
        }
        if rc != 0:
            issues.append(Issue("AUTOSCAN_FAIL", f"autoscan failed (rc={rc})", str(atlas_path)))

    # Autoscan when allowed (missing or stale atlas).
    if allow_autoscan and not atlas_path.exists():
        _maybe_autoscan("missing")

    if allow_autoscan and atlas_path.exists():
        try:
            raw = _read_json(atlas_path)
            ts = raw.get("captured_at_utc") if isinstance(raw, dict) else None
            dt = _parse_iso(ts) if isinstance(ts, str) else None
            if dt is None:
                _maybe_autoscan("invalid_timestamp")
            else:
                age = datetime.now(timezone.utc) - dt
                if age > timedelta(days=max_age_days):
                    _maybe_autoscan("stale")
        except Exception:
            _maybe_autoscan("unreadable")

    if not atlas_path.exists():
        issues.append(Issue("MISSING_ATLAS", f"missing atlas: {args.atlas}", str(atlas_path)))
        atlas: Dict[str, Any] = {}
    else:
        try:
            atlas = _validate_atlas(_read_json(atlas_path), str(atlas_path), issues)
        except Exception as e:
            issues.append(Issue("ATLAS_READ", f"failed to read atlas: {e}", str(atlas_path)))
            atlas = {}

    # freshness
    now = datetime.now(timezone.utc)
    refreshed_ts = atlas.get("captured_at_utc") if isinstance(atlas, dict) else None
    refreshed_dt = _parse_iso(refreshed_ts) if isinstance(refreshed_ts, str) else None
    if refreshed_dt is None:
        issues.append(Issue("ATLAS_TIME", "atlas captured_at_utc missing or invalid", str(atlas_path) + "#/captured_at_utc"))
    else:
        age = now - refreshed_dt
        if age > timedelta(days=max_age_days):
            issues.append(Issue("ATLAS_STALE", f"atlas is stale: age_days={age.days} > max_age_days={max_age_days}", str(atlas_path)))
    report = {
        "schema": "sdde.repo_atlas_report.v1",
        "captured_at_utc": _utc_now(),
        "root": str(root),
        "ok": len(issues) == 0,
        "policy": {
            "path": args.policy,
            "max_age_days": max_age_days,
            "allow_autoscan": allow_autoscan,
        },
        "autoscan": autoscan,
        "atlas_path": args.atlas,
        "issue_count": len(issues),
        "issues": [asdict(i) for i in issues],
    }

    out_path = out_dir / "repo_atlas_report.json"
    _write_json(out_path, report)

    if report["ok"]:
        print(f"OK: repo atlas gate passed -> {out_path}")
        return 0

    print(f"FAIL: repo atlas gate failed -> {out_path}")
    for i in issues[:50]:
        print(f"- {i.code}: {i.message} ({i.path})")
    if len(issues) > 50:
        print(f"and {len(issues)-50} more")
    return 1 if args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
