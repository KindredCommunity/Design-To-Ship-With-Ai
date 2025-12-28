# Hello Support Queue

A minimal, deterministic support ticketing flow.

This capstone is intentionally small. Its purpose is to exercise the SDDE kernel
across engineering, design, and experience surfaces without requiring a specific tech stack.

## What you will prove

- **Intent lock:** `intake.json` captures the project with no free‑text requirements.
- **Spec:** `feature.sddl` expresses roles, data, scenes, flows, and policies.
- **Generation:** `tools/sddl_compile.py` produces `feature.json` deterministically from `feature.sddl`.
- **Verification:** `tools/sdde_verify.py` + `tools/sdde_capstones_gate.py` enforce the kernel and the capstone pack.
- **Ship:** `tools/ship_bundle.py` produces a deterministic zip you can hash and reproduce.

## Run (workflow, recommended)

From repo root:

```bash
python3 tools/sdde_workflow_run.py --root . --workflow workflows/capstone_hello_support_queue.json --out dist/run_reports/hello_support_queue_run.json
