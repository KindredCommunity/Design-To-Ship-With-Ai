
#!/usr/bin/env python3

from __future__ import annotations

import argparse

import hashlib

import html

import json

import os

import re

from dataclasses import dataclass

from datetime import datetime, timezone

from pathlib import Path

from typing import Dict, Iterable, List, Optional, Tuple

@dataclass

class Heading:

    level: int

    text: str

    hid: str

    line_no: int

def sha256_bytes(b: bytes) -> str:

    h = hashlib.sha256()

    h.update(b)

    return h.hexdigest()

def slugify(raw: str) -> str:

    s = raw.strip().lower()

    s = re.sub(r"[^\w\s-]", "", s)

    s = re.sub(r"\s+", "-", s)

    s = re.sub(r"-{2,}", "-", s)

    s = s.strip("-")

    return s or "section"

def iter_lines(path: Path) -> Iterable[Tuple[int, str]]:

    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):

        yield i, line

def fence_starts(line: str) -> Optional[Tuple[str, str]]:

    """Return (delim, lang) if this line starts a fence, else None."""

    m = re.match(r"^(`{3,})(\s*[\w.+-]+)?\s*$", line)

    if not m:

        return None

    delim = m.group(1)

    lang = (m.group(2) or "").strip()

    return delim, lang

def render_inline(text: str) -> str:

    '''Minimal inline renderer (best-effort).

    - escapes HTML

    - renders `inline code`

    - renders **bold**

    - renders *italic* (simple)

    '''

    escaped = html.escape(text, quote=False)

    def repl_code(m: re.Match) -> str:

        inner = html.escape(m.group(1), quote=False)

        return f"<code>{inner}</code>"

    out = escaped

    out = re.sub(r"`([^`]+)`", repl_code, out)

    out = re.sub(r"\*\*([^*]+)\*\*", lambda m: f"<strong>{html.escape(m.group(1), quote=False)}</strong>", out)

    out = re.sub(

        r"(?<!\*)\*([^*\s][^*]*?[^*\s])\*(?!\*)",

        lambda m: f"<em>{html.escape(m.group(1), quote=False)}</em>",

        out,

  )

    return out

def build_html(md_path: Path) -> Tuple[str, List[Heading]]:

    headings: List[Heading] = []

    used_ids: Dict[str, int] = {}

    def unique_id(base: str) -> str:

        n = used_ids.get(base, 0) + 1

        used_ids[base] = n

        return base if n == 1 else f"{base}-{n}"

    out: List[str] = []

    in_code = False

    code_delim = ""

    code_lang = ""

    code_buf: List[str] = []

    in_list = False

    for line_no, raw in iter_lines(md_path):

        start = fence_starts(raw)

        if in_code:

            if start and start[0] == code_delim and raw.strip() == code_delim:

                code = "\n".join(code_buf)

                out.append(

                    f"<pre><code class=\"language-{html.escape(code_lang)}\">{html.escape(code)}</code></pre>"

              )

                in_code = False

                code_delim = ""

                code_lang = ""

                code_buf = []

                continue

            code_buf.append(raw)

            continue

        if start:

            if in_list:

                out.append("</ul>")

                in_list = False

            delim, lang = start

            in_code = True

            code_delim = delim

            code_lang = lang or "text"

            code_buf = []

            continue

        if raw.strip() == "":

            if in_list:

                out.append("</ul>")

                in_list = False

            out.append("")

            continue

        hm = re.match(r"^(#{1,6})\s+(.*)\s*$", raw)

        if hm:

            if in_list:

                out.append("</ul>")

                in_list = False

            level = len(hm.group(1))

            htxt = hm.group(2).strip()

            hid_base = slugify(htxt)

            hid = unique_id(hid_base)

            headings.append(Heading(level=level, text=htxt, hid=hid, line_no=line_no))

            out.append(f"<h{level} id=\"{hid}\">{render_inline(htxt)}</h{level}>")

            continue

        lm = re.match(r"^\s*-\s+(.*)$", raw)

        if lm:

            if not in_list:

                out.append("<ul>")

                in_list = True

            out.append(f"<li>{render_inline(lm.group(1).strip())}</li>")

            continue

        if in_list:

            out.append("</ul>")

            in_list = False

        out.append(f"<p>{render_inline(raw.strip())}</p>")

    if in_code:

        raise RuntimeError(f"Unclosed code fence (missing closing {code_delim!r}).")

    if in_list:

        out.append("</ul>")

    body = "\n".join(out)

    return body, headings

def check_fences_closed(md_path: Path) -> None:

    in_code = False

    code_delim = ""

    start_line = 0

    for line_no, raw in iter_lines(md_path):

        start = fence_starts(raw)

        if not in_code:

            if start:

                in_code = True

                code_delim = start[0]

                start_line = line_no

        else:

            if start and start[0] == code_delim and raw.strip() == code_delim:

                in_code = False

                code_delim = ""

                start_line = 0

    if in_code:

        raise RuntimeError(f"Unclosed code fence starting at line {start_line} (missing closing {code_delim}).")

def write_json(path: Path, obj: object) -> None:

    path.parent.mkdir(parents=True, exist_ok=True)

    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def main(argv: Optional[List[str]] = None) -> None:

    ap = argparse.ArgumentParser(description="Build a simple HTML artefact from the manuscript (stdlib-only).")

    ap.add_argument("--in", dest="inp", required=True, help="Input Markdown manuscript path")

    ap.add_argument("--out-dir", dest="out_dir", required=True, help="Output directory (e.g. dist)")

    ap.add_argument("--title", dest="title", default="Design to Ship with AI", help="HTML title")

    ap.add_argument("--check-fences", action="store_true", help="Fail if any code fence is unclosed")

    args = ap.parse_args(argv)

    md_path = Path(args.inp).resolve()

    if not md_path.exists():

        raise SystemExit(f"Input file not found: {md_path}")

    out_dir = Path(args.out_dir).resolve()

    out_dir.mkdir(parents=True, exist_ok=True)

    if args.check_fences:

        check_fences_closed(md_path)

    md_hash = sha256_bytes(md_path.read_bytes())

    body, headings = build_html(md_path)

    toc = [

        {"level": h.level, "text": h.text, "id": h.hid, "line": h.line_no}

        for h in headings

        if h.level <= 3

    ]

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    build = {

        "schema": "sdde.book.build.v1",

        "built_at_utc": now,

        "input": {"path": str(md_path), "sha256": md_hash},

        "output": {

            "dir": str(out_dir),

            "html": str(out_dir / "index.html"),

            "toc_json": str(out_dir / "toc.json"),

            "build_json": str(out_dir / "build.json"),

        },

        "env": {

            "python_version": f"{os.sys.version_info.major}.{os.sys.version_info.minor}.{os.sys.version_info.micro}",

        },

    }

    css = (

        "body { font-family: system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif; "

        "margin: 2rem auto; max-width: 920px; line-height: 1.5; padding: 0 1rem; }\n"

        "pre { overflow-x: auto; padding: 1rem; background: #111; color: #eee; border-radius: 8px; }\n"

        "code { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', 'Courier New', monospace; }\n"

        "h1,h2,h3,h4,h5,h6 { margin-top: 1.8rem; }\n"

        "a { color: inherit; }\n"

  )

    html_doc = (

        "<!doctype html>\n"

        "<html lang=\"en\">\n"

        "<head>\n"

        "  <meta charset=\"utf-8\">\n"

        "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"

        f"  <title>{html.escape(args.title)}</title>\n"

        f"  <style>{css}</style>\n"

        "</head>\n"

        "<body>\n"

        f"{body}\n"

        "</body>\n"

        "</html>\n"

  )

    (out_dir / "index.html").write_text(html_doc, encoding="utf-8")

    write_json(out_dir / "toc.json", toc)

    write_json(out_dir / "build.json", build)

    print(str(out_dir / "index.html"))

if __name__ == "__main__":

    main()
