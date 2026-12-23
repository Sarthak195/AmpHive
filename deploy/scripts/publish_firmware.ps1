# =============================================================================
# Publish the built (signed) gateway firmware image on the production server.
#
# Copies firmware/build/amphive-gateway.bin over SSH into the server's firmware
# volume under a versioned name (version read from PROJECT_VER in
# firmware/CMakeLists.txt), checks that it downloads from the firmware address
# in vm_target.ps1 with the right length, and prints the
# firmware-release registration call (feat/ota-version-picker, 2026-08-02) so
# the version shows up in the CPO portal's OTA dropdown, plus the raw
# admin-only OTA-trigger call for a direct/unregistered push. It does NOT
# register the release or trigger the OTA itself. An image of the same version
# already on the server is replaced.
#
# Without SSH: the admin console's "Upload image" (Firmware releases) does the
# same and registers the release as well.
#
# The image must be the SIGNED build output (the default amphive-gateway.bin;
# never amphive-gateway-unsigned.bin) - firmware >= 1.4.0 rejects unsigned
# images. Full runbook: deploy/docs/ota_image_publishing.md.
#
# Needs the server key (~/.ssh/oci_amphive); see vm_target.ps1.
#
# Usage:
#   .\deploy\scripts\publish_firmware.ps1
#   .\deploy\scripts\publish_firmware.ps1 -ImagePath firmware\build\amphive-gateway.bin
# =============================================================================
param(
    [string]$ImagePath = "firmware\build\amphive-gateway.bin"
)

function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$image = Join-Path $repoRoot $ImagePath
$cmake = Join-Path $repoRoot "firmware\CMakeLists.txt"

if (-not (Test-Path $image)) { Fail "$image not found - run idf.py build first." }

$verLine = Select-String -Path $cmake -Pattern 'set\(PROJECT_VER\s+"([^"]+)"\)'
if (-not $verLine) { Fail "PROJECT_VER not found in $cmake." }
$version = $verLine.Matches[0].Groups[1].Value
# The version ends up in a file name, a URL and a remote command line.
if ($version -notmatch '^[A-Za-z0-9._+-]+$') { Fail "PROJECT_VER '$version' may only contain [A-Za-z0-9._+-]." }

# Guard against shipping the unsigned artifact: the signed image is exactly
# 68 bytes (one ECDSA v1 signature block) larger than its -unsigned sibling.
$unsigned = $image -replace '\.bin$', '-unsigned.bin'
if ((Test-Path $unsigned) -and ((Get-Item $image).Length -le (Get-Item $unsigned).Length)) {
    Fail "$image is not larger than the -unsigned artifact - it looks unsigned."
}

. (Join-Path $PSScriptRoot "vm_target.ps1")
Assert-VmAccess
$sshOpts = Get-VmSshOptions

$file = "amphive-gateway-$version.bin"
$url = "$FirmwareUrl/$file"
$remoteTmp = "/tmp/$file"

Write-Host "Copying $ImagePath (fw $version) to ${VmTarget}:$remoteTmp ..." -ForegroundColor Cyan
& scp @sshOpts $image "${VmTarget}:$remoteTmp"
if ($LASTEXITCODE -ne 0) { Fail "scp to $VmTarget failed (exit $LASTEXITCODE) - nothing was published." }

# Placed from the host: the backend container has no capability to change owners.
# No double quotes in here (Windows PowerShell 5.1 drops them); the volume path
# has no spaces, and && stops an empty path from reaching install.
$remoteCmd = "dir=`$(sudo docker volume inspect -f '{{.Mountpoint}}' amphive-relay_firmware_images) && " +
    "sudo install -o 10001 -g 10001 -m 644 $remoteTmp `$dir/$file; rc=`$?; rm -f $remoteTmp; exit `$rc"
& ssh -n @sshOpts $VmTarget $remoteCmd
if ($LASTEXITCODE -ne 0) { Fail "could not place $file in the firmware volume (exit $LASTEXITCODE)." }

# Anonymous HTTPS check of the address the device will use.
try {
    $head = Invoke-WebRequest -Uri $url -Method Head -UseBasicParsing -TimeoutSec 30
} catch {
    Fail "copied, but $url does not download: $_"
}
$size = (Get-Item $image).Length
$served = "$($head.Headers['Content-Length'])"
if ($head.StatusCode -ne 200 -or $served -ne "$size") {
    Fail "$url answered $($head.StatusCode) with $served bytes, expected 200 with $size bytes."
}
Write-Host "OK: $url answers 200 ($served bytes)." -ForegroundColor Green

Write-Host ""
Write-Host "Register it so the CPO portal's OTA dropdown offers this version:" -ForegroundColor Cyan
Write-Host @"
curl -X POST "$AppUrl/api/admin/firmware-releases" \
    -H "Authorization: Bearer <admin JWT>" -H "Content-Type: application/json" \
    -d '{"version":"$version","url":"$url"}'
"@
Write-Host ""
Write-Host "...then push it from the CPO portal (Gateways -> Update firmware -> pick $version)," -ForegroundColor Cyan
Write-Host "or trigger it directly (bypasses the registry, admin role only):" -ForegroundColor Cyan
Write-Host @"
curl -X POST "$AppUrl/api/cpo/gateways/<gateway_id>/ota" \
    -H "Authorization: Bearer <admin JWT>" -H "Content-Type: application/json" \
    -d '{"firmware_url":"$url"}'
"@
