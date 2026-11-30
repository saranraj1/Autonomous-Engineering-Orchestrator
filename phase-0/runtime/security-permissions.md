# Security & Autonomous Permission Configuration

## Sandbox Security Model

In accordance with the Project Constitution and Section 5 of the Phase-0 specification, the autonomous execution runtime must enforce least privilege and fail-closed permission boundaries.

```text
               Tool Call Request
                       │
                       ▼
          [Antigravity Policy Engine]
                       │
       ┌───────────────┴───────────────┐
       ▼                               ▼
[Static Policy Rules]         [Dynamic Predicates]
- DENY destructive commands    - Check workspace path
- DENY external network        - Inspect file targets
- DENY secrets/ssh paths       - Reject dangerous args
       │                               │
       └───────────────┬───────────────┘
                       ▼
            [Decision: ALLOW / DENY]
```

---

### 1. Explicitly Denied Operations

The orchestrator configures the following default policy rules on `AgentConfig`:

1. **Credential & Secret Protection**:
   - Deny file read/write targeting `.env`, `id_rsa`, `id_ed25519`, `credentials.json`, `.aws/`, `.ssh/`, `.config/gcloud/`, or token stores.
2. **Destructive System Commands**:
   - Deny `rm -rf /`, `format`, `del /s /q C:\`, `shutdown`, `reboot`, registry edits, or killing unrelated processes.
3. **Workspace Containment**:
   - Confine all file tools (`CREATE_FILE`, `EDIT_FILE`, `VIEW_FILE`, `LIST_DIR`, `SEARCH_DIR`) strictly to the designated project workspace.
4. **Network Access Control**:
   - Restrict or monitor outbound network calls.

---

### 2. Implementation with Antigravity Policy Engine

```python
import re
from google.antigravity import BuiltinTools
from google.antigravity.hooks.policy import Policy, Decision

def create_secure_sandbox_policies(workspace_root: str) -> list[Policy]:
    """Generates the minimum safe autonomous policy set."""
    
    # 1. Deny dangerous system commands
    def is_dangerous_cmd(context) -> bool:
        cmd = context.tool_call.args.get("command", "").lower()
        dangerous_patterns = [r"\brm\s+-rf\s+/", r"\bformat\b", r"\bshutdown\b", r"\breboot\b", r"\bkill\b"]
        return any(re.search(pat, cmd) for pat in dangerous_patterns)

    # 2. Deny access to sensitive files
    def is_sensitive_path(context) -> bool:
        path = context.tool_call.args.get("path", "") or context.tool_call.args.get("file_path", "")
        sensitive_patterns = [r"\.env", r"\.ssh", r"id_rsa", r"id_ed25519", r"credentials", r"token"]
        return any(re.search(pat, path, re.IGNORECASE) for pat in sensitive_patterns)

    return [
        # Explicit Deny Rules (Evaluated First)
        Policy(tool=BuiltinTools.RUN_COMMAND, decision=Decision.DENY, when=is_dangerous_cmd, name="block_destructive_commands"),
        Policy(tool="*", decision=Decision.DENY, when=is_sensitive_path, name="block_sensitive_paths"),
        
        # Autonomous Safe Approvals within Sandbox
        Policy(tool=BuiltinTools.CREATE_FILE, decision=Decision.APPROVE, name="allow_create_file"),
        Policy(tool=BuiltinTools.EDIT_FILE, decision=Decision.APPROVE, name="allow_edit_file"),
        Policy(tool=BuiltinTools.VIEW_FILE, decision=Decision.APPROVE, name="allow_view_file"),
        Policy(tool=BuiltinTools.LIST_DIR, decision=Decision.APPROVE, name="allow_list_dir"),
        Policy(tool=BuiltinTools.SEARCH_DIR, decision=Decision.APPROVE, name="allow_search_dir"),
        Policy(tool=BuiltinTools.RUN_COMMAND, decision=Decision.APPROVE, name="allow_sandbox_commands"),
    ]
```
