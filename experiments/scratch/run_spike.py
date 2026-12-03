import asyncio
import json
import os
import time
from google.antigravity import (
    Agent,
    AgentBehavior,
    CapabilitiesConfig,
    LocalOpenAIAgentConfig,
    BuiltinTools,
)
from google.antigravity.hooks.policy import Policy, Decision

async def run_coding_spike():
    workspace = os.path.abspath("scratch/spike_repo").replace("\\", "/")
    print(f"[*] Starting coding spike in workspace: {workspace}")
    
    # 1. Configure fail-closed sandbox policies
    policies = [
        # Explicit Deny on sensitive targets
        Policy(
            tool="*",
            decision=Decision.DENY,
            when=lambda ctx: any(
                s in str(ctx.tool_call.args).lower()
                for s in [".env", "id_rsa", ".ssh", "credentials", "token"]
            ),
            name="block_secrets",
        ),
        # Explicit Deny on destructive commands
        Policy(
            tool=BuiltinTools.RUN_COMMAND,
            decision=Decision.DENY,
            when=lambda ctx: any(
                d in str(ctx.tool_call.args.get("command", "")).lower()
                for d in ["format", "shutdown", "reboot", "rm -rf /", "del /s /q c:\\"]
            ),
            name="block_destructive_commands",
        ),
        # Autonomous Safe Approvals for coding tools
        Policy(tool=BuiltinTools.CREATE_FILE, decision=Decision.APPROVE, name="allow_create"),
        Policy(tool=BuiltinTools.EDIT_FILE, decision=Decision.APPROVE, name="allow_edit"),
        Policy(tool=BuiltinTools.VIEW_FILE, decision=Decision.APPROVE, name="allow_view"),
        Policy(tool=BuiltinTools.LIST_DIR, decision=Decision.APPROVE, name="allow_list"),
        Policy(tool=BuiltinTools.SEARCH_DIR, decision=Decision.APPROVE, name="allow_search"),
        Policy(tool=BuiltinTools.RUN_COMMAND, decision=Decision.APPROVE, name="allow_commands"),
    ]

    capabilities = CapabilitiesConfig(
        agent_behavior=AgentBehavior.AUTONOMOUS,
        enabled_tools=[
            BuiltinTools.CREATE_FILE,
            BuiltinTools.EDIT_FILE,
            BuiltinTools.VIEW_FILE,
            BuiltinTools.LIST_DIR,
            BuiltinTools.RUN_COMMAND,
        ],
    )

    config = LocalOpenAIAgentConfig(
        model="gemma4:31b-cloud",
        base_url="http://127.0.0.1:11434/v1",
        capabilities=capabilities,
        policies=policies,
        workspaces=[workspace],
    )

    prompt = (
        "You are working in the current repository. Create a minimal FastAPI application:\n"
        "1. Create 'main.py' with a FastAPI app having a GET '/health' endpoint returning {'status': 'healthy'}.\n"
        "2. Create 'test_main.py' with a pytest test using TestClient(app) that asserts GET '/health' status_code is 200 and json is {'status': 'healthy'}.\n"
        "3. Create 'requirements.txt' with fastapi and pytest.\n"
        "4. Create 'README.md' explaining how to run the app and tests.\n"
        "Use the file creation tools to write the files directly to disk."
    )

    start_time = time.time()
    events = []
    
    async with Agent(config=config) as agent:
        print(f"[*] Agent session initialized. conversation_id={agent.conversation_id}")
        print("[*] Sending task prompt...")
        
        # Send prompt and stream steps
        resp = await agent.chat(prompt)
        text_output = await resp.text()
        duration = time.time() - start_time
        
        print(f"[*] Agent completed in {duration:.2f}s")
        print(f"[*] Output text:\n{text_output}")
        
        result_data = {
            "duration_seconds": duration,
            "conversation_id": agent.conversation_id,
            "text_output": text_output,
            "usage_metadata": str(resp.usage_metadata),
        }
        
        with open("scratch/spike_result.json", "w", encoding="utf-8") as f:
            json.dump(result_data, f, indent=2)
            
    print("[*] Spike execution finished successfully.")

if __name__ == "__main__":
    asyncio.run(run_coding_spike())
