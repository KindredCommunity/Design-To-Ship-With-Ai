# Tasks (durable work)

A task is the smallest unit of work that SDDE OS can track **as an artefact**.

Why this exists:

- work should not live only in a chat transcript,
- a task must be reproducible days/weeks later,
- and every run should emit machine-readable evidence.

This folder is intentionally lightweight:

- `tasks/<task_id>/task.json` is the canonical record (`schema: sdde.task.v1`).
- Optional notes can live alongside it (`notes.md`, diagrams, screenshots).
- A workflow run report can be linked from the task via `evidence_refs`.
- Status history is appended to `tasks/<task_id>/status_log.jsonl`.

Create and list tasks:

```bash
python3 tools/sdde_task.py init --root . --title "My first SDDE task"
python3 tools/sdde_task.py list --root .
python3 tools/sdde_task.py show --root . --id T20251222_123045
```

Update status and attach evidence:

```bash
python3 tools/sdde_task.py status --root . --id T20251222_123045 --set in_progress --note "started"
python3 tools/sdde_task.py status --root . --id T20251222_123045 --set done --add-evidence dist/run_day0_R20251222_123045.json
```
```bash
python3 tools/sdde_task.py init --title "Describe the work" --root .
python3 tools/sdde_task.py list --root .
```
