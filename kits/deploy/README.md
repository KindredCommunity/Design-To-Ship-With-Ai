# Kit: Deployment Playbooks (documentation-first)

This Kit turns `contracts/deploy.plan.json` into **safe, repeatable shipping steps**.

It is intentionally kernel-neutral:
- the kernel records *intent* (surface + provider class + release posture)
- the Kit tells you how to implement that intent in the ecosystem you choose

Nothing here is required to run the Golden Path. Use it when you are ready to ship.

## How this Kit fits the SDDE method

**Inputs (contracts):**
- `contracts/deploy.plan.json` — your chosen surface + provider class + release posture
- `blueprint/targets.json` — the surfaces you committed to support

**Gate:**
- `python3 tools/sdde_deploy_plan_gate.py --root . --out-dir dist`

The gate is not a deployment engine. It is a **truth guard**: it ensures you recorded a coherent plan.

## Provider classes (choose one; switch later by updating the plan)

This Kit names common provider classes because beginners need concrete options. None are load-bearing.

### Web (static or SSR)
Common classes:
- **Preview deploy platforms**: good for web previews and PR reviews (e.g., Vercel, Netlify).
- **Service platforms**: good for SSR web apps or mixed web+API (e.g., Render).
- **Container-first platforms**: good when you ship as a container (e.g., Fly.io).
- **Self-hosted**: a VM or bare metal you manage.

### API / services
Common classes:
- **Container/service platforms** (Render, Fly.io, etc.)
- **Managed runtimes / serverless** (provider-specific)
- **Self-hosted** (VM/bare metal)

### CLI / desktop / mobile
These are usually “deploy by release artefacts”:
- **GitHub releases** (or equivalent) for installers / binaries
- **App stores** (mobile) with their own submission workflows

## Minimal runbook (copy/paste template)

A runbook is a *publicly readable* set of steps that a future maintainer can follow.
Avoid secrets. Link to secret locations, never paste them.

### Runbook: Release checklist

1. Confirm the repo is green:
   - `python3 tools/publish_ready.py --root . --out-dir dist --strict`
2. Produce build artefacts for the target surface(s).
3. Publish to your chosen provider.
4. Verify externally:
   - load the web page / call the API endpoint / install the binary
5. Capture evidence:
   - keep `dist/publish_report.json` and the relevant logs / screenshots in your evidence system.

## Safety rails (recommended)

- Prefer **preview + production** for web: it makes mistakes cheap.
- Keep a single “source of truth” config:
  - plans in `contracts/*`
  - provider-specific secrets outside the repo (local `.env`, host secret stores)
- Never log secrets. Treat logs as public.

## Next steps

- Run the wizard action for Deploy Plan and re-run the gate until it passes:
  - `python3 tools/os_wizard.py`
- Then implement the plan using your preferred provider class.
