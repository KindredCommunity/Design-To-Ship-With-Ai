#!/usr/bin/env python3
"""tools/sdde_debug_bundle.py — create a redacted debug bundle for support.

Beginners get stuck on environment issues. When that happens, the fastest path to help is a
single portable bundle that contains:

- gate reports under dist/ (JSON)
- doctor report (if present; otherwise generated)
- the key contracts and intent artefacts (never secrets)
- optional git metadata (HEAD + status), if git is available

This tool is conservative:
- It refuses to include obvious secrets (.env, .sdde/secrets.json, private keys).
- It scans included text for common secret patterns and skips files that look risky.
- It caps per-file and total size so bundles stay shareable.

Stdlib-only. Safe in offline mode.

Outputs:
- dist/debug_bundle_YYYYMMDDTHHMMSSZ.zip
- dist/debug_bundle_manifest.json (also embedded in the ZIP)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


MANIFEST_SCHEMA = "sdde.debug_bundle.manifest.v1"

# Conservative deny-list (paths)
DENY_PATH_SUBSTRINGS = [
    "/.env",
    "\\.env",
    "/.sdde/secrets.json",
    "\\.sdde\\secrets.json",
    "id_rsa",
    "id_ed25519",
    ".pem",
    ".p12",
    ".key",
]

# Conservative deny-list (content patterns)
SECRET_PATTERNS = [
    re.compile(r"OPENAI_API_KEY\s*="),
    re.compile(r"sk-[A-Za-z0-9]{10,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),  # AWS access key id pattern
    re.compile(r"-----BEGIN (RSA|EC|OPENSSH|PRIVATE) KEY-----"),
]


@dataclass
class IncludedFile:
    path: str
    size_bytes: int
    sha256: str


@dataclass
class SkippedFile:
    path: str
    reason: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_text_best_effort(p: Path, max_bytes: int = 200_000) -> str:
    try:
        b = p.read_bytes()
        if len(b) > max_bytes:
            b = b[:max_bytes]
        return b.decode("utf-8", errors="replace")
    except Exception:
        return ""


def _is_denied_path(rel: str) -> bool:
    normalized = rel.replace("\\", "/")
    for s in DENY_PATH_SUBSTRINGS:
        if s.replace("\\", "/") in normalized:
            return True
    return False


def _looks_like_secret(text: str) -> bool:
    for rx in SECRET_PATTERNS:
        if rx.search(text):
            return True
    return False


def _git_metadata(repo: Path) -> Dict[str, str]:
    if shutil.which("git") is None:
        return {}
    meta: Dict[str, str] = {}
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if head.returncode == 0:
            meta["git_head"] = head.stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(repo),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if status.returncode == 0:
            meta["git_status_porcelain"] = status.stdout
    except Exception:
        return meta
    return meta


def _write_json(p: Path, obj: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _run_doctor(repo: Path, dist: Path) -> Path:
    doctor = repo / "tools" / "sdde_doctor.py"
    out = dist / "doctor_report.json"
    if not doctor.exists():
        return out
    try:
        subprocess.run([sys.executable, str(doctor), "--repo", str(repo), "--out-dir", str(dist)], check=False)
    except Exception:
        pass
    return out


def _collect_candidate_paths(repo: Path, dist: Path) -> List[Path]:
    candidates: List[Path] = []

    def add_glob(glob_pat: str) -> None:
        for p in repo.glob(glob_pat):
            if p.is_file():
                candidates.append(p)

    # Reports first
    add_glob(str(dist.relative_to(repo)) + "/*.json" if dist.is_relative_to(repo) else "dist/*.json")
    add_glob("dist/*.txt")
    add_glob("dist/*.log")
    add_glob("dist/*.md")

    # Core contracts and intent artefacts
    add_glob("contracts/*.json")
    add_glob("blueprint/*.json")
    add_glob("interop/*.json")
    add_glob("evidence/ledger.json")
    add_glob("ux/*.json")
    add_glob("design/*.json")

    # Keep it deterministic: de-dupe by resolved path
    uniq: Dict[str, Path] = {}
    for p in candidates:
        try:
            rp = str(p.resolve())
        except Exception:
            rp = str(p)
        uniq[rp] = p
    return list(uniq.values())


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Create a redacted SDDE debug bundle ZIP.")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--dist", default="dist", help="Dist directory relative to repo (default: dist)")
    ap.add_argument("--out", default="", help="Output zip path (default: dist/debug_bundle_<utc>.zip)")
    ap.add_argument("--max-file-bytes", type=int, default=800_000, help="Skip files larger than this (default: 800000)")
    ap.add_argument("--max-total-bytes", type=int, default=4_000_000, help="Stop after this total (default: 4000000)")
    args = ap.parse_args(argv)

    repo = Path(args.repo).resolve()
    dist = (repo / args.dist).resolve()
    dist.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y%m%dT%H%M%SZ")
    out_zip = Path(args.out).resolve() if args.out else (dist / f"debug_bundle_{ts}.zip")

    # Ensure doctor report exists (best effort)
    doctor_report = dist / "doctor_report.json"
    if not doctor_report.exists():
        _run_doctor(repo, dist)

    skipped: List[SkippedFile] = []
    included: List[IncludedFile] = []
    total = 0

    candidates = _collect_candidate_paths(repo, dist)

    # Add synthetic metadata files (git) into dist temporarily
    git_meta = _git_metadata(repo)
    git_head_path = dist / "git_head.txt"
    git_status_path = dist / "git_status_porcelain.txt"
    try:
        if "git_head" in git_meta:
            git_head_path.write_text(git_meta["git_head"] + "\n", encoding="utf-8")
        if "git_status_porcelain" in git_meta:
            git_status_path.write_text(git_meta["git_status_porcelain"], encoding="utf-8")
    except Exception:
        pass

    # Ensure those meta files are candidates if created
    for p in (git_head_path, git_status_path):
        if p.exists():
            candidates.append(p)

    # Create the ZIP
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(candidates, key=lambda x: str(x)):
            try:
                rp = p.resolve()
            except Exception:
                rp = p

            try:
                rel = str(rp.relative_to(repo)).replace("\\", "/")
            except Exception:
                # Only include repo-relative files.
                skipped.append(SkippedFile(path=str(p), reason="not_repo_relative"))
                continue

            if _is_denied_path(rel):
                skipped.append(SkippedFile(path=rel, reason="deny_path"))
                continue

            try:
                size = rp.stat().st_size
            except Exception:
                skipped.append(SkippedFile(path=rel, reason="stat_failed"))
                continue

            if size > int(args.max_file_bytes):
                skipped.append(SkippedFile(path=rel, reason=f"too_large:{size}"))
                continue

            # Best-effort secret scan on text-like files
            if rel.endswith((".json", ".txt", ".md", ".log", ".yml", ".yaml", ".env")):
                txt = _read_text_best_effort(rp)
                if _looks_like_secret(txt):
                    skipped.append(SkippedFile(path=rel, reason="looks_like_secret"))
                    continue

            if total + size > int(args.max_total_bytes):
                skipped.append(SkippedFile(path=rel, reason="max_total_bytes_reached"))
                break

            sha = _sha256_file(rp)
            zf.write(str(rp), arcname=rel)
            included.append(IncludedFile(path=rel, size_bytes=size, sha256=sha))
            total += size

        manifest = {
            "schema": MANIFEST_SCHEMA,
            "captured_at_utc": _utc_now_iso(),
            "repo": str(repo).replace("\\", "/"),
            "zip": str(out_zip).replace("\\", "/"),
            "limits": {
                "max_file_bytes": int(args.max_file_bytes),
                "max_total_bytes": int(args.max_total_bytes),
                "total_included_bytes": int(total),
            },
            "included": [asdict(x) for x in included],
            "skipped": [asdict(x) for x in skipped],
        }

        # Write manifest into dist and embed it into the ZIP
        manifest_path = dist / "debug_bundle_manifest.json"
        _write_json(manifest_path, manifest)
        zf.write(str(manifest_path), arcname="debug_bundle_manifest.json")

    print(f"SDDE Debug Bundle: wrote {out_zip}")
    print(f"Included files: {len(included)} (bytes: {total})")
    print(f"Skipped files: {len(skipped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
