# =============================================================================
# Create (or reset) a per-gateway MQTT account on the production broker.
#
# Username MUST equal the gateway_id: the broker ACL line
# `pattern readwrite amphive/gateways/%u/#` scopes each gateway to its own
# subtree (SECURITY.md section 3), so a matching username is what isolates one
# client site from another. Redeploys preserve these accounts (deploy.ps1
# never ships the broker files).
#
# Uploads deploy/scripts/relay_set_gateway_password.sh (the logic of the reset
# that was verified live on 2026-10-19) to /tmp on the production server and
# runs it over plain OpenSSH, with the password on STDIN only - never on any
# command line. That script's header explains the broker-side gotchas (blank
# lines vs. mosquitto_passwd, the inode-pinning bind mount,
# verify-by-subscribe). One of them shapes THIS file: on Windows the repo is
# checked out with CRLF (core.autocrlf) and bash chokes on CR, so an LF-only
# copy of the script is uploaded.
#
# Usage:
#   .\deploy\scripts\add_gateway_user.ps1 -GatewayId 1cc3abb4fb54
#       Generates a strong password and prints it ONCE; it is not stored
#       anywhere, so put it straight into the gateway: the setup portal's MQTT
#       field on a fresh/unjoined device only (the firmware opens the portal
#       only when it has no saved Wi-Fi or can't join it at boot), otherwise
#       mqtt_pwd for tools/gateway_provision/provision_nvs.py over USB.
#   .\deploy\scripts\add_gateway_user.ps1 -GatewayId 1cc3abb4fb54 -Password <pwd>
#       Uses yours (16-63 chars of [A-Za-z0-9_-]). It then sits in your
#       PowerShell history, which is why omitting -Password is preferred.
#
# For an existing account this RESETS the password: the gateway loses its
# broker login (expect it to be dropped at once) until its own NVS holds the
# new one, so have the USB tool ready. The remote script refuses (exit 9)
# while the database shows an active charging session on the gateway's plugs;
# -Force skips that check (e.g. to lock out a compromised gateway at once).
#
# Requires the Windows OpenSSH client (ssh + scp) and the server key
# ($HOME\.ssh\oci_amphive, or -KeyFile). The server address and the SSH
# options are in vm_target.ps1. The server's host key is pinned in
# deploy/config/prod_known_hosts: a machine with any other key is refused
# before anything is uploaded or the password is sent.
# The software agent uses the same account via .env AMPHIVE_MQTT_USER/PASS.
# =============================================================================
param(
    [Parameter(Mandatory = $true)][string]$GatewayId,
    [string]$Password,
    # Default: the key named in vm_target.ps1.
    [string]$KeyFile,
    # Reset an existing account even if the database shows an active charging
    # session on the gateway's plugs (or the check can't run).
    [switch]$Force
)

function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

# The id ends up in a remote command line and in grep patterns.
if ($GatewayId -notmatch '^[A-Za-z0-9_-]{1,63}$') {
    Fail "GatewayId may only contain [A-Za-z0-9_-] (1-63 chars)."
}

$generated = $false
if (-not $Password) {
    # 21 random bytes -> 28 chars of base64url ([A-Za-z0-9_-]), 168 bits.
    $bytes = New-Object byte[] 21
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    $Password = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_').TrimEnd('=')
    $generated = $true
}
# Same rule the remote script enforces: fits the firmware's 64-byte mqtt_pwd
# buffer and is safe to type into the setup portal.
if ($Password -notmatch '^[A-Za-z0-9_-]{16,63}$') {
    Fail "Password must be 16-63 chars of [A-Za-z0-9_-]."
}

. (Join-Path $PSScriptRoot "vm_target.ps1")
if ($KeyFile) { $VmKeyFile = $KeyFile }
Assert-VmAccess
$src = Join-Path $PSScriptRoot "relay_set_gateway_password.sh"
if (-not (Test-Path $src)) { Fail "$src not found." }

$target = $VmTarget
$sshOpts = Get-VmSshOptions
$remoteScript = "/tmp/relay_set_gateway_password.sh"

# LF-only, BOM-less copy for the server.
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) "relay_set_gateway_password.sh"
$text = [System.IO.File]::ReadAllText($src) -replace "`r`n", "`n"
[System.IO.File]::WriteAllText($tmp, $text, (New-Object System.Text.UTF8Encoding($false)))

Write-Host "Uploading the broker script to ${target}:$remoteScript ..." -ForegroundColor Cyan
& scp @sshOpts $tmp "${target}:$remoteScript"
$scpRc = $LASTEXITCODE
Remove-Item $tmp -ErrorAction SilentlyContinue
if ($scpRc -ne 0) { Fail "scp to $target failed (exit $scpRc) - nothing changed on the server." }

Write-Host "Setting the broker password for '$GatewayId' (sent over stdin) ..." -ForegroundColor Cyan
# The id (validated above) and the fixed --force flag are the only
# interpolated values.
$forceArg = if ($Force) { " --force" } else { "" }
$remoteCmd = 'bash {0} {1}{2}; rc=$?; rm -f {0}; exit $rc' -f $remoteScript, $GatewayId, $forceArg
$Password | & ssh @sshOpts $target $remoteCmd
$rc = $LASTEXITCODE

switch ($rc) {
    0 {
        Write-Host "Done. '$GatewayId' can now use amphive/gateways/$GatewayId/# on both listeners." -ForegroundColor Green
        if ($generated) {
            Write-Host ""
            Write-Host "MQTT password for $GatewayId (shown ONCE, not stored anywhere):" -ForegroundColor Yellow
            Write-Host "  $Password"
            Write-Host "Put it into the gateway now: the setup portal's MQTT field (fresh/unjoined device only), or mqtt_pwd in the USB provisioning file (tools/gateway_provision; the way to reach a deployed unit)."
        }
        exit 0
    }
    9 {
        Write-Host "Refused (see above): the database shows an active charging session on this gateway's plugs, or the check could not run. Nothing changed. A reset now would lock the gateway out mid-session; re-run once the session has ended, or with -Force after checking the CPO dashboard yourself." -ForegroundColor Red
        exit 9
    }
    { $_ -in 2, 3, 4, 5, 7 } {
        Write-Host "FAILED (remote exit $rc, see the output above) - the passwd file was NOT changed." -ForegroundColor Red
        exit $rc
    }
    6 {
        Write-Host "The passwd file WAS updated, but the broker reload or the verify failed (see above; the backup path is printed there)." -ForegroundColor Red
        if ($generated) { Write-Host "New password for $GatewayId (needed if you keep this change): $Password" -ForegroundColor Yellow }
        exit 6
    }
    8 {
        Write-Host "Write-back FAILED - restore the passwd file from the backup named above." -ForegroundColor Red
        exit 8
    }
    255 {
        Write-Host "ssh failed (connection or authentication, exit 255). If it dropped mid-run, check $VmStackDir/config/mosquitto_passwd on the server." -ForegroundColor Red
        exit 255
    }
    default {
        Write-Host "Unexpected exit $rc - check the output above and the passwd file on the server." -ForegroundColor Red
        exit 1
    }
}
