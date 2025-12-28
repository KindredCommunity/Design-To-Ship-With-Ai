#!/usr/bin/env python3
"""tools/publish_pack.py

Create a deterministic publishing bundle for *Design to Ship with AI*.

This tool is stdlib-only and is designed to run offline.

What it does:
- (Optional) Run tools/publish_ready.py to generate the public manuscript, HTML build, and reports.
- (Optional) Run one or more workflows (via tools/sdde_workflow_run.py) to generate extra artefacts
  such as ship bundles.
- Assemble a publish directory (default: dist/publish_pack/) containing:
  - book_public.md (scrubbed manuscript)
  - html/ (book HTML build)
  - extracted_repo/ (printed repo extracted from the book)
  - reports/ (dist/*_report.json and dist/run_*.json)
  - ship_bundles/ (dist/ship_bundles/*.zip, if present)
- Write a manifest with SHA-256 checksums.
- (Optional) Write a deterministic zip file.

Determinism:
- The zip writer sorts file paths and uses a fixed ZIP timestamp (1980-01-01T00:00:00).
- The manifest lists files in sorted order.

Exit codes:
- 0 on success
- 2 on a packaging or step failure
- 3 on invalid arguments / missing required files

Stdlib-only by design.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

FIXED_ZIP_DT = (1980, 1, 1, 0, 0, 0)

@dataclass
class Step:
    name: str
    argv: List[str]

@dataclass
class StepResult:
    name: str
    ok: bool
    returncode: int
    stdout: str
    stderr: str

def _utc_now() -> str:
    # ISO-8601, seconds precision, UTC 'Z'
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def _run(step: Step, *, cwd: Path) -> StepResult:
    proc = subprocess.run(
        step.argv,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=os.environ.copy(),
    )
    return StepResult(
        name=step.name,
        ok=proc.returncode == 0,
        returncode=proc.returncode,
        stdout=proc.stdout[-4000:],
        stderr=proc.stderr[-4000:],
    )

def _safe_copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)

def _safe_copytree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst)

def _iter_report_files(dist_dir: Path) -> Iterable[Path]:
    if not dist_dir.exists():
        return []
    out: List[Path] = []
    for p in dist_dir.rglob("*.json"):
        # Include top-level reports and workflow run reports.
        if p.name.endswith("_report.json") or p.name.startswith("run_") or p.name in {
            "publish_report.json",
            "verify_report.json",
        }:
            out.append(p)
    return sorted(set(out), key=lambda x: x.as_posix())

def _write_manifest(pack_dir: Path) -> Dict[str, str]:
    files: List[Path] = []
    for p in pack_dir.rglob("*"):
        if p.is_file():
            files.append(p)
    files = sorted(files, key=lambda x: x.relative_to(pack_dir).as_posix())

    manifest: Dict[str, str] = {}
    for p in files:
        rel = p.relative_to(pack_dir).as_posix()
        manifest[rel] = _sha256_file(p)
    return manifest

def _write_deterministic_zip(src_dir: Path, zip_out: Path) -> None:
    zip_out.parent.mkdir(parents=True, exist_ok=True)
    files: List[Path] = [p for p in src_dir.rglob("*") if p.is_file()]
    files = sorted(files, key=lambda x: x.relative_to(src_dir).as_posix())

    # Use writestr with a fixed timestamp for determinism.
    with zipfile.ZipFile(zip_out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            arc = p.relative_to(src_dir).as_posix()
            zi = zipfile.ZipInfo(filename=arc, date_time=FIXED_ZIP_DT)
            # Preserve executable bit when possible.
            mode = p.stat().st_mode
            zi.external_attr = (mode & 0xFFFF) << 16
            data = p.read_bytes()
            zf.writestr(zi, data)

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Create a publish directory and optional zip for release.")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--book", default="design_to_ship_with_ai_current.md", help="Input manuscript .md path")
    ap.add_argument("--dist-dir", default="dist", help="Dist directory (default: dist)")
    ap.add_argument("--extract-dir", default="dist/extracted_repo", help="Extracted repo directory (default: dist/extracted_repo)")
    ap.add_argument("--release-out", default="dist/release/book_public.md", help="Scrubbed public manuscript output path")
    ap.add_argument("--pack-dir", default="dist/publish_pack", help="Publish pack directory (default: dist/publish_pack)")
    ap.add_argument("--zip-out", default="dist/publish_pack.zip", help="Zip output path (default: dist/publish_pack.zip)")
    ap.add_argument("--no-zip", action="store_true", help="Do not create a zip file.")
    ap.add_argument("--skip-publish-ready", action="store_true", help="Skip running tools/publish_ready.py.")
    ap.add_argument("--workflows", nargs="*", default=[], help="Workflow JSON paths to run before packaging.")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    book = (root / args.book).resolve() if not Path(args.book).is_absolute() else Path(args.book)
    dist_dir = (root / args.dist_dir).resolve() if not Path(args.dist_dir).is_absolute() else Path(args.dist_dir)
    extract_dir = (root / args.extract_dir).resolve() if not Path(args.extract_dir).is_absolute() else Path(args.extract_dir)
    release_out = (root / args.release_out).resolve() if not Path(args.release_out).is_absolute() else Path(args.release_out)
    pack_dir = (root / args.pack_dir).resolve() if not Path(args.pack_dir).is_absolute() else Path(args.pack_dir)
    zip_out = (root / args.zip_out).resolve() if not Path(args.zip_out).is_absolute() else Path(args.zip_out)

    if not book.is_file():
        sys.stderr.write(f"ERROR: book not found: {book}\n")
        return 3

    tools_dir = root / "tools"
    publish_ready = tools_dir / "publish_ready.py"
    release_scrub = tools_dir / "release_scrub.py"
    workflow_run = tools_dir / "sdde_workflow_run.py"

    steps: List[StepResult] = []

    # 1) Run publish_ready (recommended).
    if not args.skip_publish_ready:
        if not publish_ready.exists():
            sys.stderr.write(f"ERROR: expected tool not found: {publish_ready}\n")
            return 3

        dist_dir.mkdir(parents=True, exist_ok=True)
        release_out.parent.mkdir(parents=True, exist_ok=True)
        extract_dir.parent.mkdir(parents=True, exist_ok=True)

        steps.append(
            _run(
                Step(
                    name="publish_ready",
                    argv=[
                        sys.executable,
                        str(publish_ready),
                        "--book",
                        str(book),
                        "--extract-dir",
                        str(extract_dir),
                        "--dist-dir",
                        str(dist_dir),
                        "--release-out",
                        str(release_out),
                    ],
                ),
                cwd=root,
            )
        )

    # 2) Run requested workflows (optional).
    for wf in list(args.workflows or []):
        wf_path = (root / wf).resolve() if not Path(wf).is_absolute() else Path(wf)
        if not wf_path.is_file():
            steps.append(StepResult(name=f"workflow:{wf}", ok=False, returncode=3, stdout="", stderr=f"workflow not found: {wf_path}"))
            continue
        if not workflow_run.exists():
            steps.append(StepResult(name=f"workflow:{wf}", ok=False, returncode=3, stdout="", stderr=f"expected tool not found: {workflow_run}"))
            continue

        steps.append(
            _run(
                Step(
                    name=f"workflow:{wf_path.name}",
                    argv=[
                        sys.executable,
                        str(workflow_run),
                        "--root",
                        str(root),
                        "--workflow",
                        str(wf_path),
                    ],
                ),
                cwd=root,
            )
        )

    # 3) Ensure we have a scrubbed public manuscript.
    if not release_out.is_file():
        if not release_scrub.exists():
            sys.stderr.write(f"ERROR: expected tool not found: {release_scrub}\n")
            return 3
        release_out.parent.mkdir(parents=True, exist_ok=True)
        steps.append(
            _run(
                Step(
                    name="release_scrub",
                    argv=[sys.executable, str(release_scrub), str(book), "--out", str(release_out)],
                ),
                cwd=root,
            )
        )

    if not release_out.is_file():
        steps.append(StepResult(name="release_out_exists", ok=False, returncode=3, stdout="", stderr=f"missing release out: {release_out}"))

    # 4) Ensure we have an extracted repo directory (typically produced by publish_ready via sdde_gate).
    if not extract_dir.exists():
        steps.append(StepResult(name="extract_dir_exists", ok=False, returncode=3, stdout="", stderr=f"missing extract dir: {extract_dir}"))

    # 5) Assemble pack directory.
    try:
        if pack_dir.exists():
            shutil.rmtree(pack_dir)
        pack_dir.mkdir(parents=True, exist_ok=True)

        # 5.1 Public manuscript
        _safe_copy_file(release_out, pack_dir / "book_public.md")

        # 5.2 HTML build (if present)
        html_src = dist_dir / "index.html"
        if html_src.is_file():
            _safe_copy_file(html_src, pack_dir / "html" / "index.html")
        assets_src = dist_dir / "assets"
        if assets_src.is_dir():
            _safe_copytree(assets_src, pack_dir / "html" / "assets")

        # 5.3 Extracted repo
        _safe_copytree(extract_dir, pack_dir / "extracted_repo")

        # 5.4 Reports
        reports_dir = pack_dir / "reports"
        for rp in _iter_report_files(dist_dir):
            rel = rp.relative_to(dist_dir).as_posix()
            _safe_copy_file(rp, reports_dir / rel)

        # 5.5 Ship bundles
        ship_src = dist_dir / "ship_bundles"
        if ship_src.is_dir():
            _safe_copytree(ship_src, pack_dir / "ship_bundles")

        # 5.6 Manifest + report
        meta_dir = pack_dir / "meta"
        meta_dir.mkdir(parents=True, exist_ok=True)
        manifest = _write_manifest(pack_dir)

        manifest_path = meta_dir / "publish_pack_manifest.json"
        manifest_path.write_text(json.dumps(
            {
                "schema": "sdde.publish_pack_manifest.v1",
                "ts_utc": _utc_now(),
                "files": [{"path": k, "sha256": v} for k, v in manifest.items()],
            },
            indent=2,
            sort_keys=True,
        ) + "\n", encoding="utf-8")

    except Exception as e:
        steps.append(StepResult(name="assemble_pack", ok=False, returncode=2, stdout="", stderr=f"failed to assemble pack: {e}"))

    # 6) Create deterministic zip.
    if not args.no_zip:
        try:
            _write_deterministic_zip(pack_dir, zip_out)
            steps.append(StepResult(name="zip", ok=True, returncode=0, stdout=str(zip_out), stderr=""))
        except Exception as e:
            steps.append(StepResult(name="zip", ok=False, returncode=2, stdout="", stderr=f"failed to write zip: {e}"))

    ok = all(s.ok for s in steps)

    # 7) Write a publish-pack run report into dist for traceability.
    try:
        dist_dir.mkdir(parents=True, exist_ok=True)
        out_report = dist_dir / "publish_pack_report.json"
        out_report.write_text(json.dumps(
            {
                "schema": "sdde.publish_pack_report.v1",
                "ts_utc": _utc_now(),
                "book": str(book),
                "release_out": str(release_out),
                "extract_dir": str(extract_dir),
                "pack_dir": str(pack_dir),
                "zip_out": "" if args.no_zip else str(zip_out),
                "steps": [
                    {
                        "name": s.name,
                        "ok": s.ok,
                        "returncode": s.returncode,
                        "stdout": s.stdout,
                        "stderr": s.stderr,
                    }
                    for s in steps
                ],
                "ok": ok,
            },
            indent=2,
            sort_keys=True,
        ) + "\n", encoding="utf-8")
    except Exception:
        # Report failure should not mask earlier failures.
        pass

    if ok:
        print(f"PASS: publish pack written to {pack_dir}")
        if not args.no_zip:
            print(f"PASS: zip written to {zip_out}")
        return 0

    sys.stderr.write("FAIL: publish pack\n")
    for s in steps:
        if not s.ok:
            sys.stderr.write(f"- {s.name}: {s.stderr or s.stdout}\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
