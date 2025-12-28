#!/usr/bin/env python3
"""tools/brownfield.py — scan an existing codebase into SDDE artefacts (stdlib-only).

This tool supports the Brownfield capstone and operator workflows:

- Inventory a repo (languages, build signals, entrypoints)
- Emit a durable report JSON
- Optionally emit an additive-only overlay patch that introduces SDDE scaffolding
  **without modifying** legacy source files.

The overlay patch is designed for proposal/review. It only adds files under `sdde/`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


EXT_LANG = {
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".jsx": "javascript",
    ".tsx": "typescript",
    ".md": "markdown",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".html": "html",
    ".css": "css",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".c": "c",
    ".cpp": "cpp",
    ".h": "c",
    ".hpp": "cpp",
    ".sql": "sql",
}

DEFAULT_IGNORES = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".venv",
    "venv",
    ".sdde",
    "dist",
    "node_modules",
}


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sha256_file(path: Path, *, max_bytes: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        remaining = max_bytes
        while remaining > 0:
            chunk = f.read(min(65536, remaining))
            if not chunk:
                break
            h.update(chunk)
            remaining -= len(chunk)
    return h.hexdigest()


def _detect_build_signals(root: Path) -> Dict[str, Any]:
    signals: Dict[str, Any] = {
        "docker": (root / "Dockerfile").is_file(),
        "make": (root / "Makefile").is_file() or (root / "makefile").is_file(),
        "python_requirements": (root / "requirements.txt").is_file(),
        "python_pyproject": (root / "pyproject.toml").is_file(),
        "node_package": (root / "package.json").is_file(),
        "ci_github": (root / ".github" / "workflows").is_dir(),
        "compose": (root / "docker-compose.yml").is_file() or (root / "compose.yaml").is_file(),
    }
    return signals


def _detect_entrypoints(root: Path) -> List[str]:
    candidates: List[str] = []
    for rel in [
        "app.py",
        "main.py",
        "server.py",
        "src/index.js",
        "src/main.js",
        "src/index.ts",
        "src/main.ts",
    ]:
        p = root / rel
        if p.is_file():
            candidates.append(rel)
    return candidates


def _iter_files(root: Path, *, max_files: int, ignores: set[str]) -> List[Path]:
    out: List[Path] = []
    for p in sorted(root.rglob("*")):
        if len(out) >= max_files:
            break
        try:
            rel = p.relative_to(root)
        except Exception:
            continue
        if _should_ignore(rel.parts, ignores):
            continue
        if p.is_file():
            out.append(p)
    return out


def _should_ignore(rel_parts: Sequence[str], ignores: set[str]) -> bool:
    for part in rel_parts:
        if part in ignores:
            return True
    return False


def _fingerprint(root: Path, files: List[Path]) -> str:
    # deterministic fingerprint based on relative path + size + first-1MB sha
    h = hashlib.sha256()
    for p in files:
        rel = p.relative_to(root).as_posix()
        size = p.stat().st_size
        sha = _sha256_file(p)
        h.update(rel.encode("utf-8") + b"\0")
        h.update(str(size).encode("utf-8") + b"\0")
        h.update(sha.encode("utf-8") + b"\n")
    return h.hexdigest()


def _patch_add_file(rel_path: str, content: str) -> str:
    # unified diff adding a new file (additive-only)
    content_n = content.replace("\r\n", "\n").replace("\r", "\n")
    if not content_n.endswith("\n"):
        content_n += "\n"
    lines = content_n.splitlines(True)
    # hunk header uses 1-based lines for new file
    out = []
    out.append(f"diff --git a/{rel_path} b/{rel_path}\n")
    out.append("new file mode 100644\n")
    out.append("index 0000000..1111111\n")
    out.append("--- /dev/null\n")
    out.append(f"+++ b/{rel_path}\n")
    out.append(f"@@ -0,0 +1,{len(lines)} @@\n")
    for l in lines:
        out.append("+" + l)
    return "".join(out)


def _emit_overlay_patch(patch_path: Path, *, overlay_files: Dict[str, str]) -> None:
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    parts: List[str] = []
    for rel in sorted(overlay_files.keys()):
        parts.append(_patch_add_file(rel, overlay_files[rel]))
        if not parts[-1].endswith("\n"):
            parts[-1] += "\n"
    patch_path.write_text("".join(parts), encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Scan an existing project and emit a brownfield report.")
    ap.add_argument("--root", default=".", help="Project root to scan (default: .)")
    ap.add_argument("--out", default="dist/brownfield_report.json", help="Output report path")
    ap.add_argument("--max-files", type=int, default=5000, help="Cap scanned files (default: 5000)")
    ap.add_argument("--ignore", action="append", default=[], help="Ignore path segment (repeatable)")
    ap.add_argument(
        "--emit-overlay-patch",
        default="",
        help="If set, write an additive-only unified diff that adds SDDE overlay files under sdde/.",
    )
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    out = Path(args.out)

    ignores = set(DEFAULT_IGNORES)
    ignores.update({s.strip() for s in args.ignore if s and s.strip()})

    files = _iter_files(root, max_files=int(args.max_files), ignores=ignores)

    lang_counts = Counter()
    sample: List[Dict[str, Any]] = []
    for p in files[: min(len(files), 200)]:
        rel = p.relative_to(root).as_posix()
        ext = p.suffix.lower()
        lang = EXT_LANG.get(ext, "")
        if lang:
            lang_counts[lang] += 1
        sample.append({"path": rel, "bytes": p.stat().st_size, "sha256": _sha256_file(p)})

    report: Dict[str, Any] = {
        "schema": "sdde.brownfield_report.v1",
        "root": str(root),
        "file_count": len(files),
        "languages": [{"language": k, "count": int(v)} for k, v in sorted(lang_counts.items())],
        "build_signals": _detect_build_signals(root),
        "entrypoints": _detect_entrypoints(root),
        "fingerprint_sha256": _fingerprint(root, files),
        "files_sample": sample,
    }

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if args.emit_overlay_patch:
        patch_path = Path(args.emit_overlay_patch)
        overlay_files = {
            "sdde/README.md": (
                "# SDDE overlay\n\n"
                "This folder is an additive-only overlay emitted by tools/brownfield.py.\n\n"
                "- It does not modify legacy source files.\n"
                "- It is meant for proposal/review and can be removed cleanly.\n"
            ),
            "sdde/brownfield.inventory.json": json.dumps(
                {
                    "schema": "sdde.brownfield_overlay.v1",
                    "source_report": str(out).replace(os.sep, "/"),
                    "fingerprint_sha256": report["fingerprint_sha256"],
                    "build_signals": report["build_signals"],
                    "languages": report["languages"],
                    "entrypoints": report["entrypoints"],
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
        }
        _emit_overlay_patch(patch_path, overlay_files=overlay_files)

    print(json.dumps({"ok": True, "out": str(out).replace(os.sep, "/")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
