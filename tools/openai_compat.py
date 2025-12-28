#!/usr/bin/env python3
"""tools/openai_compat.py — stdlib runtime config loader for AI models.

SDDE OS supports three AI modes:

- AI_MODE=hosted  : hosted provider (BYOK: bring your own key)
- AI_MODE=local   : OpenAI-compatible endpoint on your machine
- AI_MODE=offline : no network calls

This module is intentionally small and dependency-free. It provides helpers to
resolve the active AI runtime *without printing secrets*.

Key sources (highest precedence first):
1) process environment variables
2) .sdde/secrets.json (local-only, recommended for beginners)
3) .env (optional local dev convenience)

Nothing in this module writes secrets to reports or stdout.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

AI_CONTRACT = Path("contracts/ai.connection.json")
SECRETS_FILE = Path(".sdde/secrets.json")
DOTENV_FILE = Path(".env")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _parse_dotenv(path: Path) -> Dict[str, str]:
    """Parse a simple .env file (KEY=VALUE). No shell expansion."""
    out: Dict[str, str] = {}
    if not path.exists():
        return out

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip()
        if not key:
            continue

        # Strip optional quotes
        if (val.startswith("\"") and val.endswith("\"")) or (val.startswith("'") and val.endswith("'")):
            val = val[1:-1]

        out[key] = val
    return out


def _key_name_for_provider(provider: str) -> Optional[str]:
    p = (provider or "").strip().lower()
    if p in ("openai", "openai_compatible", "azure_openai"):
        return "OPENAI_API_KEY"
    if p == "anthropic":
        return "ANTHROPIC_API_KEY"
    if p == "google":
        return "GOOGLE_API_KEY"
    if p in ("none", ""):
        return None
    # Fallback: many OpenAI-compatible services still use OPENAI_API_KEY
    return "OPENAI_API_KEY"


def fingerprint(secret: str) -> str:
    """Stable SHA-256 fingerprint for redacted reporting."""
    h = hashlib.sha256(secret.encode("utf-8")).hexdigest()
    return h[:12]


def _normalize_base_url(url: str) -> str:
    u = url.strip()
    u = re.sub(r"\s+", "", u)
    # Avoid trailing slashes for consistent joins
    return u[:-1] if u.endswith("/") else u


def _read_contract(root: Path) -> Dict[str, Any]:
    path = root / AI_CONTRACT
    if not path.exists():
        return {}
    try:
        obj = _read_json(path)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _read_secrets(root: Path) -> Dict[str, str]:
    path = root / SECRETS_FILE
    if not path.exists():
        return {}
    try:
        obj = _read_json(path)
        if not isinstance(obj, dict):
            return {}
        secrets = obj.get("secrets")
        if not isinstance(secrets, dict):
            return {}
        out: Dict[str, str] = {}
        for k, v in secrets.items():
            if isinstance(k, str) and isinstance(v, str):
                out[k] = v
        return out
    except Exception:
        return {}


@dataclass(frozen=True)
class RuntimeConfig:
    ai_mode: str
    provider: str
    base_url: Optional[str]
    key_name: Optional[str]
    has_key: bool
    key_fingerprint: Optional[str]


def resolve_ai_mode(root: Path = Path(".")) -> str:
    env_mode = str(os.environ.get("AI_MODE", "")).strip().lower()
    if env_mode in {"hosted", "local", "offline"}:
        return env_mode

    contract = _read_contract(root)
    c_mode = str(contract.get("mode", "")).strip().lower()
    if c_mode in {"hosted", "local", "offline"}:
        return c_mode

    return "hosted"


def resolve_provider(root: Path = Path("."), ai_mode: Optional[str] = None) -> str:
    mode = (ai_mode or resolve_ai_mode(root)).strip().lower()
    contract = _read_contract(root)
    provider = str(contract.get("provider") or "").strip().lower()
    if provider:
        return provider
    if mode == "local":
        return "openai_compatible"
    if mode == "offline":
        return "none"
    return "openai"


def resolve_base_url(root: Path = Path("."), provider: Optional[str] = None) -> Optional[str]:
    contract = _read_contract(root)
    base = contract.get("base_url")
    if isinstance(base, str) and base.strip():
        return _normalize_base_url(base)

    # Optional env override
    env_base = os.environ.get("OPENAI_BASE_URL") or os.environ.get("OPENAI_API_BASE") or os.environ.get("OPENAI_BASE")
    if isinstance(env_base, str) and env_base.strip():
        return _normalize_base_url(env_base)

    p = (provider or resolve_provider(root)).strip().lower()
    if p == "openai":
        return "https://api.openai.com/v1"
    return None


def resolve_api_key(root: Path = Path("."), provider: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    """Return (api_key, key_name) for the chosen provider."""
    p = (provider or resolve_provider(root)).strip().lower()
    key_name = _key_name_for_provider(p)
    if not key_name:
        return None, None

    env_val = str(os.environ.get(key_name, "")).strip()
    if env_val:
        return env_val, key_name

    secrets = _read_secrets(root)
    sec = str(secrets.get(key_name, "")).strip()
    if sec:
        return sec, key_name

    dotenv = _parse_dotenv(root / DOTENV_FILE)
    dv = str(dotenv.get(key_name, "")).strip()
    if dv:
        return dv, key_name

    return None, key_name


def get_runtime_config(root: Path = Path(".")) -> Dict[str, Any]:
    """Return a redacted runtime config dict (no secrets)."""
    root = Path(root).resolve()
    ai_mode = resolve_ai_mode(root)
    provider = resolve_provider(root, ai_mode=ai_mode)
    base_url = resolve_base_url(root, provider=provider)
    api_key, key_name = resolve_api_key(root, provider=provider)

    fp = fingerprint(api_key) if api_key else None
    return {
        "schema": "sdde.ai_runtime_config.v1",
        "root": str(root),
        "ai_mode": ai_mode,
        "provider": provider,
        "base_url": base_url,
        "key_name": key_name,
        "has_key": bool(api_key),
        "key_fingerprint": fp,
    }


def network_test_openai_compatible(base_url: str, api_key: str, timeout_sec: int = 8) -> Tuple[bool, str]:
    """Minimal GET /models test for OpenAI-compatible endpoints."""
    url = _normalize_base_url(base_url) + "/models"
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            if 200 <= int(resp.status) < 300:
                return True, f"ok ({resp.status})"
            return False, f"http {resp.status}"
    except urllib.error.HTTPError as e:
        return False, f"http {e.code}"
    except Exception as e:
        return False, f"error: {e}"
