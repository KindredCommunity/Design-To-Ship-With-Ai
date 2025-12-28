#!/usr/bin/env python3
from __future__ import annotations

"""tools/sdde_design_gate.py

A lightweight design-token sanity gate.

Purpose:
- Validate that a tokens JSON file is structurally sane (nested objects, leaf tokens with $type and $value).
- Optionally validate WCAG-style contrast ratios for declared foreground/background pairs.

This tool is intentionally conservative and stack-neutral:
- It does not assume any particular design system or naming scheme.
- If you do not provide --pairs, it will only validate structure and exit 0.

Inputs:
- --tokens: path to a JSON file (default: design/tokens.json)
- --pairs: optional JSON file defining contrast checks.

Pairs file schema (sdde.design_contrast_pairs.v1):
{
  "schema": "sdde.design_contrast_pairs.v1",
  "pairs": [
    {"name": "body-on-surface", "fg": "color.text.body", "bg": "color.surface", "min_ratio": 4.5}
  ]
}

Token paths are dot-separated.

Exit codes:
- 0: success (or only warnings)
- 1: gate failed (invalid structure or failing contrast)
- 2: usage / filesystem error
"""

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _is_token_leaf(node: Any) -> bool:
    return isinstance(node, dict) and "$type" in node and "$value" in node


def _walk_tokens(node: Any, prefix: str = "") -> List[Tuple[str, Dict[str, Any]]]:
    found: List[Tuple[str, Dict[str, Any]]] = []
    if _is_token_leaf(node):
        found.append((prefix.strip("."), node))
        return found
    if isinstance(node, dict):
        for k in sorted(node.keys()):
            child = node[k]
            child_prefix = f"{prefix}.{k}" if prefix else k
            found.extend(_walk_tokens(child, child_prefix))
    return found


def _parse_hex_color(s: str) -> Optional[Tuple[float, float, float]]:
    s = s.strip()
    if not s.startswith("#"):
        return None
    h = s[1:]
    if len(h) == 3:
        r = int(h[0] * 2, 16)
        g = int(h[1] * 2, 16)
        b = int(h[2] * 2, 16)
        return (r / 255.0, g / 255.0, b / 255.0)
    if len(h) == 6:
        r = int(h[0:2], 16)
        g = int(h[2:4], 16)
        b = int(h[4:6], 16)
        return (r / 255.0, g / 255.0, b / 255.0)
    if len(h) == 8:
        r = int(h[0:2], 16)
        g = int(h[2:4], 16)
        b = int(h[4:6], 16)
        # ignore alpha for contrast purposes (caller should pre-compose if needed)
        return (r / 255.0, g / 255.0, b / 255.0)
    return None


def _parse_rgb_color(s: str) -> Optional[Tuple[float, float, float]]:
    s = s.strip().lower()
    if s.startswith("rgb(") and s.endswith(")"):
        inner = s[len("rgb(") : -1]
        parts = [p.strip() for p in inner.split(",")]
        if len(parts) != 3:
            return None
        try:
            r, g, b = [int(x) for x in parts]
        except ValueError:
            return None
        return (r / 255.0, g / 255.0, b / 255.0)
    if s.startswith("rgba(") and s.endswith(")"):
        inner = s[len("rgba(") : -1]
        parts = [p.strip() for p in inner.split(",")]
        if len(parts) != 4:
            return None
        try:
            r, g, b = [int(parts[0]), int(parts[1]), int(parts[2])]
        except ValueError:
            return None
        return (r / 255.0, g / 255.0, b / 255.0)
    return None


def _srgb_to_linear(c: float) -> float:
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def _relative_luminance(rgb: Tuple[float, float, float]) -> float:
    r, g, b = rgb
    rl = _srgb_to_linear(r)
    gl = _srgb_to_linear(g)
    bl = _srgb_to_linear(b)
    return 0.2126 * rl + 0.7152 * gl + 0.0722 * bl


def _contrast_ratio(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    la = _relative_luminance(a)
    lb = _relative_luminance(b)
    l1, l2 = (la, lb) if la >= lb else (lb, la)
    return (l1 + 0.05) / (l2 + 0.05)


def _parse_color(value: Any) -> Optional[Tuple[float, float, float]]:
    if not isinstance(value, str):
        return None
    return _parse_hex_color(value) or _parse_rgb_color(value)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Validate design tokens and optional contrast pairs.")
    ap.add_argument("--tokens", default="design/tokens.json", help="Tokens JSON file path.")
    ap.add_argument("--pairs", default="", help="Optional contrast pairs JSON file path.")
    ap.add_argument("--report", default="dist/design_gate_report.json", help="Write a JSON report here.")
    ns = ap.parse_args(argv)

    tokens_path = Path(ns.tokens)
    if not tokens_path.exists():
        print(f"design_gate error: tokens file not found: {tokens_path}", file=sys.stderr)
        return 2

    try:
        tokens = _load_json(tokens_path)
    except Exception as e:
        print(f"design_gate error: failed to parse tokens JSON: {e}", file=sys.stderr)
        return 2

    leaves = _walk_tokens(tokens)
    problems: List[str] = []
    token_map: Dict[str, Dict[str, Any]] = {}

    for path, leaf in leaves:
        token_map[path] = leaf
        if not isinstance(leaf.get("$type"), str):
            problems.append(f"token {path}: $type must be a string")
        if "$value" not in leaf:
            problems.append(f"token {path}: missing $value")

    report: Dict[str, Any] = {
        "schema": "sdde.design_gate_report.v1",
        "tokens_file": str(tokens_path).replace("\\", "/"),
        "token_count": len(leaves),
        "structure_problems": problems,
        "contrast": {"checked": 0, "failed": 0, "results": []},
    }

    failed = False
    if problems:
        failed = True

    pairs_path = Path(ns.pairs) if ns.pairs else None
    if pairs_path and pairs_path.exists():
        try:
            pairs_doc = _load_json(pairs_path)
        except Exception as e:
            print(f"design_gate error: failed to parse pairs JSON: {e}", file=sys.stderr)
            return 2
        if pairs_doc.get("schema") != "sdde.design_contrast_pairs.v1":
            print("design_gate error: pairs schema must be sdde.design_contrast_pairs.v1", file=sys.stderr)
            return 2
        pairs = pairs_doc.get("pairs", [])
        if not isinstance(pairs, list):
            print("design_gate error: pairs must be a list", file=sys.stderr)
            return 2

        for pair in pairs:
            name = str(pair.get("name", "(unnamed)"))
            fg_path = str(pair.get("fg", ""))
            bg_path = str(pair.get("bg", ""))
            min_ratio = float(pair.get("min_ratio", 4.5))
            fg = token_map.get(fg_path)
            bg = token_map.get(bg_path)
            ok = False
            ratio = None
            err = None
            if fg is None or bg is None:
                err = "missing token(s)"
            else:
                fg_rgb = _parse_color(fg.get("$value"))
                bg_rgb = _parse_color(bg.get("$value"))
                if fg_rgb is None or bg_rgb is None:
                    err = "non-color value(s)"
                else:
                    ratio = _contrast_ratio(fg_rgb, bg_rgb)
                    ok = ratio >= min_ratio
            report["contrast"]["checked"] += 1
            if not ok:
                report["contrast"]["failed"] += 1
                failed = True
            report["contrast"]["results"].append(
                {
                    "name": name,
                    "fg": fg_path,
                    "bg": bg_path,
                    "min_ratio": min_ratio,
                    "ratio": ratio,
                    "ok": ok,
                    "error": err,
                }
          )
    elif pairs_path and not pairs_path.exists():
        print(f"design_gate warning: pairs file not found (skipping): {pairs_path}", file=sys.stderr)

    report_path = Path(ns.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if failed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
