# Kit: Desktop Workbench (documentation-first)

This Kit describes a desktop wrapper for SDDE: a launcher and reports viewer that calls the kernel tools.

## What this Kit is for

Use a desktop workbench when you want:

- a “single app” feel (open a project, run the wizard, see reports),
- local-first operation (works offline when `AI_MODE=offline`),
- a friendly UI for troubleshooting and sharing redacted bundles.

## Non-negotiables

A desktop workbench must preserve these properties:

- The kernel tools remain the source of behaviour (CLI commands still work).
- Contracts remain plain files in the repo.
- Reports are produced in `dist/` and are reviewable without the workbench.

## Suggested UI surfaces

A minimal desktop workbench usually has:

- Project chooser (repo root selector).
- Buttons that execute kernel commands:
  - Day‑0 wizard
  - Verify (run gates)
  - Create debug bundle
- A report viewer for `dist/*_report.json` with:
  - PASS/FAIL
  - issues and warnings
  - “next step” links to the relevant chapter/contract

## Secret handling

A desktop workbench should store secrets in a secure local store (OS keychain or equivalent) and only write *redacted* fingerprints into `contracts/ai.connection.json`. It must never write raw keys into the repo.

## Operator flow

1. Open a repo folder.
2. Run Day‑0 and complete deterministic intake.
3. Run verification and review reports.
4. Export a redacted debug bundle when you need help.
