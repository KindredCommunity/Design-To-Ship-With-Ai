#!/usr/bin/env python3
"""tools/sdde_content_gate.py

Validate `content/voice.json` as a contract for UX writing and microcopy.

Why this exists:
- A beginner can generate UI text quickly, but good products require *disciplined* copy.
- SDDE does not try to "infer" tone from the user. It makes tone and microcopy rules explicit.

This is stack-neutral: it does not scan UI strings. It enforces the *policy* exists and is reviewable.

Usage:
  python3 tools/sdde_content_gate.py \
    --voice content/voice.json \
    --brand design/brand.json \
    --report dist/content_voice_report.json \
    --allow-unreviewed

Exit codes:
- 0: pass
- 2: fail
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise ValueError(f"Failed to parse JSON at {path}: {e}") from e


def is_nonempty_str(x: Any) -> bool:
    return isinstance(x, str) and x.strip() != ""


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True, help="Path to content/voice.json")
    parser.add_argument("--brand", default="", help="Path to design/brand.json (optional, used for alignment checks)")
    parser.add_argument("--report", required=True, help="Write JSON report to this path")
    parser.add_argument("--allow-unreviewed", action="store_true", help="Do not fail if review.reviewed is false (emit warnings instead)")
    args = parser.parse_args(argv)

    voice_path = Path(args.voice)
    brand_path = Path(args.brand) if args.brand else None
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    errors: List[str] = []
    warnings: List[str] = []
    facts: Dict[str, Any] = {}

    try:
        voice = load_json(voice_path)
    except FileNotFoundError:
        errors.append(f"Missing voice file: {voice_path}")
        voice = None
    except Exception as e:
        errors.append(str(e))
        voice = None

    brand = None
    if brand_path:
        try:
            brand = load_json(brand_path)
        except FileNotFoundError:
            warnings.append(f"Optional brand file not found: {brand_path}")
        except Exception as e:
            warnings.append(str(e))

    if isinstance(voice, dict):
        if voice.get("schema") != "sdde.content_voice.v1":
            errors.append("content/voice.json schema must be 'sdde.content_voice.v1'")

        v = voice.get("voice")
        if not isinstance(v, dict):
            errors.append("content.voice must be an object")
            v = {}

        tone_axes = v.get("tone_axes")
        if not isinstance(tone_axes, list) or len(tone_axes) == 0:
            errors.append("content.voice.tone_axes must be a non-empty list")
        else:
            for axis in tone_axes:
                if not isinstance(axis, dict):
                    errors.append("Each tone axis must be an object")
                    continue
                name = axis.get("name")
                val = axis.get("value")
                if not is_nonempty_str(name):
                    errors.append("Each tone axis must have a non-empty name")
                if not isinstance(val, (int, float)):
                    errors.append(f"Tone axis '{name}' value must be a number between 0 and 1")
                elif not (0.0 <= float(val) <= 1.0):
                    errors.append(f"Tone axis '{name}' value must be between 0 and 1")

        do_list = v.get("do")
        dont_list = v.get("dont")
        if not isinstance(do_list, list) or not all(is_nonempty_str(x) for x in do_list):
            warnings.append("content.voice.do should be a list of non-empty strings")
        if not isinstance(dont_list, list) or not all(is_nonempty_str(x) for x in dont_list):
            warnings.append("content.voice.dont should be a list of non-empty strings")

        microcopy = voice.get("microcopy_rules")
        if not isinstance(microcopy, dict):
            errors.append("content.microcopy_rules must be an object")
            microcopy = {}

        # Error message requirements
        err = microcopy.get("error_messages")
        if not isinstance(err, dict):
            errors.append("content.microcopy_rules.error_messages must be an object")
        else:
            must = err.get("must_include")
            if not isinstance(must, list) or not all(is_nonempty_str(x) for x in must):
                errors.append("content.microcopy_rules.error_messages.must_include must be a list of non-empty strings")
            forbidden = err.get("forbidden")
            if not isinstance(forbidden, list) or not all(is_nonempty_str(x) for x in forbidden):
                warnings.append("content.microcopy_rules.error_messages.forbidden should be a list of non-empty strings")

        # Confirmations
        conf = microcopy.get("confirmations")
        if not isinstance(conf, dict):
            warnings.append("content.microcopy_rules.confirmations missing")
        else:
            must = conf.get("must_include")
            if not isinstance(must, list) or not all(is_nonempty_str(x) for x in must):
                warnings.append("content.microcopy_rules.confirmations.must_include should be a list of non-empty strings")

        lexicon = voice.get("lexicon")
        if not isinstance(lexicon, dict):
            warnings.append("content.lexicon missing; term discipline will be harder")
        else:
            avoid = lexicon.get("avoid_terms")
            if avoid is not None and (not isinstance(avoid, list) or not all(is_nonempty_str(x) for x in avoid)):
                warnings.append("content.lexicon.avoid_terms should be a list of non-empty strings")

        # Brand alignment (lightweight, stack-neutral).
        if isinstance(brand, dict):
            bpos = brand.get("positioning")
            if isinstance(bpos, dict):
                # if brand has a "tone" keyword list, ensure content doesn't claim a conflicting opposite
                # (this is intentionally loose; we avoid false certainty).
                pass
            else:
                warnings.append("design/brand.json positioning not found; content/voice alignment cannot be checked")

        review = voice.get("review")
        reviewed = None
        if isinstance(review, dict):
            reviewed = review.get("reviewed")
        if reviewed is not True:
            msg = "content.review.reviewed is not true; treat this voice as provisional"
            if args.allow_unreviewed:
                warnings.append(msg)
            else:
                errors.append(msg + " (pass --allow-unreviewed to treat as provisional)")

        facts["tone_axes_count"] = len(tone_axes) if isinstance(tone_axes, list) else 0

    status = "pass" if not errors else "fail"
    report = {
        "gate": "sdde_content_gate.v1",
        "checked_at_utc": utc_now_iso(),
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "facts": facts,
    }
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if status == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
