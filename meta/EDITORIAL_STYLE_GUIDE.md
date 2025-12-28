# Editorial Style Guide — Design to Ship with AI (SDDE OS)

This file is normative for *writing* the book. It does not change SDDE OS behavior,
but it prevents the manuscript from drifting into a single bland tone.

## Two intentional voices (strict separation)

### Essay voice (Meaning / framing)

Use Essay voice when the reader is building a *mental model*.

- Patient, historical, grounded.
- Uses metaphor sparingly and only to clarify.
- Names real players and real events **only** when it helps a beginner orient.
- Avoids freezing volatile details into the load-bearing method.
  - If a detail will be wrong in 6–12 months, it belongs in `meta/SCENE_PLAYERS.md` or a dated snapshot section, not in core chapters.

### Docs voice (Method / machine / gates / ops)

Use Docs voice when the reader must *do something deterministically*.

- Imperative, checklists, exact commands.
- Avoid metaphor and hype.
- Every procedure must terminate in a verifiable artefact (file, log, hash, report).
- Contract fences are sacred: any `python/js/bash/json/yaml` fence must run/parse as printed.

## Kernel neutrality, Kits specificity

- Kernel content must be stack-neutral and product-neutral.
- Anything that depends on a specific cloud, database, vendor API, or framework belongs in an opt-in Kit.
- If you mention a vendor in kernel chapters, it must be an example, clearly labeled as optional, and never required for the Golden Path.

## Beginner determinism (NO_FREE_TEXT_INTAKE_V1)

- The beginner kernel intake has **no free-text requirements entry**.
- Text is allowed only for labels and non-normative notes.
- Anything that affects compilation must be structured and schema-validated.

## Naming and definitions

- Define new terms once, early, with a short, stable definition.
- Prefer nouns over slogans: “evidence ledger” beats “memory.”
- Use consistent filenames, schema names, and gate names across the entire manuscript.

## Sources and recency

- When referencing the external world (tools, models, benchmarks), prefer primary sources.
- Put volatile details (dates, funding rounds, leaderboard scores) into `meta/SCENE_PLAYERS.md` and keep a “last updated” date.
