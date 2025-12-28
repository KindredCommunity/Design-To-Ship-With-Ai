Countermeasures (sdde.competition.countermeasures.v1)
Captured: 2025-12-23

Each dimension has one of three SDDE answers:
- Kernel: shipped as stack-neutral kernel mechanism + gate
- Kit: shipped as an optional kit (stack/service specifics)
- Boundary: we narrow the promise and state the limit explicitly

Non-negotiables (must be Kernel):

- deterministic_intake
  Answer: Kernel.
  Mechanism: palette-first deterministic intake; schema-locked intent.
  Proof: intent JSON + intake gate reports.

- schema_lock
  Answer: Kernel.
  Mechanism: typed holes; schema validation; refusal to compile without required fields.
  Proof: schema lock gate + failing examples in the book.

- gates_as_contracts
  Answer: Kernel.
  Mechanism: runnable gates for every claim; failing gates stop the workflow.
  Proof: dist/*_report.json + exit codes.

- evidence_outputs
  Answer: Kernel.
  Mechanism: every gate emits a report and a manifest of what ran.
  Proof: reports checked into snapshots or attached to PRs.

- kernel_stack_neutral
  Answer: Kernel.
  Mechanism: all kernel tools are stdlib-only; stack specifics in Kits.
  Proof: no third-party deps in kernel; kits live under kits/.

- design_plane_contracts
  Answer: Kernel.
  Mechanism: design contracts (brand, standards, emotions, a11y, layout, tokens, UX) + design gates.
  Proof: design plane reports + a11y checks + layout inventory.

Parity targets (Kernel or Kit):

- workflow_as_artefacts
  Current status: Planned → Kernel.
  Target: tasks/workflows/runs represented as files; replayable verification streams.

- multi_repo_atlas
  Current status: Shipped → Kernel.
  Target: deterministic repo atlas generator + freshness gate (kernel, stdlib-only).

- org_governance_layer
  Current status: Kit.
  Target: optional dashboards, budgets, role controls, exports.

This file is the “answer key.” If a competitor gains a real advantage, we update either:
- Kernel mechanisms and gates,
- Kit implementations,
- or the stated boundary.
