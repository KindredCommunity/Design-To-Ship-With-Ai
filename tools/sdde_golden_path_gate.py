#!/usr/bin/env python3
"""
tools/sdde_golden_path_gate.py

Golden Path gate: validates that a golden path run report exists and is valid.

By default, if the report is missing, this gate is SKIPPED (ok=true) to keep `sdde verify`
useful during iterative work.

In release mode, pass --strict to require a successful golden path report.

Stdlib-only.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _now_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _read_json(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def _write(out: Path, obj: Dict[str, Any]) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="sdde_golden_path_gate.py")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--dist", default="dist", help="Dist directory (default: dist)")
    ap.add_argument("--report", default="dist/golden_path_report.json", help="Golden path run report path")
    ap.add_argument("--out", default=None, help="Output report path (default: <dist>/golden_path_gate_report.json)")
    ap.add_argument("--strict", action="store_true", help="Require a successful golden path report.")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    dist = (root / args.dist).resolve()
    dist.mkdir(parents=True, exist_ok=True)

    report_path = (root / args.report).resolve() if not Path(args.report).is_absolute() else Path(args.report).resolve()
    out_path = Path(args.out).resolve() if args.out else (dist / "golden_path_gate_report.json")

    if not report_path.exists():
        status = "skipped"
        ok = True if not args.strict else False
        out = {
            "schema_version": "sdde.golden_path_gate_report.v1",
            "captured_at_utc": _now_utc(),
            "root": str(root).replace("\\", "/"),
            "report": str(report_path).replace("\\", "/"),
            "strict": bool(args.strict),
            "status": status,
            "ok": ok,
            "message": "golden path report missing" if args.strict else "golden path report missing (skipped)",
        }
        _write(out_path, out)
        print(f"{'OK' if ok else 'FAIL'}: golden path gate -> {out_path}")
        return 0 if ok else 1

    try:
        rep = _read_json(report_path)
    except Exception as e:
        out = {
            "schema_version": "sdde.golden_path_gate_report.v1",
            "captured_at_utc": _now_utc(),
            "root": str(root).replace("\\", "/"),
            "report": str(report_path).replace("\\", "/"),
            "strict": bool(args.strict),
            "status": "fail",
            "ok": False,
            "message": f"failed to parse golden path report JSON: {e}",
        }
        _write(out_path, out)
        print(f"FAIL: golden path gate -> {out_path}")
        return 1

    schema = rep.get("schema_version")
    ok_field = rep.get("ok")
    if schema != "sdde.golden_path_report.v1":
        msg = f"unexpected schema_version: {schema!r}"
        ok = False
    elif ok_field is not True:
        msg = "golden path report ok != true"
        ok = False
    else:
        msg = "ok"
        ok = True

    out = {
        "schema_version": "sdde.golden_path_gate_report.v1",
        "captured_at_utc": _now_utc(),
        "root": str(root).replace("\\", "/"),
        "report": str(report_path).replace("\\", "/"),
        "strict": bool(args.strict),
        "status": "pass" if ok else "fail",
        "ok": ok,
        "message": msg,
    }
    _write(out_path, out)
    print(f"{'OK' if ok else 'FAIL'}: golden path gate -> {out_path}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
