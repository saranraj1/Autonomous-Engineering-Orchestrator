"""Safe .env & models.json inspection and write-only secret rotation store."""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any

from src.runtime.custom_models import GLOBAL_MODEL_REGISTRY, ModelEndpointConfig
from src.ui_server.schemas import EnvUpdateEntry, ModelEndpointUpdate


ENV_SCHEMA: list[dict[str, Any]] = [
    {"key": "AEO_RUNTIME", "group": "Runtime & Storage", "secret": False, "multi": False, "default": "auto", "description": "Primary execution runtime mode (auto, agy-cli, gemini-cli, ollama, sdk, gemini, dahl, custom, local)."},
    {"key": "ANTIGRAVITY_CLI_PATH", "group": "CLI Subscriptions", "secret": False, "multi": False, "default": "", "description": "Optional path to Antigravity CLI executable (agy.exe / agy)."},
    {"key": "AGY_MODEL", "group": "CLI Subscriptions", "secret": False, "multi": False, "default": "", "description": "Optional model override for agy-cli subscription (e.g. gemini-3.8-flash-low, gemini-4-hydrogen-high)."},
    {"key": "GEMINI_CLI_PATH", "group": "CLI Subscriptions", "secret": False, "multi": False, "default": "", "description": "Optional path to Gemini CLI executable (gemini.cmd / gemini.exe)."},
    {"key": "GEMINI_CLI_MODEL", "group": "CLI Subscriptions", "secret": False, "multi": False, "default": "", "description": "Optional model override for gemini-cli."},
    {"key": "AEO_DB_PATH", "group": "Runtime & Storage", "secret": False, "multi": False, "default": "orchestrator.db", "description": "Local SQLite database path when AEO_DATABASE_URL is unset."},
    {"key": "AEO_DATABASE_URL", "group": "Runtime & Storage", "secret": True, "multi": False, "default": "", "description": "Optional PostgreSQL connection URI (password always masked on read)."},
    {"key": "AEO_INTEGRATION_POLICY", "group": "Runtime & Storage", "secret": False, "multi": False, "default": "MANUAL_REVIEW", "description": "Default merge policy (MANUAL_REVIEW or DIRECT_MERGE)."},
    {"key": "AEO_INT5_RECOVERY_ENABLED", "group": "Runtime & Storage", "secret": False, "multi": False, "default": "true", "description": "Enable INT-5 bounded diagnostic auto-repair loops."},
    {"key": "GEMINI_MODEL", "group": "Google Gemini Pool", "secret": False, "multi": False, "default": "gemini-3.1-pro-preview", "description": "Default Gemini model identifier."},
    {"key": "GEMINI_API_KEY", "group": "Google Gemini Pool", "secret": True, "multi": False, "default": "", "description": "Primary single Gemini API key."},
    {"key": "GEMINI_API_KEYS", "group": "Google Gemini Pool", "secret": True, "multi": True, "default": "", "description": "Comma-separated Gemini key pool for round-robin rotation."},
    {"key": "DAHL_MODEL", "group": "Dahl Inference", "secret": False, "multi": False, "default": "deepseek-ai/DeepSeek-V4-Flash-0731", "description": "Dahl model identifier."},
    {"key": "DAHL_BASE_URL", "group": "Dahl Inference", "secret": False, "multi": False, "default": "https://api.dahl.ai/v1", "description": "OpenAI-compatible inference base URL for Dahl."},
    {"key": "DAHL_API_KEY", "group": "Dahl Inference", "secret": True, "multi": False, "default": "", "description": "Primary Dahl API key."},
    {"key": "DAHL_API_KEYS", "group": "Dahl Inference", "secret": True, "multi": True, "default": "", "description": "Comma-separated Dahl key pool."},
    {"key": "CUSTOM_MODEL_NAME", "group": "Custom Endpoints", "secret": False, "multi": False, "default": "", "description": "Default custom model name alias."},
    {"key": "CUSTOM_MODEL_BASE_URL", "group": "Custom Endpoints", "secret": False, "multi": False, "default": "", "description": "Custom OpenAI-compatible base URL."},
    {"key": "CUSTOM_MODEL_PROVIDER", "group": "Custom Endpoints", "secret": False, "multi": False, "default": "openai_compatible", "description": "Provider protocol identifier."},
    {"key": "CUSTOM_MODEL_API_KEYS", "group": "Custom Endpoints", "secret": True, "multi": True, "default": "", "description": "Comma-separated custom endpoint API keys."},
    {"key": "AEO_MODELS_CONFIG", "group": "Custom Endpoints", "secret": False, "multi": False, "default": "models.json", "description": "Path to JSON endpoint registry configuration."},
    {"key": "ANTHROPIC_BASE_URL", "group": "Anthropic / Other", "secret": False, "multi": False, "default": "", "description": "Optional Anthropic API base URL."},
    {"key": "ANTHROPIC_API_KEY", "group": "Anthropic / Other", "secret": True, "multi": False, "default": "", "description": "Optional Anthropic API key."},
    {"key": "AEO_DISTRIBUTED_ENABLED", "group": "Cluster & Team Governance", "secret": False, "multi": False, "default": "false", "description": "Enable resource-gated distributed mTLS worker dispatch."},
    {"key": "AEO_TEAM_AUTH_ENABLED", "group": "Cluster & Team Governance", "secret": False, "multi": False, "default": "false", "description": "Require GitHub OAuth or API Bearer tokens and enforce RBAC."},
    {"key": "AEO_GITHUB_CLIENT_ID", "group": "Cluster & Team Governance", "secret": False, "multi": False, "default": "", "description": "GitHub OAuth App Client ID for Team SSO."},
    {"key": "AEO_GITHUB_CLIENT_SECRET", "group": "Cluster & Team Governance", "secret": True, "multi": False, "default": "", "description": "GitHub OAuth App Client Secret for Team SSO."},
    {"key": "AEO_GITHUB_WEBHOOK_SECRET", "group": "Cluster & Team Governance", "secret": True, "multi": False, "default": "", "description": "HMAC-SHA256 secret verifying /api/webhooks/github."},
    {"key": "AEO_STRIPE_WEBHOOK_SECRET", "group": "Cluster & Team Governance", "secret": True, "multi": False, "default": "", "description": "HMAC-SHA256 secret verifying /api/webhooks/stripe."},
]

ALLOWED_ENV_KEYS = {item["key"] for item in ENV_SCHEMA}
SECRET_ENV_KEYS = {item["key"] for item in ENV_SCHEMA if item["secret"]}
MULTI_ENV_KEYS = {item["key"] for item in ENV_SCHEMA if item["multi"]}


def mask_secret_token(raw: str) -> str:
    """Returns a non-reversible masked preview (e.g. 'g......9f2a')."""
    token = raw.strip()
    if not token:
        return ""
    if "://" in token and "@" in token:
        # Mask credentials embedded in URIs (e.g. postgresql://user:***@host/db)
        scheme_rest = token.split("://", 1)
        creds_host = scheme_rest[1].split("@", 1)
        if ":" in creds_host[0]:
            user = creds_host[0].split(":", 1)[0]
            return f"{scheme_rest[0]}://{user}:***@{creds_host[1]}"
        return f"{scheme_rest[0]}://***@{creds_host[1]}"
    if len(token) <= 6:
        return "*" * len(token)
    if len(token) <= 10:
        return f"{token[0]}......{token[-2:]}"
    return f"{token[:3]}......{token[-4:]}"


def _parse_env_file(env_path: str) -> tuple[list[str], dict[str, str]]:
    if not os.path.exists(env_path):
        return ([], {})
    with open(env_path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    parsed: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and ((v[0] == v[-1] == '"') or (v[0] == v[-1] == "'")):
            v = v[1:-1]
        if k:
            parsed[k] = v
    return (lines, parsed)


def _reject_control_chars(label: str, val: str) -> str:
    if any(ch in val for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"Invalid control/newline character in .env {label}.")
    return val


def _format_env_value(val: str) -> str:
    _reject_control_chars("value", val)
    if any(ch in val for ch in (" ", "#", '"', "'", "\\")) or val == "":
        escaped = val.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return val


def _atomic_write_text(path: str, content: str) -> None:
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".aeo_tmp_", dir=parent, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def get_env_status(env_path: str = ".env") -> dict[str, Any]:
    """Returns categorized .env settings with all secrets strictly masked."""
    _, file_vals = _parse_env_file(env_path)
    entries: list[dict[str, Any]] = []

    for schema in ENV_SCHEMA:
        key = schema["key"]
        raw = file_vals.get(key)
        source = "dotenv" if key in file_vals else ("environ" if key in os.environ else "default")
        if raw is None:
            raw = os.environ.get(key, "")

        if schema["secret"]:
            if schema["multi"]:
                pool = [t.strip() for t in raw.split(",") if t.strip()]
                masked_items = [mask_secret_token(t) for t in pool]
                entries.append({
                    **schema,
                    "is_set": len(pool) > 0,
                    "source": source,
                    "value": None,
                    "masked_preview": ", ".join(masked_items) if masked_items else "",
                    "key_pool_masked": masked_items,
                    "key_count": len(pool),
                })
            else:
                entries.append({
                    **schema,
                    "is_set": bool(raw.strip()),
                    "source": source,
                    "value": None,
                    "masked_preview": mask_secret_token(raw) if raw.strip() else "",
                    "key_pool_masked": [mask_secret_token(raw)] if raw.strip() else [],
                    "key_count": 1 if raw.strip() else 0,
                })
        else:
            entries.append({
                **schema,
                "is_set": bool(raw.strip()),
                "source": source,
                "value": raw if raw.strip() else schema["default"],
                "masked_preview": "",
                "key_pool_masked": [],
                "key_count": 0,
            })

    models_cfg_path = file_vals.get("AEO_MODELS_CONFIG") or os.environ.get("AEO_MODELS_CONFIG") or "models.json"
    return {
        "env_path": os.path.abspath(env_path),
        "env_exists": os.path.exists(env_path),
        "models_config_path": os.path.abspath(models_cfg_path),
        "models_config_exists": os.path.exists(models_cfg_path),
        "entries": entries,
    }


def apply_env_updates(updates: list[EnvUpdateEntry], env_path: str = ".env") -> dict[str, Any]:
    """Atomically updates .env entries supporting write-only secret rotation and reload."""
    lines, existing = _parse_env_file(env_path)
    updated_keys: list[str] = []
    final_map: dict[str, str] = dict(existing)

    for entry in updates:
        key = _reject_control_chars("key", entry.key.strip())
        if key not in ALLOWED_ENV_KEYS:
            raise ValueError(f"Unsupported or disallowed .env key: '{key}'.")

        current_raw = final_map.get(key) or os.environ.get(key, "")

        if entry.clear:
            final_map.pop(key, None)
            os.environ.pop(key, None)
            updated_keys.append(key)
            continue

        if key in MULTI_ENV_KEYS:
            current_pool = [k.strip() for k in current_raw.split(",") if k.strip()]
            if entry.value is not None and entry.value.strip():
                # Direct full replacement when user types a new pool string
                new_pool = [k.strip() for k in entry.value.split(",") if k.strip()]
            else:
                # Incremental add/remove by masked index
                remove_set = set(entry.remove_masked_indices)
                new_pool = [k for idx, k in enumerate(current_pool) if idx not in remove_set]
                for add_k in entry.add_keys:
                    cleaned = _reject_control_chars("key pool entry", add_k.strip())
                    if cleaned and cleaned not in new_pool:
                        new_pool.append(cleaned)
                if not entry.add_keys and not entry.remove_masked_indices:
                    # No-op leave intact
                    continue
            new_val = _reject_control_chars("value", ",".join(new_pool))
        else:
            if entry.value is None:
                continue
            new_val = _reject_control_chars("value", entry.value.strip())
            if key in SECRET_ENV_KEYS and new_val == "":
                # Empty write on non-cleared secret means keep existing secret untouched
                continue

        if new_val:
            final_map[key] = new_val
            os.environ[key] = new_val
        else:
            final_map.pop(key, None)
            os.environ.pop(key, None)
        updated_keys.append(key)

    # Rebuild lines preserving comments and order, updating/removing keys cleanly
    new_lines: list[str] = []
    seen_keys: set[str] = set()
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue
        k = stripped.split("=", 1)[0].strip()
        if k in final_map:
            if k not in seen_keys:
                new_lines.append(f"{k}={_format_env_value(final_map[k])}")
                seen_keys.add(k)
        # If removed via clear=True, omit old line

    for k, v in final_map.items():
        if k not in seen_keys:
            new_lines.append(f"{k}={_format_env_value(v)}")

    content = "\n".join(new_lines) + ("\n" if new_lines else "")
    _atomic_write_text(env_path, content)

    # Reload model registry cleanly
    reload_registry()

    return {
        "updated_keys": updated_keys,
        "status": get_env_status(env_path),
    }


def reload_registry() -> None:
    """Clears and reloads GLOBAL_MODEL_REGISTRY from current environment & models.json."""
    with GLOBAL_MODEL_REGISTRY._lock:  # noqa: SLF001
        GLOBAL_MODEL_REGISTRY._endpoints.clear()  # noqa: SLF001
    GLOBAL_MODEL_REGISTRY.load_from_environment()


def get_models_config_path() -> str:
    return os.environ.get("AEO_MODELS_CONFIG") or "models.json"


def apply_models_config_updates(
    endpoints: list[ModelEndpointUpdate],
    remove_names: list[str],
) -> list[dict[str, Any]]:
    """Updates models.json preserving unedited API keys and reloads GLOBAL_MODEL_REGISTRY."""
    cfg_path = get_models_config_path()
    payload: dict[str, Any] = {"endpoints": {}}
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict) and isinstance(loaded.get("endpoints"), dict):
                payload = loaded
        except Exception:
            pass

    ep_map: dict[str, Any] = dict(payload.get("endpoints", {}))
    for rem in remove_names:
        ep_map.pop(rem, None)

    for upd in endpoints:
        prev = ep_map.get(upd.name, {})
        existing_keys: list[str] = list(prev.get("api_keys") or ([] if not prev.get("api_key") else [prev["api_key"]]))
        # Also pull from runtime registry if file didn't exist yet
        if not existing_keys:
            reg_ep = GLOBAL_MODEL_REGISTRY.get_endpoint(upd.name)
            if reg_ep:
                existing_keys = list(reg_ep.api_keys)

        if upd.clear_keys:
            final_keys: list[str] = []
        elif upd.replace_keys:
            final_keys = [k.strip() for k in upd.new_api_keys if k.strip()]
        elif upd.new_api_keys:
            final_keys = existing_keys + [k.strip() for k in upd.new_api_keys if k.strip() and k.strip() not in existing_keys]
        else:
            final_keys = existing_keys

        ep_map[upd.name] = {
            "name": upd.name,
            "provider": upd.provider,
            "model_id": upd.model_id,
            "base_url": upd.base_url,
            "api_keys": final_keys,
            "temperature": upd.temperature,
            "max_tokens": upd.max_tokens,
            "timeout_seconds": upd.timeout_seconds,
        }

    payload["endpoints"] = ep_map
    _atomic_write_text(cfg_path, json.dumps(payload, indent=2) + "\n")
    reload_registry()
    return serialize_registered_endpoints()


def serialize_registered_endpoints() -> list[dict[str, Any]]:
    """Serializes distinct registered model endpoints with API keys strictly masked."""
    endpoints = GLOBAL_MODEL_REGISTRY.list_endpoints()
    seen_targets: set[tuple[str, str, str | None]] = set()
    canonical_names: set[tuple[str, str, str | None]] = set()
    for ep in endpoints:
        if ep.name != ep.model_id:
            canonical_names.add((ep.provider, ep.model_id, ep.base_url))

    result: list[dict[str, Any]] = []
    for ep in endpoints:
        sig = (ep.provider, ep.model_id, ep.base_url)
        # Skip redundant model_id alias entries when a canonical provider entry exists
        if ep.name == ep.model_id and sig in canonical_names:
            continue
        if sig in seen_targets and ep.name == ep.model_id:
            continue
        seen_targets.add(sig)
        result.append({
            "name": ep.name,
            "provider": ep.provider,
            "model_id": ep.model_id,
            "base_url": ep.base_url,
            "key_count": ep.key_count(),
            "masked_keys": [mask_secret_token(k) for k in ep.api_keys],
            "temperature": ep.temperature,
            "max_tokens": ep.max_tokens,
            "timeout_seconds": ep.timeout_seconds,
        })
    return result
