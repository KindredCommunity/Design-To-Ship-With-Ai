# Capstones

Capstones are small, reproducible projects that prove the SDDE OS Kernel works end‑to‑end.

Each capstone is a folder with:
- `README.md` — the walkthrough and acceptance criteria
- `intake.json` — deterministic intake (no free‑text requirements)
- `feature.sddl` — a small SDDL spec
- `feature.json` — compiled output, kept in sync by gates
- a matching workflow: `workflows/capstone_<capstone_id>.json`

Run the capstones gate:

```bash
python3 tools/sdde_capstones_gate.py --root . --capstones capstones --out-dir dist
