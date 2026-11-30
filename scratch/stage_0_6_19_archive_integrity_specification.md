# AEO Stage 0.6.19 — Archive & Artifact Integrity Specification

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Priority:** P1 Archive Security & Extraction Hardening (Finding F06)  
**Target Platform:** Windows NTFS Filesystem & Win32 Path Semantics  

---

## 1. Executive Summary & Defect Remediation (Finding F06)

Stage 0.6.18 established basic path traversal, ADS, and symlink rejection, but left sixteen critical filesystem and archive attack vectors unaddressed. Furthermore, Stage 0.6.18's path filter blindly blocked any filename starting with `.git`, inadvertently breaking legitimate repository configuration files such as `.gitignore` and `.gitattributes`.

Stage 0.6.19 provides an exhaustive archive integrity specification, a pre-scan validation engine, fine-grained Git metadata rules, and a full-lifecycle manifest supporting `CREATE`, `MODIFY`, `DELETE`, and `RENAME` operations.

---

## 2. Comprehensive Archive Attack Matrix & Defenses

| Attack Class | Threat Vector & Attacker Mechanism | Windows / NTFS Vulnerability | Mandatory Pre-Scan Defense |
| :--- | :--- | :--- | :--- |
| **1. Hard Links** | Archive contains hard link member (`type == '1'`) targeting an existing host file. | On extraction, modifying the target mutates the linked host file outside quarantine. | **REJECTED:** Any member with `tarfile.LNKTYPE` or hard link flag is immediately rejected. |
| **2. Device Entries** | Archive contains character devices, block devices, or FIFOs (`type == '3'`, `'4'`, `'6'`). | Creating device nodes can hang extraction or trigger driver bugs. | **REJECTED:** Only regular files (`REGTYPE`) and directories (`DIRTYPE`) are permitted. |
| **3. Duplicate Member Names** | Archive contains multiple entries for the same path (e.g. clean file followed by malicious file). | Extractors overwrite earlier entries with later entries without inspection. | **REJECTED:** Pre-scanner detects duplicate normalized paths and fails closed. |
| **4. Case-Insensitive Collisions** | Archive contains `README.md` and `readme.md`. | Linux is case-sensitive; Windows NTFS is case-insensitive by default. Extraction silently overwrites the file. | **REJECTED:** Pre-scanner converts paths to uppercase and rejects collisions. |
| **5. Unicode Normalization Collisions** | Archive contains `café.py` in NFC (`U+00E9`) and NFD (`U+0065 U+0301`). | Windows filesystem normalizes Unicode forms, causing silent file collisions and overwrites. | **REJECTED:** Pre-scanner normalizes all paths to Unicode NFC before collision checking. |
| **6. Trailing Dots and Spaces** | Archive member named `exploit.py.` or `script.py `. | Win32 APIs silently strip trailing dots and spaces, turning `exploit.py.` into `exploit.py`, bypassing name filters. | **REJECTED:** Pre-scanner strips trailing dots/spaces and verifies identity; flags any difference. |
| **7. PAX Extended Header Overrides** | Tar archive uses PAX `path` or `linkpath` headers to override standard header names. | Vulnerable parsers validate the UStar header while the OS extracts the PAX override path. | **REJECTED:** Pre-scanner parses PAX headers and validates the final resolved path. |
| **8. Sparse File Abuse** | Archive member declares a 50 GB sparse size with minimal disk bytes. | Extracting causes disk space exhaustion or buffer overflow in host verification. | **REJECTED:** Max declared virtual size strictly bounded ($\le 100$ MB total unpacked size). |
| **9. Compression Bombs (Zip-Bomb)** | Highly compressed archive expanding to gigabytes. | Host memory and disk exhaustion during decompression. | **REJECTED:** Streaming decompressor checks uncompressed bytes against a hard 100 MB limit and max 20:1 ratio. |
| **10. Alternate Data Streams (ADS)** | Member named `test.txt:malicious.exe`. | Windows NTFS attaches an executable stream to the file, hiding code from standard listings. | **REJECTED:** Any path containing `:` is immediately rejected. |
| **11. DOS Reserved Names** | Member named `CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9` (with or without extension). | Win32 treats these as physical devices. Opening or creating hangs the extractor or accesses hardware. | **REJECTED:** Path components matching reserved DOS names are rejected. |
| **12. Symlinks & Reparse Points** | Member contains a symbolic link targeting `/etc/shadow` or `C:\Windows`. | Extraction can create directory traversal escapes or delete host files. | **REJECTED:** Any entry with `S_ISLNK` or Windows reparse attributes is rejected. |
| **13. TOCTOU Extraction Races** | Attacker creates a directory, then swaps it with a symlink during extraction. | Malicious race condition during multi-threaded extraction. | **PREVENTED:** Single-threaded extraction into a fresh, isolated quarantine directory. |
| **14. Unexpected Permissions / SUID** | Member declares SUID/SGID bits (`04755`) or non-standard file modes. | Preserving permission bits can lead to privilege escalation on target systems. | **SANITIZED:** Host resets permission masks to standard file (`0644`) and directory (`0755`) modes. |

---

## 3. Fine-Grained Git Metadata Separation

Stage 0.6.18's blanket filter (`p.lower().startswith('.git')`) broke legitimate project workflows. Stage 0.6.19 specifies **exact Git component classification**:

```mermaid
flowchart TD
    Path["Candidate Archive Path"] --> CheckGit{"Does path contain .git?"}
    CheckGit -->|No| SafePath["Path Safe for File Inspection"]
    CheckGit -->|Yes| InspectComponent{"Inspect Specific Path Component"}
    
    InspectComponent -->|Matches exactly .gitignore| AllowIgnore["PERMITTED (Valid Text File)"]
    InspectComponent -->|Matches exactly .gitattributes| AllowAttr["PERMITTED (Valid Text File)"]
    InspectComponent -->|Matches exactly .gitmodules| BlockModules["REJECTED (Submodule Hazard)"]
    InspectComponent -->|Component equals .git or .git/...| BlockGitDir["STRICTLY REJECTED (Canonical Git Metadata)"]
    InspectComponent -->|Contains hooks, objects, refs, config| BlockInternal["STRICTLY REJECTED (Internal Git State)"]
```

### 3.1 Git Whitelist and Blacklist Rules
1. **Permitted Configuration Files:**
   - `.gitignore` (at root or within subdirectories).
   - `.gitattributes` (at root or within subdirectories).
   - *Requirement:* Must be valid UTF-8 plain text; cannot be a symlink or executable.
2. **Strictly Forbidden Git Metadata:**
   - Any path component named exactly `.git` (directory or gitdir file).
   - `.gitmodules` (blocks unauthorized submodule injection).
   - Any path referencing `.git/hooks/`, `.git/objects/`, `.git/refs/`, or `.git/config`.
   - Any Git alternate object database reference (`objects/info/alternates`).

---

## 4. Full-Lifecycle Task Output Manifest Schema

To support modern engineering tasks that rename, move, or delete files, the task output manifest must explicitly record all change operations:

```json
{
  "manifest_version": "2.0",
  "task_id": "task-01b4c9e8",
  "base_commit": "c4a7f92b4d8e11ba873c2f11161202b945ed12ab",
  "base_snapshot_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "output_archive_sha256": "7a8b9c...",
  "total_files": 4,
  "total_bytes": 14250,
  "changes": [
    {
      "operation": "MODIFY",
      "path": "src/runtime/adapter.py",
      "file_type": "FILE",
      "sha256": "9f1e...",
      "size_bytes": 4096,
      "mode": "0644"
    },
    {
      "operation": "CREATE",
      "path": "tests/test_new_feature.py",
      "file_type": "FILE",
      "sha256": "2a3b...",
      "size_bytes": 1820,
      "mode": "0644"
    },
    {
      "operation": "RENAME",
      "path": "src/utils/old_helper.py",
      "new_path": "src/utils/new_helper.py",
      "file_type": "FILE",
      "sha256": "1c4d...",
      "size_bytes": 2100,
      "mode": "0644"
    },
    {
      "operation": "DELETE",
      "path": "deprecated_module.py",
      "file_type": "FILE",
      "sha256": null,
      "size_bytes": 0,
      "mode": null
    }
  ]
}
```

### 4.1 Manifest Validation Sequence
1. **Pre-Extraction Scan:** The host reads `manifest.json` and the archive index simultaneously before extracting any file.
2. **Digest Verification:** Every file listed in the archive must have an exact match in `manifest.json` for path, size, and SHA-256.
3. **No Unaccounted Files:** Any file present in the archive but missing from `manifest.json` causes immediate quarantine rejection.
4. **Operation Reconciliation:** For `DELETE` and `RENAME` operations, the host verifies that the source files existed in the base commit snapshot.
