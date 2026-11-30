# AEO Stage 0.6.19 — Operator Activation Guide for Mode B (Candidate E4R)

**Target Platform:** Windows 11 Home Single Language (OS Build 26100.1882)  
**System:** Autonomous Engineering Orchestrator (AEO)  
**Date:** November 11, 2026  

---

## 1. How Dual-Mode Works in Practice

With Stage 0.6.19 integrated, AEO is **automatically mode-adaptive**:
- **Right Now (Host Baseline):** AEO runs in **Mode A** (`OPTION_A_STANDARD_USER`). No accounts need to be created. Worktree isolation, process Job Objects, and in-process policy allowlists protect the host.
- **When You Want Hardware-Enforced Identity Separation (Mode B):** You run the elevated provisioning script once. AEO immediately detects the provisioned pool and begins executing tasks under `aeo-worker-01`, `aeo-worker-02`, and `aeo-worker-03` with automated profile resets.

---

## 2. Activation Procedure (Operator Step-by-Step)

### Step 1: Preflight Dry-Run (Unprivileged)
Open standard PowerShell (no elevation required) and run:
```powershell
cd "c:\Production level projects\autonomous engineering orchestrator"
powershell -NoProfile -ExecutionPolicy Bypass -File "scratch/provision_aeo_worker_pool.ps1" -PreflightOnly
```
*Verify output shows `status: OK` and zero colliding accounts.*

### Step 2: Elevated Pool Provisioning (Administrator)
Open **PowerShell as Administrator** and run:
```powershell
cd "c:\Production level projects\autonomous engineering orchestrator"
powershell -NoProfile -ExecutionPolicy Bypass -File "scratch/provision_aeo_worker_pool.ps1" -PoolSize 3
```
*This creates `aeo-worker-01..03`, generates 36-char random passwords, encrypts credentials via DPAPI, creates clean template hives, and writes `provisioning_journal.json`.*

### Step 3: Start AEO
Run AEO as normal from your standard non-elevated user account:
```powershell
python -m src.cli.main run --project-id ...
```
*AEO's `WorkerPoolExecutionBridge` will automatically detect the provisioned pool and run all tasks in **Mode B**!*

---

## 3. Reverting Back to Mode A (Instant Rollback)

To return the host back to Option A at any time:
1. Open **PowerShell as Administrator**.
2. Run:
   ```powershell
   cd "c:\Production level projects\autonomous engineering orchestrator"
   powershell -NoProfile -ExecutionPolicy Bypass -File "scratch/rollback_aeo_worker_pool.ps1" -PoolSize 3
   ```
3. AEO immediately falls back to **Mode A** on its next run.
