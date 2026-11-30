# AEO Stage 0.6.17 — Template Hive Restoration & Integrity Report

**Classification:** Technical Implementation & Cryptographic Integrity Specification  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Candidate Evaluated:** Offline Template Hive Restoration (`NTUSER.DAT.clean`)  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Date:** November 10, 2026  

---

## 1. Executive Summary

This report specifies the mechanics, cryptographic validation, and failure modes of **Offline Template Hive Restoration** for AEO worker identities.

On Windows 11, the primary user registry hive is stored on disk at `%USERPROFILE%\NTUSER.DAT`. When a process running under that user exits and its logon session terminates, the User Profile Service unmounts the hive from `HKEY_USERS\<SID>`.

While unmounted, the hive exists as an offline binary file on the NTFS volume. Restoring a pre-computed clean template hive (`NTUSER.DAT.clean`) returns the user's entire `HKCU` registry tree back to its pristine post-provisioning baseline within milliseconds.

---

## 2. Cryptographic Integrity & Tamper Prevention

To ensure that the baseline template hive itself cannot be subverted or poisoned:

1. **Manifest Registration (`ProfileBaselineMetadata`):**
   ```python
   @dataclass
   class ProfileBaselineMetadata:
       username: str
       template_hive_path: str
       template_hive_sha256: str
       created_at: float
       allowed_subdirs: list[str]
   ```
2. **Pre-Copy Hash Verification:**
   Before copying `NTUSER.DAT.clean` over `NTUSER.DAT`, `ProfileResetManager` recalculates the SHA-256 digest of `template_hive_path`.
   If `computed_sha256 != expected_sha256`, the operation aborts immediately:
   - Worker state: `QUARANTINED`
   - Diagnostic: `"Template hive corrupted or altered"`
3. **ACL Hardening on Template Hive:**
   The template repository (`C:\ProgramData\AEO\templates`) is provisioned with NTFS ACLs granting:
   - `SYSTEM`: Full Control
   - `Administrators`: Full Control
   - `tamil` (Orchestrator): Read & Execute
   - `BUILTIN\Users` / `aeo-worker*`: **No Access (No ACE)**.
   Worker processes have zero permissions to read, write, or modify the template hives.

---

## 3. Offline Hive Restoration Flow

```mermaid
sequenceDiagram
    participant Orch as Orchestrator (tamil)
    participant Mgr as ProfileResetManager
    participant Disk as NTFS Storage (Profile Dir)
    participant Helper as Elevated Helper (Optional)

    Orch->>Mgr: complete_task_and_reconcile()
    Mgr->>Disk: inspect_profile_cleanliness()
    Note over Mgr,Disk: Detects unapproved files or registry canary
    Mgr->>Mgr: Transition state -> RESETTING
    Mgr->>Disk: Verify SHA-256 of NTUSER.DAT.clean
    alt Hash Matches Baseline
        Mgr->>Disk: Copy NTUSER.DAT.clean -> NTUSER.DAT
        Mgr->>Disk: Purge AppData\Local\Temp
        Mgr->>Mgr: Transition state -> AVAILABLE
        Mgr-->>Orch: Return AVAILABLE (Worker Reusable)
    else Hash Mismatch or File Locked
        Note over Mgr,Disk: ERROR_SHARING_VIOLATION or Hash Mismatch
        Mgr->>Mgr: Transition state -> QUARANTINED
        Mgr-->>Orch: Return QUARANTINED (Locked Out)
    end
```

---

## 4. Failure Modes & Mitigations

| Failure Mode | Trigger Condition | AEO Behavioral Response | Security Consequence |
| :--- | :--- | :--- | :--- |
| **In-Use File Lock** | Background daemon holding registry hive open | `PermissionError: [WinError 32]` trapped; worker quarantined | Hive not overwritten partially; corrupt state never reused |
| **Corrupted Template** | Bit-flip or unauthorized edit to template hive | SHA-256 mismatch detected; aborts copy; worker quarantined | Attacker cannot plant persistent template backdoors |
| **Missing Template** | Template file deleted from disk | `FileNotFoundError` trapped; worker quarantined | Fail-closed operation guaranteed |
| **Orchestrator Crash** | Power loss while state is `RESETTING` | Startup reconciliation marks worker as `QUARANTINED` | Partial restore never treated as clean |
