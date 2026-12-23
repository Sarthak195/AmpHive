# =============================================================================
# The production server, as the PowerShell scripts see it. Dot-source it:
#   . (Join-Path $PSScriptRoot "vm_target.ps1")
#
# This is the only place in PowerShell where a server address appears.
#
# The server's SSH host keys are pinned in deploy/config/prod_known_hosts, and
# StrictHostKeyChecking=yes refuses any machine with another key, or none on
# file, before anything is sent to it.
# =============================================================================
$VmUser       = "ubuntu"
$VmHost       = "mqtt.amphive.app"
$VmTarget     = "$VmUser@$VmHost"
$VmKeyFile    = Join-Path $HOME ".ssh\oci_amphive"
$VmStackDir   = "/home/ubuntu/amphive-relay"
$VmKnownHosts = Join-Path (Split-Path -Parent $PSScriptRoot) "config\prod_known_hosts"
$AppUrl       = "https://amphive.app"
$FirmwareUrl  = "https://fw.amphive.app:8443"

# Options for both ssh and scp. Reads $VmKeyFile when called, so a script can
# set another key first.
function Get-VmSshOptions {
    # ssh splits the UserKnownHostsFile value at spaces unless it is quoted.
    # Single quotes reach ssh intact from both Windows PowerShell and PowerShell 7.
    @(
        "-i", $VmKeyFile,
        "-o", "IdentitiesOnly=yes",
        "-o", "UserKnownHostsFile='$VmKnownHosts'",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "ConnectTimeout=15"
    )
}

# Stops the calling script when ssh, scp or the key is missing.
function Assert-VmAccess {
    $problem = $null
    foreach ($tool in "ssh", "scp") {
        if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
            $problem = "$tool not found - install the Windows OpenSSH client."
        }
    }
    if (-not (Test-Path -LiteralPath $VmKeyFile)) {
        $problem = "SSH key $VmKeyFile not found - copy the server key there (deploy/docs/new_device_setup.md)."
    }
    if ($problem) { Write-Host "ERROR: $problem" -ForegroundColor Red; exit 1 }
}
