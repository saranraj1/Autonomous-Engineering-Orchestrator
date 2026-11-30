# AEO Stage 0.6.18 — Workspace Transfer & Git Integration Design

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** P0 Execution Trust Boundary — Repository Protection & Workspace Design  
**Fundamental Principle:** The guest executes engineering tasks. The host controls repository integrity.  

---

## 1. Core Architectural Mandate

In Candidate Option C, the virtual machine environment is treated as untrusted and potentially hostile. Under no circumstances may an untrusted guest virtual machine possess direct, unrestricted access to the host file system or canonical Git repositories.

### 1.1 Prohibited Access Boundaries
The guest is strictly prohibited from directly accessing or mutating:
1. **Canonical `.git/` Metadata:** Object databases, index files, `HEAD`, refs, logs, hooks, and configuration files.
2. **Host Working Trees:** Production repositories, sibling task directories, or uncommitted worktrees.
3. **Host Git Configuration:** Global `~/.gitconfig`, system `gitconfig`, or signing keys (`gpg`, `ssh-agent`).
4. **Host User Directory:** `C:\Users\tamil` and all associated profile, application data, and temporary storage.

---

## 2. Evaluation of Workspace Transfer Mechanisms

| Architecture Option | Host Filesystem Exposure | Reparse / Symlink Hazard | Implementation Complexity | Security Verdict |
| :--- | :--- | :--- | :--- | :--- |
| **Option 1: Shared Folder / Directory Mount** (VirtioFS / 9P / CIFS) | **CRITICAL:** Host directory mapped directly into guest filesystem. Untrusted code can create malicious symlinks, NTFS reparse points, or traverse host directories. | **High:** Guest can manipulate directory junctions or hard links pointing outside the share. | Medium | **REJECTED AS INSECURE** |
| **Option 2: Input & Output Archives** (Bounded tar.gz / zip archives) | **ZERO:** Host files never mounted; transfer occurs entirely via isolated memory/stream archives. | **Controlled:** Archives are pre-scanned and unpacked into host quarantine before admission. | Low | **RECOMMENDED CORE DESIGN** |
| **Option 3: Dedicated Broker Mediation** (Virtio-serial framed chunk streaming) | **ZERO:** Broker acts as a strict protocol gate validating each chunk and enforcing quotas. | **Controlled:** Chunks reassembled in isolated staging directories outside canonical storage. | Low | **ADOPTED WITH OPTION 2** |

---

## 3. The 10-Step Repository Integration Workflow

```mermaid
sequenceDiagram
    autonumber
    participant Host as Host Orchestrator
    participant Broker as Host-Side Broker (TCB)
    participant VM as Untrusted Guest VM
    participant Quarantine as Host Quarantine Staging
    participant Human as Human Operator
    participant Canon as Canonical Git Repo

    Host->>Host: 1. Create Bounded Input Archive (Sanitized, NO .git/)
    Host->>Broker: 2. Stream task_input.tar.gz
    Broker->>VM: 3. Deliver via Virtio-Serial Channel
    VM->>VM: 4. Unpack in /workspace/scratch/ & Execute Workload
    VM->>VM: 5. Run Tests, Repairs, and Package Output
    VM->>Broker: 6. Stream task_output.tar.gz via Virtio-Serial
    Broker->>Quarantine: 7. Stage in Quarantine Directory
    Quarantine->>Quarantine: 8. Scan: Reparse Points, ADS, Traversal, Quotas
    Quarantine->>Host: 9. Independent Diff & Regression Verification
    Host->>Human: 10. Present Verified Diff for Canonical Integration
    Human->>Canon: 11. Authorize DirectMergeAuthorization Token
    Host->>Canon: 12. Perform Canonical Merge via Quarantine Authority
```

### 3.1 Step-by-Step Security Specifications

1. **Host Input Preparation:**
   - Host extracts only the authorized files required for task $T_k$.
   - The `.git/` directory, sensitive configuration files (`.env`, credentials, local settings), and host-specific files are **strictly excluded**.
   - Input archive `task_input.tar.gz` is generated with normalized relative paths.
2. **Transfer to Guest:**
   - Streamed via the narrow virtio-serial broker.
   - Enforces a 50 MB input archive quota.
3. **Guest Execution:**
   - Unpacked into a private guest RAM disk or scratch directory `/workspace/scratch/`.
   - Guest can initialize an ephemeral, isolated Git repo locally if needed for local branching/diffing, but this repository remains inside the disposable QCOW2 overlay.
4. **Guest Submission:**
   - On completion, guest packages modified files and structured execution logs into `task_output.tar.gz`.
   - Streams output chunks to Host Broker.
5. **Host Quarantine Ingestion:**
   - Broker writes incoming chunks into a disposable directory: `C:\AEO\quarantine\task-Tk-xxxx\`.
   - Never writes directly to the canonical worktree.
6. **Host Path & Structure Validation:**
   - Inspects archive members before extraction:
     - Path Traversal: Rejects `..`, absolute paths, drive letters (`C:`), UNC paths (`\\host\share`).
     - NTFS Alternate Data Streams (ADS): Rejects paths containing `:`.
     - DOS Reserved Device Names: Rejects `CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`.
     - Symlinks & Reparse Points: Rejects any member with `S_ISLNK` or Windows reparse tags (`IO_REPARSE_TAG_MOUNT_POINT`, `IO_REPARSE_TAG_SYMLINK`).
     - Metadata Protection: Rejects any path matching `.git*` or `.aeo*`.
     - Size & Count Quotas: Max 1,000 files, max 100 MB unpacked bytes.
7. **Attribution & Provenance Validation:**
   - Validates that changes only touch files explicitly listed in the task scope.
   - Checks authorship metadata against task identity.
8. **Independent Regression Testing:**
   - Host runs test verification battery against the quarantined changes in an isolated runner.
9. **Human Authorization Gate:**
   - Verified changes are rendered as a structured unified diff.
   - Human operator explicitly approves integration via cryptographic token (`DirectMergeAuthorization`).
10. **Canonical Integration:**
    - Host imports changes using the existing Stage 0.6.x `TrustedMergeAuthorizationAuthority` and commits to canonical repository.
