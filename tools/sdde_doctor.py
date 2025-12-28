#!/usr/bin/env python3
"""tools/sdde_doctor.py — environment and repo sanity checks for beginners.

This is a "second set of eyes" tool. It answers:
- Am I in the right folder?
- Do I have a usable Python?
- Is the repo structure intact?
- Is my chosen AI mode consistent with my environment?
- Is dist/ writable?
- Do I have common beginner pitfalls (missing files, old Python) present?

Stdlib-only. Safe in offline mode.

Outputs:
- dist/doctor_report.json (or --json-out path)
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


REPORT_SCHEMA = "sdde.doctor.report.v1"


@dataclass
class Finding:
    severity: str  # "error" | "warn" | "info"
    code: str
    message: str
    hint: str = ""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _python_ok() -> Tuple[bool, str]:
    vi = sys.version_info
    return (vi.major, vi.minor) >= (3, 10), f"{vi.major}.{vi.minor}.{vi.micro}"


def _safe_env_get(name: str) -> str:
    # Do not print secrets. Only report presence and last-4 where appropriate.
    v = os.environ.get(name, "")
    if not v:
        return ""
    return f"<set:{len(v)}>"


def _git_info(repo: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {"present": False}
    if shutil.which("git") is None:
        return out

    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if head.returncode != 0:
            return out
        out["present"] = True
        out["head"] = head.stdout.strip()

        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(repo),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        out["dirty"] = bool(status.stdout.strip())
        out["status_porcelain_lines"] = len([ln for ln in status.stdout.splitlines() if ln.strip()])
        return out
    except Exception as e:
        return {"present": False, "error": str(e)}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="SDDE Doctor: environment and repo sanity checks.")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--out-dir", default="dist", help="Output directory (default: dist)")
    ap.add_argument("--json-out", default="", help="Write report to this path (overrides --out-dir)")
    ap.add_argument("--strict", action="store_true", help="Treat warnings as errors (exit 1).")
    args = ap.parse_args(argv)

    repo = Path(args.repo).resolve()
    out_dir = (repo / args.out_dir).resolve()
    json_out = Path(args.json_out).resolve() if args.json_out else (out_dir / "doctor_report.json")

    findings: List[Finding] = []

    ok_py, py_ver = _python_ok()
    if not ok_py:
        findings.append(
            Finding(
                severity="error",
                code="PYTHON_TOO_OLD",
                message=f"Python {py_ver} is too old. SDDE requires Python 3.10+ (recommended 3.11+).",
                hint="Use Codespaces / Dev Container, or install Python 3.11+ and rerun.",
            )
        )
    else:
        findings.append(Finding(severity="info", code="PYTHON_OK", message=f"Python {py_ver} detected."))

    # Folder sanity: we expect tools/ and contracts/ at repo root.
    required_dirs = ["tools", "contracts", "blueprint"]
    for d in required_dirs:
        if not (repo / d).exists():
            findings.append(
                Finding(
                    severity="error",
                    code="MISSING_DIR",
                    message=f"Missing required directory: {d}/",
                    hint="Ensure you are in the SDDE OS repo root (the folder that contains tools/).",
                )
            )

    required_files = [
        "tools/sdde_verify.py",
        "contracts/manifest.json",
        "contracts/manifest.policy.json",
    ]
    for f in required_files:
        if not (repo / f).exists():
            findings.append(
                Finding(
                    severity="error",
                    code="MISSING_FILE",
                    message=f"Missing required file: {f}",
                    hint="If you cloned the repo, pull the latest changes. If you extracted from the book, re-run extraction.",
                )
            )

    # dist writability
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        probe = out_dir / ".doctor_write_probe"
        probe.write_text("ok\n", encoding="utf-8")
        probe.unlink(missing_ok=True)
        findings.append(Finding(severity="info", code="DIST_WRITABLE", message=f"dist/ writable: {out_dir}"))
    except Exception as e:
        findings.append(
            Finding(
                severity="error",
                code="DIST_NOT_WRITABLE",
                message=f"Cannot write to dist directory: {out_dir} ({e})",
                hint="Check filesystem permissions; avoid read-only mounts; try a fresh workspace.",
            )
        )

    # AI mode sanity (no secrets printed)
    ai_mode = os.environ.get("AI_MODE", "").strip().lower() or "hosted"
    if ai_mode not in ("hosted", "local", "offline"):
        findings.append(
            Finding(
                severity="warn",
                code="AI_MODE_UNKNOWN",
                message=f"AI_MODE={ai_mode!r} is not one of hosted/local/offline.",
                hint="Set AI_MODE to hosted, local, or offline.",
            )
        )
    else:
        findings.append(Finding(severity="info", code="AI_MODE", message=f"AI_MODE={ai_mode}"))

    if ai_mode == "hosted":
        key_presence = _safe_env_get("OPENAI_API_KEY")
        if not key_presence:
            findings.append(
                Finding(
                    severity="warn",
                    code="OPENAI_API_KEY_MISSING",
                    message="OPENAI_API_KEY is not set (hosted mode).",
                    hint="Run Connect AI in the Workbench Wizard, or export OPENAI_API_KEY, or switch to AI_MODE=offline.",
                )
            )
        else:
            findings.append(Finding(severity="info", code="OPENAI_API_KEY_SET", message="OPENAI_API_KEY is set."))

    if ai_mode == "local":
        base = os.environ.get("AI_BASE_URL", "").strip()
        if not base:
            findings.append(
                Finding(
                    severity="warn",
                    code="AI_BASE_URL_MISSING",
                    message="AI_BASE_URL is not set (local mode).",
                    hint="Set AI_BASE_URL to your local OpenAI-compatible endpoint, or switch to hosted/offline.",
                )
            )
        else:
            findings.append(Finding(severity="info", code="AI_BASE_URL_SET", message="AI_BASE_URL is set."))

    git = _git_info(repo)
    if git.get("present"):
        findings.append(Finding(severity="info", code="GIT_HEAD", message=f"git HEAD: {git.get('head','')}"))
        if git.get("dirty"):
            findings.append(
                Finding(
                    severity="warn",
                    code="GIT_DIRTY",
                    message=f"Working tree has uncommitted changes ({git.get('status_porcelain_lines',0)} paths).",
                    hint="This is fine while experimenting; for reproducibility, commit or stash before publishing.",
                )
            )
    else:
        findings.append(Finding(severity="info", code="GIT_NOT_AVAILABLE", message="git not detected (or not a git repo)."))

    # Determine overall status
    has_error = any(f.severity == "error" for f in findings)
    has_warn = any(f.severity == "warn" for f in findings)
    status = "pass"
    exit_code = 0

    if has_error:
        status = "fail"
        exit_code = 1
    elif has_warn and args.strict:
        status = "fail"
        exit_code = 1
    elif has_warn:
        status = "warn"

    report = {
        "schema": REPORT_SCHEMA,
        "captured_at_utc": _utc_now_iso(),
        "repo": str(repo).replace("\\", "/"),
        "out_dir": str(out_dir).replace("\\", "/"),
        "status": status,
        "strict": bool(args.strict),
        "findings": [asdict(f) for f in findings],
    }

    _write_json(json_out, report)

    # Minimal CLI feedback
    print(f"SDDE Doctor: {status.upper()} — report: {json_out}")
    for f in findings:
        if f.severity in ("error", "warn"):
            msg = f"{f.severity.upper()} {f.code}: {f.message}"
            if f.hint:
                msg += f" (hint: {f.hint})"
            print(msg)

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
