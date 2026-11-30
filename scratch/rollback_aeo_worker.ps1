# ==============================================================================
# AEO Stage 0.6.8 Option B Rollback Script (State-Aware, Fail-Closed, Non-Destructive)
# Reverts ONLY changes introduced by AEO provisioning; preserves subsequent ACL edits
# Supports:
# - Journal and receipt state awareness (recovers from completed or partial runs)
# - Fail-closed native command execution with exit code checking and timeouts
# - Exact worker SID provenance verification before account deletion
# - Surgical ACE removal without blanket destructive resets
# Requires: Elevated PowerShell (Run as Administrator)
# Supports: -PreflightOnly for non-destructive dry-run inspection
# ==============================================================================

[CmdletBinding()]
param(
    [string]$RepoRoot = "c:\Production level projects\autonomous engineering orchestrator",
    [string]$WorkerName = "aeo-worker",
    [switch]$ForceRestoreOriginalSnapshot,
    [switch]$PreflightOnly
)

$ErrorActionPreference = "Stop"

Write-Host "=== AEO Option B State-Aware Rollback Starting (Stage 0.6.8) ===" -ForegroundColor Yellow

$stateDir = Join-Path $RepoRoot "scratch\provisioning_state"
$receiptFile = Join-Path $stateDir "provisioning_receipt.json"
$journalFile = Join-Path $stateDir "provisioning_journal.json"
$auditLog = Join-Path $stateDir "rollback_audit.log"
$auditJson = Join-Path $stateDir "rollback_audit.json"

function Log-Audit([string]$message) {
    $ts = (Get-Date).ToUniversalTime().ToString("o")
    $entry = "[$ts] $message"
    Write-Host $entry
    if (-not $PreflightOnly) {
        if (-not (Test-Path -LiteralPath $stateDir)) {
            New-Item -ItemType Directory -Path $stateDir -Force | Out-Null
        }
        Add-Content -LiteralPath $auditLog -Value $entry -Encoding UTF8
    }
}

function Format-ProcessArguments([string[]]$argsList) {
    $escaped = @()
    foreach ($a in $argsList) {
        if ($a -match '[\s"]') {
            $sanitized = $a -replace '(\\*)(")', '$1$1\"'
            $sanitized = $sanitized -replace '(\\+)$', '$1$1'
            $escaped += "`"$sanitized`""
        } else {
            $escaped += $a
        }
    }
    return ($escaped -join " ")
}

function Invoke-SecurityCommand {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [string]$Description = "Security Command",
        [int]$TimeoutSeconds = 30,
        [switch]$AllowNonZero,
        [int[]]$AcceptableExitCodes = @(0)
    )

    $resolvedPath = $FilePath
    if (-not [System.IO.Path]::IsPathRooted($FilePath)) {
        $cmdInfo = Get-Command -Name $FilePath -CommandType Application -ErrorAction SilentlyContinue
        if ($null -eq $cmdInfo) {
            throw "CRITICAL: Security command executable not found: $FilePath ($Description)"
        }
        $resolvedPath = $cmdInfo.Source
    } else {
        if (-not (Test-Path -LiteralPath $FilePath)) {
            throw "CRITICAL: Security command executable not found: $FilePath ($Description)"
        }
    }

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $resolvedPath
    $hasArgList = ($psi.GetType().GetProperty('ArgumentList') -ne $null)
    if ($hasArgList) {
        foreach ($arg in $ArgumentList) {
            [void]$psi.ArgumentList.Add($arg)
        }
    } else {
        $psi.Arguments = Format-ProcessArguments $ArgumentList
    }
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true

    $p = New-Object System.Diagnostics.Process
    $p.StartInfo = $psi

    try {
        [void]$p.Start()
        $stdOutTask = $p.StandardOutput.ReadToEndAsync()
        $stdErrTask = $p.StandardError.ReadToEndAsync()

        $completed = $p.WaitForExit($TimeoutSeconds * 1000)
        if (-not $completed) {
            try { $p.Kill() } catch {}
            throw "CRITICAL: Security command TIMED OUT after $TimeoutSeconds seconds: $FilePath ($Description)"
        }

        $stdout = $stdOutTask.GetAwaiter().GetResult()
        $stderr = $stdErrTask.GetAwaiter().GetResult()
        $exitCode = $p.ExitCode
    } catch {
        try { if (-not $p.HasExited) { $p.Kill() } } catch {}
        throw
    } finally {
        $p.Dispose()
    }

    if (-not $AllowNonZero -and ($AcceptableExitCodes -notcontains $exitCode)) {
        $errMsg = "CRITICAL: Security command FAILED with exit code $exitCode ($Description).`nError: $stderr`nOutput: $stdout"
        throw $errMsg
    }

    return [PSCustomObject]@{
        ExitCode = $exitCode
        StandardOutput = $stdout
        StandardError = $stderr
        Success = ($AcceptableExitCodes -contains $exitCode)
    }
}

Log-Audit "Rollback initiated for repository: $RepoRoot, target worker: $WorkerName"

# 1. Load and Verify Provisioning Receipt and Journal
$receipt = $null
$receiptValid = $false
$journal = $null
$journalValid = $false

if (Test-Path -LiteralPath $receiptFile) {
    try {
        $receipt = Get-Content -LiteralPath $receiptFile -Raw | ConvertFrom-Json
        if ($receipt.schema_version -and $receipt.account_name) {
            $receiptValid = $true
            Log-Audit "Loaded verified provisioning receipt from: $receiptFile (Schema: $($receipt.schema_version))"
        } else {
            Log-Audit "[WARNING] Provisioning receipt schema invalid or incomplete."
        }
    } catch {
        Log-Audit "[ERROR] Corrupted provisioning receipt at ${receiptFile}: $_"
    }
}

if (Test-Path -LiteralPath $journalFile) {
    try {
        $journal = Get-Content -LiteralPath $journalFile -Raw | ConvertFrom-Json
        if ($journal.schema_version -and $journal.target_account) {
            $journalValid = $true
            Log-Audit "Loaded provisioning journal from: $journalFile (Run ID: $($journal.run_id), State: $($journal.state))"
        }
    } catch {
        Log-Audit "[ERROR] Corrupted provisioning journal at ${journalFile}: $_"
    }
}

# 2. State-Aware Account Removal Inspection
$user = Get-LocalUser -Name $WorkerName -ErrorAction SilentlyContinue

if ($PreflightOnly) {
    Write-Host "`n=== ROLLBACK PREFLIGHT DRY-RUN ===" -ForegroundColor Cyan
    Write-Host "Receipt valid: $receiptValid"
    Write-Host "Journal valid: $journalValid"
    Write-Host "Target Account '$WorkerName': $(if ($user) { "PRESENT (SID: $($user.SID.Value))" } else { "ABSENT" })"
    if ($receiptValid) {
        Write-Host "Entities in receipt: $(($receipt.modified_entities).Count)"
        foreach ($e in $receipt.modified_entities) {
            Write-Host "  - Path: $($e.path) (Action: $($e.action))"
        }
    } elseif ($journalValid) {
        Write-Host "Operations in journal: $(($journal.operations).Count)"
        foreach ($op in $journal.operations) {
            Write-Host "  - Operation: $($op.id) (Status: $($op.status))"
        }
    } else {
        Write-Host "No valid receipt or journal present on disk. Nothing to roll back."
    }
    Write-Host "Preflight dry-run completed. Zero system state modified." -ForegroundColor Green
    exit 0
}

$accountDeleted = $false
$expectedSID = if ($receiptValid -and $receipt.account_sid) { $receipt.account_sid } elseif ($journalValid -and $journal.target_sid) { $journal.target_sid } else { $null }

if ($user) {
    if ($null -ne $expectedSID -and ($user.SID.Value -eq $expectedSID)) {
        Log-Audit "Verified account '$WorkerName' was created by AEO provisioning run (SID: $($user.SID.Value)). Deleting account..."
        Remove-LocalUser -Name $WorkerName
        Log-Audit "Account '$WorkerName' deleted successfully."
        $accountDeleted = $true
    } elseif ($receiptValid -and ($receipt.created_account -eq $false)) {
        Log-Audit "[SAFEGUARD] Account '$WorkerName' was marked as pre-existing in receipt. Refusing to delete."
    } elseif ($null -ne $expectedSID -and ($user.SID.Value -ne $expectedSID)) {
        Log-Audit "[SAFEGUARD] Account SID '$($user.SID.Value)' DOES NOT MATCH expected SID '$expectedSID'. Refusing to delete potentially unrelated account."
    } else {
        Log-Audit "[SAFEGUARD] Missing or invalid receipt/journal. Refusing to delete account '$WorkerName' without verified provenance."
    }
} else {
    Log-Audit "Account '$WorkerName' is already absent."
}

# 3. Surgical, Non-Destructive ACL Reversion
Log-Audit "Evaluating filesystem ACL state across modified entities..."

$entitiesToProcess = @()
if ($receiptValid -and $receipt.modified_entities) {
    $entitiesToProcess = $receipt.modified_entities
} elseif ($journalValid) {
    # Construct entities from default paths if journal is present
    $entitiesToProcess = @(
        @{ name = "repo_root"; path = $RepoRoot },
        @{ name = "worktrees_dir"; path = (Join-Path $RepoRoot ".aeo\worktrees") },
        @{ name = "git_root"; path = (Join-Path $RepoRoot ".git") },
        @{ name = "git_info"; path = (Join-Path $RepoRoot ".git\info") },
        @{ name = "credential_file"; path = (Join-Path $RepoRoot ".git\info\.aeo_worker.cred") }
    )
} else {
    Log-Audit "[CRITICAL] Cannot safely determine which ACL changes or accounts belong to AEO without a valid receipt or journal."
    Log-Audit "Rollback aborted to prevent modifying unrelated system security descriptors."
    Write-Host @"
================================================================================
MANUAL RECOVERY INSTRUCTIONS (Missing or Corrupted Provisioning Record):
================================================================================
1. Inspect local accounts:
   Get-LocalUser -Name "$WorkerName"
2. If confirmed to be the isolated AEO worker account created for testing:
   Remove-LocalUser -Name "$WorkerName"
3. Inspect current filesystem ACLs:
   icacls "$RepoRoot"
   icacls "$RepoRoot\.aeo\worktrees"
   icacls "$RepoRoot\.git"
   icacls "$RepoRoot\.git\info"
4. To remove '$WorkerName' ACEs manually without affecting other users:
   icacls "<path>" /remove:d "$WorkerName"
   icacls "<path>" /remove:g "$WorkerName"
5. Remove DPAPI credential file if present:
   Remove-Item "$RepoRoot\.git\info\.aeo_worker.cred" -Force -ErrorAction SilentlyContinue
================================================================================
"@ -ForegroundColor Red
    throw "ABORT: Missing or corrupted provisioning receipt/journal. Manual recovery required."
}

$reversionResults = @()

foreach ($entity in $entitiesToProcess) {
    $targetPath = $entity.path
    if (-not (Test-Path -LiteralPath $targetPath)) {
        continue
    }

    $currentSddl = (Get-Acl -LiteralPath $targetPath).Sddl
    $postSddl = if ($entity.post_sddl) { $entity.post_sddl } else { $null }
    $preSddl = if ($entity.pre_sddl) { $entity.pre_sddl } else { $null }

    if ($ForceRestoreOriginalSnapshot -and ($receiptValid -or $journalValid)) {
        $backupFile = if ($receiptValid) { $receipt.acl_backup_file } else { $journal.acl_backup_file }
        if (Test-Path -LiteralPath $backupFile) {
            Log-Audit "[FORCE_RESTORE] Blanket restoration requested for $targetPath from $backupFile..."
            Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($targetPath, "/restore", $backupFile, "/Q") -Description "ACL snapshot restore"
            $status = "RestoredFromSnapshot"
        } else {
            $status = "SnapshotFileNotFound"
        }
    } elseif ($null -ne $postSddl -and $currentSddl -ne $postSddl) {
        # Independent modification detected after provisioning!
        Log-Audit "[INDEPENDENT_MODIFICATION_DETECTED] $targetPath current SDDL differs from post-provisioning SDDL."
        Log-Audit "Preserving unrelated ACL modifications. Surgically stripping only '$WorkerName' ACEs..."
        Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($targetPath, "/remove:d", $WorkerName, "/Q") -Description "Strip deny ACE" -AllowNonZero
        Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($targetPath, "/remove", $WorkerName, "/Q") -Description "Strip grant ACE" -AllowNonZero
        $status = "TargetedRemoval_PreservedIndependentModifications"
    } else {
        # Clean state: no subsequent modifications
        Log-Audit "Surgically stripping '$WorkerName' ACEs from $targetPath..."
        Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($targetPath, "/remove:d", $WorkerName, "/Q") -Description "Strip deny ACE" -AllowNonZero
        Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($targetPath, "/remove", $WorkerName, "/Q") -Description "Strip grant ACE" -AllowNonZero
        if ($entity.name -eq "worktrees_dir" -or $entity.name -eq "git_root") {
            # Re-enable inheritance on container if clean
            Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($targetPath, "/inheritance:e", "/Q") -Description "Re-enable inheritance" -AllowNonZero
        }
        $status = "CleanTargetedReversion"
    }

    $reversionResults += @{
        path = $targetPath
        status = $status
    }
}

# 4. Remove DPAPI Credential File
$credPath = Join-Path $RepoRoot ".git\info\.aeo_worker.cred"
if (Test-Path -LiteralPath $credPath) {
    Log-Audit "Removing DPAPI credential file '$credPath'..."
    Remove-Item -Force -LiteralPath $credPath
}

# 5. Archive Receipt and Journal (Preserve Audit Trail, Never Delete Evidence)
$tsArchive = (Get-Date).ToString("yyyyMMdd_HHmmss")
if (Test-Path -LiteralPath $receiptFile) {
    $archiveReceipt = Join-Path $stateDir "provisioning_receipt.json.rolledback_$tsArchive"
    Log-Audit "Archiving provisioning receipt to: $archiveReceipt"
    Move-Item -LiteralPath $receiptFile -Destination $archiveReceipt -Force
}
if (Test-Path -LiteralPath $journalFile) {
    $archiveJournal = Join-Path $stateDir "provisioning_journal.json.rolledback_$tsArchive"
    Log-Audit "Archiving provisioning journal to: $archiveJournal"
    Move-Item -LiteralPath $journalFile -Destination $archiveJournal -Force
}

# 6. Write Structured Rollback Receipt
$auditData = @{
    rollback_timestamp_utc = (Get-Date).ToUniversalTime().ToString("o")
    account_name = $WorkerName
    account_deleted = $accountDeleted
    receipt_was_valid = $receiptValid
    journal_was_valid = $journalValid
    force_snapshot_used = [bool]$ForceRestoreOriginalSnapshot
    reversion_results = $reversionResults
}
$auditData | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $auditJson -Encoding UTF8

Log-Audit "=== Rollback Completed Successfully (Idempotent & State-Preserved) ==="
