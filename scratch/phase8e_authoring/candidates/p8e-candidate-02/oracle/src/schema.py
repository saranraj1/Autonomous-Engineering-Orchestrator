"""Config schema definition and legacy key migration."""
LEGACY_MAPPINGS = {
    "db_host": ("database", "host"),
    "db_port": ("database", "port"),
    "http_port": ("server", "port"),
}

def migrate_legacy_keys(raw: dict) -> dict:
    migrated = dict(raw)
    for old_key, (section, new_key) in LEGACY_MAPPINGS.items():
        if old_key in migrated:
            val = migrated.pop(old_key)
            if section not in migrated or not isinstance(migrated[section], dict):
                migrated[section] = {}
            migrated[section][new_key] = val
    return migrated

def validate_schema(cfg: dict) -> dict:
    if "database" not in cfg or "host" not in cfg["database"]:
        raise ValueError("Missing required config: database.host")
    if "server" not in cfg or "port" not in cfg["server"]:
        raise ValueError("Missing required config: server.port")
    if not isinstance(cfg["server"]["port"], int):
        raise TypeError("server.port must be an integer")
    return cfg
