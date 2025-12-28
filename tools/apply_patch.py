from __future__ import annotations

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

@dataclass
class Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: List[str]  # includes leading markers: ' ', '+', '-'

@dataclass
class FilePatch:
    path: str
    hunks: List[Hunk]

class PatchApplyError(Exception):
    pass

BASE_SHA_RE = re.compile(r"(?m)^\s*X-SDDE-Base-SHA256:\s*([0-9a-f]{64})\s*$")

def sha256_text(s: str) -> str:
    h = hashlib.sha256()
    h.update(s.encode("utf-8"))
    return h.hexdigest()

def parse_unified_diff(diff_text: str) -> List[FilePatch]:
    lines = diff_text.splitlines()
    i = 0
    patches: List[FilePatch] = []

    def strip_prefix(p: str) -> str:
        if p.startswith("a/") or p.startswith("b/"):
            return p[2:]
        return p

    while i < len(lines):
        line = lines[i]

        if not (line.startswith("--- ") or line.startswith("diff ") or line.startswith("Index: ")):
            i += 1
            continue

        if line.startswith("--- "):
            old_path = line[4:].strip()
            i += 1
            if i >= len(lines) or not lines[i].startswith("+++ "):
                raise PatchApplyError("Malformed diff: missing '+++ ' after '--- '.")
            new_path = lines[i][4:].strip()
            i += 1

            path = strip_prefix(new_path if new_path != "/dev/null" else old_path)
            if path == "/dev/null":
                raise PatchApplyError("Refusing to apply patch to /dev/null.")

            hunks: List[Hunk] = []

            while i < len(lines):
                if lines[i].startswith("--- ") or lines[i].startswith("diff ") or lines[i].startswith("Index: "):
                    break
                if not lines[i].startswith("@@ "):
                    i += 1
                    continue

                header = lines[i]
                m = re.match(r"^@@\s+\-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@", header)
                if not m:
                    raise PatchApplyError(f"Malformed hunk header: {header}")
                old_start = int(m.group(1))
                old_count = int(m.group(2) or "1")
                new_start = int(m.group(3))
                new_count = int(m.group(4) or "1")
                i += 1

                hunk_lines: List[str] = []
                while i < len(lines):
                    l = lines[i]
                    if l.startswith("@@ ") or l.startswith("--- ") or l.startswith("diff ") or l.startswith("Index: "):
                        break
                    if l.startswith("\\ No newline at end of file"):
                        i += 1
                        continue
                    if l and l[0] in {" ", "+", "-"}:
                        hunk_lines.append(l)
                    i += 1

                hunks.append(Hunk(old_start, old_count, new_start, new_count, hunk_lines))

            patches.append(FilePatch(path=path, hunks=hunks))
            continue

        i += 1

    if not patches:
        raise PatchApplyError("No file patches found in diff.")
    return patches

def try_apply_hunk_at(lines: List[str], idx: int, hunk: Hunk) -> Optional[List[str]]:
    out: List[str] = []
    out.extend(lines[:idx])

    cursor = idx
    for hl in hunk.lines:
        tag = hl[0]
        text = hl[1:]
        if tag == " ":
            if cursor >= len(lines) or lines[cursor] != text:
                return None
            out.append(lines[cursor])
            cursor += 1
        elif tag == "-":
            if cursor >= len(lines) or lines[cursor] != text:
                return None
            cursor += 1
        elif tag == "+":
            out.append(text)
        else:
            return None

    out.extend(lines[cursor:])
    return out

def find_hunk_location(lines: List[str], hunk: Hunk) -> int:
    direct_idx = max(hunk.old_start - 1, 0)
    if try_apply_hunk_at(lines, direct_idx, hunk) is not None:
        return direct_idx

    needle = [hl[1:] for hl in hunk.lines if hl and hl[0] in {" ", "-"}]
    if not needle:
        raise PatchApplyError("Cannot locate hunk (empty context).")

    matches: List[int] = []
    for i in range(0, len(lines) - len(needle) + 1):
        if lines[i : i + len(needle)] == needle:
            matches.append(i)

    if len(matches) == 1:
        return matches[0]
    if len(matches) == 0:
        raise PatchApplyError("Hunk context not found in target file.")
    raise PatchApplyError("Hunk context matched multiple locations; refusing to apply ambiguously.")

def apply_file_patch(text: str, patch: FilePatch) -> str:
    lines = text.splitlines()
    for hunk in patch.hunks:
        loc = find_hunk_location(lines, hunk)
        applied = try_apply_hunk_at(lines, loc, hunk)
        if applied is None:
            raise PatchApplyError("Failed to apply hunk even after locating it.")
        lines = applied
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")

def main(argv: List[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="apply_patch.py",
        description="Apply a unified diff patch deterministically (SDDE emergency artefact fallback).",
  )
    p.add_argument("--file", default="design_to_ship_with_ai.md", help="Target file to patch.")
    p.add_argument("--patch", help="Path to patch file. If omitted, read patch from stdin.")
    p.add_argument("--check-base-sha", action="store_true", help="If patch includes X-SDDE-Base-SHA256, verify it matches before applying.")
    p.add_argument("--backup", action="store_true", help="Write a .bak backup before applying.")
    args = p.parse_args(argv)

    target = Path(args.file)
    if not target.exists():
        raise PatchApplyError(f"Target file not found: {target}")

    patch_text = Path(args.patch).read_text(encoding="utf-8") if args.patch else sys.stdin.read()
    if not patch_text.strip():
        raise PatchApplyError("Empty patch input.")

    text = target.read_text(encoding="utf-8")

    m = BASE_SHA_RE.search(patch_text)
    if args.check_base_sha and m:
        expected = m.group(1)
        actual = sha256_text(text)
        if expected != actual:
            raise PatchApplyError(
                "Base SHA mismatch. Refusing to apply patch.\n"
                f"expected: {expected}\n"
                f"actual:   {actual}"
          )

    patches = parse_unified_diff(patch_text)

    wanted = [fp for fp in patches if fp.path == target.name or Path(fp.path).as_posix() == target.as_posix()]
    if not wanted:
        raise PatchApplyError(
            "No patches found for the target file.\n"
            f"target: {target}\n"
            f"patch paths: {[fp.path for fp in patches]}"
      )
    if len(wanted) != 1:
        raise PatchApplyError("Multiple patches target the same file; refusing (expected exactly one).")

    new_text = apply_file_patch(text, wanted[0])

    if args.backup:
        backup = target.with_suffix(target.suffix + ".bak")
        backup.write_text(text, encoding="utf-8")

    target.write_text(new_text, encoding="utf-8")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PatchApplyError as e:
        print(f"apply_patch error: {e}", file=sys.stderr)
        raise SystemExit(2)
