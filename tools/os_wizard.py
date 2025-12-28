#!/usr/bin/env python3
"""tools/os_wizard.py — SDDE OS Workbench Wizard (beginner-safe).

Goal: a non-technical operator can move from "fresh repo" to "green reports"
without editing config files by hand or inventing requirements in free text.

This wizard:
- only asks forced-choice questions (no "0", no neutral, no empty answers)
- writes structured artefacts (JSON contracts) into the repo
- runs gates and prints the next deterministic command to try

Stdlib-only. Works in AI_MODE=offline.

Notes:
- Free-text may appear only as *non-normative* notes fields in certain JSON files.
- This is a CLI wizard by design; a web UI is an optional Kit that can call the same tools.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _repo_root() -> Path:
    return Path(".").resolve()


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _run(argv: Sequence[str], cwd: Optional[Path] = None) -> int:
    try:
        p = subprocess.run(list(argv), cwd=str(cwd) if cwd else None)
        return int(p.returncode)
    except FileNotFoundError:
        print(f"Missing executable: {argv[0]}")
        return 127
    except KeyboardInterrupt:
        print("Interrupted.")
        return 130


def _choose_one(prompt: str, options: List[Tuple[str, str]]) -> str:
    """Return chosen option key."""
    while True:
        print()
        print(prompt)
        for i, (key, label) in enumerate(options, start=1):
            print(f"  {i}. {label}")
        raw = input("Choose 1-" + str(len(options)) + ": ").strip()
        if raw.isdigit():
            n = int(raw)
            if 1 <= n <= len(options):
                return options[n - 1][0]
        print("Please choose a number from the list.")


def _choose_many(prompt: str, options: List[Tuple[str, str]], max_pick: int) -> List[str]:
    """Return chosen keys. Requires at least 1 choice."""
    while True:
        print()
        print(prompt)
        for i, (key, label) in enumerate(options, start=1):
            print(f"  {i}. {label}")
        print(f"Pick 1-{max_pick}. Example: 1,3,4")
        raw = input("Choices: ").strip()
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        if not parts:
            print("Please pick at least one.")
            continue
        nums: List[int] = []
        ok = True
        for p in parts:
            if not p.isdigit():
                ok = False
                break
            nums.append(int(p))
        if not ok:
            print("Please enter numbers only.")
            continue
        nums = sorted(set(nums))
        if not nums:
            print("Please pick at least one.")
            continue
        if len(nums) > max_pick:
            print(f"Please pick at most {max_pick}.")
            continue
        if any(n < 1 or n > len(options) for n in nums):
            print("One of your choices is out of range.")
            continue
        return [options[n - 1][0] for n in nums]


def _pause() -> None:
    input("\nPress Enter to continue. ")


def action_doctor(repo: Path, dist: Path) -> None:
    print("\nRunning SDDE Doctor.")
    rc = _run([sys.executable, str(repo / "tools" / "sdde_doctor.py"), "--repo", str(repo), "--out-dir", str(dist)])
    if rc == 0:
        print("Doctor report: dist/doctor_report.json")
    else:
        print("Doctor found blocking issues. Open dist/doctor_report.json and fix the first ERROR.")


def action_connect_ai(repo: Path, dist: Path) -> None:
    print("\nConnect AI Wizard.")
    rc = _run([sys.executable, str(repo / "tools" / "sdde_connect_ai.py"), "--repo", str(repo), "--out-dir", str(dist)])
    if rc == 0:
        print("AI connection configured.")
    else:
        print("AI connection did not complete. You can rerun this step at any time.")


def action_targets(repo: Path, dist: Path) -> None:
    print("\nTargets: decide your primary surface and platform reach.")
    primary = _choose_one(
        "Primary surface (what are you shipping first?)",
        [
            ("web", "Web app"),
            ("mobile", "Mobile app"),
            ("desktop", "Desktop app"),
            ("cli", "CLI tool"),
            ("api", "API service"),
            ("dapp", "dApp / blockchain client"),
        ],
    )

    reach = _choose_one(
        "Reach strategy (how wide are you trying to run on Day-0?)",
        [
            ("single_target_first", "Single target first (fastest path)"),
            ("multi_target_now", "Multi-target now (more work, more reach)"),
            ("interoperable_everywhere", "Interoperable everywhere (hardest, most future-proof)"),
        ],
    )

    surface_opts = [
        ("web", "Web"),
        ("mobile", "Mobile"),
        ("desktop", "Desktop"),
        ("cli", "CLI"),
        ("api", "API"),
        ("dapp", "dApp"),
    ]
    selected_surfaces = _choose_many("Surfaces in scope (pick up to 3 now):", surface_opts, max_pick=3)

    platform_opts = [
        ("windows", "Windows"),
        ("macos", "macOS"),
        ("linux", "Linux (Ubuntu, etc.)"),
        ("android", "Android"),
        ("ios", "iOS"),
        ("browser", "Browser (evergreen)"),
    ]

    surfaces: List[Dict[str, Any]] = []
    for sid in selected_surfaces:
        status = "now" if sid == primary else "later"
        print()
        print(f"Platforms for {sid.upper()} — triage now/later/not needed.")
        now = _choose_many("Choose platforms to support NOW (pick up to 3):", platform_opts, max_pick=3)
        remaining = [o for o in platform_opts if o[0] not in now]
        later = []
        not_needed = []
        if remaining:
            later = _choose_many("Choose platforms to support LATER (pick up to 3):", remaining, max_pick=min(3, len(remaining)))
            rest = [o for o in remaining if o[0] not in later]
            not_needed = [o[0] for o in rest]
        surfaces.append({"id": sid, "status": status, "platforms": {"now": now, "later": later, "not_needed": not_needed}, "distribution": []})

    targets = {
        "schema": "sdde.targets.v1",
        "captured_at_utc": _utc_now_iso(),
        "primary_surface": primary,
        "reach_strategy": reach,
        "surfaces": surfaces,
    }

    out = repo / "blueprint" / "targets.json"
    _write_json(out, targets)
    print(f"Wrote {out.relative_to(repo)}")

    # Run gate
    rc = _run([sys.executable, str(repo / "tools" / "sdde_targets_gate.py"), "--repo", str(repo), "--out-dir", str(dist)])
    if rc == 0:
        print("Targets gate: PASS")
    else:
        print("Targets gate: FAIL (see dist/targets_gate_report.json)")


def action_tradeoffs(repo: Path, dist: Path) -> None:
    preset = _choose_one(
        "Tradeoff interview rigor preset:",
        [
            ("quick", "Quick (defaults + fewer dilemmas)"),
            ("power", "Power (more dilemmas, higher confidence)"),
            ("pinnacle", "Pinnacle (strictest, most evidence)"),
        ],
    )
    print("\nRunning tradeoff interview.")
    rc = _run(
        [
            sys.executable,
            str(repo / "tools" / "tradeoffs_interview.py"),
            "--repo",
            str(repo),
            "--out-dir",
            str(dist),
            "--preset",
            preset,
        ]
    )
    if rc == 0:
        print("Tradeoffs profile recorded (see dist/tradeoffs_* reports).")
    else:
        print("Tradeoff interview did not complete. You can rerun this step.")


def action_deploy_plan(repo: Path, dist: Path) -> None:
    print("\nDeploy Plan (web publishing / release posture).")
    surface = _choose_one(
        "Which surface does this deploy plan apply to?",
        [
            ("web", "Web"),
            ("api", "API"),
            ("cli", "CLI"),
            ("desktop", "Desktop"),
            ("mobile", "Mobile"),
            ("dapp", "dApp"),
        ],
    )
    provider = _choose_one(
        "Default deploy provider (choose one):",
        [
            ("vercel", "Vercel (web, preview deploys)"),
            ("netlify", "Netlify (web, preview deploys)"),
            ("cloudflare_pages", "Cloudflare Pages (static web)"),
            ("github_pages", "GitHub Pages (static web)"),
            ("render", "Render (web/api services)"),
            ("fly_io", "Fly.io (services)"),
            ("railway", "Railway (services)"),
            ("self_hosted", "Self-hosted (you operate it)"),
        ],
    )
    strategy = _choose_one("Release strategy:", [("preview", "Preview + Production"), ("production", "Production only")])
    triage = _choose_one("Triage (when do you add a runbook and on-call plan?):", [("now", "Now"), ("later", "Later"), ("not_needed", "Not needed")])

    plan = {
        "schema": "sdde.deploy.plan.v1",
        "captured_at_utc": _utc_now_iso(),
        "surface": surface,
        "deployment": {"provider": provider, "strategy": strategy},
        "triage": triage,
    }
    out = repo / "contracts" / "deploy.plan.json"
    _write_json(out, plan)
    print(f"Wrote {out.relative_to(repo)}")
    rc = _run([sys.executable, str(repo / "tools" / "sdde_deploy_plan_gate.py"), "--root", str(repo), "--out-dir", str(dist)])
    if rc == 0:
        print("Deploy plan gate: PASS")
    else:
        print("Deploy plan gate: FAIL (see dist/deploy_plan_report.json)")

    print("\nOptional Kit: kits/deploy (deployment playbooks; provider-specific checklists).")
    print("  Docs: kits/deploy/README.md")
def action_observability_plan(repo: Path, dist: Path) -> None:
    print("\nObservability Plan (error tracking + telemetry).")
    error_tracking = _choose_one("Error tracking:", [("now", "Now"), ("later", "Later"), ("not_needed", "Not needed")])
    provider = _choose_one(
        "Error tracking provider:",
        [
            ("sentry", "Sentry"),
            ("rollbar", "Rollbar"),
            ("bugsnag", "Bugsnag"),
            ("honeycomb", "Honeycomb"),
            ("self_hosted", "Self-hosted"),
        ],
    )
    telemetry = _choose_one("Telemetry:", [("now", "Now"), ("later", "Later"), ("not_needed", "Not needed")])
    stack = _choose_one("Telemetry stack:", [("opentelemetry", "OpenTelemetry"), ("self_hosted", "Self-hosted minimal")])

    plan = {
        "schema": "sdde.observability.plan.v1",
        "captured_at_utc": _utc_now_iso(),
        "error_tracking": error_tracking,
        "error_tracking_provider": provider,
        "telemetry": telemetry,
        "telemetry_stack": stack,
    }
    out = repo / "contracts" / "observability.plan.json"
    _write_json(out, plan)
    print(f"Wrote {out.relative_to(repo)}")
    rc = _run([sys.executable, str(repo / "tools" / "sdde_observability_plan_gate.py"), "--root", str(repo), "--out-dir", str(dist)])
    if rc == 0:
        print("Observability plan gate: PASS")
    else:
        print("Observability plan gate: FAIL (see dist/observability_plan_report.json)")

    print("\nOptional Kit: kits/observability (baseline logging + provider options).")
    print("  Docs: kits/observability/README.md")
def action_verify(repo: Path, dist: Path) -> None:
    print("\nRunning SDDE Verify (composite gate suite).")
    rc = _run([sys.executable, str(repo / "tools" / "sdde_verify.py"), "--repo", str(repo), "--out-dir", str(dist)])
    if rc == 0:
        print("Verify: PASS — see dist/verify_report.json")
    else:
        print("Verify: FAIL — open dist/verify_report.json and fix the first failing gate.")


def action_debug_bundle(repo: Path, dist: Path) -> None:
    print("\nCreating a redacted debug bundle.")
    rc = _run([sys.executable, str(repo / "tools" / "sdde_debug_bundle.py"), "--repo", str(repo), "--dist", str(dist)])
    if rc == 0:
        print("Debug bundle written to dist/. Share the ZIP + debug_bundle_manifest.json when asking for help.")
    else:
        print("Debug bundle failed. Run Doctor first and try again.")


def action_guided_day0(repo: Path, dist: Path) -> None:
    """A short "inevitable" path: doctor → connect AI (optional) → targets → verify."""
    print("\nGuided Day-0: a short path to a green report.")
    action_doctor(repo, dist)

    ai_mode = os.environ.get("AI_MODE", "").strip().lower() or "hosted"
    if ai_mode != "offline":
        choice = _choose_one(
            "AI connection step:",
            [
                ("connect", "Connect AI now (recommended)"),
                ("skip", "Skip (I will run offline / configure later)"),
            ],
        )
        if choice == "connect":
            action_connect_ai(repo, dist)
    else:
        print("AI_MODE=offline — skipping Connect AI.")

    action_targets(repo, dist)
    action_verify(repo, dist)

    print("\nIf anything failed, run:")
    print("  python3 tools/sdde_doctor.py --repo . --out-dir dist")
    print("  python3 tools/sdde_debug_bundle.py --repo . --dist dist")
    print("and share the debug bundle ZIP when asking for help.")


def main(argv: Optional[List[str]] = None) -> int:
    repo = _repo_root()
    dist = repo / "dist"
    dist.mkdir(parents=True, exist_ok=True)

    actions = [
        ("guided_day0", "Guided Day-0 (recommended)", action_guided_day0),
        ("doctor", "Run Doctor (sanity checks)", action_doctor),
        ("connect_ai", "Connect AI (wizard)", action_connect_ai),
        ("targets", "Set Targets (surfaces + platforms)", action_targets),
        ("tradeoffs", "Tradeoff Interview (dilemmas)", action_tradeoffs),
        ("deploy_plan", "Deploy Plan", action_deploy_plan),
        ("observability_plan", "Observability Plan", action_observability_plan),
        ("verify", "Run Verify (gates)", action_verify),
        ("debug_bundle", "Create Debug Bundle (redacted ZIP)", action_debug_bundle),
        ("exit", "Exit", None),
    ]

    while True:
        print()
        print("SDDE Workbench Wizard")
        print("---------------------")
        for i, (_, label, __) in enumerate(actions, start=1):
            print(f"  {i}. {label}")
        raw = input("Choose 1-" + str(len(actions)) + ": ").strip()
        if not raw.isdigit():
            print("Please choose a number from the list.")
            continue
        n = int(raw)
        if n < 1 or n > len(actions):
            print("Choice out of range.")
            continue
        key, label, fn = actions[n - 1]
        if key == "exit":
            print("Bye.")
            return 0
        if fn is None:
            continue
        fn(repo, dist)
        _pause()


if __name__ == "__main__":
    raise SystemExit(main())
