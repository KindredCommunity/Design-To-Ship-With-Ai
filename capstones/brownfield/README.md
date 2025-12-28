# Brownfield — Legacy Assimilation (Capstone)

This capstone proves that SDDE OS can **assimilate an existing repository** (brownfield) without rewriting it.

It demonstrates four operator moves:

1. **Inventory**: scan the legacy repo and emit a durable report (`dist/brownfield_report.json`).
2. **Characterization**: capture stable facts about the repo (languages, build signals, entrypoints, footprint).
3. **Safe migration**: produce an **additive-only overlay** patch (`dist/brownfield_overlay.patch`) that introduces SDDE scaffolding
   without touching legacy source files.
4. **Evidence**: run kernel gates and ship a bundle.

The legacy project used here is intentionally small, but structured like a real repo.

## Run (workflow)

From the repo root:

```bash
python3 tools/sdde_workflow_run.py --root . --workflow workflows/capstone_brownfield.json
