#!/usr/bin/env python3
"""tools/sdde_day0.py

Day-0 runner for beginners and CI.

This is designed to be irreducibly simple:

- validates AI mode and key presence (AI is default; offline is opt-out)
- validates the manuscript’s no-elision contract (stdlib-only)
- extracts a repo from the manuscript into an output directory
- optionally verifies the extracted repo using stdlib-only checks

Typical use:
  python tools/sdde_day0.py --book design_to_ship_with_ai.md --out <dir> --write-manifest --verify

Opt out of AI wiring checks:
  AI_MODE=offline python tools/sdde_day0.py --book design_to_ship_with_ai.md --out <dir> --verify
"""

from __future__ import annotations

import argparse
import os
import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

def _ai_mode() -> str:
    return str(os.environ.get("AI_MODE", "hosted")).strip() or "hosted"

def _has_openai_key() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


def _load_openai_compat():
    tools_dir = Path(__file__).resolve().parent
    compat_path = tools_dir / "openai_compat.py"
    if not compat_path.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location("sdde_openai_compat", str(compat_path))
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[attr-defined]
        return mod
    except Exception:
        return None

def _ai_runtime(repo_root: Path):
    mod = _load_openai_compat()
    if mod is None:
        return None
    fn = getattr(mod, "get_runtime_config", None)
    if callable(fn):
        try:
            return fn(root=repo_root)
        except Exception:
            return None
    return None

def _validate_ai_wiring() -> int:
    mode = _ai_mode()
    if mode == "offline":
        return 0
    if mode not in {"hosted", "local"}:
        print(f"ERROR: invalid AI_MODE={mode!r}. Use hosted|local|offline.", file=sys.stderr)
        return 2

    repo_root = Path.cwd()
    rt = _ai_runtime(repo_root)

    # If openai_compat is available, prefer it: it checks .env and .sdde/secrets.json.
    if isinstance(rt, dict):
        provider = str(rt.get("provider") or "openai")
        base_url = rt.get("base_url")
        has_key = bool(rt.get("has_key"))
        if mode == "local":
            if not base_url:
                print("ERROR: AI_MODE=local requires a base_url in contracts/ai.connection.json.", file=sys.stderr)
                print("Run: python tools/sdde_connect_ai.py --repo .", file=sys.stderr)
                return 2
            return 0
        # hosted
        if not has_key and provider != "none":
            print("ERROR: AI is enabled (AI_MODE=hosted) but no API key was found.", file=sys.stderr)
            print("Run: python tools/sdde_connect_ai.py --repo .", file=sys.stderr)
            print("Or opt out: AI_MODE=offline", file=sys.stderr)
            return 2
        return 0

    # Fallback (env-only) for older repos
    if mode == "hosted" and not _has_openai_key():
        print("ERROR: OPENAI_API_KEY is not set (AI_MODE=hosted).", file=sys.stderr)
        print("Run: python tools/sdde_connect_ai.py --repo .", file=sys.stderr)
        print("Or opt out: AI_MODE=offline", file=sys.stderr)
        return 2
    return 0
def run(cmd: Sequence[str]) -> int:
    p = subprocess.run(list(cmd))
    return int(p.returncode)

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="SDDE OS day-0 sanity checks + book extraction (stdlib-only).")
    ap.add_argument("--book", required=True, help="Path to manuscript Markdown.")
    ap.add_argument("--out", required=True, help="Output directory for extracted repo.")
    ap.add_argument("--force", action="store_true", help="Overwrite extracted files.")
    ap.add_argument("--write-manifest", action="store_true", help="Write a SHA-256 manifest after extraction.")
    ap.add_argument("--verify", action="store_true", help="Verify extracted repo tree.")
    ap.add_argument("--skip-ai-check", action="store_true", help="Skip AI wiring checks (for constrained CI).")
    args = ap.parse_args(list(argv) if argv is not None else None)

    if not args.skip_ai_check:
        rc = _validate_ai_wiring()
        if rc != 0:
            return rc

    tools_dir = Path(__file__).resolve().parent

    checker = tools_dir / "check_code_fences.py"
    rc = run([sys.executable, str(checker), "--book", str(Path(args.book))])
    if rc != 0:
        return rc

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    rc = run(
        [
            sys.executable,
            str(tools_dir / "sdde_extract_repo_from_book.py"),
            "--book",
            args.book,
            "--out",
            str(out_dir),
        ]
        + (["--force"] if args.force else [])
        + (["--write-manifest"] if args.write_manifest else [])
  )
    if rc != 0:
        return rc

    if args.verify:
        rc = run([sys.executable, str(tools_dir / "sdde_verify.py"), "--repo", str(out_dir)])
        if rc != 0:
            return rc

    print("OK: day-0 completed.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
