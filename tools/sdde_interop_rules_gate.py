#!/usr/bin/env python3
"""\
SDDE Interoperability Gate: discover and inventory external rule/instruction sources.

Purpose
- Make interoperability real (not guesswork) by producing a deterministic report of
  rule/instruction sources in a repository.
- Keep the kernel neutral: this gate *does not* interpret semantics; it only inventories
  what exists so Kits (or future kernel extensions) can import/export with full visibility.

Outputs
- Writes JSON report to: <out-dir>/interop_rules_report.json

Exit codes
- 0: Report written. (Warnings may exist.)
- 2: Strict mode failure (e.g., unacknowledged sources).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Tuple


@dataclass(frozen=True)
class FoundRuleSource:
    source_id: str
    path: str
    size_bytes: int
    sha256: str
    mtime_utc: str


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _mtime_utc_iso(p: Path) -> str:
    ts = p.stat().st_mtime
    dt = _dt.datetime.fromtimestamp(ts, tz=_dt.timezone.utc)
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _load_json_if_exists(p: Path) -> Any:
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _discover_sources(root: Path) -> List[FoundRuleSource]:
    found: List[FoundRuleSource] = []

    candidates: List[Tuple[str, List[str], List[str]]] = [
        # (source_id, paths, globs)
        ("zencoder_zen_rules", [".zencoder/rules"], ["**/*.md", "**/*.mdc"]),
        ("continue_rules", [".continue/rules"], ["**/*.md"]),
        ("continue_root_rules", [".continuerules"], []),
        ("copilot_instructions", [".github/copilot-instructions.md"], []),
        ("cline_rules_file", [".clinerules"], []),
        ("cline_rules_dir", [".clinerules"], ["**/*.md"]),
    ]

    for source_id, paths, globs in candidates:
        for rel in paths:
            base = root / rel
            if not base.exists():
                continue

            if base.is_file():
                found.append(
                    FoundRuleSource(
                        source_id=source_id,
                        path=str(base.relative_to(root)).replace(os.sep, "/"),
                        size_bytes=base.stat().st_size,
                        sha256=_sha256_file(base),
                        mtime_utc=_mtime_utc_iso(base),
                  )
              )
                continue

            # directory
            if not globs:
                # directory declared but no globs; record directory presence as a single entry
                found.append(
                    FoundRuleSource(
                        source_id=source_id,
                        path=str(base.relative_to(root)).replace(os.sep, "/") + "/",
                        size_bytes=0,
                        sha256="",
                        mtime_utc=_mtime_utc_iso(base),
                  )
              )
                continue

            for g in globs:
                for p in base.glob(g):
                    if not p.is_file():
                        continue
                    found.append(
                        FoundRuleSource(
                            source_id=source_id,
                            path=str(p.relative_to(root)).replace(os.sep, "/"),
                            size_bytes=p.stat().st_size,
                            sha256=_sha256_file(p),
                            mtime_utc=_mtime_utc_iso(p),
                      )
                  )

    found.sort(key=lambda x: (x.source_id, x.path))
    return found


def _summarize(found: List[FoundRuleSource]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for f in found:
        counts[f.source_id] = counts.get(f.source_id, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: kv[0]))


def _acknowledged(found: List[FoundRuleSource], import_log: Any) -> Dict[str, bool]:
    """\
    Very light acknowledgment logic:
    - If interop/import_log.json exists and lists a source_id+source_path with status != "unreviewed",
      we treat that as acknowledged.

    NOTE: This is intentionally modest in the kernel. Kits may add richer mapping/translation.
    """

    ack: Dict[str, bool] = {}
    if not isinstance(import_log, dict):
        for f in found:
            ack[f"{f.source_id}:{f.path}"] = False
        return ack

    imports = import_log.get("imports", [])
    indexed: Dict[str, str] = {}
    if isinstance(imports, list):
        for it in imports:
            if not isinstance(it, dict):
                continue
            sid = it.get("source_id")
            sp = it.get("source_path")
            st = it.get("status")
            if isinstance(sid, str) and isinstance(sp, str) and isinstance(st, str):
                indexed[f"{sid}:{sp}"] = st

    for f in found:
        key = f"{f.source_id}:{f.path}"
        status = indexed.get(key)
        ack[key] = bool(status) and status != "unreviewed"

    return ack


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".", help="Repo root to scan (default: .)")
    ap.add_argument("--out-dir", default="dist", help="Directory to write reports (default: dist)")
    ap.add_argument("--strict", action="store_true", help="Fail if rule sources are present but unacknowledged in interop/import_log.json")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    out_dir = (root / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    found = _discover_sources(root)
    summary = _summarize(found)

    import_log_path = root / "interop" / "import_log.json"
    import_log = _load_json_if_exists(import_log_path)
    ack = _acknowledged(found, import_log)

    unack = [k for k, v in ack.items() if not v]
    ok = (not bool(args.strict)) or (len(unack) == 0)
    status = "pass" if ok else "fail"
    report: Dict[str, Any] = {
        "schema_version": "sdde.interop_rules_report.v1",
        "generated_at_utc": _dt.datetime.now(tz=_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "root": str(root).replace(os.sep, "/"),
        "ok": ok,
        "status": status,
        "found": [asdict(x) for x in found],
        "summary": summary,
        "import_log_path": str(import_log_path).replace(os.sep, "/") if import_log_path.exists() else None,
        "interop_strict_ack": bool(args.strict) and (len(unack) == 0),
        "acknowledgement": {
            "strict": bool(args.strict),
            "unacknowledged": unack,
            "note": "Set entries in interop/import_log.json to status=imported or rejected to acknowledge.",
        },
    }

    out_path = out_dir / "interop_rules_report.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.strict and unack:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
