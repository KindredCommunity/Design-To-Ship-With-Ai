# Analytics insights

This file is an optional scratchpad for maintainers to capture analysis notes.
It has no effect on the kernel, gates, or capstones.

## House rules
- Do not store secrets or personal data.
- Prefer linking to evidence reports in dist/ over repeating their contents.
- When you record an observation, also record the command that produced it.

## Example entry
- Date: 2025-12-25
- Command: python3 tools/sdde_verify.py --repo . --out-dir dist
- Observation: design_plane/layout_inventory failed because two global states were missing.
- Fix: add "visited" and "selected" to ui/states.json required_global_states.
