import asyncio
import os
import sys
import tempfile
from pathlib import Path

# Enforce protobuf version check bypass on Windows
os.environ["TEMPORARILY_DISABLE_PROTOBUF_VERSION_CHECK"] = "true"

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Load .env if present
env_path = Path(".env")
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip().strip("\"'")

from src.runtime.adapter import AntigravitySDKAdapter
from src.runtime.events import UsageUpdated

async def run_single_minimal_probe():
    request_counter = 0
    adapter = AntigravitySDKAdapter()
    
    provider_name = "google.antigravity"
    model_name = adapter.config.model
    endpoint_url = adapter.config.base_url
    
    print(f"[PREFLIGHT CONFIG] Provider: {provider_name}")
    print(f"[PREFLIGHT CONFIG] Model: {model_name}")
    print(f"[PREFLIGHT CONFIG] Endpoint: {endpoint_url}")
    
    # Strictly isolated temporary workspace to prevent any repository contamination
    with tempfile.TemporaryDirectory(prefix="preflight_probe_") as isolated_ws:
        print(f"[PREFLIGHT WS] Isolated temporary workspace: {isolated_ws}")
        print("[PREFLIGHT ACTION] Dispatching single minimal inference probe...")
        
        request_counter += 1
        dispatched = True
        
        try:
            res = await adapter.execute_task(
                prompt="Respond with the single word 'PONG'.",
                workspace_path=isolated_ws,
                timeout_seconds=60.0,
            )
            completed = (res.status.value == "COMPLETED")
            error_msg = res.error_message
            text_out = res.text_output.strip() if res.text_output else ""
            
            # Extract usage metadata from events if present
            prompt_tok = res.prompt_tokens
            cand_tok = res.candidates_tokens
            total_tok = res.total_tokens
            for ev in res.events:
                if isinstance(ev, UsageUpdated):
                    prompt_tok = ev.prompt_tokens
                    cand_tok = ev.candidates_tokens
                    total_tok = ev.total_tokens
            
            print(f"[PREFLIGHT RESULT] Dispatched: {dispatched}")
            print(f"[PREFLIGHT RESULT] Request Count: {request_counter}")
            print(f"[PREFLIGHT RESULT] Status: {res.status.value}")
            print(f"[PREFLIGHT RESULT] Completed: {completed}")
            print(f"[PREFLIGHT RESULT] Duration: {res.duration_seconds:.2f}s")
            print(f"[PREFLIGHT RESULT] Output Text: {text_out!r}")
            print(f"[PREFLIGHT RESULT] Error: {error_msg!r}")
            print(f"[PREFLIGHT USAGE] Prompt Tokens: {prompt_tok}")
            print(f"[PREFLIGHT USAGE] Candidates Tokens: {cand_tok}")
            print(f"[PREFLIGHT USAGE] Total Tokens: {total_tok}")
            
        except Exception as exc:
            print(f"[PREFLIGHT RESULT] Dispatched: {dispatched}")
            print(f"[PREFLIGHT RESULT] Request Count: {request_counter}")
            print(f"[PREFLIGHT RESULT] Exception: {type(exc).__name__}: {exc}")
            raise

if __name__ == "__main__":
    asyncio.run(run_single_minimal_probe())

