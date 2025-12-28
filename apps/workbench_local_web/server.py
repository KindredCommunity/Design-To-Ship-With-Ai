#!/usr/bin/env python3
"""apps/workbench_local_web/server.py — Local web Workbench shell (stdlib only).

This is a UI wrapper around kernel tools. It does not redefine truth:
- inputs/decisions live in files under the workspace
- gates run as commands
- reports are written under workspace/dist/

Run:
  python3 apps/workbench_local_web/server.py

Then open:
  http://127.0.0.1:7331
"""

from __future__ import annotations

import json
import os
import pathlib
import shlex
import subprocess
import sys
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = pathlib.Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]  # repo root (apps/... -> repo)
DEFAULT_PORT = int(os.environ.get("SDDE_WORKBENCH_PORT", "7331"))


def _json(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    body = json.dumps(payload, indent=2).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _read_json_file(p: pathlib.Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _safe_workspace(path_str: str) -> pathlib.Path:
    if not path_str:
        raise ValueError("workspace is required")
    p = pathlib.Path(path_str).expanduser().resolve()
    if not p.exists():
        raise ValueError(f"workspace does not exist: {p}")
    if not p.is_dir():
        raise ValueError(f"workspace is not a folder: {p}")
    return p


def _run_cmd(cmd: list[str], cwd: pathlib.Path) -> dict:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out, err = proc.communicate()
    return {"code": proc.returncode, "stdout": out, "stderr": err}


def _list_reports(ws: pathlib.Path) -> list[dict]:
    dist = ws / "dist"
    if not dist.exists():
        return []
    reports = []
    for p in sorted(dist.glob("*.json")):
        reports.append({"name": p.name, "path": p.name})
    return reports


def _open_folder(p: pathlib.Path) -> None:
    # Linux: xdg-open, macOS: open, Windows: explorer
    if sys.platform.startswith("linux"):
        subprocess.Popen(["xdg-open", str(p)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    elif sys.platform.startswith("win"):
        subprocess.Popen(["explorer", str(p)])
    else:
        raise RuntimeError(f"Unsupported platform for open: {sys.platform}")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        # quieter default
        sys.stderr.write("[workbench] " + (fmt % args) + "\n")

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/":
            return self._serve_static("index.html", "text/html; charset=utf-8")
        if path.startswith("/static/"):
            name = path[len("/static/") :]
            if name.endswith(".css"):
                return self._serve_static(name, "text/css; charset=utf-8")
            if name.endswith(".js"):
                return self._serve_static(name, "application/javascript; charset=utf-8")
            return self._serve_static(name, "application/octet-stream")

        if path == "/api/repo_root":
            return _json(self, 200, {"ok": True, "repo_root": str(REPO_ROOT)})

        if path == "/api/example_workspace":
            # Use the repo root as an example workspace (it already has dist/ etc)
            return _json(self, 200, {"ok": True, "workspace": str(REPO_ROOT)})

        if path == "/api/reports":
            try:
                ws = _safe_workspace(qs.get("workspace", [""])[0])
                return _json(self, 200, {"ok": True, "reports": _list_reports(ws)})
            except Exception as e:
                return _json(self, 400, {"ok": False, "error": str(e)})

        if path == "/api/report":
            try:
                ws = _safe_workspace(qs.get("workspace", [""])[0])
                rel = qs.get("path", [""])[0]
                if not rel:
                    raise ValueError("path is required")
                p = (ws / "dist" / rel).resolve()
                if not str(p).startswith(str((ws / "dist").resolve())):
                    raise ValueError("invalid report path")
                if not p.exists():
                    raise ValueError(f"report not found: {rel}")
                return _json(self, 200, {"ok": True, "json": _read_json_file(p)})
            except Exception as e:
                return _json(self, 400, {"ok": False, "error": str(e)})

        return _json(self, 404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/api/run":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                ws = _safe_workspace(str(payload.get("workspace", "")))
                action = str(payload.get("action", "")).strip()

                if action == "verify":
                    cmd = [sys.executable, "tools/sdde_verify.py"]
                elif action == "wizard":
                    cmd = [sys.executable, "tools/os_wizard.py"]
                elif action == "debug_bundle":
                    cmd = [sys.executable, "tools/sdde_debug_bundle.py"]
                else:
                    raise ValueError("unknown action")

                result = _run_cmd(cmd, cwd=ws)
                ok = result["code"] == 0
                return _json(self, 200, {"ok": ok, **result})
            except Exception as e:
                return _json(self, 400, {"ok": False, "error": str(e)})

        if path == "/api/create_project":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                name = str(payload.get("name", "My First SDDE Project")).strip() or "My First SDDE Project"
                parent_dir = payload.get("parent_dir", None)
                if parent_dir:
                    parent = pathlib.Path(str(parent_dir)).expanduser().resolve()
                else:
                    parent = REPO_ROOT / "projects"
                parent.mkdir(parents=True, exist_ok=True)
                safe = "".join([c for c in name if c.isalnum() or c in ("-", "_", " ")]).strip().replace(" ", "-")
                ws = (parent / safe).resolve()
                ws.mkdir(parents=True, exist_ok=True)

                # run genesis.py in that folder
                cmd = [sys.executable, str((REPO_ROOT / "genesis.py").resolve()), "--name", name]
                result = _run_cmd(cmd, cwd=ws)
                ok = result["code"] == 0
                return _json(self, 200, {"ok": ok, "workspace": str(ws), **result})
            except Exception as e:
                return _json(self, 400, {"ok": False, "error": str(e)})

        if path == "/api/open_dist":
            try:
                ws = _safe_workspace(qs.get("workspace", [""])[0])
                dist = ws / "dist"
                dist.mkdir(parents=True, exist_ok=True)
                _open_folder(dist)
                return _json(self, 200, {"ok": True})
            except Exception as e:
                return _json(self, 400, {"ok": False, "error": str(e)})

        return _json(self, 404, {"ok": False, "error": "not found"})

    def _serve_static(self, name: str, ctype: str) -> None:
        p = (HERE / "static" / name).resolve()
        if not str(p).startswith(str((HERE / "static").resolve())):
            return _json(self, 400, {"ok": False, "error": "invalid static path"})
        if not p.exists():
            return _json(self, 404, {"ok": False, "error": "static not found"})
        body = p.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main(argv: list[str]) -> int:
    host = "127.0.0.1"
    port = DEFAULT_PORT
    httpd = HTTPServer((host, port), Handler)
    url = f"http://{host}:{port}/"
    print(f"SDDE Workbench running at {url}")
    print("Press Ctrl+C to stop.")
    try:
        # open the browser best-effort
        webbrowser.open(url)
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping...")
        return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
