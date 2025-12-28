#!/usr/bin/env python3
"""tools/sdde_brand_gate.py

Validate `design/brand.json` and emit a structured report.

This is intentionally stdlib-only.

Why it exists:
- Brand positioning is not "marketing fluff" in SDDE OS.
- It is a stabilizer that prevents design and copy drift during iteration.
- The gate does NOT unit-test taste; it ensures the inputs to taste are explicit, bounded, and reviewable.

Exit codes:
- 0: PASS (no errors)
- 2: FAIL (errors present)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


ISO_Z_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


@dataclass
class Finding:
    level: str  # "error" | "warning"
    code: str
    message: str
    path: str


def _load_json(path: str) -> Tuple[Optional[Dict[str, Any]], List[Finding]]:
    findings: List[Finding] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            findings.append(Finding("error", "BRAND_JSON_NOT_OBJECT", "Brand file must be a JSON object.", "$"))
            return None, findings
        return data, findings
    except FileNotFoundError:
        findings.append(Finding("error", "BRAND_FILE_MISSING", f"Missing required file: {path}", "$"))
        return None, findings
    except json.JSONDecodeError as e:
        findings.append(
            Finding("error", "BRAND_JSON_INVALID", f"Invalid JSON: {e.msg} at line {e.lineno} col {e.colno}.", "$")
      )
        return None, findings


def _get(obj: Dict[str, Any], key: str, path: str) -> Tuple[Any, str]:
    return obj.get(key), f"{path}.{key}" if path != "$" else f"$.{key}"


def _require_str(obj: Dict[str, Any], key: str, path: str, findings: List[Finding]) -> Optional[str]:
    v, p = _get(obj, key, path)
    if v is None:
        findings.append(Finding("error", "REQUIRED_MISSING", f"Missing required field: {key}", p))
        return None
    if not isinstance(v, str) or not v.strip():
        findings.append(Finding("error", "REQUIRED_NOT_STRING", f"Field must be a non-empty string: {key}", p))
        return None
    return v.strip()


def _require_list(obj: Dict[str, Any], key: str, path: str, findings: List[Finding]) -> Optional[List[Any]]:
    v, p = _get(obj, key, path)
    if v is None:
        findings.append(Finding("error", "REQUIRED_MISSING", f"Missing required field: {key}", p))
        return None
    if not isinstance(v, list) or len(v) == 0:
        findings.append(Finding("error", "REQUIRED_NOT_LIST", f"Field must be a non-empty list: {key}", p))
        return None
    return v


def _no_placeholders(s: str) -> bool:
    # Catch common placeholder styles: [like this], {like_this}, <like-this>
    return not (re.search(r"\[[^\]]+\]", s) or re.search(r"\{[^}]+\}", s) or re.search(r"<[^>]+>", s))


def _validate_timestamp(ts: str, findings: List[Finding], path: str) -> None:
    if not ISO_Z_RE.match(ts):
        findings.append(
            Finding(
                "error",
                "TIMESTAMP_INVALID",
                "captured_at_utc must be in 'YYYY-MM-DDTHH:MM:SSZ' format (UTC, Z-suffix).",
                path,
          )
      )
        return
    try:
        datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        findings.append(Finding("error", "TIMESTAMP_INVALID", "captured_at_utc is not a valid UTC timestamp.", path))


def validate_brand(data: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[Finding] = []
    warnings: List[Finding] = []

    ts = _require_str(data, "captured_at_utc", "$", errors)
    if ts is not None:
        _validate_timestamp(ts, errors, "$.captured_at_utc")

    _require_str(data, "brand_name", "$", errors)
    _require_str(data, "product_category", "$", errors)

    audience, ap = _get(data, "target_audience", "$")
    if not isinstance(audience, dict):
        errors.append(Finding("error", "AUDIENCE_MISSING", "target_audience must be an object.", ap))
    else:
        _require_str(audience, "primary", ap, errors)
        secondary = audience.get("secondary")
        if secondary is not None and (not isinstance(secondary, str) or not secondary.strip()):
            errors.append(
                Finding("error", "AUDIENCE_SECONDARY_INVALID", "secondary must be a non-empty string.", f"{ap}.secondary")
          )

    positioning, pp = _get(data, "positioning", "$")
    if not isinstance(positioning, dict):
        errors.append(Finding("error", "POSITIONING_MISSING", "positioning must be an object.", pp))
    else:
        one = _require_str(positioning, "one_sentence", pp, errors)
        if one is not None and not _no_placeholders(one):
            errors.append(
                Finding(
                    "error",
                    "POSITIONING_PLACEHOLDER",
                    "positioning.one_sentence contains placeholders. Replace bracketed text with real language.",
                    f"{pp}.one_sentence",
              )
          )

        statement, sp = _get(positioning, "statement", pp)
        if not isinstance(statement, dict):
            errors.append(Finding("error", "POSITIONING_STATEMENT_MISSING", "positioning.statement must be an object.", sp))
        else:
            for k in ["for", "who", "is", "that", "unlike", "because"]:
                v = _require_str(statement, k, sp, errors)
                if v is not None and not _no_placeholders(v):
                    errors.append(
                        Finding(
                            "error",
                            "POSITIONING_PLACEHOLDER",
                            f"positioning.statement.{k} contains placeholders. Replace bracketed text with real language.",
                            f"{sp}.{k}",
                      )
                  )

    _require_list(data, "differentiators", "$", errors)
    _require_list(data, "reasons_to_believe", "$", errors)

    voice, vp = _get(data, "voice", "$")
    if not isinstance(voice, dict):
        errors.append(Finding("error", "VOICE_MISSING", "voice must be an object.", vp))
    else:
        adjectives = _require_list(voice, "adjectives", vp, errors)
        if adjectives is not None:
            if any((not isinstance(a, str) or not a.strip()) for a in adjectives):
                errors.append(
                    Finding("error", "VOICE_ADJECTIVES_INVALID", "voice.adjectives must be a list of non-empty strings.", f"{vp}.adjectives")
              )
            if len(adjectives) < 3 or len(adjectives) > 9:
                warnings.append(
                    Finding(
                        "warning",
                        "VOICE_ADJECTIVES_BOUNDS",
                        "3–9 adjectives tends to be the sweet spot for a stable voice. Too few is vague; too many is incoherent.",
                        f"{vp}.adjectives",
                  )
              )

        _require_list(voice, "do", vp, errors)
        _require_list(voice, "dont", vp, errors)

    competitors, cp = _get(data, "competitors_and_alternatives", "$")
    if not isinstance(competitors, list) or len(competitors) == 0:
        errors.append(Finding("error", "COMPETITORS_MISSING", "competitors_and_alternatives must be a non-empty list.", cp))
    else:
        for i, c in enumerate(competitors):
            if not isinstance(c, dict):
                errors.append(Finding("error", "COMPETITOR_NOT_OBJECT", "Each competitor entry must be an object.", f"{cp}[{i}]"))
                continue
            name = c.get("name")
            note = c.get("note")
            if not isinstance(name, str) or not name.strip():
                errors.append(Finding("error", "COMPETITOR_NAME_MISSING", "competitor.name must be a non-empty string.", f"{cp}[{i}].name"))
            if not isinstance(note, str) or not note.strip():
                warnings.append(Finding("warning", "COMPETITOR_NOTE_MISSING", "competitor.note should explain the alternative and the tradeoff.", f"{cp}[{i}].note"))

    report = {
        "tool": "sdde_brand_gate",
        "version": "1.0.0",
        "passed": len(errors) == 0,
        "errors": [e.__dict__ for e in errors],
        "warnings": [w.__dict__ for w in warnings],
        "notes": [
            "This gate checks completeness and placeholder drift; it does not score taste.",
            "Treat brand.json as a stabilizer for iterative design and copy changes; update it intentionally and review diffs.",
        ],
    }
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate design/brand.json and emit a report.")
    ap.add_argument("--brand", default="design/brand.json", help="Path to design/brand.json")
    ap.add_argument("--report", default="dist/brand_report.json", help="Path to write JSON report")
    args = ap.parse_args()

    data, load_findings = _load_json(args.brand)
    if data is None:
        report = {
            "tool": "sdde_brand_gate",
            "version": "1.0.0",
            "passed": False,
            "errors": [f.__dict__ for f in load_findings],
            "warnings": [],
            "notes": ["Brand file could not be loaded."],
        }
    else:
        report = validate_brand(data)

    report_path = args.report
    dist_dir = report_path.rsplit("/", 1)[0] if "/" in report_path else "."
    if dist_dir and dist_dir != ".":
        import os
        os.makedirs(dist_dir, exist_ok=True)

    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, sort_keys=True)
        f.write("\n")

    return 0 if report.get("passed") else 2


if __name__ == "__main__":
    raise SystemExit(main())
