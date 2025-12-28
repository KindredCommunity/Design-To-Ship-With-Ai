#!/usr/bin/env python3
# tools/analyst.py — drift and gate-failure analysis (stdlib-only).

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Analyze analytics/events.jsonl and write insights.")
    ap.add_argument("--repo", default=".", help="Repo root (default: .)")
    ap.add_argument("--events", default="analytics/events.jsonl", help="Events file (default: analytics/events.jsonl)")
    ap.add_argument("--out", default="analytics/insights.md", help="Output markdown path (default: analytics/insights.md)")
    args = ap.parse_args(argv)

    root = Path(args.repo).resolve()
    events_path = root / args.events
    out_path = root / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not events_path.exists() or events_path.stat().st_size == 0:
        out_path.write_text(f"# Analytics Insights\n\nGenerated: {utc_now_iso()}\n\nNo events found.\n", encoding="utf-8")
        return 0

    kinds = Counter()
    verdicts = Counter()
    by_kind_verdict = defaultdict(Counter)

    with events_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                evt = json.loads(line)
            except Exception:
                continue
            k = str(evt.get("kind", "unknown"))
            v = str(evt.get("verdict", ""))
            kinds[k] += 1
            if v:
                verdicts[v] += 1
                by_kind_verdict[k][v] += 1

    lines = []
    lines.append("# Analytics Insights")
    lines.append("")
    lines.append(f"Generated: {utc_now_iso()}")
    lines.append("")
    lines.append("## Event kinds")
    for k, n in kinds.most_common():
        lines.append(f"- {k}: {n}")
    lines.append("")
    lines.append("## Verdicts")
    for v, n in verdicts.most_common():
        lines.append(f"- {v}: {n}")
    lines.append("")
    lines.append("## Kind × verdict")
    for k in sorted(by_kind_verdict.keys()):
        parts = ", ".join(f"{v}={n}" for v, n in by_kind_verdict[k].most_common())
        lines.append(f"- {k}: {parts}")

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
