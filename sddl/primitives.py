#!/usr/bin/env python3
"""sddl/primitives.py

Kernel primitive vocabulary for SDDL.

A "primitive" is the smallest machine-checkable unit the Council and Guardians are allowed
to reason over. This module defines:

- the closed set of primitive kinds
- required fields per kind
- derivation from a parsed SDDL document
- validation helpers used by the compiler and gates

Design goals:
- Determinism: stable IDs, closed vocabularies, sorted outputs
- Stdlib-only: no third-party YAML/JSONschema dependencies
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence

PRIMITIVE_KINDS: Sequence[str] = (
    "palette",
    "actor",
    "scene",
    "flow",
    "data_entity",
    "policy",
    "output_goal",
)

# Required fields per kind. "id" is required for referenceable kinds.
REQUIRED_FIELDS: Dict[str, Sequence[str]] = {
    "palette": ("kind", "id", "spec"),
    "actor": ("kind", "id", "spec"),
    "scene": ("kind", "id", "spec"),
    "flow": ("kind", "id", "spec"),
    "data_entity": ("kind", "id", "spec"),
    "policy": ("kind", "id", "spec"),
    "output_goal": ("kind", "id", "spec"),
}

@dataclass(frozen=True)
class Primitive:
    kind: str
    id: str
    spec: Any
    refs: Optional[List[str]] = None

    def as_json(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"kind": self.kind, "id": self.id, "spec": self.spec}
        if self.refs:
            out["refs"] = list(self.refs)
        return out

def _stable_id(prefix: str, raw: str) -> str:
    raw_norm = str(raw).strip()
    if not raw_norm:
        raise ValueError(f"Empty id for primitive prefix={prefix}")
    return f"{prefix}:{raw_norm}"

def derive_primitives(parsed_sddl: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Derive a deterministic primitive list from a parsed SDDL document.

    The compiler keeps the SDDL document lossless in JSON form; primitives are an additional,
    machine-consumable graph that is closed-vocabulary and ID-stable.

    Ref discipline (SCHEMA_LOCK_V1):
    - references are explicit and typed by prefix: e.g. actor:<id>, scene:<id>, data_entity:<name>
    - refs are derived only from well-known keys (no heuristic parsing)
    """

    def _as_list(v: Any) -> List[Any]:
        if v is None:
            return []
        if isinstance(v, list):
            return v
        return [v]

    def _ref(prefix: str, raw: Any) -> str:
        return _stable_id(prefix, str(raw))

    def _refs_from_obj(obj: Any, *, mapping: Dict[str, str]) -> List[str]:
        # mapping: key -> primitive prefix
        refs: List[str] = []
        if not isinstance(obj, dict):
            return refs
        for key, prefix in mapping.items():
            if key not in obj:
                continue
            for item in _as_list(obj.get(key)):
                if item is None:
                    continue
                refs.append(_ref(prefix, item))
        return refs

    prims: List[Primitive] = []

    # Palettes (list of strings)
    palettes = parsed_sddl.get("palettes") or []
    if isinstance(palettes, list):
        for name in palettes:
            pid = _stable_id("palette", str(name))
            prims.append(Primitive(kind="palette", id=pid, spec={"name": str(name)}))
    else:
        raise ValueError("Expected 'palettes' to be a list")

    # Actors (mapping id -> mapping)
    actors = parsed_sddl.get("actors") or {}
    if isinstance(actors, dict):
        for aid, spec in actors.items():
            pid = _stable_id("actor", aid)
            prims.append(Primitive(kind="actor", id=pid, spec=spec))
    else:
        raise ValueError("Expected 'actors' to be a mapping")

    # Scenes (either mapping id -> mapping OR list of objects each containing an id field)
    scenes = parsed_sddl.get("scenes") or {}
    if isinstance(scenes, dict):
        for sid, spec in scenes.items():
            pid = _stable_id("scene", sid)
            refs = _refs_from_obj(spec, mapping={
                "actors": "actor",
                "uses_data": "data_entity",
                "policies": "policy",
                "next": "scene",
                "next_scenes": "scene",
            })
            prims.append(Primitive(kind="scene", id=pid, spec=spec, refs=sorted(set(refs)) or None))
    elif isinstance(scenes, list):
        for item in scenes:
            if not isinstance(item, dict) or "id" not in item:
                raise ValueError("Expected each scene in list form to be an object with an 'id' field")
            sid = str(item["id"])
            pid = _stable_id("scene", sid)
            refs = _refs_from_obj(item, mapping={
                "actors": "actor",
                "uses_data": "data_entity",
                "policies": "policy",
                "next": "scene",
                "next_scenes": "scene",
            })
            prims.append(Primitive(kind="scene", id=pid, spec=item, refs=sorted(set(refs)) or None))
    else:
        raise ValueError("Expected 'scenes' to be a mapping or a list")

    # Flows (list; each element may be a string or an object)
    flows = parsed_sddl.get("flows") or []
    if isinstance(flows, list):
        for i, item in enumerate(flows, start=1):
            if isinstance(item, dict):
                # Optional stable id for named flows
                fid_raw = item.get("id") if isinstance(item.get("id"), (str, int)) else str(i)
                pid = _stable_id("flow", str(fid_raw))
                refs = _refs_from_obj(item, mapping={
                    "scenes": "scene",
                    "actors": "actor",
                    "uses_data": "data_entity",
                    "policies": "policy",
                })
                prims.append(Primitive(kind="flow", id=pid, spec=item, refs=sorted(set(refs)) or None))
            else:
                pid = _stable_id("flow", f"{i}")
                prims.append(Primitive(kind="flow", id=pid, spec={"trace": str(item)}))
    else:
        raise ValueError("Expected 'flows' to be a list")

    # Data (mapping entity -> mapping)
    data = parsed_sddl.get("data") or {}
    if isinstance(data, dict):
        for ename, espec in data.items():
            pid = _stable_id("data_entity", ename)
            refs = _refs_from_obj(espec, mapping={
                "owner_actor": "actor",
                "owners": "actor",
                "readers": "actor",
                "writers": "actor",
            })
            prims.append(Primitive(kind="data_entity", id=pid, spec=espec, refs=sorted(set(refs)) or None))
    else:
        raise ValueError("Expected 'data' to be a mapping")

    # Policies (mapping category -> mapping)
    policies = parsed_sddl.get("policies") or {}
    if isinstance(policies, dict):
        for cat, pspec in policies.items():
            pid = _stable_id("policy", cat)
            refs = _refs_from_obj(pspec, mapping={
                "actors": "actor",
                "uses_data": "data_entity",
                "scenes": "scene",
                "flows": "flow",
            })
            prims.append(Primitive(kind="policy", id=pid, spec=pspec, refs=sorted(set(refs)) or None))
    else:
        raise ValueError("Expected 'policies' to be a mapping")

    # Outputs (mapping maybe contains wants list; optional structured list is allowed)
    outputs = parsed_sddl.get("outputs") or {}
    if isinstance(outputs, dict):
        wants = outputs.get("wants") or []
        if isinstance(wants, list):
            for i, goal in enumerate(wants, start=1):
                if isinstance(goal, dict):
                    gid_raw = goal.get("id") if isinstance(goal.get("id"), (str, int)) else str(i)
                    pid = _stable_id("output_goal", str(gid_raw))
                    refs = _refs_from_obj(goal, mapping={
                        "scenes": "scene",
                        "actors": "actor",
                        "uses_data": "data_entity",
                        "policies": "policy",
                        "flows": "flow",
                    })
                    prims.append(Primitive(kind="output_goal", id=pid, spec=goal, refs=sorted(set(refs)) or None))
                else:
                    pid = _stable_id("output_goal", f"{i}")
                    prims.append(Primitive(kind="output_goal", id=pid, spec={"goal": str(goal)}))
        else:
            raise ValueError("Expected 'outputs.wants' to be a list")
    elif outputs:
        raise ValueError("Expected 'outputs' to be a mapping")

    # Deterministic ordering: sort by (kind, id)
    prim_dicts = [p.as_json() for p in prims]
    prim_dicts.sort(key=lambda d: (str(d.get("kind")), str(d.get("id"))))
    return prim_dicts

def validate_primitives(primitives: Iterable[Dict[str, Any]]) -> List[str]:
    errors: List[str] = []
    prim_list: List[Dict[str, Any]] = list(primitives)

    # Shape + required fields
    for i, p in enumerate(prim_list):
        if not isinstance(p, dict):
            errors.append(f"primitives[{i}] is not an object")
            continue
        kind = p.get("kind")
        if kind not in PRIMITIVE_KINDS:
            errors.append(f"primitives[{i}].kind is invalid: {kind!r}")
            continue
        required = REQUIRED_FIELDS.get(kind, ())
        for field in required:
            if field not in p:
                errors.append(f"primitives[{i}] missing required field: {field}")
        pid = p.get("id")
        if not isinstance(pid, str) or not pid.strip():
            errors.append(f"primitives[{i}].id must be a non-empty string")
        # refs (optional)
        refs = p.get("refs")
        if refs is not None and not isinstance(refs, list):
            errors.append(f"primitives[{i}].refs must be a list of strings when present")

    # Uniqueness
    ids: List[str] = []
    for i, p in enumerate(prim_list):
        pid = p.get("id")
        if isinstance(pid, str):
            ids.append(pid)
    seen = set()
    for pid in ids:
        if pid in seen:
            errors.append(f"Duplicate primitive id: {pid!r}")
        seen.add(pid)

    # Reference integrity (only if basic shape is okay)
    id_set = set(ids)
    valid_prefixes = {"palette", "actor", "scene", "flow", "data_entity", "policy", "output_goal"}

    for i, p in enumerate(prim_list):
        refs = p.get("refs")
        if not isinstance(refs, list):
            continue
        for r in refs:
            if not isinstance(r, str) or ":" not in r:
                errors.append(f"primitives[{i}].refs contains invalid ref: {r!r}")
                continue
            prefix = r.split(":", 1)[0]
            if prefix not in valid_prefixes:
                errors.append(f"primitives[{i}].refs contains unknown ref prefix: {r!r}")
                continue
            if r not in id_set:
                errors.append(f"primitives[{i}].refs points to missing id: {r!r}")

    return errors
