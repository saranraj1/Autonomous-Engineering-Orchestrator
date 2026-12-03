# AEO Stage 0.6.18 — Network & Credential Security Specification

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** P0 Execution Trust Boundary — Network Policy & Credential Isolation  
**Operating Posture:** Option A Active; Option B Unprovisioned  

---

## 1. Network Containment Modes & Side-Effect Boundaries

### 1.1 Non-Reversibility Contract
> [!WARNING]
> **Fundamental Security Axiom:** Discarding a virtual disk overlay does **NOT** reverse external network side effects.

While local filesystem mutations, temporary files, package installations, and registry keys are cleanly rolled back when the QCOW2 overlay is deleted, network interactions cannot be revoked once transmitted:
- HTTP `POST` requests to third-party endpoints cannot be undone.
- External Git pushes (`git push`) permanently mutate remote repositories.
- Webhook notifications trigger non-revertible remote workflows.
- Exfiltrated credentials or intellectual property remain compromised.

Therefore, network isolation must be enforced proactively at the hypervisor boundary.

---

## 2. Three Network Containment Modes

```mermaid
flowchart TD
    subgraph Mode1 ["Mode 1: Network Disabled (DEFAULT)"]
        M1_QEMU["QEMU: -net none"]
        M1_Guest["Guest OS: No Network Interface (Loopback Only)"]
        M1_Effect["Zero Inbound / Zero Outbound"]
    end

    subgraph Mode2 ["Mode 2: Restricted Outbound (Host Proxy)"]
        M2_QEMU["QEMU: -netdev user,restrict=on"]
        M2_Guest["Guest OS: Internal Host Interface Only"]
        M2_Proxy["Host-Side Filtering Proxy<br/>(Allowlist: PyPI, npm, crates.io)"]
    end

    subgraph Mode3 ["Mode 3: General Outbound (Operator Override)"]
        M3_QEMU["QEMU: -netdev user,id=net0"]
        M3_Guest["Guest OS: Direct Outbound NAT"]
        M3_Gate["Operator Authorization + Audit Log"]
    end

    M1_QEMU --> M1_Guest --> M1_Effect
    M2_QEMU --> M2_Guest --> M2_Proxy
    M3_QEMU --> M3_Guest --> M3_Gate
```

### 2.1 Comparative Policy Matrix

| Mode | QEMU Network Configuration | Allowed Network Paths | Target Workload Types | Risk Level & Side-Effect Exposure |
| :--- | :--- | :--- | :--- | :--- |
| **Mode 1: Network Disabled (DEFAULT)** | `-net none` | **None** (Guest sees only local loopback `127.0.0.1`). | Pure computation, test execution with pre-cached dependencies, refactoring, code formatting, security analysis. | **ZERO EXTERNAL EXPOSURE:** Impossible to exfiltrate data or mutate external services. |
| **Mode 2: Restricted Outbound** | `-netdev user,id=net0,restrict=on -device virtio-net-pci,netdev=net0` | Strict host-brokered forward proxy on approved TCP ports (443 only) to explicitly allowlisted package domains (`pypi.org`, `registry.npmjs.org`, `crates.io`). Blocks all LAN, RFC 1918 IPs, and cloud metadata (`169.254.169.254`). | Dependency resolution, package installations, external documentation fetching. | **LOW / CONTROLLED:** Exfiltration bounded to approved package registries; no LAN or host service access. |
| **Mode 3: General Outbound** | `-netdev user,id=net0` | Standard user-mode NAT with general outbound internet access. Blocks host private addresses (`127.0.0.1`, `10.0.0.0/8`, `192.168.0.0/16`). | End-to-end integration tests requiring external third-party APIs. | **HIGH:** Requires explicit operator authorization, task risk acceptance, and full traffic packet capture. |

### 2.2 Default Policy & Controlled Exception Mechanism
1. **Default Enforcement:** All tasks run under **Mode 1 (Network Disabled)** by default.
2. **Exception Gate:** If an engineering task specifies dependency acquisition, the orchestrator evaluates whether dependencies can be pre-cached in the task input archive.
3. **Escalation to Mode 2:** Permitted only when pre-caching is impossible, strictly restricted to domain allowlists.
4. **Escalation to Mode 3:** Strictly requires explicit human operator confirmation.

---

## 3. Credential Isolation & Secret Protection

### 3.1 Host DPAPI & Secret Segregation
The guest virtual machine must never receive, store, or access host orchestrator secrets.

```mermaid
flowchart LR
    subgraph Host_TCB ["Host Trusted Computing Base"]
        DPAPI["Windows DPAPI<br/>(CryptProtectData)"]
        SSHKey["Host SSH Keys<br/>(~/.ssh/id_rsa)"]
        GitToken["GitHub/GitLab Tokens"]
        OrchKeys["AEO Signing Keys"]
    end

    subgraph Barrier ["Isolation Barrier"]
        Firewall["Zero Host Pass-Through<br/>Zero Env Var Inheritance<br/>Zero Shared Volume Mounts"]
    end

    subgraph Guest_Environment ["Untrusted Guest VM"]
        GuestEnv["Guest Process Environment"]
        TaskToken["Ephemeral Task Token<br/>(Scope: PyPI Proxy Only, TTL: 300s)"]
    end

    DPAPI -.->|BLOCKED| Firewall
    SSHKey -.->|BLOCKED| Firewall
    GitToken -.->|BLOCKED| Firewall
    OrchKeys -.->|BLOCKED| Firewall
    Firewall --> GuestEnv
    Host_TCB ==>|"Issues Narrow Scoped Token"| TaskToken --> GuestEnv
```

### 3.2 Concrete Credential Protections

1. **Zero Host Credential Mounting:** Host user directories (`C:\Users\tamil\.ssh`, `.aws`, `.config`, `.git-credentials`) are never mounted into the guest.
2. **Environment Variable Sanitization:** When launching QEMU or generating input archives, all host environment variables are strictly filtered. Any variable containing `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, `AUTH`, `PASS`, `CREDENTIAL`, or `SSH` is stripped.
3. **Command-Line Secret Elimination:** Secrets are never passed via QEMU command-line parameters (which are visible in host process listings via Task Manager or `Get-Process`).
4. **Ephemeral Task-Scoped Tokens:**
   - If an external package registry requires authentication, the orchestrator generates a short-lived token with strict Time-To-Live (TTL $\le 300$ seconds).
   - The token is cryptographically bound to the specific `task_id` and revoked immediately upon task exit.
5. **Secret Redaction in Logs:** Host broker automatically scans all guest console output, test logs, and structured reports using regex redaction filters before saving execution receipts.
