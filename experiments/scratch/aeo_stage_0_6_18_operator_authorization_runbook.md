# AEO Stage 0.6.18 — Operator Authorization & Provisioning Runbook

**Target Platform:** Windows 11 Home Single Language (OS Build 26100.1882)  
**System:** Autonomous Engineering Orchestrator (AEO)  
**Role:** Human System Administrator / Security Operator  
**Date:** November 10, 2026  

---

## 1. Overview & Operational Preconditions

Candidate E4R establishes a bounded pool of $N = 3$ standard local Windows accounts to run untrusted engineering workloads with operating-system-enforced isolation.

To maintain strict adherence to AEO's security model:
- **Zero Runtime Elevation:** Autonomous tasks run unprivileged under the standard user account (`tamil`). No UAC elevation prompts will occur during regular orchestrator operations.
- **One-Time Elevated Setup:** Creating local accounts in Windows SAM requires Administrator privileges. This runbook instructs the human operator on how to safely inspect, execute, and verify the one-time provisioning package.

---

## 2. Pre-Provisioning Dry-Run (Unprivileged Safe Check)

Before running with administrative privileges, the operator should execute a non-destructive dry-run:

```powershell
# Open standard PowerShell (no administrator privileges needed)
cd "c:\Production level projects\autonomous engineering orchestrator"

powershell -NoProfile -ExecutionPolicy Bypass -File "scratch/provision_aeo_worker_pool.ps1" -PreflightOnly
```

### Expected Output:
- Elevation Check: `IsElevated=False`
- Existing Accounts: `[]`
- Status: `OK`
- Preflight report written to `scratch/provisioning_state/preflight_audit.json`
- Zero changes committed to the host.

---

## 3. Elevated Provisioning Execution (Operator Action)

When the operator decides to provision Option B (Candidate E4R):

1. Click **Start**, type `PowerShell`, right-click **Windows PowerShell**, and select **Run as Administrator**.
2. Navigate to the project root:
   ```powershell
   cd "c:\Production level projects\autonomous engineering orchestrator"
   ```
3. Execute the bounded pool provisioning script:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File "scratch/provision_aeo_worker_pool.ps1" -PoolSize 3
   ```
4. Confirm script output:
   - Elevation Check: `IsElevated=True`
   - Accounts `aeo-worker-01`, `aeo-worker-02`, and `aeo-worker-03` created.
   - High-entropy passwords generated and DPAPI encrypted.
   - Pristine template hives (`NTUSER.DAT.clean`) created with SHA-256 manifests.
   - Journal state transitioned to `PROVISIONED`.

---

## 4. Post-Provisioning Verification Commands

From the administrator terminal, verify account and service status:

```powershell
# 1. Verify all three accounts exist in local SAM
net user aeo-worker-01
net user aeo-worker-02
net user aeo-worker-03

# 2. Verify account group memberships (must be standard Users only)
Get-LocalGroupMember -Group "Users" | Where-Object { $_.Name -like "*aeo-worker*" }
Get-LocalGroupMember -Group "Administrators" | Where-Object { $_.Name -like "*aeo-worker*" } # MUST BE EMPTY

# 3. Verify seclogon service configuration
Get-Service seclogon | Select-Object Name, Status, StartType

# 4. Enable seclogon service for worker process launches (if activating Option B)
Set-Service -Name seclogon -StartupType Manual
Start-Service -Name seclogon
```

---

## 5. De-Provisioning & Emergency Rollback Runbook

To revert the host back to Option A (clean host state, zero worker accounts):

1. Open **Windows PowerShell (Run as Administrator)**.
2. Execute the rollback script:
   ```powershell
   cd "c:\Production level projects\autonomous engineering orchestrator"
   powershell -NoProfile -ExecutionPolicy Bypass -File "scratch/rollback_aeo_worker_pool.ps1" -PoolSize 3
   ```
3. Re-verify host cleanliness:
   ```powershell
   net user aeo-worker-01 2>&1
   # Must output: The user name could not be found. (Error 2221)
   
   # Stop seclogon service and reset start type
   Stop-Service -Name seclogon
   Set-Service -Name seclogon -StartupType Manual
   ```
