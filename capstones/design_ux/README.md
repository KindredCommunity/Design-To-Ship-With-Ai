# Design + UX Capstone (v1)

This capstone proves the **Experience → Design → Interop** chain end-to-end using verifiable artefacts and gate reports.

It is intentionally **bounded**:
- It does not add a new product stack.
- It does not rely on subjective taste.
- It produces reviewer-facing evidence (`dist/*_report.json`) you can publish alongside a release.

## Scenario

A one-person enterprise offers a support channel.

- A customer can submit a support request.
- A support agent can triage and respond.
- The system must be usable on common targets (desktop web, mobile web), and portable across typical workflow engines.

The goal is not to ship a UI implementation. The goal is to ship **contracts** that make UI/UX outcomes reviewable and repeatable.

## Required artefacts (this capstone’s scope lock)

This capstone is green only when these artefacts exist and the reports below are produced.

### Capstone artefacts

- `capstones/design_ux/intake.json`
- `capstones/design_ux/experience_slice.json` (includes `experience_outcomes[]`)
- `capstones/design_ux/design_slice.json`
- `capstones/design_ux/interop_slice.json`
- `capstones/design_ux/feature.sddl` and `capstones/design_ux/feature.json`
- `workflows/capstone_design_ux.json`

The capstone is **contract-driven**: `design_slice.json` declares which **surfaces** and **components** are in scope for review, and binds them to the Design Plane gates.

### Plane artefacts (inputs)

These are already part of the SDDE OS Kernel and are validated by `sdde_verify`:

- Experience Plane: `experience/*`
- Design Plane: `design/*`
- Interop rule sources: `interop/*`

**Experience binding for this capstone**

- Persona: `p_beginner` (in `experience/journey.json`)
- Scenario: `s_design_ux_capstone` (added this cycle)
- Success signal: `dist/capstones_report.json` shows `design_ux` as `ok == true`
- Support posture: `experience/support.json` (docs + community + issues)


### Evidence artefacts (outputs)

This capstone must produce (at minimum):

The reviewer-facing evidence for this capstone is the **ship bundle zip** plus the matching **dist/*_report.json** files listed below.

- `dist/verify_report.json`
- `dist/design_plane_report.json`
- `dist/experience_plane_report.json`
- `dist/interop_rules_report.json`
- `dist/capstones_report.json`
- `dist/ship_bundles/design_ux.zip`

## Measurable outcomes (reviewer-facing)

This capstone is intentionally measurable in terms of *contracts and checks*, not taste.

1. **Experience is declared and checked.**
   - `sdde_experience_plane_gate` passes and the report counts are non-zero.

2. **Design standards are declared and checked.**
   - `sdde_design_plane_gate` passes and the report counts are non-zero.
   - Tokens / layout inventory / brand profile exist as concrete JSON, not prose.
   - The capstone binds these files to the scenario via `capstones/design_ux/design_slice.json`.

3. **Interop constraints are declared and checked.**
   - `sdde_interop_rules_gate` passes and lists at least one rule source and at least one import-log entry.

4. **Capstone evidence is packaged.**
   - `dist/ship_bundles/design_ux.zip` exists and contains the capstone folder (the contracts and scope lock).

## Interop binding for this capstone

This capstone treats interoperability as a **declared constraint**, not a guess.

- Targets: desktop web + mobile web (`capstones/design_ux/interop_slice.json`).
- Repository rule sources are inventoried by the kernel (`dist/interop_rules_report.json`) and acknowledged via `interop/import_log.json`.
- The capstone maps design surfaces to targets so reviewers can reason about constraints without a stack-specific UI implementation.


## Run

From the repo root:

```bash
python3 tools/sdde_workflow_run.py --root . --workflow workflows/capstone_design_ux.json
