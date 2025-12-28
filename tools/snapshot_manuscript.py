#!/usr/bin/env python3
"""tools/snapshot_manuscript.py - Versioned backups for the Director."""
from __future__ import annotations

import argparse
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

BUILD_RE = re.compile(r"^Manuscript build:\s*(v\d+\.\d+)\b", re.IGNORECASE)
STAMP_RE = re.compile(r"^Build stamp \(UTC\):\s*([0-9T:\-]+Z)\b", re.IGNORECASE)

@dataclass(frozen=True)
class ParsedHeader:
    build: str
    date_yyyy_mm_dd: str

def _parse_header(src_text: str) -> ParsedHeader:
    build: Optional[str] = None
    stamp: Optional[str] = None
    for line in src_text.splitlines():
        if build is None:
            m = BUILD_RE.match(line.strip())
            if m:
                build = m.group(1)
                continue
        if stamp is None:
            m = STAMP_RE.match(line.strip())
            if m:
                stamp = m.group(1)
                continue
        if build and stamp:
            break

    if not build:
        raise SystemExit("snapshot_manuscript: could not find 'Manuscript build:' header")
    if not stamp:
        now = datetime.now(timezone.utc).date()
        date_yyyy_mm_dd = now.isoformat()
        return ParsedHeader(build=build, date_yyyy_mm_dd=date_yyyy_mm_dd)

    try:
        dt = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise SystemExit(f"snapshot_manuscript: invalid 'Build stamp (UTC)' format: {stamp!r}")
    return ParsedHeader(build=build, date_yyyy_mm_dd=dt.date().isoformat())

def _normalise_nick(nick: str) -> str:
    nick = nick.strip().lower()
    nick = re.sub(r"[^a-z0-9\-]+", "-", nick)
    return nick.strip("-")

def compute_dest_filename(build: str, date_yyyy_mm_dd: str, nick: str) -> str:
    nick = _normalise_nick(nick) if nick else ""
    suffix = f"__{nick}" if nick else ""
    return f"design_to_ship_with_ai__{build}__{date_yyyy_mm_dd}{suffix}.md"

def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="snapshot_manuscript.py")
    p.add_argument("--src", required=True)
    p.add_argument("--out-dir", default=".")
    p.add_argument("--nick", default="")
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    src = Path(args.src)
    if not src.exists():
        raise SystemExit(f"Source not found: {src}")

    header = _parse_header(src.read_text(encoding="utf-8"))
    dest_name = compute_dest_filename(header.build, header.date_yyyy_mm_dd, args.nick)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / dest_name

    if args.dry_run:
        print(str(dest))
        return 0

    if dest.exists() and not args.force:
        raise SystemExit(f"Destination exists: {dest}")

    shutil.copyfile(src, dest)
    print(f"Wrote: {dest}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
