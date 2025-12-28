#!/usr/bin/env python3
"""tools/sdde_ux_gate.py

UX gate for SDDE OS (stdlib-only).

This does not attempt to "measure usability" automatically.
Instead it enforces that a UX review exists, is complete, and is recorded
in a machine-readable format.

The checklist is intentionally simple and is designed to support:
- heuristic evaluation (e.g., Nielsen-style heuristics)
- explicit "pass/fail/na" statuses
- a short evidence pointer per item (what you looked at, where)

Usage:
  python3 tools/sdde_ux_gate.py --checklist ux/checklist.json --report dist/ux_report.json

Exit codes:
- 0: pass
- 2: fail (unreviewed items, missing evidence, or any explicit fail)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple


ALLOWED_STATUS = {"pass", "fail", "na"}
UNREVIEWED_STATUS = "unreviewed"


def _fail(msg: str) -> None:
    print(f"UX_GATE_FAIL: {msg}", file=sys.stderr)


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_report(path: Path, report: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run SDDE UX checklist gate (stdlib-only).")
    ap.add_argument("--checklist", required=True, help="Path to UX checklist JSON.")
    ap.add_argument("--report", required=True, help="Where to write a JSON report.")
    ap.add_argument(
        "--allow-unreviewed",
        action="store_true",
        help="Exit 0 even if items are still unreviewed (writes report).",
  )
    ap.add_argument(
        "--allow-fail",
        action="store_true",
        help="Exit 0 even if some items are marked fail (writes report).",
  )
    args = ap.parse_args(argv)

    checklist_path = Path(args.checklist)
    report_path = Path(args.report)

    if not checklist_path.exists():
        _fail(f"checklist file not found: {checklist_path}")
        _write_report(report_path, {"ok": False, "error": "missing_checklist_file", "checklist": str(checklist_path)})
        return 2

    try:
        data = _load_json(checklist_path)
    except Exception as e:
        _fail(f"checklist file is not valid JSON: {e}")
        _write_report(report_path, {"ok": False, "error": "invalid_json", "checklist": str(checklist_path)})
        return 2

    if not isinstance(data, dict):
        _fail("checklist root must be an object")
        _write_report(report_path, {"ok": False, "error": "invalid_root", "checklist": str(checklist_path)})
        return 2

    items = data.get("items")
    if not isinstance(items, list):
        _fail("checklist must contain an 'items' array")
        _write_report(report_path, {"ok": False, "error": "missing_items", "checklist": str(checklist_path)})
        return 2

    failures: List[Dict[str, Any]] = []
    unreviewed: List[Dict[str, Any]] = []

    for i, item in enumerate(items):
        if not isinstance(item, dict):
            failures.append({"index": i, "error": "item_not_object"})
            continue

        item_id = item.get("id")
        title = item.get("title")
        status = item.get("status")
        evidence = item.get("evidence")

        if not isinstance(item_id, str) or not item_id.strip():
            failures.append({"index": i, "error": "missing_id"})
            continue
        if not isinstance(title, str) or not title.strip():
            failures.append({"id": item_id, "error": "missing_title"})
            continue
        if not isinstance(status, str) or not status.strip():
            failures.append({"id": item_id, "error": "missing_status"})
            continue

        status_norm = status.strip().lower()
        if status_norm == UNREVIEWED_STATUS:
            unreviewed.append({"id": item_id, "title": title})
            continue

        if status_norm not in ALLOWED_STATUS:
            failures.append({"id": item_id, "error": "invalid_status", "status": status})
            continue

        if status_norm in {"pass", "fail"}:
            if not isinstance(evidence, str) or not evidence.strip():
                failures.append({"id": item_id, "error": "missing_evidence_for_status", "status": status_norm})
                continue

        if status_norm == "fail":
            failures.append({"id": item_id, "error": "explicit_fail", "title": title})

    ok = True
    if unreviewed and not args.allow_unreviewed:
        ok = False
    # "explicit_fail" counts as failure, but allow-fail can override exit code while keeping ok false in report
    has_explicit_fail = any(f.get("error") == "explicit_fail" for f in failures)
    if has_explicit_fail and not args.allow_fail:
        ok = False
    # structural failures always fail
    has_structural_fail = any(f.get("error") not in {"explicit_fail"} for f in failures)
    if has_structural_fail:
        ok = False

    report = {
        "ok": ok,
        "checklist": str(checklist_path),
        "summary": {
            "total_items": len(items),
            "unreviewed_items": len(unreviewed),
            "failures": len(failures),
        },
        "unreviewed": unreviewed,
        "failures": failures,
        "allow_unreviewed": bool(args.allow_unreviewed),
        "allow_fail": bool(args.allow_fail),
    }
    _write_report(report_path, report)

    if ok:
        return 0

    # human-readable stderr
    for u in unreviewed:
        _fail(f"unreviewed: {u['id']} — {u['title']}")
    for f in failures:
        if "id" in f:
            _fail(f"failure: {f['id']} — {f.get('error')}")
        else:
            _fail(f"failure at index {f.get('index')} — {f.get('error')}")

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
