# AEO Stage 0.6.17 — Elevated Helper Contract Specification

**Classification:** Privilege Boundary Specification & IPC Protocol Ledger  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Component:** Profile Reset Elevated Helper Service / Scheduled Task  
**Date:** November 10, 2026  

---

## 1. Executive Summary

A core architectural invariant of AEO is:
> **The orchestrator runs continuously as an unprivileged standard user (`tamil`). It must NEVER execute with continuous administrator privileges or prompt for UAC during autonomous task execution.**

However, on Windows 11 Home, reverting a standard user profile's locked system files or accessing files restricted by DACLs requires elevated rights (`SYSTEM` or `Administrators`).

This specification defines the decoupled **Elevated Helper Contract**:
1. An unprivileged orchestrator delegates profile restoration to an isolated elevated helper via an atomic file-based message queue (`profile_staging/requests/`).
2. The helper (implemented as a pre-registered Windows Scheduled Task or background service running under `NT AUTHORITY\SYSTEM`) processes requests, executes the template hive swap, purges temporary profile directories, and writes a cryptographically verifiable receipt (`profile_staging/receipts/`).
3. If the helper is absent, errors, times out, or emits a corrupt receipt, the orchestrator fails closed and transitions the worker to `QUARANTINED`.

---

## 2. Request and Receipt Packet Schema

### 2.1 Request Schema (`profile_reset_request.json`)

```json
{
  "request_id": "REQ-0617-20261110-001",
  "worker_id": "aeo-worker-01",
  "username": "aeo-worker-01",
  "requested_mode": "TEMPLATE_RESTORE",
  "requested_at": 1794305800.125,
  "worktree_path": "C:\\repo\\.aeo\\worktrees\\task-101",
  "expected_template_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "timeout_seconds": 30.0
}
```

### 2.2 Receipt Schema (`profile_reset_receipt.json`)

```json
{
  "request_id": "REQ-0617-20261110-001",
  "worker_id": "aeo-worker-01",
  "username": "aeo-worker-01",
  "success": true,
  "completed_at": 1794305800.350,
  "restored_hive_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "files_purged": 14,
  "duration_seconds": 0.225,
  "error_message": null
}
```

---

## 3. Step-by-Step Helper Execution Protocol

When triggered by the arrival of a request packet:
1. **Request Validation:**
   - Parse JSON request; verify `expected_template_sha256` is valid 64-char hex string.
   - Verify that `username` belongs to the approved list (`aeo-worker-01`, `aeo-worker-02`, `aeo-worker-03`).
2. **Process Drainage Check:**
   - Query all running processes. If any process SID equals the worker SID, helper aborts with error: `"Process still active under worker SID"`.
3. **Template Integrity Check:**
   - Compute SHA-256 of `C:\ProgramData\AEO\templates\<username>\NTUSER.DAT.clean`.
   - If mismatch, helper aborts with error: `"Template digest mismatch"`.
4. **Offline Hive Restoration:**
   - Copy `NTUSER.DAT.clean` over `C:\Users\<username>\NTUSER.DAT`.
5. **Filesystem Sanitization:**
   - Purge `C:\Users\<username>\AppData\Local\Temp\*`.
   - Remove any root-level files outside the allowed whitelist.
6. **Receipt Emission:**
   - Atomically write receipt to `profile_staging/receipts/<request_id>.json`.

---

## 4. Privilege Boundary Security Matrix

| Component | Execution Context | Privileges Held | Surface Exposed to Worker | Security Mitigations |
| :--- | :--- | :--- | :--- | :--- |
| **Orchestrator** | `tamil` (Standard) | Standard Token | None | Runs in separate user session |
| **Worker Process** | `aeo-worker-XX` | Standard Token | Task worktree | Confined via Job Object & Discrete Deny ACL |
| **Helper Service** | `SYSTEM` | Full System Rights | Staging directory queue | Staging dir DACL: Orchestrator Write, Worker NO ACCESS |
