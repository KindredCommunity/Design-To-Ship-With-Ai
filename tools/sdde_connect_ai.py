#!/usr/bin/env python3
"""tools/sdde_connect_ai.py

SDDE Protocol: Connect AI (beginner-safe, default-on lane)

Goal
- Provide a near-zero-friction path from "fresh install" to "AI works"
- Keep the kernel provider-neutral and stdlib-only
- Store *no* secrets in contracts or reports (redacted only)

This wizard writes:
- contracts/ai.connection.json  (redacted connection contract)
Optionally writes:
- .sdde/secrets.json            (local secret store; gitignored)

Notes
- Core intake remains deterministic: this wizard configures runtime connectivity, not product requirements.
- If the user refuses to answer a question, they choose a direction with low conviction (a weak preset).
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


AI_CONTRACT = Path("contracts/ai.connection.json")
AI_SCHEMA = Path("contracts/ai.connection.schema.json")
SECRETS_FILE = Path(".sdde/secrets.json")
GITIGNORE_FILE = Path(".gitignore")
AI_CONNECT_REPORT_NAME = "ai_connect_report.json"



def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _fingerprint(secret: str) -> str:
    b = secret.encode("utf-8")
    h = hashlib.sha256(b).hexdigest()
    last4 = secret[-4:] if len(secret) >= 4 else secret
    return f"sha256:{h[:12]}.. last4:{last4}"


def _ensure_posix_private(path: Path) -> None:
    # Best-effort: on non-POSIX systems chmod may be a no-op; that's ok.
    try:
        os.chmod(path, 0o600)
    except Exception:
        return


def _choose_one(prompt: str, options: List[Tuple[str, str]]) -> str:
    """Return the option key. Options are (key, label)."""
    while True:
        print(f"\n{prompt}")
        for i, (k, label) in enumerate(options, start=1):
            print(f"  {i}. {label}")
        raw = input("> ").strip()
        if not raw:
            print("Choose 1..N.")
            continue
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(options):
                return options[idx - 1][0]
        print("Choose a valid option number.")


def _choose_budget_gbp(spend_profile: str) -> Optional[int]:
    if spend_profile == "no_cap":
        return None

    presets: List[Tuple[str, str]] = [
        ("10", "£10 / month"),
        ("25", "£25 / month"),
        ("50", "£50 / month"),
        ("100", "£100 / month"),
        ("custom", "Custom (enter a positive number)"),
    ]
    choice = _choose_one("Choose a budget cap (cost safety rail).", presets)
    if choice != "custom":
        return int(choice)

    while True:
        raw = input("Enter cap in GBP (positive integer): ").strip()
        if raw.isdigit() and int(raw) >= 1:
            return int(raw)
        print("Enter a positive integer (e.g., 25).")


def _key_name_for_provider(provider: str) -> Optional[str]:
    if provider in ("openai", "openai_compatible", "azure_openai"):
        return "OPENAI_API_KEY"
    if provider == "anthropic":
        return "ANTHROPIC_API_KEY"
    if provider == "google":
        return "GOOGLE_API_KEY"
    return None


def _default_base_url(mode: str, provider: str) -> Optional[str]:
    if mode == "local":
        # Common local OpenAI-compatible endpoints.
        return "http://localhost:11434/v1"
    if provider == "openai_compatible":
        # Require an explicit base URL for non-OpenAI endpoints.
        return None
    return None


def _normalize_base_url(url: str) -> str:
    u = url.strip()
    u = re.sub(r"/+$", "", u)
    return u


def _network_test_openai_compatible(base_url: str, api_key: str, timeout_sec: int = 8) -> Tuple[bool, str]:
    """Minimal network test: GET /v1/models (OpenAI-compatible)."""
    url = _normalize_base_url(base_url) + "/models"
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            status = getattr(resp, "status", 200)
            body = resp.read(256).decode("utf-8", errors="replace")
            if 200 <= int(status) < 300:
                return True, f"connected ({status})"
            return False, f"http {status}: {body[:120]}"
    except urllib.error.HTTPError as e:
        try:
            body = e.read(256).decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return False, f"http {e.code}: {body[:120]}"
    except Exception as e:
        return False, f"network error: {e}"


def _ensure_gitignore_has_lines(root: Path, lines: List[str]) -> None:
    path = root / GITIGNORE_FILE
    existing: List[str] = []
    if path.exists():
        existing = path.read_text(encoding="utf-8").splitlines()

    want = list(lines)
    out = list(existing)
    changed = False
    for ln in want:
        if ln not in out:
            out.append(ln)
            changed = True

    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(out).rstrip("\n") + "\n", encoding="utf-8")


@dataclass
class Result:
    ok: bool
    message: str


def run_wizard(root: Path, out_dir: Path, allow_network_test: bool) -> int:
    print("SDDE Protocol: Connect AI")
    print("------------------------")
    print("You will make forced-choice decisions. No neutral. If unsure, pick the weak/default direction.")

    out_dir.mkdir(parents=True, exist_ok=True)


    lane = _choose_one(
        "Choose how SDDE will run AI.",
        [
            ("connect", "Connect AI (recommended) — hosted provider (BYOK)"),
            ("local", "Local AI — OpenAI-compatible endpoint on your machine"),
            ("offline", "Offline mode — limited, but safe and deterministic"),
            ("expert", "Expert — I will configure manually (unsafe for beginners)"),
        ],
    )

    if lane == "offline":
        contract = _read_json(root / AI_CONTRACT) if (root / AI_CONTRACT).exists() else {}
        contract.update(
            {
                "schema": "sdde.ai_connection.v1",
                "mode": "offline",
                "provider": "none",
                "storage": "env_only",
                "spend_profile": "safe",
                "budget_cap_gbp": 25,
                "speed_policy": "auto",
                "base_url": None,
                "key_fingerprint": None,
                "last_tested_at_utc": None,
                "created_at_utc": contract.get("created_at_utc") or _utc_now_iso(),
                "updated_at_utc": _utc_now_iso(),
            }
        )
        _write_json(root / AI_CONTRACT, contract)
        print("\n✅ Set AI mode to offline (no network).")
        report = {
            "schema": "sdde.ai_connect_report.v1",
            "created_at_utc": _utc_now_iso(),
            "mode": "offline",
            "provider": "none",
            "storage": "env_only",
            "base_url": None,
            "key_fingerprint": None,
            "last_tested_at_utc": None,
            "test_ok": True,
            "test_message": "offline (no test)",
            "warnings": [],
        }
        _write_json(out_dir / AI_CONNECT_REPORT_NAME, report)
        print(f"Report: {out_dir.as_posix()}/{AI_CONNECT_REPORT_NAME}")
        return 0

    mode = "hosted" if lane in ("connect", "expert") else "local"

    provider = "openai"
    base_url: Optional[str] = None

    if mode == "hosted":
        provider = _choose_one(
            "Choose a hosted provider (BYOK).",
            [
                ("openai", "OpenAI"),
                ("openai_compatible", "OpenAI-compatible endpoint (gateway/proxy/other provider)"),
                ("anthropic", "Anthropic"),
                ("google", "Google"),
                ("azure_openai", "Azure OpenAI"),
            ],
        )
    else:
        # local
        provider = "openai_compatible"

    base_url = _default_base_url(mode, provider)
    if provider == "openai_compatible":
        presets: List[Tuple[str, str]] = [
            ("ollama", "Ollama (http://localhost:11434/v1)"),
            ("lmstudio", "LM Studio (http://localhost:1234/v1)"),
            ("other", "Other base URL (enter manually)"),
        ]
        choice = _choose_one("Choose your OpenAI-compatible base URL.", presets)
        if choice == "ollama":
            base_url = "http://localhost:11434/v1"
        elif choice == "lmstudio":
            base_url = "http://localhost:1234/v1"
        else:
            while True:
                raw = input("Enter base URL (example: http://localhost:11434/v1): ").strip()
                if raw:
                    base_url = raw
                    break
                print("Base URL cannot be empty for OpenAI-compatible endpoints.")

    storage = _choose_one(
        "Where should SDDE store the key (no secrets in git)?",
        [
            ("sdde_store", "Secure-ish local store (.sdde/secrets.json) — recommended for beginners"),
            ("env_only", "Environment only (Codespaces/CI secrets)"),
            ("dotenv", "Project .env (local dev)"),
            ("secret_manager", "Secret Manager (advanced)"),
        ],
    )

    spend_profile = _choose_one(
        "Choose a spend profile (cost safety rail).",
        [
            ("safe", "Safe — hard caps, prefer cheaper/faster routes"),
            ("balanced", "Balanced"),
            ("premium", "Premium"),
            ("no_cap", "No cap (expert) — requires intent"),
        ],
    )

    budget_cap_gbp = _choose_budget_gbp(spend_profile)

    speed_policy = _choose_one(
        "Choose a routing policy (speed vs quality).",
        [
            ("fast_first", "Fast first"),
            ("quality_first", "Quality first"),
            ("auto", "Auto (SDDE chooses: fast for questions, slower for critique)"),
        ],
    )

    key_name = _key_name_for_provider(provider)
    api_key: Optional[str] = None
    if key_name:
        existing_env = (os.environ.get(key_name) or "").strip()
        if existing_env and storage != "sdde_store":
            use_existing = _choose_one(
                f"Detected {key_name} in your environment. Use it?",
                [("yes", "Yes (use environment value)"), ("no", "No (paste a different key)")],
            )
            if use_existing == "yes":
                api_key = existing_env

        if api_key is None:
            print(f"\nPaste your key for {provider} ({key_name}). It will be stored according to your chosen storage.")
            k1 = getpass.getpass("Key (hidden): ").strip()
            k2 = getpass.getpass("Confirm (hidden): ").strip()
            if not k1 or k1 != k2:
                print("❌ Keys did not match (or were empty).")
                return 2
            api_key = k1

    # Write secrets if using sdde_store
    if storage == "sdde_store" and key_name and api_key:
        secrets_path = root / SECRETS_FILE
        secrets_obj: Dict[str, Any] = {"schema": "sdde.secrets.v1", "secrets": {}}
        if secrets_path.exists():
            try:
                secrets_obj = _read_json(secrets_path)
            except Exception:
                secrets_obj = {"schema": "sdde.secrets.v1", "secrets": {}}
        if "secrets" not in secrets_obj or not isinstance(secrets_obj.get("secrets"), dict):
            secrets_obj["secrets"] = {}
        secrets_obj["secrets"][key_name] = api_key
        _write_json(secrets_path, secrets_obj)
        _ensure_posix_private(secrets_path)

    # Ensure .gitignore protects secrets and common artefacts
    _ensure_gitignore_has_lines(
        root,
        [
            ".env",
            ".env.*",
            ".sdde/secrets.json",
            ".sdde/secrets.*.json",
            "dist/",
            "__pycache__/",
            "*.pyc",
            "_sdde_extracted/",
            "_sdde_book_tools/",
        ],
    )

    # Redacted contract
    contract: Dict[str, Any] = {}
    contract_path = root / AI_CONTRACT
    if contract_path.exists():
        try:
            contract = _read_json(contract_path)
        except Exception:
            contract = {}

    fp = _fingerprint(api_key) if api_key else None

    contract.update(
        {
            "schema": "sdde.ai_connection.v1",
            "mode": mode,
            "provider": provider,
            "storage": storage,
            "spend_profile": spend_profile,
            "budget_cap_gbp": budget_cap_gbp,
            "speed_policy": speed_policy,
            "base_url": _normalize_base_url(base_url) if base_url else None,
            "key_fingerprint": fp,
            "created_at_utc": contract.get("created_at_utc") or _utc_now_iso(),
            "updated_at_utc": _utc_now_iso(),
        }
    )

    # Minimal test (optional)
    last_tested: Optional[str] = None
    test_msg = "not tested"
    test_ok = True

    do_test = False
    if mode != "offline" and provider in ("openai", "openai_compatible") and api_key:
        if allow_network_test:
            do_test = True
        else:
            choice = _choose_one(
                "Run a minimal connection test now? (requires network; safe, no prompts)",
                [("yes", "Yes (run test)"), ("no", "No (skip for now)")],
            )
            do_test = choice == "yes"

    if do_test:
        base = contract.get("base_url")
        if base:
            ok, msg = _network_test_openai_compatible(base, api_key)
            test_ok, test_msg = ok, msg
            last_tested = _utc_now_iso()
        else:
            test_ok, test_msg = False, "missing base_url"
    else:
        if mode == "offline":
            test_msg = "offline (no test)"
        elif provider not in ("openai", "openai_compatible"):
            test_msg = f"provider {provider} not supported for test"
        elif not api_key:
            test_msg = "missing api key"
        else:
            test_msg = "skipped"

    contract["last_tested_at_utc"] = last_tested
    _write_json(contract_path, contract)

    report = {
        "schema": "sdde.ai_connect_report.v1",
        "created_at_utc": _utc_now_iso(),
        "mode": contract.get("mode"),
        "provider": contract.get("provider"),
        "storage": contract.get("storage"),
        "base_url": contract.get("base_url"),
        "key_fingerprint": contract.get("key_fingerprint"),
        "last_tested_at_utc": contract.get("last_tested_at_utc"),
        "test_ok": bool(test_ok),
        "test_message": str(test_msg),
        "warnings": [],
    }
    _write_json(out_dir / AI_CONNECT_REPORT_NAME, report)
    print(f"Report: {out_dir.as_posix()}/{AI_CONNECT_REPORT_NAME}")


    print("\nConnection summary (redacted):")
    print(f"  mode: {mode}")
    print(f"  provider: {provider}")
    print(f"  storage: {storage}")
    print(f"  spend_profile: {spend_profile}")
    print(f"  budget_cap_gbp: {budget_cap_gbp if budget_cap_gbp is not None else 'NO_CAP'}")
    print(f"  speed_policy: {speed_policy}")
    print(f"  base_url: {contract.get('base_url')}")
    print(f"  key_fingerprint: {contract.get('key_fingerprint')}")
    print(f"  test: {'✅' if test_ok else '⚠️'} {test_msg}")

    print("\nNext:")
    print("  - Run: python3 tools/sdde_ai_connection_gate.py --root . --out-dir dist")
    print("  - Or from the Wizard menu: Connect AI")

    return 0


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None, help="Repo root")
    ap.add_argument("--repo", default=None, help="Repo root (alias of --root)")
    ap.add_argument(
        "--out-dir",
        default="dist",
        help="Output directory for reports (relative to repo root unless absolute).",
    )
    ap.add_argument(
        "--network-test",
        action="store_true",
        help="Perform a minimal network test (OpenAI/OpenAI-compatible only).",
    )
    args = ap.parse_args(argv)

    root_arg = args.root or args.repo or "."
    root = Path(root_arg).resolve()
    out_dir = Path(str(args.out_dir)).expanduser()
    if not out_dir.is_absolute():
        out_dir = root / out_dir
    return run_wizard(root=root, out_dir=out_dir, allow_network_test=bool(args.network_test))

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
