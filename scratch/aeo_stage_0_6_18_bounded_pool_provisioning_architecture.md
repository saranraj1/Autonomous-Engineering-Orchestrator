# AEO Stage 0.6.18 — Bounded Worker Pool (N=3) Provisioning Architecture Specification

**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18  
**Architecture:** Candidate E4R — Bounded Worker Identity Pool ($N=3$) with Profile Reset & Identity Quarantine  
**Target Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Date:** November 10, 2026  
**Status:** QUALIFIED FOR ELEVATED OPERATOR PROVISIONING  

---

## 1. Executive Summary

Stage 0.6.18 delivers the complete, production-grade provisioning architecture for Candidate E4R. Operating on Windows 11 Home Single Language, AEO requires a defensible OS-enforced execution trust boundary when running arbitrary, project-controlled engineering tasks.

To eliminate cross-task persistent state inheritance without incurring the severe latency and quota overhead of per-task dynamic account provisioning, Candidate E4R deploys a bounded pool of $N = 3$ dedicated standard Windows worker accounts:
1. `aeo-worker-01` (`worker-01`)
2. `aeo-worker-02` (`worker-02`)
3. `aeo-worker-03` (`worker-03`)

Combined with the 7-state worker lifecycle engine and offline template hive restoration (`NTUSER.DAT.clean`) developed in Stage 0.6.17, the bounded pool guarantees that:
- Sequential tasks execute under distinct Windows security principals (distinct SIDs).
- File access is strictly separated via NTFS ACLs.
- User registries (`HKCU`) and user profiles (`%USERPROFILE%`) are completely segregated.
- Worker identities exhibiting dirty state undergo cryptographic offline template restoration before reuse, or fail closed into `QUARANTINED`.

```mermaid
flowchart TD
    subgraph PoolState ["Candidate E4R Bounded Worker Pool (N=3)"]
        W1["aeo-worker-01<br/>SID: S-1-5-21-...-1005<br/>State: AVAILABLE"]
        W2["aeo-worker-02<br/>SID: S-1-5-21-...-1006<br/>State: AVAILABLE"]
        W3["aeo-worker-03<br/>SID: S-1-5-21-...-1007<br/>State: AVAILABLE"]
    end

    subgraph Orchestrator ["AEO Unprivileged Control Plane (tamil)"]
        Vault["DPAPI Credential Vault<br/>C:\\ProgramData\\AEO\\credentials\\*.dpapi"]
        FSM["7-State Lifecycle Manager<br/>identity_journal.json"]
        Preflight["Preflight Audit Engine<br/>provisioning_preflight.py"]
    end

    subgraph TemplateRepo ["Baseline Template Repository"]
        T1["worker-01\\NTUSER.DAT.clean<br/>SHA-256 Digest"]
        T2["worker-02\\NTUSER.DAT.clean<br/>SHA-256 Digest"]
        T3["worker-03\\NTUSER.DAT.clean<br/>SHA-256 Digest"]
    end

    Vault -->|Decrypt In-Memory| FSM
    FSM -->|Allocate Worker| PoolState
    TemplateRepo -->|Offline Restore on Dirty| PoolState
```

---

## 2. Worker Identity Pool Specifications

| Parameter | Specification | Security Justification |
| :--- | :--- | :--- |
| **Pool Size ($N$)** | $3$ identities | Allows up to 2 concurrent/serialized active tasks plus 1 spare undergoing offline profile reset or diagnostic inspection. |
| **Account Naming** | `aeo-worker-01`, `aeo-worker-02`, `aeo-worker-03` | Predictable, auditable naming convention matching `WorkerIdentityRecord`. |
| **Account Type** | Local Standard User (`BUILTIN\Users`) | Strictly denies administrative privileges; cannot modify system binaries, services, or registry keys. |
| **Administrative Denials** | Not member of `Administrators`, `Backup Operators`, `Power Users` | Enforces standard least privilege; cannot take ownership or manipulate ACLs outside authorized directories. |
| **Interactive Logon** | Denied GUI interactive logon where supported (`SeDenyInteractiveLogonRight`) | Restricts worker accounts to headless background execution via `CreateProcessWithLogonW`. |
| **Password Entropy** | 36 characters, cryptographically random | Generated via `secrets.choice` across upper, lower, digits, and special characters ($\ge 216$ bits of entropy). Zero password reuse across pool members. |

---

## 3. Credential Vaulting & DPAPI Encryption

1. **Storage Location:**  
   `C:\ProgramData\AEO\credentials\aeo-worker-XX.dpapi` (or `scratch/provisioning_state/credentials/`).
2. **Cryptographic Algorithm:**  
   Windows Data Protection API (`CryptProtectData`) using `CRYPTPROTECT_UI_FORBIDDEN` scoped to `CurrentUser` (the orchestrator operator `tamil`).
3. **Decoupled Security Boundary:**  
   - Only the specific user account that encrypted the blob (`tamil`) can decrypt it via DPAPI.
   - Worker accounts (`aeo-worker-01..03`) cannot decrypt other pool members' credentials or their own stored credential files.
   - File system DACLs on credential files grant Full Control only to the orchestrator user and Read to `SYSTEM` / `Administrators`.
4. **Memory Hygiene:**  
   - Passwords are encrypted directly from mutable bytearrays.
   - In-memory buffers are immediately zeroed via `wipe_buffer` (`ctypes.memset`) in `finally` blocks, minimizing residual plaintext exposure.

---

## 4. Baseline Template Hive Infrastructure

To support sub-second automated profile reset (Stage 0.6.17), the provisioning script initializes a baseline template repository:
- `C:\ProgramData\AEO\templates\worker-01\NTUSER.DAT.clean` + `template_manifest.json`
- `C:\ProgramData\AEO\templates\worker-02\NTUSER.DAT.clean` + `template_manifest.json`
- `C:\ProgramData\AEO\templates\worker-03\NTUSER.DAT.clean` + `template_manifest.json`

Each `template_manifest.json` records:
- `worker_id` and `username`.
- `sid` assigned by Windows SAM during provisioning.
- `template_hive_sha256`: Pristine cryptographic digest.
- `allowed_subdirs`: Whitelist of permissible user profile directories (`AppData`, `Desktop`, `Documents`, etc.).
- `allowed_appdata_local`: Permissible subdirectories (`Microsoft`, `Temp`).

---

## 5. Atomic Journaling Schema (`provisioning_journal.json`)

All provisioning actions are logged through atomic file write-and-replace (`.tmp` to destination):

```json
{
  "version": "1.0.0",
  "created_at": "2026-11-10T10:45:00.000Z",
  "state": "PROVISIONED",
  "pool_size": 3,
  "worker_prefix": "aeo-worker",
  "workers": [
    {
      "worker_id": "worker-01",
      "username": "aeo-worker-01",
      "sid": "S-1-5-21-...",
      "credential_path": "C:\\ProgramData\\AEO\\credentials\\aeo-worker-01.dpapi",
      "template_hive_path": "C:\\ProgramData\\AEO\\templates\\worker-01\\NTUSER.DAT.clean",
      "template_manifest_path": "C:\\ProgramData\\AEO\\templates\\worker-01\\template_manifest.json",
      "template_sha256": "3fa91...",
      "profile_dir": "C:\\Users\\aeo-worker-01",
      "provisioned_at": "2026-11-10T10:45:10.000Z"
    }
  ],
  "step_history": [
    "PROVISIONED_worker-01",
    "PROVISIONED_worker-02",
    "PROVISIONED_worker-03"
  ]
}
```

---

## 6. Privileged Helper Integration

An unprivileged orchestrator process cannot directly overwrite locked system files in other user profiles. Therefore, offline profile resets are performed via the decoupled privileged helper contract (`ProfileResetRequest` and `ProfileResetReceipt`):
1. Orchestrator detects dirty profile state during `CLEANUP_VERIFICATION`.
2. Worker transitions to `RESETTING`.
3. Orchestrator writes `profile_reset_request.json` to the helper staging queue.
4. Elevated helper validates request token and expected template SHA-256 digest, executes offline copy of `NTUSER.DAT.clean`, purges temp files, and calculates restored SHA-256 digest.
5. Helper writes atomic `profile_reset_receipt.json`.
6. Orchestrator verifies receipt; if valid, worker transitions to `AVAILABLE`. If invalid, worker transitions to `QUARANTINED`.
