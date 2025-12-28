#!/usr/bin/env python3
"""tools/evolution_propose.py — Deterministic Evolution Proposal Emitter (stdlib-only).

Purpose
- Read analytics/events.jsonl (JSONL).
- Compute a simple, explicit failure-rate signal from PASS/FAIL verdict events.
- Write dist/proposal.json ONLY when this tool is explicitly invoked and the
  threshold criteria are met.

This tool does not apply changes. It only emits a proposal for review.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Tuple


ALLOWED_TARGETS = {"contracts/rigor.json"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def safe_read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def iter_events(events_path: Path) -> Iterable[Dict[str, Any]]:
    if not events_path.exists():
        return []
    out = []
    for i, line in enumerate(events_path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            evt = json.loads(line)
            if isinstance(evt, dict):
                out.append(evt)
        except Exception:
            # Ignore malformed lines deterministically
            continue
    return out


def extract_verdict(evt: Dict[str, Any]) -> str | None:
    v = evt.get("verdict")
    if isinstance(v, str):
        vv = v.strip().upper()
        return vv if vv in {"PASS", "FAIL"} else None

    meta = evt.get("meta")
    if isinstance(meta, dict):
        mv = meta.get("verdict")
        if isinstance(mv, str):
            vv = mv.strip().upper()
            return vv if vv in {"PASS", "FAIL"} else None
    return None


def count_verdicts(events: Iterable[Dict[str, Any]]) -> Tuple[int, int]:
    pass_cnt = 0
    fail_cnt = 0
    for evt in events:
        verdict = extract_verdict(evt)
        if verdict == "PASS":
            pass_cnt += 1
        elif verdict == "FAIL":
            fail_cnt += 1
    return pass_cnt, fail_cnt


def default_rigor() -> Dict[str, Any]:
    return {"schema": "sdde.rigor.v1", "preset": "quick", "max_rounds": 1, "stop_on_pass": True}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Emit an Evolution Proposal from analytics/events.jsonl (stdlib-only).")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--events", default="analytics/events.jsonl", help="Events JSONL path relative to repo root.")
    ap.add_argument("--out", default="dist/proposal.json", help="Proposal output path relative to repo root.")
    ap.add_argument("--target", default="contracts/rigor.json", help="Proposal target (allowlisted).")
    ap.add_argument("--threshold", type=float, default=0.30, help="Failure-rate threshold to trigger a proposal.")
    ap.add_argument("--min-samples", type=int, default=10, help="Minimum PASS/FAIL samples required.")
    ap.add_argument("--force", action="store_true", help="Overwrite an existing proposal file.")
    ap.add_argument("--dry-run", action="store_true", help="Print the proposal JSON (if any) without writing.")
    args = ap.parse_args(argv)

    root = Path(args.repo).resolve()
    events_path = root / args.events
    out_path = root / args.out
    target = args.target.strip().replace("\\", "/")

    if target not in ALLOWED_TARGETS:
        print(f"[evolution_propose] ERROR: target not allowlisted: {target!r}")
        return 2

    events = iter_events(events_path)
    pass_cnt, fail_cnt = count_verdicts(events)
    total = pass_cnt + fail_cnt

    if total < args.min_samples:
        print(f"[evolution_propose] Not enough samples: {total} (< {args.min_samples}). No proposal.")
        return 0

    fail_rate = fail_cnt / total if total else 0.0
    if fail_rate < args.threshold:
        print(f"[evolution_propose] Failure rate {fail_rate:.2f} < {args.threshold:.2f}. No proposal.")
        return 0

    current_path = root / target
    current = safe_read_json(current_path) if current_path.exists() else None
    if not isinstance(current, dict):
        current = default_rigor()

    # Deterministic recommendation: move to Quick preset to reduce iteration burden.
    change = {"preset": "quick", "max_rounds": 1, "stop_on_pass": True}
    if current.get("preset") == "quick" and int(current.get("max_rounds", 1)) <= 1:
        print("[evolution_propose] Target already at Quick. No proposal.")
        return 0

    proposal: Dict[str, Any] = {
        "schema_version": "sdde.evolution_proposal.v1",
        "created_at_utc": utc_now_iso(),
        "reason": f"High failure rate ({fail_rate:.2f}) across {total} verdicts.",
        "metrics": {"pass": pass_cnt, "fail": fail_cnt, "total": total, "failure_rate": round(fail_rate, 6)},
        "target": target,
        "change": change,
        "limits": {"apply_allowlist": sorted(ALLOWED_TARGETS)},
        "source": {"events": args.events},
    }

    if args.dry_run:
        print(json.dumps(proposal, indent=2))
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists() and not args.force:
        print(f"[evolution_propose] ERROR: proposal already exists: {out_path}")
        return 3

    out_path.write_text(json.dumps(proposal, indent=2) + "\n", encoding="utf-8")
    print(f"[evolution_propose] Wrote proposal: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(__import__('sys').argv[1:]))
