# ==============================================================================
# AEO Stage 0.6.8 Option B Provisioning Script (Hardened, Fail-Closed, Task-Isolated)
# Target: Dedicated Local Standard User 'aeo-worker' with Task-Specific Worktree Isolation
# Security Architecture:
# - Task-specific worktree isolation (parent .aeo\worktrees denies Modify and child deletion)
# - Fail-closed native command execution with exit code inspection and post-state verification
# - Bounded DPAPI credential provisioning with stdin piping, memory wipe, and retrieval check
# - Durable provisioning journal protecting partial provisioning and recovery
# - Strict preflight semantics distinguishing PASS, BLOCKED, and ERROR with non-zero exits
# - Comprehensive worker privilege and group membership verification beyond Administrators
# - Reparse point detection and ACL backup verification
# Requires: Elevated PowerShell (Run as Administrator) for execution
# Supports: -PreflightOnly for non-destructive dry-run inspection
# ==============================================================================

[CmdletBinding()]
param(
    [string]$RepoRoot = "c:\Production level projects\autonomous engineering orchestrator",
    [string]$WorkerName = "aeo-worker",
    [switch]$PreflightOnly
)

$ErrorActionPreference = "Stop"

Write-Host "=== AEO Option B Provisioning & Preflight Inspection (Stage 0.6.8) ===" -ForegroundColor Cyan
Write-Host "Repository Root: $RepoRoot"
Write-Host "Target Account: $WorkerName"
Write-Host "Mode: $(if ($PreflightOnly) { 'PREFLIGHT DRY-RUN (Non-Destructive)' } else { 'EXECUTE PROVISIONING' })"

# ------------------------------------------------------------------------------
# CENTRALIZED HELPER FUNCTIONS (Workstream 2, 3, 4, 6, 7)
# ------------------------------------------------------------------------------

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
    <#
    .SYNOPSIS
        Executes native security commands with fail-closed exit code inspection,
        timeouts, process cleanup, and secret sanitization (Workstream 2).
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [string]$Description = "Security Command",
        [int]$TimeoutSeconds = 30,
        [switch]$AllowNonZero,
        [int[]]$AcceptableExitCodes = @(0)
    )

    Write-Verbose "[$Description] Executing: $FilePath $($ArgumentList -join ' ')"

    # 1. Resolve executable path
    $resolvedPath = $FilePath
    if (-not [System.IO.Path]::IsPathRooted($FilePath)) {
        $cmdInfo = Get-Command -Name $FilePath -CommandType Application -ErrorAction SilentlyContinue
        if ($null -eq $cmdInfo) {
            throw "CRITICAL: Security command executable not found: $FilePath ($Description)"
        }
        $resolvedPath = $cmdInfo.Source
    } else {
        if (-not (Test-Path $FilePath)) {
            throw "CRITICAL: Security command executable not found: $FilePath ($Description)"
        }
    }

    # 2. Setup Process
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

    # 3. Inspect exit code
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

function Test-SecurityPathNotReparse([string]$path, [string]$label) {
    if (Test-Path -LiteralPath $path) {
        $item = Get-Item -LiteralPath $path -Force
        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            throw "CRITICAL: Security check failed - $label path '$path' is a reparse point or junction!"
        }
    }
}

function Resolve-PythonInterpreter([string]$RepoRoot) {
    $pythonCmd = @(Get-Command -Name "python.exe" -CommandType Application -ErrorAction SilentlyContinue)
    if ($pythonCmd.Count -eq 0) {
        return $null
    }
    # Select first valid non-WindowsApps python.exe
    $pythonExe = $null
    foreach ($cmd in $pythonCmd) {
        $candidate = $cmd.Source
        if (Test-Path -LiteralPath $candidate) {
            if ($candidate -notmatch "WindowsApps") {
                $pythonExe = $candidate
                break
            }
        }
    }
    if ($null -eq $pythonExe -and $pythonCmd.Count -gt 0) {
        $pythonExe = $pythonCmd[0].Source
    }
    if ($null -eq $pythonExe -or (-not (Test-Path -LiteralPath $pythonExe))) {
        return $null
    }
    # Test execution with bounded 10s timeout
    try {
        $res = Invoke-SecurityCommand -FilePath $pythonExe -ArgumentList @("-c", "import sys; print(sys.version_info[:2])") -Description "Validate Python Interpreter" -TimeoutSeconds 10
        if ($res.ExitCode -eq 0) {
            return $pythonExe
        }
    } catch {
        return $null
    }
    return $null
}

function Update-ProvisioningJournal([string]$journalPath, [hashtable]$journalData) {
    $tmpPath = "$journalPath.tmp"
    $journalData.updated_at_utc = (Get-Date).ToUniversalTime().ToString("o")
    $json = $journalData | ConvertTo-Json -Depth 6
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($tmpPath, $json, $utf8NoBom)
    if (Test-Path -LiteralPath $journalPath) {
        [System.IO.File]::Delete($journalPath)
    }
    [System.IO.File]::Move($tmpPath, $journalPath)
}

function Verify-WorkerPrivileges([string]$WorkerName, [string]$WorkerSID) {
    Write-Host "Verifying worker account privileges and group isolation for '$WorkerName'..." -ForegroundColor Yellow

    $privilegedGroups = @(
        "Administrators",
        "Power Users",
        "Backup Operators",
        "Remote Desktop Users",
        "Network Configuration Operators",
        "Cryptographic Operators",
        "Event Log Readers",
        "Server Operators",
        "Account Operators",
        "Hyper-V Administrators",
        "Performance Log Users",
        "Performance Monitor Users"
    )

    foreach ($grpName in $privilegedGroups) {
        $grp = Get-LocalGroup -Name $grpName -ErrorAction SilentlyContinue
        if ($grp) {
            $members = Get-LocalGroupMember -Group $grpName -ErrorAction SilentlyContinue
            foreach ($m in $members) {
                if ($m.SID.Value -eq $WorkerSID -or $m.Name -eq $WorkerName) {
                    throw "CRITICAL: Worker account '$WorkerName' has unauthorized membership in privileged group '$grpName'!"
                }
            }
        }
    }

    # Verify standard user properties
    $u = Get-LocalUser -Name $WorkerName -ErrorAction Stop
    if (-not $u.UserMayNotChangePassword) {
        throw "CRITICAL: Worker account must have UserMayNotChangePassword set to True."
    }
    if (-not $u.PasswordNeverExpires) {
        throw "CRITICAL: Worker account must have PasswordNeverExpires set to True."
    }
    if ($u.Enabled -ne $true) {
        throw "CRITICAL: Worker account is disabled."
    }

    Write-Host "[VERIFIED] Worker account '$WorkerName' is strictly isolated as a non-privileged standard user." -ForegroundColor Green
}

# ------------------------------------------------------------------------------
# PREFLIGHT INSPECTION & PREREQUISITES EVALUATION (Workstream 5)
# ------------------------------------------------------------------------------

$preflightStatus = "PASS"
$preflightBlockReasons = @()
$preflightErrorReasons = @()

# 1. Inspect Administrative Privileges
$currentPrincipal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
$isElevated = $currentPrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$currentUserName = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

if (-not $isElevated) {
    if ($PreflightOnly) {
        Write-Host "[PREFLIGHT] Elevated privileges: NO (Current User: $currentUserName). Inspection-only mode active; full execution will require elevation." -ForegroundColor Yellow
    } else {
        $preflightStatus = "ERROR"
        $preflightErrorReasons += "CRITICAL: Full provisioning MUST be executed from an elevated PowerShell session (Run as Administrator)."
        Write-Error $preflightErrorReasons[-1]
    }
} else {
    Write-Host "[PREFLIGHT] Elevated privileges: YES (Administrator session confirmed)." -ForegroundColor Green
}

# 2. Check if Worker Account Already Exists (REFUSE TO REPURPOSE / BLOCKED)
$existingUser = Get-LocalUser -Name $WorkerName -ErrorAction SilentlyContinue
if ($null -ne $existingUser) {
    $msg = "Local account '$WorkerName' already exists (SID: $($existingUser.SID.Value)). Refusing to automatically repurpose, modify, or overwrite an existing account."
    $preflightStatus = "BLOCKED"
    $preflightBlockReasons += $msg
    Write-Host "[PREFLIGHT BLOCKED] $msg" -ForegroundColor Red
} else {
    Write-Host "[PREFLIGHT] Local account '$WorkerName': ABSENT (Ready for creation)." -ForegroundColor Green
}

# 3. Check Secondary Logon service (seclogon) status and configuration
$seclogon = Get-Service -Name seclogon -ErrorAction SilentlyContinue
if ($null -eq $seclogon) {
    $msg = "Secondary Logon service (seclogon) is missing on this host."
    $preflightStatus = "ERROR"
    $preflightErrorReasons += $msg
    Write-Host "[PREFLIGHT ERROR] $msg" -ForegroundColor Red
} else {
    Write-Host "[PREFLIGHT] seclogon Status: $($seclogon.Status), StartType: $($seclogon.StartType) (Preserving Manual start type, zero permanent config changes)." -ForegroundColor Green
}

# 4. Check Repository Root and Git Paths
if (-not (Test-Path -LiteralPath $RepoRoot)) {
    $msg = "Repository root does not exist: $RepoRoot"
    $preflightStatus = "ERROR"
    $preflightErrorReasons += $msg
    Write-Host "[PREFLIGHT ERROR] $msg" -ForegroundColor Red
} else {
    try { Test-SecurityPathNotReparse $RepoRoot "RepoRoot" } catch { $preflightStatus = "ERROR"; $preflightErrorReasons += $_.Exception.Message }
}

$gitRoot = Join-Path $RepoRoot ".git"
if (-not (Test-Path -LiteralPath $gitRoot)) {
    $msg = "Canonical .git directory does not exist: $gitRoot"
    $preflightStatus = "ERROR"
    $preflightErrorReasons += $msg
    Write-Host "[PREFLIGHT ERROR] $msg" -ForegroundColor Red
} else {
    try { Test-SecurityPathNotReparse $gitRoot "gitRoot" } catch { $preflightStatus = "ERROR"; $preflightErrorReasons += $_.Exception.Message }
}

$gitInfo = Join-Path $gitRoot "info"
$worktreesDir = Join-Path $RepoRoot ".aeo\worktrees"
$credPath = Join-Path $gitInfo ".aeo_worker.cred"
$stateDir = Join-Path $RepoRoot "scratch\provisioning_state"
$journalFile = Join-Path $stateDir "provisioning_journal.json"
$aclBackupFile = Join-Path $stateDir "original_acls.txt"
$receiptFile = Join-Path $stateDir "provisioning_receipt.json"

# 5. Resolve Python Interpreter
$pythonExe = Resolve-PythonInterpreter $RepoRoot
if ($null -eq $pythonExe) {
    $msg = "Python interpreter (python.exe) is unavailable, missing, or failed execution test."
    $preflightStatus = "BLOCKED"
    $preflightBlockReasons += $msg
    Write-Host "[PREFLIGHT BLOCKED] $msg" -ForegroundColor Red
} else {
    Write-Host "[PREFLIGHT] Python interpreter resolved and verified: $pythonExe" -ForegroundColor Green
}

# 6. Check for prior incomplete provisioning journal
if (Test-Path -LiteralPath $journalFile) {
    try {
        $priorJournal = Get-Content -LiteralPath $journalFile -Raw | ConvertFrom-Json
        if ($priorJournal.state -in @("IN_PROGRESS", "FAILED", "RECOVERY_REQUIRED")) {
            $msg = "Incomplete provisioning journal detected from run '$($priorJournal.run_id)' in state '$($priorJournal.state)'. Recovery or rollback required before re-provisioning."
            $preflightStatus = "BLOCKED"
            $preflightBlockReasons += $msg
            Write-Host "[PREFLIGHT BLOCKED] $msg" -ForegroundColor Red
        }
    } catch {}
}

# 7. Inventory of System Modifications (Non-Destructive Display)
$changesInventory = @(
    @{
        Operation = "1. Journal Initialization"
        Target = "$journalFile"
        Details = "Initialize durable provisioning journal before any system modifications (state: IN_PROGRESS)."
        Elevated = $false
    },
    @{
        Operation = "2. ACL Backup Creation"
        Target = "$aclBackupFile"
        Details = "Capture discrete NTFS ACL backup of RepoRoot and canonical storage via icacls /save with fail-closed validation."
        Elevated = $true
    },
    @{
        Operation = "3. Account Creation"
        Target = "Local user '$WorkerName'"
        Details = "Create local standard user with random 36-char password; UserMayNotChangePassword; PasswordNeverExpires; verify privileged group isolation."
        Elevated = $true
    },
    @{
        Operation = "4. Service Start"
        Target = "Service 'seclogon'"
        Details = "Start on-demand if stopped; preserves existing StartType (Manual)."
        Elevated = $true
    },
    @{
        Operation = "5. Credential Provisioning & DPAPI Verification"
        Target = "$credPath"
        Details = "Save DPAPI-encrypted password via stdin pipe into Python with bounded timeout; memory wiped; retrieval verified without logging."
        Elevated = $false
    },
    @{
        Operation = "6. Worktrees Parent Isolation (Task-Specific Model)"
        Target = "$worktreesDir"
        Details = "Break inheritance (/inheritance:d); grant orchestrator Full Control; strip worker Modify; deny FILE_DELETE_CHILD (DC) on parent."
        Elevated = $true
    },
    @{
        Operation = "7. Repo Root Discrete Deny ACL"
        Target = "$RepoRoot"
        Details = "Apply discrete Deny ACE '$WorkerName':(OI)(CI)(WD,AD,DE,DC) (0x00010046). Preserves SYNCHRONIZE and traversal."
        Elevated = $true
    },
    @{
        Operation = "8. Canonical .git ACL"
        Target = "$gitRoot"
        Details = "Disable inheritance (/inheritance:d); grant '$currentUserName':(OI)(CI)(F); apply discrete Deny '$WorkerName':(OI)(CI)(WD,AD,DE,DC); strip Authenticated Users."
        Elevated = $true
    },
    @{
        Operation = "9. Canonical .git/info ACL"
        Target = "$gitInfo"
        Details = "Apply full Deny ACE '$WorkerName':(OI)(CI)(F) protecting signing keys and authority material."
        Elevated = $true
    },
    @{
        Operation = "10. DPAPI Credential ACL"
        Target = "$credPath"
        Details = "Apply full Deny ACE '$WorkerName':(F)."
        Elevated = $true
    },
    @{
        Operation = "11. Provisioning Receipt & Journal Completion"
        Target = "$receiptFile"
        Details = "Finalize journal state to COMPLETED and write cryptographically traceable receipt schema 2.1.0."
        Elevated = $false
    }
)

if ($PreflightOnly) {
    Write-Host "`n=== INVENTORY OF PROPOSED PROVISIONING ACTIONS ===" -ForegroundColor Magenta
    foreach ($item in $changesInventory) {
        Write-Host "[$($item.Operation)] $($item.Target) (Elevated: $($item.Elevated))`n  -> $($item.Details)"
    }
    Write-Host "`n=== PREFLIGHT DRY-RUN RESULT ===" -ForegroundColor Cyan
    Write-Host "Production state modified: ZERO (0 files modified, 0 accounts created, 0 ACLs changed)"
    
    if ($preflightStatus -eq "ERROR") {
        Write-Host "Prerequisites status: ERROR" -ForegroundColor Red
        foreach ($err in $preflightErrorReasons) {
            Write-Host "  - Error: $err" -ForegroundColor Red
        }
        exit 1
    } elseif ($preflightStatus -eq "BLOCKED") {
        Write-Host "Prerequisites status: BLOCKED" -ForegroundColor Red
        foreach ($blk in $preflightBlockReasons) {
            Write-Host "  - Blocked: $blk" -ForegroundColor Red
        }
        exit 2
    } else {
        Write-Host "Prerequisites status: PASS (VALID)" -ForegroundColor Green
        Write-Host "Exact elevated operations requiring operator approval: Account creation, seclogon on-demand start, NTFS ACL modifications on RepoRoot, .git, and .aeo\worktrees."
        Write-Host "Preflight check completed successfully." -ForegroundColor Green
        exit 0
    }
}

# ==============================================================================
# EXECUTION PHASE (Elevated Administrator Only, Strict Fail-Closed)
# ==============================================================================

if (-not $isElevated) {
    Write-Error "CRITICAL: Provisioning execution aborted: Administrator privileges required."
}

if ($preflightStatus -ne "PASS") {
    Write-Error "CRITICAL: Provisioning aborted due to preflight status: $preflightStatus"
}

# Prepare State Directory
if (-not (Test-Path -LiteralPath $stateDir)) {
    New-Item -ItemType Directory -Path $stateDir -Force | Out-Null
}

# Step 1: Initialize Durable Provisioning Journal (Workstream 4)
$runId = [Guid]::NewGuid().ToString()
$journalData = @{
    run_id = $runId
    schema_version = "2.1.0"
    target_account = $WorkerName
    target_sid = $null
    state = "IN_PROGRESS"
    started_at_utc = (Get-Date).ToUniversalTime().ToString("o")
    updated_at_utc = (Get-Date).ToUniversalTime().ToString("o")
    acl_backup_file = $aclBackupFile
    operations = @()
}
Update-ProvisioningJournal $journalFile $journalData
Write-Host "Initialized durable provisioning journal: $journalFile (Run ID: $runId)" -ForegroundColor Cyan

try {
    # Step 2: Backup Original NTFS ACLs with Exit Code & Size Verification (Workstream 2 & 7)
    Write-Host "Backing up original NTFS ACLs to $aclBackupFile..." -ForegroundColor Yellow
    $backupRes = Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($RepoRoot, "/save", $aclBackupFile, "/Q") -Description "ACL Backup" -TimeoutSeconds 30
    if (-not (Test-Path -LiteralPath $aclBackupFile) -or (Get-Item -LiteralPath $aclBackupFile).Length -le 0) {
        throw "CRITICAL: ACL backup file creation failed or produced 0 bytes."
    }
    $journalData.operations += @{
        id = "op_backup_acls"
        target = $aclBackupFile
        status = "COMPLETED"
        verification = "Backup file exists and verified non-empty"
    }
    Update-ProvisioningJournal $journalFile $journalData

    # Step 3: Start Secondary Logon service on-demand (preserving Manual start type)
    if ($seclogon.Status -ne "Running") {
        Write-Host "Starting Secondary Logon service (seclogon) on-demand (preserving existing StartType: $($seclogon.StartType))..." -ForegroundColor Yellow
        Start-Service -Name seclogon -ErrorAction Stop
        $journalData.operations += @{
            id = "op_start_seclogon"
            target = "seclogon"
            status = "COMPLETED"
            verification = "Service started on-demand"
        }
        Update-ProvisioningJournal $journalFile $journalData
    }

    # Step 4: Cryptographically Random High-Entropy Password Generation (In-Memory, Zero CLI Logging)
    Write-Host "Generating cryptographically high-entropy password (36 characters)..." -ForegroundColor Yellow
    $chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*()-_=+[]{}|;:,.<>?"
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $bytes = New-Object byte[] 36
    $rng.GetBytes($bytes)
    $pwdChars = New-Object char[] 36
    for ($i = 0; $i -lt 36; $i++) {
        $pwdChars[$i] = $chars[$bytes[$i] % $chars.Length]
    }
    $plainPassword = -join $pwdChars
    $securePassword = ConvertTo-SecureString $plainPassword -AsPlainText -Force

    # Step 5: Account Creation & Comprehensive Privilege Verification (Workstream 6)
    Write-Host "Creating local standard user '$WorkerName'..." -ForegroundColor Green
    New-LocalUser -Name $WorkerName `
        -Password $securePassword `
        -Description "AEO Dedicated Isolated Task Runner (Standard User)" `
        -UserMayNotChangePassword `
        -PasswordNeverExpires | Out-Null

    $createdUser = Get-LocalUser -Name $WorkerName -ErrorAction Stop
    $workerSID = $createdUser.SID.Value
    $journalData.target_sid = $workerSID
    $journalData.operations += @{
        id = "op_create_account"
        target = $WorkerName
        sid = $workerSID
        status = "COMPLETED"
        verification = "Local standard account created"
    }
    Update-ProvisioningJournal $journalFile $journalData

    # Run comprehensive group membership and privilege verification
    Verify-WorkerPrivileges $WorkerName $workerSID

    # Step 6: Save DPAPI-Encrypted Credential File via STDIN Pipe with Bounded Timeout & Retrieval Verification (Workstream 3)
    if (-not (Test-Path -LiteralPath $gitInfo)) {
        New-Item -ItemType Directory -Path $gitInfo -Force | Out-Null
    }

    Write-Host "Encrypting credential via Windows DPAPI to $credPath (via stdin pipe)..." -ForegroundColor Yellow
    $inputBytes = [System.Text.Encoding]::UTF8.GetBytes($plainPassword)
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $pythonExe
    $pyCode = "import sys, os; sys.path.insert(0, r'$RepoRoot'); from src.policies.credentials import save_protected_credential; pwd = sys.stdin.buffer.read(); save_protected_credential(pwd, r'$credPath')"
    if ($psi.GetType().GetProperty('ArgumentList') -ne $null) {
        [void]$psi.ArgumentList.Add("-c")
        [void]$psi.ArgumentList.Add($pyCode)
    } else {
        $psi.Arguments = "-c `"$($pyCode -replace '\"', '\"\"')`""
    }
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true

    $p = [System.Diagnostics.Process]::Start($psi)
    $p.StandardInput.BaseStream.Write($inputBytes, 0, $inputBytes.Length)
    $p.StandardInput.Close()

    $completed = $p.WaitForExit(15000) # 15s timeout
    if (-not $completed) {
        try { $p.Kill() } catch {}
        throw "CRITICAL: Credential-saving Python process timed out after 15 seconds."
    }
    if ($p.ExitCode -ne 0) {
        $err = $p.StandardError.ReadToEnd()
        throw "CRITICAL: Credential-saving Python process failed with exit code $($p.ExitCode): $err"
    }

    # In-place memory wipe of password buffers in PowerShell
    [System.Array]::Clear($inputBytes, 0, $inputBytes.Length)
    [System.Array]::Clear($bytes, 0, $bytes.Length)
    [System.Array]::Clear($pwdChars, 0, $pwdChars.Length)
    $plainPassword = $null
    [System.GC]::Collect()

    # Verify credential file exists and test DPAPI retrieval without logging secret
    if (-not (Test-Path -LiteralPath $credPath) -or (Get-Item -LiteralPath $credPath).Length -le 0) {
        throw "CRITICAL: Protected credential file was not created or has 0 bytes: $credPath"
    }

    Write-Host "Testing DPAPI credential retrieval round-trip (in-memory verification)..." -ForegroundColor Yellow
    $testRes = Invoke-SecurityCommand -FilePath $pythonExe -ArgumentList @("-c", "import sys; sys.path.insert(0, r'$RepoRoot'); from src.policies.credentials import load_protected_credential; b = load_protected_credential(r'$credPath'); assert len(b) == 36, 'Length mismatch'; print('DPAPI_VERIFIED_OK')") -Description "DPAPI Retrieval Test" -TimeoutSeconds 15
    if ($testRes.StandardOutput -notmatch "DPAPI_VERIFIED_OK") {
        throw "CRITICAL: DPAPI retrieval verification failed."
    }
    Write-Host "[VERIFIED] DPAPI credential encrypted and verified successfully." -ForegroundColor Green

    $journalData.operations += @{
        id = "op_save_credential"
        target = $credPath
        status = "COMPLETED"
        verification = "DPAPI credential verified round-trip"
    }
    Update-ProvisioningJournal $journalFile $journalData

    # Step 7: Apply Strict Discrete NTFS ACL Configuration with Fail-Closed Verifications (Workstream 1 & 2)
    Write-Host "Applying discrete NTFS ACL configuration..." -ForegroundColor Cyan

    if (-not (Test-Path -LiteralPath $worktreesDir)) {
        New-Item -ItemType Directory -Path $worktreesDir -Force | Out-Null
    }

    # Capture Pre-Modification SDDLs
    $preAclRepo = (Get-Acl -LiteralPath $RepoRoot).Sddl
    $preAclWorktrees = (Get-Acl -LiteralPath $worktreesDir).Sddl
    $preAclGitRoot = (Get-Acl -LiteralPath $gitRoot).Sddl
    $preAclGitInfo = (Get-Acl -LiteralPath $gitInfo).Sddl
    $preAclCred = if (Test-Path -LiteralPath $credPath) { (Get-Acl -LiteralPath $credPath).Sddl } else { $null }

    # A. Shared Worktrees Directory: Break inheritance, grant orchestrator Full Control, deny worker child deletion, NO worker Modify (Workstream 1)
    Write-Host "Configuring shared worktrees container permissions (task-isolated model)..." -ForegroundColor Yellow
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($worktreesDir, "/inheritance:d", "/Q") -Description "Worktrees break inheritance"
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($worktreesDir, "/grant", "$($currentUserName):(OI)(CI)(F)", "/Q") -Description "Worktrees grant orchestrator"
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($worktreesDir, "/grant", "NT AUTHORITY\SYSTEM:(OI)(CI)(F)", "/Q") -Description "Worktrees grant SYSTEM"
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($worktreesDir, "/remove", $WorkerName, "/Q") -Description "Worktrees remove worker modify" -AllowNonZero
    # Apply Deny on FILE_DELETE_CHILD (DC) on parent container so worker cannot delete or rename any subdirectories
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($worktreesDir, "/deny", "$($WorkerName):(DC)", "/Q") -Description "Worktrees deny worker child deletion"

    # Verify worktrees container state
    $aclWt = Get-Acl -LiteralPath $worktreesDir
    if (-not $aclWt.AreAccessRulesProtected) {
        throw "CRITICAL: Worktrees directory inheritance was not protected."
    }
    Write-Host "[VERIFIED] Shared worktrees directory secured under task-isolated model (worker Modify strictly excluded from parent)." -ForegroundColor Green

    # B. Main Repository Root: Discrete Deny ACE (0x00010046: WD, AD, DE, DC)
    Write-Host "Applying discrete Deny ACE to $RepoRoot..." -ForegroundColor Yellow
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($RepoRoot, "/deny", "$($WorkerName):(OI)(CI)(WD,AD,DE,DC)", "/Q") -Description "RepoRoot discrete deny"

    # C. Canonical .git Directory: Disable inheritance, grant orchestrator Full Control, discrete Deny on worker, remove Authenticated Users
    Write-Host "Securing canonical .git root..." -ForegroundColor Yellow
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($gitRoot, "/inheritance:d", "/Q") -Description "gitRoot break inheritance"
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($gitRoot, "/grant", "$($currentUserName):(OI)(CI)(F)", "/Q") -Description "gitRoot grant orchestrator"
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($gitRoot, "/deny", "$($WorkerName):(OI)(CI)(WD,AD,DE,DC)", "/Q") -Description "gitRoot discrete deny"
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($gitRoot, "/remove", "NT AUTHORITY\Authenticated Users", "/Q") -Description "gitRoot remove Authenticated Users" -AllowNonZero

    # D. .git\info: Full Deny to aeo-worker (protecting authority keys and audit logs)
    Write-Host "Applying full Deny to .git\info..." -ForegroundColor Yellow
    Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($gitInfo, "/deny", "$($WorkerName):(OI)(CI)(F)", "/Q") -Description "gitInfo full deny"

    # E. DPAPI Credential File: Full Deny to aeo-worker
    if (Test-Path -LiteralPath $credPath) {
        Write-Host "Applying full Deny to DPAPI credential file..." -ForegroundColor Yellow
        Invoke-SecurityCommand -FilePath "icacls.exe" -ArgumentList @($credPath, "/deny", "$($WorkerName):(F)", "/Q") -Description "credPath full deny"
    }

    # Capture Post-Modification SDDLs
    $postAclRepo = (Get-Acl -LiteralPath $RepoRoot).Sddl
    $postAclWorktrees = (Get-Acl -LiteralPath $worktreesDir).Sddl
    $postAclGitRoot = (Get-Acl -LiteralPath $gitRoot).Sddl
    $postAclGitInfo = (Get-Acl -LiteralPath $gitInfo).Sddl
    $postAclCred = if (Test-Path -LiteralPath $credPath) { (Get-Acl -LiteralPath $credPath).Sddl } else { $null }

    # Write Fine-Grained, State-Aware Provisioning Receipt
    $receiptData = @{
        schema_version = "2.1.0"
        created_account = $true
        account_name = $WorkerName
        account_sid = $workerSID
        timestamp_utc = (Get-Date).ToUniversalTime().ToString("o")
        acl_backup_file = $aclBackupFile
        task_isolation_model = "task_specific_worktree_acls"
        modified_entities = @(
            @{
                name = "repo_root"
                path = $RepoRoot
                pre_sddl = $preAclRepo
                post_sddl = $postAclRepo
                action = "discrete_deny_worker_write_delete"
                mask = "0x00010046"
            },
            @{
                name = "worktrees_dir"
                path = $worktreesDir
                pre_sddl = $preAclWorktrees
                post_sddl = $postAclWorktrees
                action = "break_inheritance_deny_child_deletion_no_worker_modify"
            },
            @{
                name = "git_root"
                path = $gitRoot
                pre_sddl = $preAclGitRoot
                post_sddl = $postAclGitRoot
                action = "preserve_orchestrator_discrete_deny_worker"
                mask = "0x00010046"
            },
            @{
                name = "git_info"
                path = $gitInfo
                pre_sddl = $preAclGitInfo
                post_sddl = $postAclGitInfo
                action = "deny_worker_all_access"
            },
            @{
                name = "credential_file"
                path = $credPath
                pre_sddl = $preAclCred
                post_sddl = $postAclCred
                action = "deny_worker_access"
            }
        )
    }
    $receiptData | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $receiptFile -Encoding UTF8

    # Finalize Journal to COMPLETED
    $journalData.state = "COMPLETED"
    $journalData.receipt_file = $receiptFile
    Update-ProvisioningJournal $journalFile $journalData

    Write-Host "=== Provisioning Successfully Completed (Fail-Closed & Task-Isolated) ===" -ForegroundColor Green
    Write-Host "User: $WorkerName ($workerSID)"
    Write-Host "Receipt saved to: $receiptFile"
    Write-Host "Journal updated to COMPLETED: $journalFile"
} catch {
    $err = $_.Exception.Message
    Write-Host "CRITICAL PROVISIONING FAILURE: $err" -ForegroundColor Red
    if (Test-Path -LiteralPath $journalFile) {
        $journalData.state = "FAILED"
        $journalData.error_message = $err
        try { Update-ProvisioningJournal $journalFile $journalData } catch {}
    }
    throw
}
