# Official Antigravity SDK Deep Audit

## Package: `google-antigravity` (v0.1.12)

### 1. Architecture Overview

`google-antigravity` is the official Python SDK for building autonomous AI engineering agents. It embeds the official Antigravity core agent harness (`localharness.exe`) written in Go/C++ and communicates locally via protobuf protocols (`localharness_pb2`).

```text
Orchestrator (Python)
       │
       ▼
google.antigravity.Agent
       │
       ▼
LocalConnectionStrategy (Protobuf / IPC)
       │
       ▼
localharness.exe (Official Agent Harness)
       │
       ├── Builtin Tools (File, Terminal, Search)
       ├── Wire-Level Policy Engine
       └── Workspace Boundary Sandbox
```

---

### 2. Core Python SDK Interfaces

#### `Agent` & `AgentConfig`
- `Agent(config: AgentConfig)`: Async context manager (`async with Agent(config) as agent:`).
- `agent.chat(prompt)`: Sends prompt, runs agent loop autonomously, returns `ChatResponse`.
- `agent.conversation`: Direct access to underlying `Conversation` instance.
- `agent.conversation_id`: Unique session identifier for state persistence and resume.

#### `Conversation` Lifecycle & Streaming
- `conversation.send(prompt)`: Dispatches prompt asynchronously.
- `conversation.receive_chunks()`: Async token/text streaming generator.
- `conversation.receive_steps()`: Real-time event stream emitting tool calls, tool results, thoughts, and model decisions.
- `conversation.cancel()`: Graceful interruption of in-flight execution turns.
- `conversation.total_usage` & `trajectory_usages`: Fine-grained token usage metrics.

#### Configuration Variants
1. **`LocalAgentConfig`**: Connects via Gemini API Endpoint (`api_key`), Vertex AI (`project`, `location`), or custom endpoints.
2. **`LocalOpenAIAgentConfig`**: Connects to any OpenAI-compatible local or remote endpoint (`base_url`, `model`), while preserving full Antigravity tool and policy harness.
3. **`LiteRTAgentConfig`**: Runs on-device models via LiteRT backend.

---

### 3. Built-in Tool Matrix

The SDK provides direct access to the standard Antigravity engineering toolset:
- `BuiltinTools.RUN_COMMAND` (Terminal command execution)
- `BuiltinTools.CREATE_FILE` / `BuiltinTools.EDIT_FILE` / `BuiltinTools.VIEW_FILE` / `BuiltinTools.FIND_FILE`
- `BuiltinTools.LIST_DIR` / `BuiltinTools.SEARCH_DIR`
- `BuiltinTools.SEARCH_WEB` / `BuiltinTools.READ_URL_CONTENT`
- `BuiltinTools.START_SUBAGENT`
- `BuiltinTools.FINISH` / `BuiltinTools.ASK_QUESTION`

---

### 4. Policy Engine & Security Controls

`google.antigravity.hooks.policy` enables declarative, fail-closed policy enforcement at the protobuf harness layer:
- `Policy(tool, decision, when, name)`
- `Decision.DENY`: Wire-level block without model roundtrip.
- `Decision.APPROVE`: Autonomous execution without human prompt.
- `Decision.ASK_USER`: Escalation hook for interactive review.
- Custom predicate callbacks `when=Callable[[ToolContext], bool]` for fine-grained argument inspection (e.g. blocking destructive shell commands, secrets access, or external network calls).
