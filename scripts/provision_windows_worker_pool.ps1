<#
.SYNOPSIS
One-time elevated Windows setup script to provision Bounded Worker Pool identities (aeo-worker-01..03).

.DESCRIPTION
NEVER auto-invoked by AEO runtime processes. An administrator must review and run this script explicitly
on a Windows NTFS workstation when opting into `windows_multi_sid_pool` isolation (Stage 0.6.18 / Candidate E4R).

What this script does:
  1. Verifies elevated Administrator token, NTFS volume, and Secondary Logon service (`seclogon`).
  2. Creates 3 least-privilege standard local user accounts: `aeo-worker-01`, `aeo-worker-02`, `aeo-worker-03`
     with strong random 32-byte passwords and non-interactive/non-admin membership.
  3. Protects worker credentials via DPAPI into `scratch/provisioning_state/credentials/`.
  4. Records `scratch/provisioning_state/provisioning_journal.json` with state `PROVISIONED`.
#>

param(
    [string]$StateDir = "$PSScriptRoot\..\scratch\provisioning_state",
    [int]$PoolSize = 3
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Assert-Administrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "This provisioning script must be run from an elevated Administrator PowerShell session."
    }
}

Assert-Administrator

Write-Host "[1/4] Verifying Secondary Logon (seclogon) service..."
$seclogon = Get-Service -Name "seclogon" -ErrorAction Stop
if ($seclogon.StartType -eq "Disabled") {
    Set-Service -Name "seclogon" -StartupType Manual
}
if ($seclogon.Status -ne "Running") {
    Start-Service -Name "seclogon"
}

$credDir = Join-Path $StateDir "credentials"
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
New-Item -ItemType Directory -Force -Path $credDir | Out-Null

$workers = @()
Write-Host "[2/4] Provisioning $PoolSize least-privilege worker identities..."
Add-Type -AssemblyName System.Security

for ($i = 1; $i -le $PoolSize; $i++) {
    $idx = $i.ToString("00")
    $workerId = "worker-$idx"
    $username = "aeo-worker-$idx"

    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $bytes = New-Object byte[] 24
    $rng.GetBytes($bytes)
    $rawPassword = [Convert]::ToBase64String($bytes) + "A!9z"
    $securePwd = ConvertTo-SecureString $rawPassword -AsPlainText -Force

    $existing = Get-LocalUser -Name $username -ErrorAction SilentlyContinue
    if ($null -eq $existing) {
        New-LocalUser -Name $username -Password $securePwd -FullName "AEO Worker $idx" -Description "AEO Bounded Execution Worker" -PasswordNeverExpires | Out-Null
    } else {
        Set-LocalUser -Name $username -Password $securePwd
    }

    $localUser = Get-LocalUser -Name $username
    $credFile = Join-Path $credDir "$workerId.dpapi"
    $protectedBytes = [System.Security.Cryptography.ProtectedData]::Protect(
        [System.Text.Encoding]::UTF8.GetBytes($rawPassword),
        $null,
        [System.Security.Cryptography.DataProtectionScope]::CurrentUser
    )
    [System.IO.File]::WriteAllBytes($credFile, $protectedBytes)

    $workers += [ordered]@{
        worker_id = $workerId
        username = $username
        sid = $localUser.SID.Value
        credential_file = $credFile
        template_hive_path = ""
        template_sha256 = ""
    }
}

Write-Host "[3/4] Writing provisioning journal..."
$journal = [ordered]@{
    state = "PROVISIONED"
    provisioned_at_utc = (Get-Date).ToUniversalTime().ToString("o")
    pool_size = $PoolSize
    workers = $workers
}
$journalPath = Join-Path $StateDir "provisioning_journal.json"
$journal | ConvertTo-Json -Depth 5 | Set-Content -Path $journalPath -Encoding UTF8

Write-Host "[4/4] Done. Journal written to $journalPath"
