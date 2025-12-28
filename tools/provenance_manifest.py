#!/usr/bin/env python3
# tools/provenance_manifest.py — generate a SHA-256 provenance manifest (stdlib-only).

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Write a provenance manifest (sha256) for required kernel files.")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--contracts-manifest", default="contracts/manifest.json", help="Contracts manifest path (default: contracts/manifest.json)")
    ap.add_argument("--out", default="dist/provenance_manifest.json", help="Output JSON path (default: dist/provenance_manifest.json)")
    args = ap.parse_args(argv)

    root = Path(args.repo).resolve()
    manifest_path = root / args.contracts_manifest
    if not manifest_path.exists():
        raise SystemExit(f"Missing contracts manifest: {manifest_path}")

    manifest = read_json(manifest_path)
    required_paths = list(manifest.get("required_paths", []))
    required_tools = list(manifest.get("required_tools", []))
    targets = sorted(set(required_paths + required_tools))

    entries = []
    missing = []
    for rel in targets:
        p = root / rel
        if not p.exists():
            missing.append(rel)
            continue
        entries.append({"path": rel, "sha256": sha256_file(p), "bytes": p.stat().st_size})

    out = root / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "schema_version": "sdde.provenance_manifest.v1",
        "captured_at_utc": utc_now_iso(),
        "repo": str(root),
        "inputs": {"contracts_manifest": str(manifest_path)},
        "missing": missing,
        "entries": entries,
    }
    out.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")

    if missing:
        print(f"[provenance] WARNING: {len(missing)} missing files (see report)")
        return 1

    print(f"[provenance] wrote: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
