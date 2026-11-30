import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Load .env
env_path = Path(".env")
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip().strip("\"'")

from src.runtime.adapter import AntigravitySDKAdapter

async def test_health():
    adapter = AntigravitySDKAdapter()
    health = await adapter.check_health()
    print("Provider Health:", health.is_available, health.reason)

if __name__ == "__main__":
    asyncio.run(test_health())
