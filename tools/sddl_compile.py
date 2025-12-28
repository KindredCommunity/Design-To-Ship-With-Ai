#!/usr/bin/env python3
"""tools/sddl_compile.py

Stdlib-only SDDL compiler.

SDDL in this book is YAML-like. The kernel Golden Path forbids `pip install`, so we provide a
tiny, deterministic YAML-subset parser that supports exactly what the book uses:

- mappings: `key: value` and `key:` blocks
- lists: `- item` and `- key: value` blocks
- scalars: strings (quoted or bare), integers, booleans, null

This compiler produces:
- a lossless JSON representation next to each `.sddl` source file
- an optional primitive graph (`--emit-primitives`) derived from the parsed document

Determinism contract:
- tabs are rejected
- indentation must be spaces and structurally consistent
- unknown top-level keys are rejected in `--strict` mode unless explicitly allowed (`--allow-x`)

Import contract:
- tools are executed as `python3 tools/<tool>.py` from the repo root
- the compiler adds the repo root to `sys.path` so `sddl/*` modules can be imported deterministically
"""

from __future__ import annotations

import argparse
import json
import hashlib
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

# Ensure repo root is importable when running `python3 tools/sddl_compile.py <path>`
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sddl.primitives import derive_primitives, validate_primitives  # noqa: E402

ALLOWED_TOP_KEYS: Sequence[str] = (
    "sddl_version",
    "feature",
    "palettes",
    "actors",
    "scenes",
    "flows",
    "data",
    "policies",
    "outputs",
)

# Namespace rule for extension keys (only allowed when --allow-x)
EXT_PREFIX = "x_"

class SDdlCompileError(Exception):
    pass

def _strip_comment_line(line: str) -> Optional[str]:
    stripped = line.strip()
    if not stripped:
        return None
    if stripped.startswith("#"):
        return None
    return line.rstrip("\n")

def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if s == "":
        return ""
    # quoted strings
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        # minimal unescape for common sequences in double quotes
        inner = s[1:-1]
        if s.startswith('"'):
            inner = inner.replace('\\n', '\n').replace('\\t', '\t').replace('\\"', '"').replace('\\\\', '\\')
        return inner
    lower = s.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower == "null":
        return None
    # integer
    if s.isdigit() or (s.startswith("-") and s[1:].isdigit()):
        try:
            return int(s)
        except ValueError:
            return s
    return s

@dataclass
class _Frame:
    indent: int
    container: Any
    pending_key: Optional[str] = None

def parse_yaml_lite(text: str) -> Any:
    """Parse a YAML-like subset into Python objects (dict/list/scalar).

    This is deliberately tiny and opinionated. It is not a general YAML parser.
    """

    if "\t" in text:
        raise SDdlCompileError("Tabs are not allowed in SDDL. Use spaces for indentation.")

    lines = text.splitlines()
    root: Any = None
    stack: List[_Frame] = []

    def current_frame() -> Optional[_Frame]:
        return stack[-1] if stack else None

    def ensure_container_for_pending(child_indent: int, child_starts_list: bool) -> _Frame:
        fr = current_frame()
        if fr is None or fr.pending_key is None:
            raise SDdlCompileError("Internal parser error: expected pending key")
        if not isinstance(fr.container, dict):
            raise SDdlCompileError("Internal parser error: pending key on non-dict container")
        new_container: Any = [] if child_starts_list else {}
        fr.container[fr.pending_key] = new_container
        fr.pending_key = None
        new_fr = _Frame(indent=child_indent, container=new_container, pending_key=None)
        stack.append(new_fr)
        return new_fr

    for lineno, raw in enumerate(lines, start=1):
        kept = _strip_comment_line(raw + "\n")
        if kept is None:
            continue

        # count leading spaces
        indent = len(kept) - len(kept.lstrip(" "))
        content = kept.strip()

        # adjust stack to current indent
        while stack and indent < stack[-1].indent:
            stack.pop()

        # If we are more indented than the current frame and there is a pending key, decide container type now.
        fr = current_frame()
        if fr is not None and indent > fr.indent and fr.pending_key is not None:
            ensure_container_for_pending(child_indent=indent, child_starts_list=content.startswith("- "))

        fr = current_frame()

        # If root not set, determine from first non-empty content
        if root is None:
            if content.startswith("- "):
                root = []
                stack.append(_Frame(indent=indent, container=root))
            else:
                root = {}
                stack.append(_Frame(indent=indent, container=root))
            fr = current_frame()

        # After root created, indentation cannot jump without a pending key
        fr = current_frame()
        if fr is None:
            raise SDdlCompileError("Internal parser error: empty stack after root init")

        if indent > fr.indent and fr.pending_key is None:
            raise SDdlCompileError(f"Unexpected indentation at line {lineno}. Did you forget a ':' on the previous key?")

        # Parse list item
        if content.startswith("- "):
            if not isinstance(fr.container, list):
                raise SDdlCompileError(f"List item at line {lineno} but current container is not a list.")
            item_str = content[2:].strip()
            if item_str == "":
                raise SDdlCompileError(f"Empty list item at line {lineno} is not supported.")
            # inline mapping item: "- key: value" or "- key:"
            if ":" in item_str and not item_str.startswith('"') and not item_str.startswith("'"):
                key_part, val_part = item_str.split(":", 1)
                key = key_part.strip()
                val_raw = val_part.strip()
                item_obj: Dict[str, Any] = {}
                if val_raw == "":
                    # pending nested container
                    item_obj[key] = None
                    fr.container.append(item_obj)
                    # push new frame for this dict and set pending
                    stack.append(_Frame(indent=indent + 2, container=item_obj, pending_key=key))
                else:
                    item_obj[key] = _parse_scalar(val_raw)
                    fr.container.append(item_obj)
                    # allow additional keys on following indented lines (list-of-maps)
                    stack.append(_Frame(indent=indent + 2, container=item_obj, pending_key=None))
                continue

            fr.container.append(_parse_scalar(item_str))
            continue

        # Parse mapping entry
        if ":" not in content:
            raise SDdlCompileError(f"Expected 'key: value' at line {lineno}, got: {content!r}")

        key_part, val_part = content.split(":", 1)
        key = key_part.strip()
        val_raw = val_part.strip()

        if not isinstance(fr.container, dict):
            raise SDdlCompileError(f"Mapping entry at line {lineno} but current container is not a dict.")

        if val_raw == "":
            fr.container[key] = None
            fr.pending_key = key
        else:
            fr.container[key] = _parse_scalar(val_raw)

    # Resolve any trailing pending keys to empty dicts (deterministic default) if still None
    for fr in stack:
        if fr.pending_key is not None and isinstance(fr.container, dict):
            if fr.container.get(fr.pending_key) is None:
                fr.container[fr.pending_key] = {}
            fr.pending_key = None

    return root

def _validate_top_level(doc: Dict[str, Any], strict: bool, allow_x: bool) -> List[str]:
    errors: List[str] = []
    if not isinstance(doc, dict):
        return ["Top-level SDDL document must be a mapping/object."]

    for k in doc.keys():
        if k in ALLOWED_TOP_KEYS:
            continue
        if allow_x and k.startswith(EXT_PREFIX):
            continue
        if strict:
            errors.append(f"Unknown top-level key: {k!r}")
    if "sddl_version" not in doc:
        errors.append("Missing required top-level key: 'sddl_version'")
    else:
        v = doc.get("sddl_version")
        if not isinstance(v, int):
            errors.append("'sddl_version' must be an integer")
    return errors

def compile_file(path: Path, *, strict: bool, allow_x: bool, emit_primitives: bool) -> Dict[str, Any]:
    src = path.read_text(encoding="utf-8")
    parsed = parse_yaml_lite(src)
    if not isinstance(parsed, dict):
        raise SDdlCompileError(f"{path}: top-level SDDL must be a mapping/object.")

    errors = _validate_top_level(parsed, strict=strict, allow_x=allow_x)
    if errors:
        raise SDdlCompileError(f"{path}:\n" + "\n".join(f"- {e}" for e in errors))

    source_text = src.replace("\r\n", "\n").replace("\r", "\n")
    source_sha256 = hashlib.sha256(source_text.encode("utf-8")).hexdigest()

    cwd = Path.cwd().resolve()
    try:
        source_rel = os.path.relpath(str(path), str(cwd)).replace(os.sep, "/")
    except Exception:
        source_rel = str(path).replace(os.sep, "/")

    out: Dict[str, Any] = {
        "meta": {
            "source": source_rel,
            "source_sha256": source_sha256,
            "compiled_at_utc": "1970-01-01T00:00:00Z",
            "compiler": "tools/sddl_compile.py",
            "strict": bool(strict),
            "allow_x": bool(allow_x),
            "emit_primitives": bool(emit_primitives),
        },
        "sddl": parsed,
    }

    if emit_primitives:
        prims = derive_primitives(parsed)
        prim_errors = validate_primitives(prims)
        if prim_errors:
            raise SDdlCompileError(f"{path}: primitive validation failed:\n" + "\n".join(f"- {e}" for e in prim_errors))
        out["primitives"] = prims

    return out

def _iter_sddl_files(input_path: Path) -> List[Path]:
    if input_path.is_file():
        return [input_path]
    out: List[Path] = []
    for p in sorted(input_path.rglob("*.sddl")):
        if p.is_file():
            out.append(p)
    return out

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Compile .sddl (YAML-like) files to JSON (stdlib-only).")
    ap.add_argument("path", help="A .sddl file or a directory containing .sddl files.")
    ap.add_argument("--strict", action="store_true", help="Reject unknown top-level keys (recommended).")
    ap.add_argument("--allow-x", action="store_true", help="Allow extension keys with 'x_' prefix at top level.")
    ap.add_argument("--emit-primitives", action="store_true", help="Emit derived primitive graph under 'primitives'.")
    ap.add_argument("--write-report", default="", help="Write a compilation report JSON to this path (directory compile only).")
    args = ap.parse_args(argv)

    input_path = Path(args.path).resolve()
    if not input_path.exists():
        raise SDdlCompileError(f"Path does not exist: {input_path}")

    strict = bool(args.strict)
    allow_x = bool(args.allow_x)
    emit_primitives = bool(args.emit_primitives)

    files = _iter_sddl_files(input_path)
    if not files:
        raise SDdlCompileError(f"No .sddl files found under: {input_path}")

    results: List[Dict[str, Any]] = []
    ok = 0
    for f in files:
        compiled = compile_file(f, strict=strict, allow_x=allow_x, emit_primitives=emit_primitives)
        out_path = f.with_suffix(".json")
        out_path.write_text(json.dumps(compiled, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        results.append({"source": str(f), "output": str(out_path)})
        ok += 1

    if args.write_report:
        report_path = Path(args.write_report).resolve()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report = {
            "compiled_count": ok,
            "inputs_root": str(input_path),
            "outputs": results,
            "compiled_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SDdlCompileError as e:
        print(str(e), file=sys.stderr)
        raise SystemExit(2)
    except Exception as e:  # pragma: no cover
        print(f"Unexpected error: {e}", file=sys.stderr)
        raise SystemExit(1)
