#!/usr/bin/env python3
"""tools/self_hosting_readiness.py

Self-hosting gate for *Design to Ship with AI*.

This checks whether your environment is ready to self-host SDDE OS AI modes
in a stack-neutral way:

- Validates the `AI_MODE` contract (`hosted`, `offline`, `local`).
- For `AI_MODE=hosted`, requires `OPENAI_API_KEY` to be present.
- For `AI_MODE=local`, requires `OPENAI_COMPAT_BASE_URL` (an OpenAI-compatible HTTP endpoint).
- Optionally writes a JSON report to `dist/self_hosting_report.json`.

Exit codes:
- 0 → OK (ready to self-host).
- 2 → Not ready (one or more blocking issues).
- 1 → Unexpected error.

This script is stdlib-only and safe to run anywhere Python 3.9+ is available.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List

VALID_AI_MODES = {"hosted", "offline", "local"}

@dataclass
class ReadinessReport:
    ai_mode: str
    ai_mode_valid: bool
    issues: List[str]
    warnings: List[str]
    env: Dict[str, str]

    @property
    def ok(self) -> bool:
        return self.ai_mode_valid and not self.issues

def collect_report() -> ReadinessReport:
    env: Dict[str, str] = {}
    for key in ("AI_MODE", "OPENAI_API_KEY", "OPENAI_COMPAT_BASE_URL", "SDDE_LOCAL_BASE_URL"):
        if key in os.environ:
            # Store a masked version for safety; we never print full secrets.
            value = os.environ[key]
            masked = value if len(value) <= 8 else value[:4] + "<redacted>" + str(len(value) - 4)
            env[key] = masked

    issues: List[str] = []
    warnings: List[str] = []

    ai_mode = os.environ.get("AI_MODE", "").strip() or "hosted"
    if ai_mode not in VALID_AI_MODES:
        issues.append(
            f"AI_MODE must be one of {sorted(VALID_AI_MODES)}, found {ai_mode!r}. "
            "Set AI_MODE=hosted, offline, or local."
      )
        ai_mode_valid = False
    else:
        ai_mode_valid = True

    if ai_mode == "hosted":
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            issues.append(
                "AI_MODE=hosted but OPENAI_API_KEY is not set. " 
                "Add it as an environment variable or Codespaces secret."
          )
    elif ai_mode == "local":
        base_url = os.environ.get("OPENAI_COMPAT_BASE_URL", "").strip()
        if not base_url:
            issues.append(
                "AI_MODE=local but OPENAI_COMPAT_BASE_URL is not set. " 
                "Point this at your local OpenAI-compatible endpoint."
          )

    if ai_mode == "offline":
        warnings.append(
            "AI_MODE=offline: SDDE OS will run without network calls. " 
            "Some hosted-only examples may not work until you switch modes."
      )

    return ReadinessReport(
        ai_mode=ai_mode,
        ai_mode_valid=ai_mode_valid,
        issues=issues,
        warnings=warnings,
        env=env,
  )

def write_json_report(report: ReadinessReport, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf8") as f:
        json.dump(asdict(report), f, indent=2, sort_keys=True)

def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="self_hosting_readiness",
        description=(
            "Check whether your environment is ready to self-host SDDE OS AI modes " 
            "(hosted, offline, or local). "
            "Produces a human-readable summary and an optional JSON report."
      ),
  )
    parser.add_argument(
        "--json-out",
        default="dist/self_hosting_report.json",
        help="Where to write the JSON report (default: dist/self_hosting_report.json)",
  )
    args = parser.parse_args(argv)

    try:
        report = collect_report()
        print("Self-hosting readiness for SDDE OS", file=sys.stdout)
        print("----------------------------------", file=sys.stdout)
        print(f"AI_MODE: {report.ai_mode}", file=sys.stdout)
        if report.env:
            print("Observed environment variables:", file=sys.stdout)
            for key, value in sorted(report.env.items()):
                print(f"  {key}={value}", file=sys.stdout)
        else:
            print("Observed environment variables: (none)", file=sys.stdout)

        if report.issues:
            print("", file=sys.stdout)
            print("Blocking issues:", file=sys.stdout)
            for issue in report.issues:
                print(f"  - {issue}", file=sys.stdout)

        if report.warnings:
            print("", file=sys.stdout)
            print("Warnings:", file=sys.stdout)
            for warning in report.warnings:
                print(f"  - {warning}", file=sys.stdout)

        out_path = Path(args.json_out)
        write_json_report(report, out_path)
        print("", file=sys.stdout)
        print(f"JSON report written to {out_path}", file=sys.stdout)
        return 0 if report.ok else 2
    except Exception as exc:  # pragma: no cover - defensive
        print(f"Unexpected error in self_hosting_readiness: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
