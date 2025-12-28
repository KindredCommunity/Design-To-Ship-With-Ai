#!/usr/bin/env python3
"""tools/publish_ready.py

Publish readiness runner for *Design to Ship with AI*.

This is the deterministic, stdlib-only “ship gate” that ties together:

- tools/sdde_gate.py (book fence checks + extract printed repo + verify)
- tools/book_build.py (stdlib HTML build)
- an internal anchor checker (broken `#anchor` links)
- tools/book_refcheck.py (reference gate: commands + tool paths are backed by printed artefacts)
- tools/book_authoring_only_guard.py (ensure authoring workflow does not leak into public prose)
- tools/release_scrub.py (remove AUTHORING_ONLY blocks for public release)
- tools/sdde_milestones_gate.py (release completeness tracker)

It produces a machine-readable report at: dist/publish_report.json

Exit codes:
- 0: all checks passed
- 2: a required check failed
- 3: a required tool could not be found
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

@dataclass
class StepResult:
    name: str
    ok: bool
    returncode: int
    stdout: str
    stderr: str

def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _run(argv: Sequence[str], cwd: Optional[Path] = None) -> StepResult:
    name = " ".join(argv)
    try:
        p = subprocess.run(
            list(argv),
            cwd=str(cwd) if cwd else None,
            text=True,
            capture_output=True,
            check=False,
      )
    except FileNotFoundError as e:
        return StepResult(name=name, ok=False, returncode=127, stdout="", stderr=str(e))

    ok = p.returncode == 0
    return StepResult(name=name, ok=ok, returncode=p.returncode, stdout=p.stdout, stderr=p.stderr)

def _slugify(raw: str) -> str:
    s = raw.strip().lower()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"-{2,}", "-", s)
    s = s.strip("-")
    return s or "section"

def _iter_non_code_lines(md_text: str) -> Iterable[str]:
    """Yield manuscript lines that are not inside fenced code blocks (CommonMark-compatible).

    Closing fences must not include an info string.
    """
    in_code = False
    fence_char = ""
    fence_len = 0

    for raw_line in md_text.splitlines():
        line = raw_line.rstrip("\n")
        stripped = line.strip()

        fm = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
        if fm:
            fence = fm.group(1)
            rest = fm.group(2)
            ch = fence[0]
            n = len(fence)

            if not in_code:
                in_code = True
                fence_char = ch
                fence_len = n
            else:
                if ch == fence_char and n >= fence_len and rest.strip() == "":
                    in_code = False
                    fence_char = ""
                    fence_len = 0
            continue

        if not in_code:
            yield line


def _iter_markdown_headings(md_text: str) -> Iterable[Tuple[int, str]]:
    """Yield (level, heading_text) for ATX headings, skipping fenced code blocks."""
    for line in _iter_non_code_lines(md_text):
        hm = re.match(r"^(#{1,6})\s+(.*)\s*$", line)
        if hm:
            level = len(hm.group(1))
            htxt = hm.group(2).strip()
            yield level, htxt

def _heading_ids(md_text: str) -> Set[str]:
    used: Dict[str, int] = {}
    out: Set[str] = set()
    for _, htxt in _iter_markdown_headings(md_text):
        base = _slugify(htxt)
        n = used.get(base, 0) + 1
        used[base] = n
        hid = base if n == 1 else f"{base}-{n}"
        out.add(hid)
    return out


def _explicit_html_ids(md_text: str) -> Set[str]:
    """Return explicit HTML id attributes declared outside code fences.

    This allows stable anchors like: <a id="my-anchor"></a>
    """
    corpus = "\n".join(_iter_non_code_lines(md_text))
    out: Set[str] = set()
    for m in re.finditer(r'\bid\s*=\s*"([^"\s]+)"', corpus):
        out.add(m.group(1))
    return out

def _extract_internal_anchors(md_text: str) -> List[str]:
    """Return every anchor referenced as a local `#anchor` target (outside code blocks)."""
    anchors: List[str] = []
    corpus = "\n".join(_iter_non_code_lines(md_text))

    # Markdown links: [text](#anchor)
    for m in re.finditer(r"\]\((#[^)\s]+)\)", corpus):
        anchors.append(m.group(1)[1:])

    # HTML hrefs: href="#anchor"
    for m in re.finditer(r'href\s*=\s*"#([^"\s]+)"', corpus):
        anchors.append(m.group(1))

    return anchors

def _check_anchors(book_path: Path) -> Tuple[bool, List[str]]:
    md = book_path.read_text(encoding="utf-8")
    ids = _heading_ids(md) | _explicit_html_ids(md)
    refs = _extract_internal_anchors(md)

    broken: List[str] = []
    for a in refs:
        if a not in ids:
            broken.append(a)

    broken = sorted(set(broken))
    return (len(broken) == 0), broken

def _must_exist(path: Path, label: str) -> Optional[str]:
    if path.exists():
        return None
    return f"Missing required {label}: {path}"

def _check_release_leaks(release_path: Path) -> Tuple[bool, List[str]]:
    """Fail if maintainer-only markers or banned terms leak into the scrubbed release output."""
    if not release_path.exists():
        return False, [f"release output missing: {release_path}"]

    txt = release_path.read_text(encoding="utf-8", errors="replace")
    corpus = "\n".join(_iter_non_code_lines(txt))

    forbidden_substrings = [
        "AUTHORING_ONLY_BEGIN",
        "AUTHORING_ONLY_END",
        "WINDOW_ROTATION_RULE_V1",
        "WINDOW_CARD_V1",
        "WINDOW_EXIT_NOTE_V1",
        "<STABLE_FILENAME_TO_SHIP>",
        "<ONE_BOUNDED_BIG_ROCK>",
        "How to Use This Ledger in Future Continue Passes",
        "Appendix Z: Window Rotation",
        "upload + say",
        "prompt cycles",
    ]

    found: List[str] = [s for s in forbidden_substrings if s in corpus]

    forbidden_regex: List[Tuple[str, re.Pattern[str]]] = [
        # Avoid slang that reads as inside-baseball in a professional book.
        ("slang_no_cap", re.compile(r"\bno\s+cap\b", re.IGNORECASE)),
        ("internal_zenflow", re.compile(r"\bzenflow\b", re.IGNORECASE)),
        ("internal_grokking", re.compile(r"\bgrokking\b", re.IGNORECASE)),
        ("internal_parity_pack", re.compile(r"\bparity\s+pack\b", re.IGNORECASE)),
        ("internal_superiority_strategy", re.compile(r"\bsuperiority\s+strategy\b", re.IGNORECASE)),
        ("internal_prompt_roulette", re.compile(r"\bprompt\s+roulette\b", re.IGNORECASE)),
        ("internal_prompt_fodder", re.compile(r"\bprompt\s+fodder\b", re.IGNORECASE)),
    ]
    for pid, rx in forbidden_regex:
        if rx.search(corpus):
            found.append(f"regex:{pid}")

    return (len(found) == 0), found

def main() -> int:
    ap = argparse.ArgumentParser(description="Run publish readiness checks for the SDDE OS book.")
    ap.add_argument("--book", required=True, help="Path to manuscript Markdown.")
    ap.add_argument("--extract-dir", default="./_sdde_extracted", help="Where to extract the printed repo.")
    ap.add_argument("--dist-dir", default="./dist", help="Where to write distributable artefacts.")
    ap.add_argument(
        "--release-out",
        default="./dist/design_to_ship_with_ai_release.md",
        help="Scrubbed release manuscript output.",
  )
    ap.add_argument("--strict", action="store_true", help="Fail the run if any check fails.")
    ap.add_argument("--skip-extract-verify", action="store_true", help="Skip tools/sdde_gate.py.")
    ap.add_argument("--skip-html", action="store_true", help="Skip tools/book_build.py.")
    ap.add_argument("--skip-anchors", action="store_true", help="Skip the internal anchor check.")
    ap.add_argument("--skip-reference", action="store_true", help="Skip tools/book_refcheck.py.")
    ap.add_argument("--skip-authoring-guard", action="store_true", help="Skip tools/book_authoring_only_guard.py.")
    ap.add_argument("--skip-release-scrub", action="store_true", help="Skip tools/release_scrub.py.")
    ap.add_argument("--skip-milestones", action="store_true", help="Skip milestone strict check.")
    args = ap.parse_args()

    book = Path(args.book)
    extract_dir = Path(args.extract_dir)
    dist_dir = Path(args.dist_dir)
    release_out = Path(args.release_out)

    errors: List[str] = []
    steps: List[StepResult] = []

    missing = _must_exist(book, "book file")
    if missing:
        print(missing, file=sys.stderr)
        return 2

    tools_dir = Path("tools")
    sdde_gate = tools_dir / "sdde_gate.py"
    book_build = tools_dir / "book_build.py"
    release_scrub = tools_dir / "release_scrub.py"
    refcheck = tools_dir / "book_refcheck.py"
    authoring_guard = tools_dir / "book_authoring_only_guard.py"
    milestones_gate = tools_dir / "sdde_milestones_gate.py"

    if not args.skip_extract_verify:
        miss = _must_exist(sdde_gate, "tool")
        if miss:
            errors.append(miss)

    if not args.skip_html:
        miss = _must_exist(book_build, "tool")
        if miss:
            errors.append(miss)

    if not args.skip_reference:
        miss = _must_exist(refcheck, "tool")
        if miss:
            errors.append(miss)
    if not args.skip_release_scrub:
        miss = _must_exist(release_scrub, "tool")
        if miss:
            errors.append(miss)

    if errors:
        for e in errors:
            print(e, file=sys.stderr)
        return 3

    # 1) Extract + verify (also runs the fence checks).
    if not args.skip_extract_verify:
        extract_dir.mkdir(parents=True, exist_ok=True)
        steps.append(
            _run(
                [
                    sys.executable,
                    str(sdde_gate),
                    "--book",
                    str(book),
                    "--out",
                    str(extract_dir),
                    "--force",
                    "--write-manifest",
                ]
          )
      )

    # 2) Build HTML artefact (stdlib).
    if not args.skip_html:
        dist_dir.mkdir(parents=True, exist_ok=True)
        steps.append(
            _run(
                [
                    sys.executable,
                    str(book_build),
                    "--in",
                    str(book),
                    "--out-dir",
                    str(dist_dir),
                    "--title",
                    "Design to Ship with AI",
                    "--check-fences",
                ]
          )
      )

    # 3) Anchor check.
    if not args.skip_anchors:
        anchor_ok, broken = _check_anchors(book)
        if not anchor_ok:
            msg = "Broken internal anchors: " + ", ".join(broken[:25])
            if len(broken) > 25:
                msg += f" (+{len(broken) - 25} more)"
            steps.append(StepResult(name="anchor_check", ok=False, returncode=2, stdout="", stderr=msg))
        else:
            steps.append(StepResult(name="anchor_check", ok=True, returncode=0, stdout="", stderr=""))

    # 4) Reference check (commands + tool refs are backed by printed artefacts).
    if not args.skip_reference:
        dist_dir.mkdir(parents=True, exist_ok=True)
        ref_report = dist_dir / "reference_report.json"
        cmd = [
            sys.executable,
            str(refcheck),
            "--book",
            str(book),
            "--report-json",
            str(ref_report),
            "--check-disk",
        ]
        if args.strict:
            cmd.append("--strict")
        steps.append(_run(cmd))
    # 5) Authoring-only guard (public prose must not contain authoring protocol).
    if not args.skip_authoring_guard:
        dist_dir.mkdir(parents=True, exist_ok=True)
        guard_report = dist_dir / "authoring_only_guard_report.json"
        steps.append(
            _run(
                [
                    sys.executable,
                    str(authoring_guard),
                    "--book",
                    str(book),
                    "--out",
                    str(guard_report),
                ]
            )
        )


    # Milestone strict check (publish-ready subset).
    if not args.skip_milestones:
        dist_dir.mkdir(parents=True, exist_ok=True)
        steps.append(
            _run(
                [
                    sys.executable,
                    str(milestones_gate),
                    "--milestones",
                    "contracts/milestones.json",
                    "--out-dir",
                    str(dist_dir),
                    "--strict",
                    "--require-tag",
                    "publish_ready",
                ]
            )
        )

    # 6) Release scrub.
    if not args.skip_release_scrub:
        release_out.parent.mkdir(parents=True, exist_ok=True)
        steps.append(
            _run(
                [
                    sys.executable,
                    str(release_scrub),
                    str(book),
                    "--out",
                    str(release_out),
                ]
          )
      )

    # 7) Release leak check (ensure maintainer-only scaffolding was scrubbed).
    if not args.skip_release_scrub:
        leak_ok, found = _check_release_leaks(release_out)
        if leak_ok:
            steps.append(StepResult(name="release_leak_check", ok=True, returncode=0, stdout="", stderr=""))
        else:
            msg = "Release leak: " + ", ".join(found[:25])
            if len(found) > 25:
                msg += f" (+{len(found) - 25} more)"
            steps.append(StepResult(name="release_leak_check", ok=False, returncode=2, stdout="", stderr=msg))

    all_ok = all(s.ok for s in steps)

    report = {
        "ts_utc": _utc_now(),
        "book": str(book),
        "extract_dir": str(extract_dir),
        "dist_dir": str(dist_dir),
        "release_out": str(release_out),
        "strict": bool(args.strict),
        "ok": bool(all_ok),
        "steps": [
            {
                "name": s.name,
                "ok": s.ok,
                "returncode": s.returncode,
                "stdout": s.stdout,
                "stderr": s.stderr,
            }
            for s in steps
        ],
    }

    dist_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "publish_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
  )

    if not all_ok and args.strict:
        for s in steps:
            if not s.ok and s.stderr:
                print(s.stderr.strip(), file=sys.stderr)
        return 2

    return 0 if all_ok else 2

if __name__ == "__main__":
    raise SystemExit(main())
