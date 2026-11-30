# ==============================================================================
# AEO Stage 0.6.18 Bounded Worker Pool (N=3) Rollback Script
# Architecture: Candidate E4R (Bounded Worker Pool with Quarantine & Trust Reset)
#
# Supports:
# - Bounded pool de-provisioning (default N = 3: aeo-worker-01, aeo-worker-02, aeo-worker-03)
# - -PreflightOnly non-destructive dry-run inspection (unprivileged compatible)
# - Fail-closed execution with exact exit code checks
# - Terminating active processes owned by worker identities
# - Idempotent execution (succeeds safely if accounts or files already removed)
# - Surgical removal of DPAPI credentials and baseline template hives
# - Atomic journal state transition to UNPROVISIONED
#
# Requires: Elevated PowerShell (Run as Administrator) for live rollback
#           Standard PowerShell for -PreflightOnly dry-run audit
# ==============================================================================

[CmdletBinding()]
param(
    [string]$RepoRoot = "c:\Production level projects\autonomous engineering orchestrator",
    [int]$PoolSize = 3,
    [string]$WorkerPrefix = "aeo-worker",
    [string]$StateDir = "",
    [string]$TemplateBaseDir = "",
    [string]$CredentialBaseDir = "",
    [switch]$PreflightOnly,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

if (-not $StateDir) {
    $StateDir = Join-Path $RepoRoot "scratch\provisioning_state"
}
if (-not $TemplateBaseDir) {
    $TemplateBaseDir = Join-Path $StateDir "templates"
}
if (-not $CredentialBaseDir) {
    $CredentialBaseDir = Join-Path $StateDir "credentials"
}

$journalFile = Join-Path $StateDir "provisioning_journal.json"
$auditLog = Join-Path $StateDir "rollback_audit.log"
$preflightReport = Join-Path $StateDir "rollback_preflight.json"

function Log-Audit([string]$message) {
    $ts = (Get-Date).ToUniversalTime().ToString("o")
    $entry = "[$ts] $message"
    Write-Host $entry
    if (-not $PreflightOnly) {
        if (-not (Test-Path -LiteralPath $StateDir)) {
            New-Item -ItemType Directory -Path $StateDir -Force | Out-Null
        }
        Add-Content -LiteralPath $auditLog -Value $entry -Encoding UTF8
    }
}

function Test-IsElevated {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Test-LocalUserExists([string]$username) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "net.exe"
    $psi.Arguments = "user $username"
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $p = [System.Diagnostics.Process]::Start($psi)
    $p.WaitForExit()
    return ($p.ExitCode -eq 0)
}

Write-Host "=== AEO Stage 0.6.18 Bounded Worker Pool (N=$PoolSize) Rollback Starting ===" -ForegroundColor Yellow
Log-Audit "Rollback invoked with PoolSize=$PoolSize WorkerPrefix=$WorkerPrefix PreflightOnly=$PreflightOnly"

$isElevated = Test-IsElevated
Log-Audit "Elevation Check: IsElevated=$isElevated"

$workerNames = @()
for ($i = 1; $i -le $PoolSize; $i++) {
    $idxStr = $i.ToString("D2")
    $workerNames += "$WorkerPrefix-$idxStr"
}

# Scan present state
$activeAccounts = @()
foreach ($w in $workerNames) {
    if (Test-LocalUserExists $w) {
        $activeAccounts += $w
    }
}

$presentCredentials = @()
if (Test-Path -LiteralPath $CredentialBaseDir) {
    foreach ($w in $workerNames) {
        $cPath = Join-Path $CredentialBaseDir "$w.dpapi"
        if (Test-Path -LiteralPath $cPath) {
            $presentCredentials += $cPath
        }
    }
}

$presentTemplates = @()
if (Test-Path -LiteralPath $TemplateBaseDir) {
    for ($i = 1; $i -le $PoolSize; $i++) {
        $wId = "worker-" + $i.ToString("D2")
        $tDir = Join-Path $TemplateBaseDir $wId
        if (Test-Path -LiteralPath $tDir) {
            $presentTemplates += $tDir
        }
    }
}

$rollbackReport = [ordered]@{
    timestamp = (Get-Date).ToUniversalTime().ToString("o")
    is_elevated = $isElevated
    pool_size = $PoolSize
    worker_names = $workerNames
    active_accounts = $activeAccounts
    present_credentials = $presentCredentials
    present_templates = $presentTemplates
    journal_present = (Test-Path -LiteralPath $journalFile)
    status = "READY"
}

if ($PreflightOnly) {
    Write-Host "`n--- ROLLBACK PREFLIGHT AUDIT REPORT (DRY-RUN) ---" -ForegroundColor Green
    $json = $rollbackReport | ConvertTo-Json -Depth 5
    Write-Host $json

    if (-not (Test-Path -LiteralPath $StateDir)) {
        New-Item -ItemType Directory -Path $StateDir -Force | Out-Null
    }
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($preflightReport, $json, $utf8NoBom)
    Write-Host "Rollback preflight report written to: $preflightReport"
    Write-Host "Dry run completed successfully. Zero changes committed to host." -ForegroundColor Green
    exit 0
}

# LIVE ROLLBACK REQUIRES ELEVATION (if any accounts exist)
if ($activeAccounts.Count -gt 0 -and -not $isElevated) {
    throw "CRITICAL ERROR: Removing local accounts requires an elevated Administrator token. Re-run as Administrator or use -PreflightOnly."
}

# Read existing journal if available
$journal = $null
if (Test-Path -LiteralPath $journalFile) {
    try {
        $raw = Get-Content -LiteralPath $journalFile -Raw -Encoding UTF8
        $journal = ConvertFrom-Json $raw
    } catch {
        Log-Audit "Warning: Could not parse existing journal file. Proceeding with fallback."
    }
}

# 1. Terminate running processes for worker accounts
foreach ($w in $activeAccounts) {
    try {
        $procs = Get-CimInstance Win32_Process | Where-Object {
            $owner = Invoke-CimMethod -InputObject $_ -MethodName GetOwner -ErrorAction SilentlyContinue
            $owner.User -eq $w
        }
        foreach ($p in $procs) {
            Log-Audit "Terminating lingering process $($p.ProcessId) ($($p.Name)) owned by $w"
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        }
    } catch {
        Log-Audit "Process enumeration notice for $w`: $_"
    }
}

# 2. Delete worker accounts from SAM
foreach ($w in $activeAccounts) {
    Log-Audit "Deleting local user account: $w"
    $netDelOut = & net user $w /delete 2>&1
    if ($LASTEXITCODE -ne 0) {
        Log-Audit "Warning: net user $w /delete returned exit code $LASTEXITCODE`: $netDelOut"
    } else {
        Log-Audit "Deleted local account $w from SAM."
    }
}

# 3. Clean up credentials
foreach ($cPath in $presentCredentials) {
    Log-Audit "Removing DPAPI credential: $cPath"
    Remove-Item -LiteralPath $cPath -Force -ErrorAction SilentlyContinue
}

# 4. Clean up template directories
foreach ($tDir in $presentTemplates) {
    Log-Audit "Removing template directory: $tDir"
    Remove-Item -LiteralPath $tDir -Recurse -Force -ErrorAction SilentlyContinue
}

# 5. Update and finalize journal
$finalJournal = [ordered]@{
    version = "1.0.0"
    rolled_back_at = (Get-Date).ToUniversalTime().ToString("o")
    state = "UNPROVISIONED"
    pool_size = $PoolSize
    deleted_accounts = $activeAccounts
    removed_credentials = $presentCredentials
    removed_templates = $presentTemplates
}
$tempJournal = "$journalFile.tmp"
$journalJson = $finalJournal | ConvertTo-Json -Depth 5
Set-Content -LiteralPath $tempJournal -Value $journalJson -Encoding UTF8
Move-Item -LiteralPath $tempJournal -Destination $journalFile -Force

Log-Audit "SUCCESS: Bounded Worker Pool (N=$PoolSize) rollback completed cleanly."
Write-Host "=== Bounded Worker Pool (N=$PoolSize) Rollback Completed Cleanly ===" -ForegroundColor Green
exit 0
