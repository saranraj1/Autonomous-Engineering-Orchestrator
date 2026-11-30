# AEO Stage 0.6.18 — Host-Guest Communication Broker Specification

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** P0 Execution Trust Boundary — Communication Broker Protocol & Threat Model  
**Target Architecture:** Narrow Virtio-Serial Protocol over Windows Named Pipe  

---

## 1. Broker Architectural Role & Trust Grounding

The Host-Guest Communication Broker is a foundational component of AEO's **Trusted Computing Base (TCB)**. It runs on the host under standard user privileges and provides a strictly gated, authenticated interface between the untrusted guest virtual machine and the trusted orchestrator.

### 1.1 Fundamental Design Invariant
```
THE BROKER IS A NARROW CONTROL PIPE, NOT A GENERAL REMOTE SHELL.
```
The broker exposes zero arbitrary command execution endpoints, zero interactive host shell sessions, zero raw filesystem mount points, and zero credential retrieval mechanisms.

---

## 2. Evaluation of Host-Guest Communication Channels

To select the smallest practical attack surface, five communication mechanisms were systematically evaluated:

| Communication Mechanism | Host Attack Surface | Protocol Complexity | Performance & Throughput | Authentication Support | Host Platform Compatibility | Architecture Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Virtio-Serial over Named Pipe** (`-device virtio-serial -chardev pipe`) | **Minimal:** Dedicated character device with no network stack, no socket listening ports, and strict point-to-point framing. | **Low:** Plain byte-stream framing with JSON-RPC or TLV payload. | **High:** Memory-mapped Ring 0 virtio queues (~200+ MB/s). | **Strong:** Pre-shared task-bound HMAC secret and session nonce. | Native Windows Named Pipe (`\\.\pipe\aeo-broker-...`). | **RECOMMENDED: SMALLEST ATTACK SURFACE** |
| **QEMU Guest Agent** (`qemu-ga`) | **High:** Implements commands for arbitrary file reading/writing, guest command execution, and host RPC handlers. | **Medium:** Complex standard QMP/QGA JSON-RPC protocol. | **Moderate:** Limited by command parsing overhead. | Moderate: Handled via QMP interface. | Native support in QEMU Windows builds. | **REJECTED: Excessive attack surface and default capabilities.** |
| **Restricted Network Protocol** (TCP localhost via `-netdev user`) | **High:** Exposes TCP/IP network stack, loopback sockets, port listening, and IP routing hazards. | **High:** Requires socket listeners, firewall rules, and TLS configuration. | **Moderate:** Packet serialization overhead. | Strong: TLS client certificates. | Native Windows Winsock stack. | **REJECTED: Exposes network surface; susceptible to local socket probing.** |
| **Controlled File Transfer via Virtio-9P / VirtioFS** | **High:** Directly maps host filesystem directories into guest VFS. Susceptible to symlink attacks, traversal, and lock contention. | **Medium:** Requires 9P2000.L or FUSE driver support in guest. | **High:** Shared memory buffer access. | Weak: Filesystem permission mapping. | VirtioFS has limited/unstable driver support on Windows hosts. | **REJECTED: Critical security hazard (host directory exposure).** |
| **Read-Only CD-ROM ISO Input + Serial Output** | **Minimal:** Input staged as synthetic ISO image; output streamed over serial console. | **Medium:** Requires dynamic ISO creation (`mkisofs` / `genisoimage`) for each task. | **Low:** Slow CD-ROM device emulation and serial bandwidth. | Strong: Read-only hardware device. | Universally supported. | **VIABLE ALTERNATIVE (Backup for ultra-paranoid environments).** |

---

## 3. Recommended Protocol: Framed JSON-RPC over Virtio-Serial

### 3.1 Device Configuration
On the host, QEMU is launched with:
```bash
-device virtio-serial-pci,id=virtio-serial0 \
-chardev pipe,id=aeo_pipe,path=\\.\pipe\aeo-broker-task101 \
-device virtserialport,chardev=aeo_pipe,name=aeo.broker.0
```
In the guest, the endpoint appears as `/dev/virtio-ports/aeo.broker.0` (Linux) or `COM` port (Windows).

### 3.2 Frame Schema & Envelope
Every message across the channel is framed with a 4-byte big-endian length prefix followed by a signed JSON envelope:

```json
{
  "protocol_version": "1.0",
  "task_id": "task-01b4c9e8",
  "vm_instance_id": "vm-inst-a77e",
  "session_nonce": "9e2c65a7-9f7a-4c22-b5b4-d50c95cfd01e",
  "timestamp": 1794329482.15,
  "verb": "TASK_PROGRESS",
  "payload": {
    "progress_percent": 45,
    "current_stage": "running_pytest",
    "metrics": {"tests_passed": 18, "tests_failed": 0}
  },
  "hmac_digest": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"
}
```

### 3.3 Strict Verb Whitelist
Only six explicitly defined verbs are recognized by the host broker:

| Verb | Direction | Purpose | Parameter Schema & Invariants |
| :--- | :--- | :--- | :--- |
| **`HEARTBEAT`** | Guest $\to$ Host | Periodic keepalive signal | Sent every 5s; triggers host watchdog reset. |
| **`READY_FOR_INPUT`** | Guest $\to$ Host | Signals guest agent initialization | Triggers host to begin streaming `task_input.tar.gz`. |
| **`TASK_PROGRESS`** | Guest $\to$ Host | Structured progress metrics | Integer percentage, current sub-step name. |
| **`TRANSFER_OUTPUT_CHUNK`** | Guest $\to$ Host | Bounded artifact streaming | Base64 chunk ($\le 64$ KB), sequence index, total chunks, chunk SHA-256. |
| **`EXECUTION_COMPLETE`** | Guest $\to$ Host | Signals workload termination | Exit code, duration, artifact count, summary manifest. |
| **`REQUEST_SHUTDOWN`** | Guest $\to$ Host | Requests clean ACPI powerdown | Initiates host-mediated clean VM shutdown sequence. |

### 3.4 Prohibited Guest Commands (Fail-Closed Rejection)
Any message containing forbidden verbs (such as `EXEC_HOST_COMMAND`, `SPAWN_HOST_PROCESS`, `READ_HOST_FILE`, `WRITE_HOST_FILE`, `MOUNT_HOST_DIR`, `ACCESS_HOST_CREDENTIAL`, `GIT_COMMIT_CANONICAL`) results in **immediate broker disconnection, VM termination via Job Object, and task transition to `QUARANTINED`**.

---

## 4. Threat Model & Defenses

```mermaid
flowchart TD
    subgraph Attacker_Threats ["Untrusted Guest Attack Vectors"]
        T1["Malformed JSON / Buffer Overflow"]
        T2["Oversized Payload / Flood DoS"]
        T3["Replay Attack with Past Token"]
        T4["Task-ID Spoofing"]
        T5["Forged EXECUTION_COMPLETE Claim"]
    end

    subgraph Host_Broker_Defenses ["Host Broker Hardening & Gates"]
        D1["Fixed 64 KB Max Message Boundary"]
        D2["Strict Python JSON Parser in Sandbox"]
        D3["HMAC-SHA256 Token Validation"]
        D4["Session Nonce + 300s Timestamp Window"]
        D5["Independent Test & Diff Verification Engine"]
    end

    T1 --> D1
    T1 --> D2
    T2 --> D1
    T3 --> D4
    T4 --> D3
    T5 --> D5
```

1. **Denial-of-Service & Flood Defense:** The broker enforces a hard limit of 64 KB per message frame. Any frame exceeding 64 KB is dropped immediately. The channel enforces a rate limit of 50 messages/second.
2. **Replay & Session Hijacking Defense:** Every session generates a 128-bit cryptographically secure random nonce (`uuid4`) and ephemeral 256-bit HMAC key. Timestamps exceeding a 300-second window or mismatched nonces are rejected.
3. **Forged Success Defense:** The broker treats `EXECUTION_COMPLETE` as a notification of completion, **never as evidence of correctness**. The orchestrator verifies outputs independently on the host.
