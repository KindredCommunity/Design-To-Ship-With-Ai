#!/usr/bin/env python3
"""tools/tradeoffs_interview.py — Scenario-dilemma interview for SDDE Tradeoff Vectors.

This tool is stdlib-only and is designed for beginners:

- Every question is a forced choice (A or B). No neutral.
- Conviction is 1..5 (weak to strong).
- The tool samples per vector until policy thresholds are met.

Outputs:
- blueprint/tradeoffs.interview.json (raw responses; auditable)
- blueprint/tradeoffs.resolved.json (resolved profile; consumable by Kits + gates)

The kernel can proceed without a resolved profile in Quick mode, but serious shipping
(Power/Pinnacle) should resolve tradeoffs with evidence.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple


VECTOR_IDS = [
    "integrity",
    "velocity",
    "economics",
    "ux",
    "schema",
    "observability",
    "ecosystem",
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except Exception as e:
        raise RuntimeError(f"failed to read JSON: {path}: {e}") from e


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _safe_input(prompt: str) -> str:
    try:
        return input(prompt)
    except EOFError:
        return ""
    except KeyboardInterrupt:
        raise


def _normalize_choice(s: str) -> str:
    s = (s or "").strip().lower()
    if s in ("a", "1"):
        return "a"
    if s in ("b", "2"):
        return "b"
    return ""


def _parse_conviction(s: str) -> int:
    s = (s or "").strip()
    try:
        v = int(s, 10)
    except Exception:
        return 0
    if v < 1 or v > 5:
        return 0
    return v


def _sign(direction: str) -> int:
    return 1 if direction == "plus" else -1


def _compute_mean_and_certainty(responses: List[Dict[str, Any]]) -> Tuple[float, float]:
    """Weighted mean in [-1, +1]; certainty is abs(mean)."""
    total_w = 0.0
    total = 0.0
    for r in responses:
        direction = r.get("direction")
        conviction = r.get("conviction")
        if direction not in ("plus", "minus"):
            continue
        if not isinstance(conviction, int) or conviction < 1 or conviction > 5:
            continue
        w = float(conviction)
        total_w += w
        total += float(_sign(direction)) * w
    if total_w <= 0.0:
        return 0.0, 0.0
    mean = total / total_w
    if mean < -1.0:
        mean = -1.0
    if mean > 1.0:
        mean = 1.0
    certainty = abs(mean)
    return mean, certainty


def _p_plus(mean: float) -> float:
    v = (mean + 1.0) / 2.0
    if v < 0.0:
        v = 0.0
    if v > 1.0:
        v = 1.0
    return v


def _score_from_mean(mean: float) -> int:
    if mean == 0.0:
        return 0
    mag = int(round(abs(mean) * 5.0))
    if mag < 1:
        mag = 1
    if mag > 5:
        mag = 5
    return mag if mean > 0.0 else -mag


@dataclass
class VectorPolicy:
    require_resolved: bool
    min_samples: int
    certainty_threshold: float
    max_items_per_vector: int


def _select_policy(policy: Dict[str, Any], preset: str) -> VectorPolicy:
    presets = policy.get("presets") or {}
    if not isinstance(presets, dict):
        presets = {}
    p = presets.get(preset) or presets.get("quick") or {}
    if not isinstance(p, dict):
        p = {}
    require_resolved = bool(p.get("require_resolved", False))
    min_samples = int(p.get("min_samples", 0) or 0)
    threshold = float(p.get("certainty_threshold", 0.0) or 0.0)
    max_items = int(p.get("max_items_per_vector", 0) or 0)
    if min_samples < 0:
        min_samples = 0
    if threshold < 0.0:
        threshold = 0.0
    if threshold > 1.0:
        threshold = 1.0
    if max_items <= 0:
        max_items = max(7, min_samples)
    return VectorPolicy(
        require_resolved=require_resolved,
        min_samples=min_samples,
        certainty_threshold=threshold,
        max_items_per_vector=max_items,
    )


def _read_preset_from_intake(intake: Dict[str, Any]) -> str:
    dials = intake.get("dials") or {}
    if not isinstance(dials, dict):
        dials = {}
    preset = dials.get("rigor_preset")
    if isinstance(preset, str) and preset.strip():
        return preset.strip()
    return "quick"


def _load_question_bank(path: Path) -> Dict[str, List[Dict[str, Any]]]:
    obj = _read_json(path)
    if not isinstance(obj, dict):
        raise RuntimeError(f"question bank must be a JSON object: {path}")
    vectors = obj.get("vectors")
    if not isinstance(vectors, list) or not vectors:
        raise RuntimeError(f"question bank missing vectors: {path}")
    out: Dict[str, List[Dict[str, Any]]] = {}
    for v in vectors:
        if not isinstance(v, dict):
            continue
        vid = v.get("id")
        items = v.get("items")
        if vid not in VECTOR_IDS:
            continue
        if not isinstance(items, list) or not items:
            continue
        good: List[Dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            if not isinstance(it.get("id"), str) or not it["id"].strip():
                continue
            if not isinstance(it.get("scenario"), str) or not it["scenario"].strip():
                continue
            if not isinstance(it.get("option_a"), str) or not it["option_a"].strip():
                continue
            if not isinstance(it.get("option_b"), str) or not it["option_b"].strip():
                continue
            a_is = it.get("a_is")
            if a_is not in ("plus", "minus"):
                continue
            good.append(it)
        if good:
            out[vid] = good
    missing = [vid for vid in VECTOR_IDS if vid not in out]
    if missing:
        raise RuntimeError(f"question bank missing vectors: {', '.join(missing)}")
    return out


def _print_header(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def _ask_question(vector_id: str, qobj: Dict[str, Any], anchors: Tuple[str, str]) -> Dict[str, Any]:
    qid = qobj["id"]
    scenario = qobj["scenario"]
    opt_a = qobj["option_a"]
    opt_b = qobj["option_b"]
    a_is = qobj["a_is"]
    b_is = "minus" if a_is == "plus" else "plus"

    plus_anchor, minus_anchor = anchors

    print()
    print(f"Vector: {vector_id}")
    print(f"Plus  (+5) = {plus_anchor}")
    print(f"Minus (-5) = {minus_anchor}")
    print()
    print(f"Scenario: {scenario}")
    print()
    print(f"A) {opt_a}")
    print(f"B) {opt_b}")
    print()

    choice = ""
    while choice not in ("a", "b"):
        raw = _safe_input("Choose A or B (no neutral): ")
        choice = _normalize_choice(raw)

    conviction = 0
    while conviction == 0:
        raw = _safe_input("Conviction 1..5 (1=weak, 5=strong): ")
        conviction = _parse_conviction(raw)

    direction = a_is if choice == "a" else b_is

    return {
        "question_id": qid,
        "direction": direction,
        "conviction": conviction,
    }


def _vector_anchors(policy: Dict[str, Any]) -> Dict[str, Tuple[str, str]]:
    out: Dict[str, Tuple[str, str]] = {}
    vectors = policy.get("vectors") or []
    if not isinstance(vectors, list):
        vectors = []
    for v in vectors:
        if not isinstance(v, dict):
            continue
        vid = v.get("id")
        if vid not in VECTOR_IDS:
            continue
        plus5 = v.get("plus5") or ""
        minus5 = v.get("minus5") or ""
        if not isinstance(plus5, str):
            plus5 = ""
        if not isinstance(minus5, str):
            minus5 = ""
        out[vid] = (plus5, minus5)
    missing = [vid for vid in VECTOR_IDS if vid not in out]
    if missing:
        raise RuntimeError(f"tradeoffs policy missing vectors: {', '.join(missing)}")
    return out


def run(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run a scenario-dilemma interview to resolve SDDE Tradeoff Vectors.")
    ap.add_argument("--root", default=".", help="Repo root (default: .)")
    ap.add_argument("--intake", default="blueprint/intake.json", help="Path to intake.json (to read rigor preset)")
    ap.add_argument("--policy", default="contracts/tradeoffs.policy.json", help="Path to tradeoffs policy JSON")
    ap.add_argument("--questions", default="contracts/tradeoffs.question_bank.json", help="Path to question bank JSON")
    ap.add_argument("--preset", default="", help="Override preset (quick/power/pinnacle). If empty, read from intake.")
    ap.add_argument("--out-interview", default="blueprint/tradeoffs.interview.json", help="Write interview responses here")
    ap.add_argument("--out-resolved", default="blueprint/tradeoffs.resolved.json", help="Write resolved profile here")
    ap.add_argument("--noninteractive", action="store_true", help="Do not prompt; exit non-zero if inputs are missing")
    ns = ap.parse_args(argv)

    root = Path(ns.root).resolve()
    policy_path = (root / ns.policy).resolve()
    questions_path = (root / ns.questions).resolve()
    intake_path = (root / ns.intake).resolve()

    policy = _read_json(policy_path)
    if not isinstance(policy, dict):
        raise RuntimeError(f"tradeoffs policy must be a JSON object: {policy_path}")

    anchors = _vector_anchors(policy)
    bank = _load_question_bank(questions_path)

    preset = (ns.preset or "").strip()
    if not preset:
        try:
            intake = _read_json(intake_path)
            if isinstance(intake, dict):
                preset = _read_preset_from_intake(intake)
            else:
                preset = "quick"
        except FileNotFoundError:
            preset = "quick"

    if preset not in ("quick", "power", "pinnacle"):
        preset = "quick"

    vp = _select_policy(policy, preset)

    if ns.noninteractive:
        return 2

    _print_header(f"SDDE Tradeoffs Interview — preset: {preset}")
    print("Every question is a forced A/B choice. Conviction is 1..5.\n")
    print("If you are not ready to answer, choose conviction 1 and move on.\n")
    print("If you want no interview today, use the 'quick' preset and proceed without a resolved profile.\n")

    interview_vectors: List[Dict[str, Any]] = []
    resolved_vectors: List[Dict[str, Any]] = []

    all_ok = True

    try:
        for vid in VECTOR_IDS:
            items = bank[vid]
            responses: List[Dict[str, Any]] = []
            asked = 0

            _print_header(f"Vector: {vid}")
            print(
                f"Policy: min_samples={vp.min_samples}, certainty_threshold={vp.certainty_threshold}, max_items={vp.max_items_per_vector}"
            )

            while True:
                qobj = items[asked % len(items)]
                r = _ask_question(vid, qobj, anchors[vid])
                responses.append(r)
                asked += 1

                mean, certainty = _compute_mean_and_certainty(responses)

                print()
                print(f"Samples: {len(responses)}  Certainty: {certainty:.2f}  Mean: {mean:.2f}")
                print()

                if len(responses) >= vp.min_samples and certainty >= vp.certainty_threshold and mean != 0.0:
                    break

                if asked >= vp.max_items_per_vector:
                    all_ok = False
                    print("Reached max items for this vector without meeting thresholds.")
                    break

            mean, certainty = _compute_mean_and_certainty(responses)
            score = _score_from_mean(mean)
            samples = len(responses)

            interview_vectors.append({"id": vid, "responses": responses})

            resolved_vectors.append(
                {
                    "id": vid,
                    "score": score,
                    "p_plus": _p_plus(mean),
                    "certainty": certainty,
                    "samples": samples,
                }
            )

            if score == 0:
                all_ok = False

    except KeyboardInterrupt:
        print("\nInterrupted. Writing partial outputs.\n")
        all_ok = False

    interview = {
        "schema": "sdde.tradeoffs.interview.v1",
        "captured_at_utc": _utc_now_iso(),
        "policy_ref": str(Path(ns.policy)).replace("\\", "/"),
        "preset": preset,
        "tool": "tools/tradeoffs_interview.py",
        "vectors": interview_vectors,
    }

    resolved = {
        "schema": "sdde.tradeoffs.resolved.v1",
        "captured_at_utc": _utc_now_iso(),
        "policy_ref": str(Path(ns.policy)).replace("\\", "/"),
        "vectors": resolved_vectors,
    }

    out_interview = (root / ns.out_interview).resolve()
    out_resolved = (root / ns.out_resolved).resolve()

    _write_json(out_interview, interview)
    _write_json(out_resolved, resolved)

    print(f"Wrote interview: {out_interview}")
    print(f"Wrote resolved : {out_resolved}")

    if vp.require_resolved and not all_ok:
        print("\nPreset requires a resolved profile that clears thresholds. This run did not clear all vectors.\n")
        return 2

    return 0 if all_ok else 2


def main() -> int:
    try:
        return run(None)
    except FileNotFoundError as e:
        print(str(e), file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
