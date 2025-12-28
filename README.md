# SDDE OS — Repo-in-Book Kernel (Reader Distribution)

This repository is the **minimal, stdlib-only SDDE OS kernel** printed inside *Design to Ship with AI*.

It is designed so a beginner can:
- Generate a deterministic **intake** (`blueprint/intake.json`) via a wizard.
- Compile SDDL, run **gates**, and record **evidence**.
- Regenerate implementations *behind contracts* (Kits live outside the kernel posture).

## Day‑0 (Golden Path)

Verify the kernel is coherent and runnable:

```bash
python3 tools/sdde_verify.py --repo .
```

Run the guided wizard:

```bash
python3 tools/os_wizard.py
```

## Offline-first

By default, the kernel runs without network access:

```bash
export AI_MODE=offline
```

Hosted and local AI adapters are optional, and must remain behind contracts.

## Where to look

- `blueprint/` — deterministic intake + SDDL inputs
- `contracts/` — contracts and policy packs
- `tools/` — stdlib-only tooling
- `evidence/` — evidence ledger and cards
- `library/` — prompts + starter patterns
- `docs/` — phase checklists and runbooks
---

## Local Workbench UI (no dependencies)

This repo includes a minimal local web UI that wraps the kernel tools and shows gate reports.

Run:

```bash
python3 tools/workbench_local.py
```

It opens a browser at `http://127.0.0.1:7331` (override with `SDDE_WORKBENCH_PORT`).

The UI can:
- create a new workspace via `genesis.py`
- run the Wizard, Verify, and Debug Bundle tools in a chosen workspace
- list and view `dist/*.json` reports
