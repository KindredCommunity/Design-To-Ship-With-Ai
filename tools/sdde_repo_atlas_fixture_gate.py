#!/usr/bin/env python3
"""tools/sdde_repo_atlas_fixture_gate.py

Maintainer-oriented gate: prove the Repo Atlas tools can represent multiple repos.

This gate uses printed fixtures under tests/fixtures/ to scan a "multi-repo" workspace:
- repo root (.)
- tests/fixtures/repos/repo_alpha
- tests/fixtures/repos/repo_beta

It emits:
- dist/repo_atlas_fixture_atlas.json
- dist/repo_atlas_fixture_report.json

Stdlib-only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


ATLAS_SCHEMA = "sdde.repo_atlas.v1"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class Issue:
    code: str
    message: str
    path: str


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _run_scan(root: Path, policy_rel: str, out_rel: str) -> subprocess.CompletedProcess[str]:
    py = sys.executable
    cmd = [
        py,
        str((root / "tools" / "sdde_repo_atlas_scan.py").resolve()),
        "--root",
        str(root),
        "--policy",
        policy_rel,
        "--out",
        out_rel,
    ]
    return subprocess.run(cmd, cwd=str(root), text=True, capture_output=True)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="sdde_repo_atlas_fixture_gate.py")
    ap.add_argument("--root", default=".", help="repo root (default: .)")
    ap.add_argument("--policy", default="tests/fixtures/repo_atlas_fixture.policy.json", help="fixture policy path")
    ap.add_argument("--out-dir", default="dist", help="output directory (default: dist)")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    out_dir = (root / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    atlas_rel = "dist/repo_atlas_fixture_atlas.json"
    issues: List[Issue] = []

    proc = _run_scan(root, args.policy, atlas_rel)
    if proc.returncode != 0:
        issues.append(Issue("SCAN_FAIL", f"scan failed (rc={proc.returncode}): {proc.stderr.strip()}", atlas_rel))

    atlas_path = (root / atlas_rel).resolve()
    atlas: Dict[str, Any] = {}
    if not atlas_path.exists():
        issues.append(Issue("MISSING_ATLAS", "fixture atlas was not written", str(atlas_path)))
    else:
        try:
            obj = _read_json(atlas_path)
            if not isinstance(obj, dict):
                issues.append(Issue("ATLAS_TYPE", "atlas is not a JSON object", str(atlas_path)))
            else:
                atlas = obj
        except Exception as e:
            issues.append(Issue("ATLAS_READ", f"failed to read atlas: {e}", str(atlas_path)))

    repos = atlas.get("repositories") if isinstance(atlas, dict) else None
    if not isinstance(repos, list):
        issues.append(Issue("ATLAS_REPOS", "atlas.repositories missing or not a list", str(atlas_path) + "#/repositories"))
        repos_list: List[Dict[str, Any]] = []
    else:
        repos_list = [r for r in repos if isinstance(r, dict)]

    if atlas.get("schema") != ATLAS_SCHEMA:
        issues.append(Issue("ATLAS_SCHEMA", f"unexpected atlas schema: {atlas.get('schema')!r}", str(atlas_path) + "#/schema"))

    # Expect root + two fixture repos.
    expected = {
        "root": ".",
        "repo_alpha": "tests/fixtures/repos/repo_alpha",
        "repo_beta": "tests/fixtures/repos/repo_beta",
    }

    got_ids = {r.get("id") for r in repos_list if isinstance(r.get("id"), str)}
    for rid in expected.keys():
        if rid not in got_ids:
            issues.append(Issue("MISSING_REPO", f"missing repo id: {rid}", str(atlas_path) + "#/repositories"))

    # Validate repo paths for expected repos.
    by_id = {r.get("id"): r for r in repos_list if isinstance(r.get("id"), str)}
    for rid, exp_path in expected.items():
        r = by_id.get(rid)
        if not isinstance(r, dict):
            continue
        got_path = r.get("path")
        if got_path != exp_path:
            issues.append(Issue("REPO_PATH", f"repo {rid} path mismatch: expected {exp_path!r}, got {got_path!r}", str(atlas_path) + "#/repositories"))

        h = r.get("state_hash_sha256")
        if not isinstance(h, str) or len(h) < 16:
            issues.append(Issue("REPO_HASH", f"repo {rid} missing/invalid state_hash_sha256", str(atlas_path) + "#/repositories"))

    report = {
        "schema": "sdde.repo_atlas_fixture_report.v1",
        "captured_at_utc": _utc_now(),
        "ok": len(issues) == 0,
        "scan": {
            "returncode": proc.returncode,
            "stdout_tail": (proc.stdout[-400:] if proc.stdout else "").strip(),
            "stderr_tail": (proc.stderr[-400:] if proc.stderr else "").strip(),
        },
        "atlas_path": atlas_rel,
        "issue_count": len(issues),
        "issues": [asdict(i) for i in issues],
    }

    report_path = out_dir / "repo_atlas_fixture_report.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")

    if report["ok"]:
        print(f"PASS: repo atlas fixtures ok -> {report_path}")
        return 0
    print(f"FAIL: repo atlas fixtures failed -> {report_path}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
