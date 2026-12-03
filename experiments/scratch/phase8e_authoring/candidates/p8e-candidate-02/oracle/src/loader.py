"""Hierarchical configuration loader with legacy key migration."""
from src.schema import migrate_legacy_keys, validate_schema

def deep_merge(base: dict, overlay: dict) -> dict:
    res = dict(base)
    for k, v in overlay.items():
        if k in res and isinstance(res[k], dict) and isinstance(v, dict):
            res[k] = deep_merge(res[k], v)
        else:
            res[k] = v
    return res

def load_hierarchical_config(default_cfg: dict, user_cfg: dict, env_cfg: dict) -> dict:
    m_default = migrate_legacy_keys(default_cfg)
    m_user = migrate_legacy_keys(user_cfg)
    m_env = migrate_legacy_keys(env_cfg)
    merged = deep_merge(m_default, m_user)
    merged = deep_merge(merged, m_env)
    return validate_schema(merged)
