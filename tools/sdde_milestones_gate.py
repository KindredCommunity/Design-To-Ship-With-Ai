#!/usr/bin/env python3
"""tools/sdde_milestones_gate.py

Gate: milestone tracker.

Purpose:
- Provide a deterministic, machine-readable checklist of remaining work.
- Prevent "we forgot a big rock" regressions by keeping an explicit milestone ledger in the repo.

Behavior:
- In non-strict mode (default), the gate always exits 0 and emits a report.
- In strict mode, the gate fails if any required milestones are not finished.

Stdlib-only.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


ALLOWED_STATUS = {"starting", "middle", "finished"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


@dataclass
class Issue:
    level: str  # "error" or "warning"
    code: str
    message: str
    path: str = ""


def _validate_milestones(doc: Dict[str, Any]) -> Tuple[bool, List[Issue], List[Dict[str, Any]]]:
    issues: List[Issue] = []
    if not isinstance(doc, dict):
        return False, [Issue("error", "type", "milestones doc must be an object")], []

    if doc.get("schema") != "sdde.milestones.v1":
        issues.append(Issue("error", "schema", "schema must be 'sdde.milestones.v1'", "schema"))

    ms = doc.get("milestones")
    if not isinstance(ms, list) or len(ms) == 0:
        issues.append(Issue("error", "milestones", "milestones must be a non-empty array", "milestones"))
        return False, issues, []

    seen_ids = set()
    normalized: List[Dict[str, Any]] = []
    for i, m in enumerate(ms):
        pfx = f"milestones[{i}]"
        if not isinstance(m, dict):
            issues.append(Issue("error", "milestone_type", "milestone must be an object", pfx))
            continue

        mid = m.get("id")
        title = m.get("title")
        status = m.get("status")
        tracks = m.get("tracks")
        dod = m.get("definition_of_done")

        if not isinstance(mid, str) or not mid or not all(c.islower() or c.isdigit() or c == "_" for c in mid):
            issues.append(Issue("error", "id", "id must match ^[a-z0-9_]+$", f"{pfx}.id"))
            continue
        if mid in seen_ids:
            issues.append(Issue("error", "id_unique", f"duplicate id: {mid}", f"{pfx}.id"))
            continue
        seen_ids.add(mid)

        if not isinstance(title, str) or len(title.strip()) < 3:
            issues.append(Issue("error", "title", "title must be a non-empty string", f"{pfx}.title"))

        if status not in ALLOWED_STATUS:
            issues.append(Issue("error", "status", f"status must be one of {sorted(ALLOWED_STATUS)}", f"{pfx}.status"))

        if not isinstance(tracks, list) or not tracks or any(t not in ("operator", "maintainer") for t in tracks):
            issues.append(Issue("error", "tracks", "tracks must contain one or more of: operator, maintainer", f"{pfx}.tracks"))

        if not isinstance(dod, list) or not dod or any((not isinstance(x, str) or len(x.strip()) < 3) for x in dod):
            issues.append(Issue("error", "definition_of_done", "definition_of_done must be a non-empty list of strings", f"{pfx}.definition_of_done"))

        normalized.append(m)

    ok = all(i.level != "error" for i in issues)
    return ok, issues, normalized


def _filter_required(milestones: List[Dict[str, Any]], require_tag: Optional[str]) -> List[Dict[str, Any]]:
    if not require_tag:
        return milestones
    out: List[Dict[str, Any]] = []
    for m in milestones:
        tags = m.get("tags") or []
        if isinstance(tags, list) and require_tag in tags:
            out.append(m)
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="SDDE milestone tracker gate.")
    ap.add_argument("--milestones", default="contracts/milestones.json", help="Path to milestones json")
    ap.add_argument("--out-dir", default="dist", help="Output directory for report")
    ap.add_argument("--strict", action="store_true", help="Fail if required milestones are not finished")
    ap.add_argument("--require-tag", default=None, help="If set, only milestones with this tag are required in strict mode")
    args = ap.parse_args(list(argv) if argv is not None else None)

    milestones_path = Path(args.milestones)
    out_dir = Path(args.out_dir)

    if not milestones_path.exists():
        report = {
            "schema": "sdde.milestones.report.v1",
            "captured_at_utc": _utc_now(),
            "ok": False,
            "strict": bool(args.strict),
            "errors": [
                {"code": "missing_file", "message": f"missing milestones file: {milestones_path}"}
            ],
            "summary": {"total": 0, "finished": 0, "middle": 0, "starting": 0},
            "next": None,
        }
        _write_json(out_dir / "milestones_report.json", report)
        return 2 if args.strict else 0

    doc = _read_json(milestones_path)
    ok, issues, normalized = _validate_milestones(doc if isinstance(doc, dict) else {})

    counts = {"total": 0, "finished": 0, "middle": 0, "starting": 0}
    next_item: Optional[Dict[str, Any]] = None

    counts["total"] = len(normalized)
    for m in normalized:
        st = m.get("status")
        if st in counts:
            counts[st] += 1
        if next_item is None and st in ("starting", "middle"):
            next_item = {"id": m.get("id"), "title": m.get("title"), "status": st}

    required = _filter_required(normalized, args.require_tag)
    unfinished_required = []
    for m in required:
        if m.get("status") != "finished":
            unfinished_required.append({"id": m.get("id"), "title": m.get("title"), "status": m.get("status")})

    strict_ok = True
    if args.strict:
        if args.require_tag and not required:
            issues.append(
                Issue(
                    "error",
                    "require_tag_empty",
                    f"require-tag '{args.require_tag}' matched no milestones (misconfigured publish-ready set)",
                    "require_tag",
                )
            )
            strict_ok = False
        if unfinished_required:
            strict_ok = False

    report = {
        "schema": "sdde.milestones.report.v1",
        "captured_at_utc": _utc_now(),
        "ok": bool(ok and strict_ok),
        "strict": bool(args.strict),
        "require_tag": args.require_tag,
        "issues": [i.__dict__ for i in issues],
        "summary": counts,
        "unfinished_required": unfinished_required,
        "next": next_item,
    }
    _write_json(out_dir / "milestones_report.json", report)

    if not ok:
        return 2
    if args.strict and not strict_ok:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
