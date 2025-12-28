#!/usr/bin/env python3
# tools/kernel_upgrade.py — kernel upgrade helper (stdlib-only).
#
# Two modes:
#   1) Readiness report (default): validate contracts/manifest.json required_paths + required_tools exist.
#   2) Verified swap: validate a candidate file, back up the target, then install the candidate.
#
# This tool exists to make "SDDE OS can upgrade itself" a disciplined, auditable operation.

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _load_json(path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"missing file: {path}"
    except json.JSONDecodeError as e:
        return None, f"invalid json: {path}: {e}"


def _is_within(root: Path, p: Path) -> bool:
    try:
        rp = p.resolve()
        rr = root.resolve()
        return rr == rp or rr in rp.parents
    except Exception:
        return False


def _rel(root: Path, p: Path) -> str:
    try:
        return str(p.resolve().relative_to(root.resolve()))
    except Exception:
        return str(p)


def _syntax_check_python(source_path: Path, source_bytes: bytes) -> Optional[str]:
    # Compile only; do not execute.
    try:
        text = source_bytes.decode("utf-8")
    except UnicodeDecodeError as e:
        return f"python file is not valid UTF-8: {e}"
    try:
        compile(text, str(source_path), "exec")
        return None
    except SyntaxError as e:
        return f"syntax error: {e.msg} (line {e.lineno}, col {e.offset})"


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _readiness_mode(repo_root: Path, manifest_path: Path, out_path: Path) -> int:
    manifest, err = _load_json(manifest_path)
    if err is not None or manifest is None:
        report = {
            "schema": "sdde.kernel_upgrade.readiness.v1",
            "captured_at_utc": utc_now_iso(),
            "ok": False,
            "repo_root": str(repo_root),
            "manifest": str(manifest_path),
            "missing": [],
            "issues": [err or "unknown error reading manifest"],
        }
        _ensure_parent(out_path)
        out_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"[kernel_upgrade] FAIL: cannot read manifest ({out_path})")
        return 1

    required_paths = manifest.get("required_paths", [])
    required_tools = manifest.get("required_tools", [])
    required: List[str] = []
    if isinstance(required_paths, list):
        required += [str(x) for x in required_paths if isinstance(x, str)]
    if isinstance(required_tools, list):
        required += [str(x) for x in required_tools if isinstance(x, str)]

    missing: List[str] = []
    for rel in required:
        p = (repo_root / rel).resolve()
        if not p.exists():
            missing.append(rel)

    ok = len(missing) == 0
    report = {
        "schema": "sdde.kernel_upgrade.readiness.v1",
        "captured_at_utc": utc_now_iso(),
        "ok": ok,
        "repo_root": str(repo_root),
        "manifest": str(manifest_path),
        "missing": missing,
        "counts": {"required": len(required), "missing": len(missing)},
    }

    _ensure_parent(out_path)
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if not ok:
        print(f"[kernel_upgrade] FAIL: {len(missing)} missing required files/tools (see {out_path})")
        return 1

    print(f"[kernel_upgrade] PASS: repo satisfies manifest. Report: {out_path}")
    return 0


def _swap_mode(
    repo_root: Path,
    candidate_path: Path,
    target_path: Path,
    backup_dir: Path,
    report_path: Path,
    dry_run: bool,
    allow_outside_root: bool,
) -> int:
    issues: List[str] = []
    checks: Dict[str, Any] = {}

    cand = candidate_path if candidate_path.is_absolute() else (repo_root / candidate_path)
    tgt = target_path if target_path.is_absolute() else (repo_root / target_path)

    cand = cand.resolve()
    tgt = tgt.resolve()

    if not cand.exists():
        issues.append(f"candidate does not exist: {cand}")
    if not cand.is_file():
        issues.append(f"candidate is not a file: {cand}")

    if not tgt.exists():
        issues.append(f"target does not exist: {tgt} (refusing to create)")
    if tgt.exists() and not tgt.is_file():
        issues.append(f"target is not a file: {tgt}")

    if not allow_outside_root:
        if not _is_within(repo_root, cand):
            issues.append(f"candidate is outside repo root (use --allow-outside-root to override): {cand}")
        if not _is_within(repo_root, tgt):
            issues.append(f"target is outside repo root (refusing): {tgt}")

    cand_bytes: bytes = b""
    if not issues:
        try:
            cand_bytes = cand.read_bytes()
        except Exception as e:
            issues.append(f"failed to read candidate: {e!r}")

    # Syntax check candidate if it looks like python.
    if not issues and cand.suffix == ".py":
        err = _syntax_check_python(cand, cand_bytes)
        checks["python_syntax_ok"] = err is None
        if err is not None:
            issues.append(err)

    ok = len(issues) == 0
    backup_path: Optional[Path] = None

    if ok:
        ts = utc_now_iso().replace(":", "").replace("-", "")
        bdir = backup_dir if backup_dir.is_absolute() else (repo_root / backup_dir)
        bdir = bdir.resolve()
        if not allow_outside_root and not _is_within(repo_root, bdir):
            issues.append(f"backup dir is outside repo root (refusing): {bdir}")
            ok = False
        else:
            backup_path = bdir / f"{tgt.name}.bak_{ts}"
            if not dry_run:
                try:
                    bdir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(tgt, backup_path)
                except Exception as e:
                    issues.append(f"failed to write backup: {e!r}")
                    ok = False

    if ok and not dry_run:
        try:
            # Write candidate bytes to a temp file alongside target, then atomic replace.
            tmp = tgt.with_name(tgt.name + ".tmp_kernel_upgrade")
            tmp.write_bytes(cand_bytes if cand_bytes.endswith(b"\n") else cand_bytes + b"\n")
            os.replace(tmp, tgt)
        except Exception as e:
            issues.append(f"failed to install candidate: {e!r}")
            ok = False

    # Post-check target python syntax if installed.
    if ok and tgt.suffix == ".py" and not dry_run:
        try:
            post_bytes = tgt.read_bytes()
            err = _syntax_check_python(tgt, post_bytes)
            checks["post_python_syntax_ok"] = err is None
            if err is not None:
                issues.append(f"post-install syntax check failed: {err}")
                ok = False
        except Exception as e:
            issues.append(f"post-install read failed: {e!r}")
            ok = False

    report = {
        "schema": "sdde.kernel_upgrade.swap.v1",
        "captured_at_utc": utc_now_iso(),
        "ok": ok and len(issues) == 0,
        "dry_run": bool(dry_run),
        "repo_root": str(repo_root),
        "candidate": str(cand),
        "target": str(tgt),
        "backup": str(backup_path) if backup_path else None,
        "checks": checks,
        "issues": issues,
    }

    _ensure_parent(report_path)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if report["ok"]:
        if dry_run:
            print(f"[kernel_upgrade] DRY-RUN PASS: would install {_rel(repo_root, cand)} -> {_rel(repo_root, tgt)} (report: {report_path})")
        else:
            print(f"[kernel_upgrade] PASS: installed {_rel(repo_root, cand)} -> {_rel(repo_root, tgt)} (report: {report_path})")
        return 0

    print(f"[kernel_upgrade] FAIL: upgrade not applied (report: {report_path})")
    return 1


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description="SDDE kernel upgrade helper (stdlib-only).")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")

    # Swap mode arguments (if provided, we run swap mode).
    ap.add_argument("--candidate", default="", help="Candidate file to install (e.g., dist/council_v2.py)")
    ap.add_argument("--target", default="", help="Target file to replace (e.g., tools/council.py)")
    ap.add_argument("--backup-dir", default="artifacts/backups/kernel_upgrade", help="Backup directory (default: artifacts/backups/kernel_upgrade)")
    ap.add_argument("--report", default="", help="Report path (default depends on mode)")
    ap.add_argument("--dry-run", action="store_true", help="Validate and prepare, but do not write files")
    ap.add_argument("--allow-outside-root", action="store_true", help="Allow candidate outside repo root (still refuses target outside root)")

    # Readiness mode arguments
    ap.add_argument("--manifest", default="contracts/manifest.json", help="Contracts manifest path (default: contracts/manifest.json)")
    ap.add_argument("--out", default="", help="Readiness report path (default: artifacts/reports/kernel_upgrade_readiness.json)")

    args = ap.parse_args(argv)
    repo_root = Path(args.repo).resolve()

    swap_mode = bool(args.candidate.strip() or args.target.strip())
    if swap_mode:
        if not (args.candidate.strip() and args.target.strip()):
            print("[kernel_upgrade] FAIL: swap mode requires both --candidate and --target")
            return 2

        report = args.report.strip() or "artifacts/reports/kernel_upgrade_swap.json"
        return _swap_mode(
            repo_root=repo_root,
            candidate_path=Path(args.candidate),
            target_path=Path(args.target),
            backup_dir=Path(args.backup_dir),
            report_path=(repo_root / report) if not Path(report).is_absolute() else Path(report),
            dry_run=bool(args.dry_run),
            allow_outside_root=bool(args.allow_outside_root),
      )

    # Readiness mode (default)
    out = args.out.strip() or "artifacts/reports/kernel_upgrade_readiness.json"
    manifest_path = Path(args.manifest)
    manifest_path = manifest_path if manifest_path.is_absolute() else (repo_root / manifest_path)
    out_path = Path(out)
    out_path = out_path if out_path.is_absolute() else (repo_root / out_path)
    return _readiness_mode(repo_root=repo_root, manifest_path=manifest_path, out_path=out_path)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
