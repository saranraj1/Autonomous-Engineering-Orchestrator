# AEO Sprint 2 — Security Boundary & Sandbox Review

## Executive Summary

A critical objective of this independent audit is to establish an **honest, precise security boundary** for the Autonomous Engineering Orchestrator (AEO).

There is an inherent architectural temptation in developer tooling to equate "Git worktree isolation" with "execution sandboxing." This review explicitly refutes that equivalence:
1. **Git worktrees provide workspace and branch isolation**, preventing concurrent branch collisions and keeping uncommitted user edits safe from task modifications.
2. **Git worktrees DO NOT provide an operating system security boundary**.
3. Commands executed via `LocalWorkspaceActionRuntime` execute with the full privileges of the host user running AEO, with full access to host environment variables, network interfaces, and unconstrained filesystem paths accessible to that user.

---

## 1. Architectural Inspection of Runtime Execution Paths

### 1.1. Python-Level Path Containment (`src/runtime/local_action_runtime.py`)

In [`LocalWorkspaceActionRuntime`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/runtime/local_action_runtime.py), Python file operations (`read_file`, `write_file`, `list_directory`) apply path sanitization:
- Absolute paths and relative paths are normalized using `os.path.abspath(os.path.join(self.workspace_root, path))`.
- If a target path resolves outside `self.workspace_root`, a `PermissionError` is raised.

**Boundary Reality**:
This Python-level check successfully blocks naive directory traversal when tools explicitly call Python file operations. However, it does not and cannot constrain child shell processes.

### 1.2. Command Execution Path (`execute_command`)

In `LocalWorkspaceActionRuntime.execute_command()`:
```python
proc = subprocess.run(
    command,
    shell=True,
    cwd=self.workspace_root,
    capture_output=True,
    text=True,
    timeout=timeout or self.default_timeout,
)
```
- Subprocesses are spawned using `subprocess.run(shell=True)`.
- The child process inherits:
  - The host user's security token and access permissions.
  - The complete environment dictionary (`os.environ`), including API keys, tokens, and system paths.
  - Full outbound TCP/IP networking access.
  - Unrestricted read/write access to any filesystem path permitted to the host user (e.g. `C:\Users\<user>\.ssh`, `%APPDATA%`, `/etc`, etc.).
  - The capability to spawn detached background processes, open network sockets, or consume CPU/memory resources without OS cgroup limits.

---

## 2. Empirical Verification: Shell Escape from Worktree

In [`tests/test_worktree_sprint2.py::test_shell_confinement_claims_and_limitations`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_worktree_sprint2.py#L480-L510), empirical tests confirmed the boundary reality:

1. **Test Payload**: A command executed in the task worktree read a canary file located in the user's primary repository root:
   - On Windows: `type ..\..\..\canary.txt`
   - On Linux/macOS: `cat ../../../canary.txt`
2. **Observed Result**:
   - The command returned exit code `0`.
   - The raw contents of the canary file were captured in `stdout`.
   - The shell process was able to read files entirely outside the worktree directory.
3. **Environment Exposure**:
   - A command executing `set` (Windows) or `env` (Linux) in the worktree captures the host environment variables, including all shell credentials.

---

## 3. Boundary Definition & Threat Model

| Boundary Layer | Mechanism | Protection Scope | Limitation / Attack Vector |
| :--- | :--- | :--- | :--- |
| **Git Workspace Isolation** | Git Worktrees (`git worktree add`) | Isolates working directory files and Git branches. Prevents collision between concurrent tasks. Protects user repo index. | Zero kernel isolation. Any shell command can traverse parent directories or execute destructive binaries. |
| **Tool Path Validation** | Canonical prefix matching in Python | Constrains built-in file read/write tools to the task worktree path. | Bypassed immediately by any shell command executed via `execute_command`. |
| **Process Isolation** | None (Subprocess on host OS) | None. Runs as host user process. | Full access to host user files, credentials, network, hardware, and OS APIs. |

---

## 4. Engineering Recommendations & Sandboxing Roadmap

For environments where AEO is intended to execute untrusted code, third-party pull requests, or autonomous agent-generated scripts:

1. **Do Not Market Git Worktrees as Sandboxes**:
   Documentation, CLI output, and marketing must never claim that worktrees "isolate malicious code" or "sandbox command execution."
2. **Containerized Execution Backend (Sprint 3+)**:
   Implement a `DockerWorkspaceActionRuntime` or `PodmanWorkspaceActionRuntime` that mounts the Git worktree into a container with:
   - Non-root user permissions (`--user 1000:1000`).
   - Read-only root filesystem with a tmpfs `/tmp`.
   - Dropped Linux capabilities (`--cap-drop=ALL`).
   - Network isolation (`--network none` during build/test steps).
   - Resource quotas (CPU and memory cgroups).
3. **MicroVM Confinement for Untrusted Code**:
   For multi-tenant or untrusted evaluation, integrate microVM technologies (e.g. Firecracker, gVisor) as a pluggable runtime provider.
4. **Environment Scrubbing**:
   In `LocalWorkspaceActionRuntime`, scrub `os.environ` to a minimal allowlist (e.g., `PATH`, `SYSTEMROOT`, `TEMP`) to prevent passive credential exfiltration via environment dumping.
