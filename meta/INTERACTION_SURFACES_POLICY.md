# Interaction Surfaces Policy (Normative)

This file defines how SDDE OS should be used by an operator.

## Default posture

- CLI is canonical.
  - The operator runs commands and edits repo files.
  - The system writes reports and evidence to disk.

- Chat is discretionary.
  - Use chat only when it provides leverage: bootstrap, review, debugging, brainstorming, or coaching.
  - Do not let chat become the place where truth lives.

## Allowed uses of chat

1) Bootstrap
- Generating the first repo-shaped artefacts (or patching the manuscript) when the OS does not exist yet.
- Producing portability packs and norms that rehydrate new sessions.

2) Review
- Critiquing a plan, contract, report, or diff.

3) Debugging
- When a gate fails or a tool errors, interpret the report and propose the smallest safe fix.

4) Brainstorming
- Idea generation is allowed, but outcomes must be committed to repo artefacts before they are actionable.

## Disallowed uses of chat (default)

- Treating chat output as authoritative without writing it to files.
- Building production code by copy/paste from chat as the primary workflow.
- Allowing “conversation state” to substitute for contracts, evidence, or gate reports.

## The AI Coach rule

A Coach is permitted on two conditions:

1) Coach output must land in artefacts
- Coach suggestions must be written into:
  - `intent/` or `contracts/` (decisions),
  - `library/prompts/` (prompt assets),
  - `reports/` (machine outputs),
  - `evidence/` (append-only record).

2) Coach must cite file paths
- A Coach response must always point to the exact files to read/edit next.
- The Coach must not require the operator to retype context from memory.

## Enforcement

When the assistant is asked to “continue/patch/apply as build”:
- it produces an updated manuscript artefact in the same response,
- it prioritizes the biggest rock toward the telos,
- and it does not request manual copy/paste edits as “manual steps”.
