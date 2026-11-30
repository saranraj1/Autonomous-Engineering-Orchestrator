"""Hierarchical configuration loader without legacy key migration."""
from src.schema import validate_schema

def deep_merge(base: dict, overlay: dict) -> dict:
    res = dict(base)
    for k, v in overlay.items():
        if k in res and isinstance(res[k], dict) and isinstance(v, dict):
            res[k] = deep_merge(res[k], v)
        else:
            res[k] = v
    return res

def load_hierarchical_config(default_cfg: dict, user_cfg: dict, env_cfg: dict) -> dict:
    # Bug: does not call migrate_legacy_keys on configs before merging
    merged = deep_merge(default_cfg, user_cfg)
    merged = deep_merge(merged, env_cfg)
    return validate_schema(merged)
