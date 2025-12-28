#!/usr/bin/env python3
# tools/council.py — orchestration entrypoint (stdlib-only kernel).

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def append_jsonl(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, sort_keys=False) + "\n")


@dataclass
class StepResult:
    name: str
    exit_code: int
    detail: str


def run_py(root: Path, args: list[str]) -> StepResult:
    py = sys.executable
    cmd = [py] + args
    rc = subprocess.call(cmd, cwd=str(root))
    return StepResult(name=" ".join(args[:2]) if args else "python", exit_code=rc, detail=" ".join(cmd))


def ensure_ledger(root: Path) -> Path:
    ledger_path = root / "evidence" / "ledger.json"
    if not ledger_path.exists():
        ledger = {"schema_version": "sdde.evidence.ledger.v1", "created_at_utc": utc_now_iso(), "cards": []}
        write_json(ledger_path, ledger)
    return ledger_path


def append_evidence_card(root: Path, *, run_id: str, kind: str, summary: str, meta: dict, verdict: str | None = None) -> None:
    ledger_path = ensure_ledger(root)
    ledger = read_json(ledger_path)
    cards = ledger.get("cards")
    if not isinstance(cards, list):
        cards = []
        ledger["cards"] = cards

    card = {"ts": utc_now_iso(), "kind": kind, "summary": summary, "run_id": run_id, "meta": meta}
    if verdict is not None:
        card["verdict"] = verdict

    cards.append(card)
    write_json(ledger_path, ledger)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Run an SDDE Council session (kernel posture).")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--dry-run", action="store_true", help="Write a plan report, but do not change files.")
    ap.add_argument("--apply", action="store_true", help="Run deterministic compilation + gates and record evidence.")
    ap.add_argument("--with-ai", action="store_true", help="Enable AI steps (hosted/local only).")
    ap.add_argument("--json-out", default="", help="Optional path to write a session report JSON.")
    args = ap.parse_args(argv)

    root = Path(args.repo).resolve()
    ai_mode = os.environ.get("AI_MODE", "offline").strip().lower()
    run_id = f"run_{utc_now_iso().replace(':','').replace('-','')}_{uuid.uuid4().hex[:8]}"

    plan = {
        "schema_version": "sdde.council.plan.v1",
        "captured_at_utc": utc_now_iso(),
        "run_id": run_id,
        "repo": str(root),
        "ai_mode": ai_mode,
        "steps": [
            {"name": "sddl_lint", "command": [sys.executable, "tools/sddl_lint.py", "blueprint/", "--strict"]},
            {"name": "sddl_compile", "command": [sys.executable, "tools/sddl_compile.py", "blueprint/", "--strict", "--emit-primitives", "--write-report", "dist/sddl_report.json"]},
            {"name": "sdde_verify", "command": [sys.executable, "tools/sdde_verify.py", "--repo", "."]},
        ],
        "ai_steps": ["architect", "builder", "critic", "scribe"] if ai_mode in {"hosted", "local"} else [],
        "notes": "Offline mode skips AI calls and still produces evidence and reports.",
    }

    if args.dry_run and not args.apply:
        out = root / "artifacts" / "reports" / f"council_plan_{run_id}.json"
        write_json(out, plan)
        append_evidence_card(root, run_id=run_id, kind="council_plan", summary="Council plan written.", meta={"plan_path": str(out)})
        if args.json_out:
            write_json(Path(args.json_out), {"verdict": "PASS", "plan": plan})
        print(f"[council] wrote plan: {out}")
        return 0

    if not args.apply:
        ap.error("Choose one: --dry-run or --apply")

    if args.with_ai and ai_mode == "offline":
        print("[council] ERROR: --with-ai requested but AI_MODE=offline")
        return 2

    append_evidence_card(root, run_id=run_id, kind="run_started", summary="Council run started.", meta={"ai_mode": ai_mode})

    step_results: list[StepResult] = []

    if (root / "blueprint").exists():
        step_results.append(run_py(root, ["tools/sddl_lint.py", "blueprint/", "--strict"]))
        step_results.append(run_py(root, ["tools/sddl_compile.py", "blueprint/", "--strict", "--emit-primitives", "--write-report", "dist/sddl_report.json"]))
    else:
        step_results.append(StepResult(name="blueprint_missing", exit_code=0, detail="blueprint/ not present; skipped"))

    step_results.append(run_py(root, ["tools/sdde_verify.py", "--repo", "."]))

    ok = all(r.exit_code == 0 for r in step_results)
    verdict = "PASS" if ok else "FAIL"

    report = {
        "schema_version": "sdde.council.report.v1",
        "captured_at_utc": utc_now_iso(),
        "run_id": run_id,
        "repo": str(root),
        "ai_mode": ai_mode,
        "verdict": verdict,
        "steps": [{"name": r.name, "exit_code": r.exit_code, "detail": r.detail} for r in step_results],
    }

    out = root / "artifacts" / "reports" / f"council_report_{run_id}.json"
    write_json(out, report)

    append_evidence_card(
        root,
        run_id=run_id,
        kind="run_finished",
        summary=f"Council run finished: {verdict}",
        meta={"report_path": str(out), "steps": report["steps"]},
        verdict=verdict,
  )

    append_jsonl(root / "analytics" / "events.jsonl", {"ts": utc_now_iso(), "kind": "council_run", "run_id": run_id, "verdict": verdict})

    if args.json_out:
        write_json(Path(args.json_out), report)

    print(f"[council] verdict: {verdict}")
    print(f"[council] report: {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
