#!/usr/bin/env python3
"""tools/sdde_task.py

Tasks are durable work artefacts.

A task is a folder under `tasks/` with a canonical `task.json`.

This tool is stdlib-only and intentionally small:
- init: create a new task folder + task.json
- list: list tasks (human or JSON)
- show: print a task.json
- status: change task status and append to a status log

Examples:
  python3 tools/sdde_task.py init --title "Add workflow substrate" --root .
  python3 tools/sdde_task.py list --root . --json
  python3 tools/sdde_task.py show --root . --id T20251222_123045
  python3 tools/sdde_task.py status --root . --id T20251222_123045 --set in_progress --note "started"
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


TASK_SCHEMA = "sdde.task.v1"
VALID_STATUS = {"open", "in_progress", "blocked", "done", "canceled"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_id(raw: str) -> str:
    raw = raw.strip()
    raw = re.sub(r"[^A-Za-z0-9_\-\.]+", "_", raw)
    raw = raw.strip("_")
    return raw[:64] or "task"


def _default_id() -> str:
    # Stable and readable; unique enough for local use.
    return "T" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def _task_dir(root: Path) -> Path:
    return root / "tasks"


def _task_path(root: Path, task_id: str) -> Path:
    return _task_dir(root) / task_id


def _task_json_path(root: Path, task_id: str) -> Path:
    return _task_path(root, task_id) / "task.json"


def _status_log_path(root: Path, task_id: str) -> Path:
    return _task_path(root, task_id) / "status_log.jsonl"


def _read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, sort_keys=False)
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


@dataclass
class Task:
    schema: str
    id: str
    title: str
    status: str
    created_at_utc: str
    updated_at_utc: str
    palette_refs: List[str]
    intent_refs: List[str]
    workflow_refs: List[str]
    evidence_refs: List[str]


def _validate_task_obj(obj: Dict[str, Any]) -> Optional[str]:
    if obj.get("schema") != TASK_SCHEMA:
        return "wrong schema"
    tid = obj.get("id")
    if not isinstance(tid, str) or not tid:
        return "missing id"
    status = obj.get("status")
    if status not in VALID_STATUS:
        return "invalid status"
    title = obj.get("title")
    if not isinstance(title, str) or not title.strip():
        return "missing title"
    for k in ["palette_refs", "intent_refs", "workflow_refs", "evidence_refs"]:
        v = obj.get(k)
        if not isinstance(v, list):
            return f"{k} must be a list"
    return None


def cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    tid = _safe_id(args.id) if args.id else _default_id()
    title = (args.title or "").strip()
    if not title:
        sys.stderr.write("ERROR: --title is required\n")
        return 2

    now = _utc_now()
    t = Task(
        schema=TASK_SCHEMA,
        id=tid,
        title=title,
        status="open",
        created_at_utc=now,
        updated_at_utc=now,
        palette_refs=list(args.palette or []),
        intent_refs=list(args.intent or []),
        workflow_refs=list(args.workflow or []),
        evidence_refs=[],
    )

    path = _task_json_path(root, tid)
    if path.exists() and not args.force:
        sys.stderr.write(f"ERROR: task already exists: {path}\n")
        return 2

    _write_json(path, asdict(t))
    _append_jsonl(
        _status_log_path(root, tid),
        {
            "at_utc": now,
            "event": "created",
            "from_status": None,
            "to_status": "open",
            "note": "",
            "evidence_added": [],
        },
    )
    print(f"+ Created task: {tid} -> {path.relative_to(root).as_posix()}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    tdir = _task_dir(root)
    if not tdir.exists():
        if args.json:
            print("[]")
        else:
            print("(no tasks/ directory)")
        return 0

    tasks: List[Dict[str, Any]] = []
    for p in sorted(tdir.glob("*/task.json")):
        try:
            obj = _read_json(p)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("schema") != TASK_SCHEMA:
            continue
        tasks.append(obj)

    if args.json:
        print(json.dumps(tasks, indent=2, sort_keys=False))
        return 0

    if not tasks:
        print("(no tasks found)")
        return 0

    for t in tasks:
        print(f"{t.get('id','?')} [{t.get('status','?')}] {t.get('title','')}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    tid = _safe_id(args.id)
    path = _task_json_path(root, tid)
    if not path.exists():
        sys.stderr.write(f"ERROR: task not found: {path}\n")
        return 2
    obj = _read_json(path)
    err = _validate_task_obj(obj) if isinstance(obj, dict) else "not an object"
    if err:
        sys.stderr.write(f"ERROR: invalid task.json ({err}): {path}\n")
        return 2
    print(json.dumps(obj, indent=2, sort_keys=False))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    tid = _safe_id(args.id)
    new_status = (args.set or "").strip()
    if new_status not in VALID_STATUS:
        sys.stderr.write(f"ERROR: --set must be one of: {sorted(VALID_STATUS)}\n")
        return 2

    path = _task_json_path(root, tid)
    if not path.exists():
        sys.stderr.write(f"ERROR: task not found: {path}\n")
        return 2

    obj = _read_json(path)
    err = _validate_task_obj(obj) if isinstance(obj, dict) else "not an object"
    if err:
        sys.stderr.write(f"ERROR: invalid task.json ({err}): {path}\n")
        return 2

    old_status = str(obj.get("status"))
    note = (args.note or "").strip()
    evidence_added: List[str] = []
    for ev in (args.add_evidence or []):
        ev = str(ev).strip()
        if not ev:
            continue
        evidence_added.append(ev)
        if ev not in obj.get("evidence_refs", []):
            obj["evidence_refs"].append(ev)

    now = _utc_now()
    obj["status"] = new_status
    obj["updated_at_utc"] = now
    _write_json(path, obj)

    _append_jsonl(
        _status_log_path(root, tid),
        {
            "at_utc": now,
            "event": "status_change",
            "from_status": old_status,
            "to_status": new_status,
            "note": note,
            "evidence_added": evidence_added,
        },
    )

    print(f"~ Task {tid}: {old_status} -> {new_status}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="SDDE tasks (durable work artefacts).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_init = sub.add_parser("init", help="Create a new task folder and task.json")
    ap_init.add_argument("--root", default=".", help="Repo root (default: .)")
    ap_init.add_argument("--id", default="", help="Task id (optional; autogenerated if omitted)")
    ap_init.add_argument("--title", required=True, help="Task title")
    ap_init.add_argument("--palette", action="append", default=[], help="Palette reference (repeatable)")
    ap_init.add_argument("--intent", action="append", default=[], help="Intent reference (repeatable)")
    ap_init.add_argument("--workflow", action="append", default=[], help="Workflow reference (repeatable)")
    ap_init.add_argument("--force", action="store_true", help="Overwrite if task already exists")
    ap_init.set_defaults(fn=cmd_init)

    ap_list = sub.add_parser("list", help="List tasks")
    ap_list.add_argument("--root", default=".", help="Repo root (default: .)")
    ap_list.add_argument("--json", action="store_true", help="Emit JSON list")
    ap_list.set_defaults(fn=cmd_list)

    ap_show = sub.add_parser("show", help="Show a task.json")
    ap_show.add_argument("--root", default=".", help="Repo root (default: .)")
    ap_show.add_argument("--id", required=True, help="Task id")
    ap_show.set_defaults(fn=cmd_show)

    ap_status = sub.add_parser("status", help="Update task status and append to a status log")
    ap_status.add_argument("--root", default=".", help="Repo root (default: .)")
    ap_status.add_argument("--id", required=True, help="Task id")
    ap_status.add_argument("--set", required=True, help="New status: open|in_progress|blocked|done|canceled")
    ap_status.add_argument("--note", default="", help="Optional note for the status change")
    ap_status.add_argument("--add-evidence", action="append", default=[], help="Evidence reference to add (repeatable)")
    ap_status.set_defaults(fn=cmd_status)

    args = ap.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    raise SystemExit(main())
