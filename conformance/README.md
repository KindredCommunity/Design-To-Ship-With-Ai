# Conformance harness

SDDE OS is designed to be fork-safe. A fork can change Kits, add Domains, and evolve the workbench — without weakening the Kernel contracts.

This folder defines a **conformance harness**: a deterministic, offline check that a repo still satisfies the Kernel invariants required for safe community ownership.

## What conformance means

A repo is **conformant** when:

- Required Kernel artefacts exist (contracts, schemas, core tools).
- The Kernel contract gates pass in strict mode.
- The repo can emit a machine-readable report proving the above.

Conformance is not about product features. It is a *fork discipline* tool.

## Run it

From the repo root:

```bash
python3 tools/sdde_conformance_gate.py --root . --policy conformance/policy.json --out-dir dist --strict
```

Outputs:

- `dist/conformance_report.json`

Exit code:

- `0` — conformant
- `2` — nonconformant (strict mode)

## Recommended fork discipline

If you maintain a fork:

1. **Keep Kernel changes rare and explicit.**
   - Prefer adding or modifying behavior in Kits.
   - If you must change contracts, update the relevant schemas and gates as part of the same change.

2. **Never weaken the contract floor.**
   - `contracts/manifest.policy.json` is the minimum set of Kernel artefacts.
   - Add new required artefacts when needed, but do not remove required ones without a governance decision.

3. **Run verify + conformance in CI.**
   - `sdde_verify` establishes repo integrity and contract integrity.
   - `sdde_conformance_gate.py` produces a focused report suitable for third parties.

4. **Treat the report as a public claim.**
   - If you publish a fork, publish your latest `conformance_report.json` for transparency.

## Non-goals

- Conformance does not mandate a specific stack or deployment platform.
- Conformance does not guarantee feature completeness; it only guarantees Kernel integrity.
