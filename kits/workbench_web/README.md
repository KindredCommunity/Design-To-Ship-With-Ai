# Kit: Web Workbench (documentation-first)

This Kit describes a browser-based SDDE workbench that wraps the kernel tools without changing what “truth” means.

## What this Kit is for

Use a web workbench when you want:

- a browser editor and terminal,
- a guided “Run Day‑0” button that still executes the same kernel tools,
- a simple way to share gate reports with a teammate.

## Non-negotiables

A web workbench must not change these kernel rules:

- Contracts live in files (for example `blueprint/intake.json`, `contracts/*.json`, `design/*.json`).
- Gates are executed as commands and emit reports under `dist/`.
- Evidence is recorded as artefacts; secrets never appear in reports or commits.

## Allowed architectures

Choose one of these patterns:

1) Hosted development environment  
Examples include a cloud dev environment with a browser editor and terminal. The workbench runs the kernel tools inside that environment.

2) Self-hosted browser IDE  
Run a browser editor on your own machine or server. The workbench remains a thin UI that shells out to the same commands.

3) “Hybrid” web UI + local runner  
A browser UI triggers runs on a local agent process. The agent executes `python3 tools/os_wizard.py`, `python3 tools/sdde_verify.py`, and similar commands.

The kernel does not require any specific provider. This Kit exists to keep the interface layer optional and reversible.

## Minimal feature set

A web workbench is “real” when it can do these, using the printed tools:

- Run the Day‑0 wizard (`python3 tools/os_wizard.py`).
- Run verification (`python3 tools/sdde_verify.py --root . --out-dir dist`).
- Display `dist/*_report.json` with pass/fail and next steps.
- Zip a redacted debug bundle (`python3 tools/sdde_debug_bundle.py --root . --out dist`).

## Operator flow

1. Open the repo in your chosen web environment.
2. Run the Day‑0 wizard and complete deterministic intake.
3. Run verification and review reports in `dist/`.
4. Commit contracts, not secrets.
