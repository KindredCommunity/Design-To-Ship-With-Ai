# Kit: Observability Playbooks (documentation-first)

This Kit turns `contracts/observability.plan.json` into **safe defaults** plus **optional provider integrations**.

It is intentionally kernel-neutral:
- the kernel records *intent* (do we want error tracking / telemetry now?)
- the Kit explains baseline observability that works everywhere, plus common provider options

## How this Kit fits the SDDE method

**Inputs (contracts):**
- `contracts/observability.plan.json` — intent for error tracking and telemetry
- `contracts/ai.json` and other contracts — treat these as sensitive; never print secrets

**Gate:**
- `python3 tools/sdde_observability_plan_gate.py --root . --out-dir dist`

The gate ensures you recorded a coherent plan; it does not configure providers.

## Baseline observability (works everywhere)

Even if you postpone providers, keep these baseline habits:

1. **Structured logs**
   - Prefer log lines with clear fields (time, severity, component, run_id).
   - Keep logs short and actionable.

2. **No secrets in logs**
   - Never log API keys, tokens, cookies, or full request bodies.
   - When you must reference a secret, log a fingerprint (hash prefix + last-4).

3. **Deterministic run identifiers**
   - Include a `run_id` in workbench runs and attach it to error reports.
   - Keep reports in `dist/` so they can be attached as evidence.

## Error tracking (optional providers)

Common classes:
- **Managed error tracking**: Sentry, Rollbar, Bugsnag (and equivalents).
- **Self-hosted**: if you need full control.

What to record in your plan:
- whether error tracking is **now/later/not needed**
- your provider class (managed vs self-hosted)
- the surface(s) it applies to (web, api, desktop, etc.)

## Telemetry (optional)

Common classes:
- **OpenTelemetry**: portable tracing/metrics conventions.
- **Self-hosted minimal**: logs + periodic “health snapshots”.

Start small:
- logs + a health endpoint (for APIs)
- tracing later, when you have latency or reliability questions you cannot answer

## Minimal runbook (copy/paste template)

### Runbook: Incident triage (baseline)

1. Find the failing run:
   - identify `run_id` (from the CLI output or dist report file names)
2. Collect evidence:
   - relevant `dist/*_report.json`
   - relevant logs
3. Re-run deterministically:
   - re-run the same command with the same inputs
4. Decide:
   - fix now, or record as “known issue” with a planned remediation

## Next steps

- Run the wizard action for Observability Plan and re-run the gate until it passes:
  - `python3 tools/os_wizard.py`
- Implement baseline structured logging in your chosen surface(s).
- Add provider integrations only when you are ready.
