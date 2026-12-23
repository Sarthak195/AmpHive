# =============================================================================
# Deploy to the production server: a wrapper around the owner's thin-layer kit
# (default ~/amphive-deploy-2026-10-20, outside the repo).
#
# The kit (deploy_backend_thin.sh, deploy_frontend_thin.sh) adds the changed
# files as a thin layer on top of the running image and refuses what a thin
# layer cannot carry. Nothing here runs a full image build on the server: an
# on-server build once took the site down for 9.5 hours.
#
# Usage:
#   .\deploy\scripts\deploy.ps1                 # backend and frontend, origin/main
#   .\deploy\scripts\deploy.ps1 -Backend        # one side only (or -Frontend)
#   .\deploy\scripts\deploy.ps1 -DryRun         # plan and pack, nothing sent
#   .\deploy\scripts\deploy.ps1 -Ref <commit> -BaseRef <commit production runs>
#
#   -BaseRef  The commit production runs (used for both sides). When missing it
#             is read from the running container's label org.amphive.git-sha.
#   -DryRun   The kit's DRY_RUN=1: nothing is sent or changed. Without -BaseRef
#             the labels are still read over SSH. The frontend dry run builds
#             dist on this PC.
#
# With neither -Backend nor -Frontend, a side with no change since the commit it
# runs is skipped. The kit counts any lock file as a dependency change: if the
# backend script refuses only because of one outside backend/ (for example
# frontend/package-lock.json), set $env:ALLOW_NON_BACKEND_LOCK = "1".
#
# Needs the server key (~/.ssh/oci_amphive, see vm_target.ps1) and Git for
# Windows. The kit has its own pinned host file, prod_known_hosts, next to it.
#
# Exit: 0 ok; 10 deployed with warnings; 1 a check in this script failed,
# including the final status check; 3 nothing to deploy; any other code is the
# kit's (listed in its script headers).
# =============================================================================
param(
    [string]$Ref = "origin/main",
    [switch]$Backend,
    [switch]$Frontend,
    [switch]$DryRun,
    [string]$KitDir = (Join-Path $HOME "amphive-deploy-2026-10-20"),
    [string]$BaseRef
)

function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

. (Join-Path $PSScriptRoot "vm_target.ps1")

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$skipUnchanged = -not ($Backend -or $Frontend)
if ($skipUnchanged) { $Backend = $true; $Frontend = $true }
$sides = @()
if ($Backend) { $sides += "backend" }
if ($Frontend) { $sides += "frontend" }

if (-not (Test-Path -LiteralPath $KitDir -PathType Container)) { Fail "deploy kit folder $KitDir not found (pass -KitDir)." }
$KitDir = (Resolve-Path -LiteralPath $KitDir).Path
foreach ($side in $sides) {
    $script = Join-Path $KitDir "deploy_${side}_thin.sh"
    if (-not (Test-Path -LiteralPath $script)) { Fail "$script not found." }
}

# Git's own bash: "bash" on Windows can be the WSL one.
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail "git not found." }
$execPath = git --exec-path   # <Git>/<toolchain>/libexec/git-core
$bash = Join-Path (Split-Path (Split-Path (Split-Path $execPath))) "bin\bash.exe"
if (-not (Test-Path -LiteralPath $bash)) { Fail "Git's bash.exe not found at $bash - install Git for Windows." }

# Resolve once, so both sides deploy the same commit.
if ($Ref -like "origin/*") {
    git -C $repo fetch --quiet origin
    if ($LASTEXITCODE -ne 0) { Fail "git fetch origin failed." }
}
$sha = git -C $repo rev-parse --verify --quiet "$Ref^{commit}"
if ($LASTEXITCODE -ne 0) { Fail "cannot resolve -Ref '$Ref' to a commit." }
$baseSha = $null
if ($BaseRef) {
    $baseSha = git -C $repo rev-parse --verify --quiet "$BaseRef^{commit}"
    if ($LASTEXITCODE -ne 0) { Fail "cannot resolve -BaseRef '$BaseRef' to a commit." }
}

# A dry run with -BaseRef is the only case that never opens SSH.
if (-not ($DryRun -and $BaseRef)) { Assert-VmAccess }

# The commit the running container was built from; "" when its image has no label.
function Read-ProductionCommit($side) {
    $sshOpts = Get-VmSshOptions
    $cmd = 'sudo docker inspect -f ''{{index .Config.Labels `org.amphive.git-sha`}}'' amphive-relay-' + $side + '-1'
    $out = & ssh -n @sshOpts $VmTarget $cmd
    if ($LASTEXITCODE -ne 0) { Fail "could not read the running $side commit (ssh exit $LASTEXITCODE) - nothing was deployed." }
    $label = "$out".Trim()
    if ($label -match '^[0-9a-f]{7,40}$') { $label }
}

$base = @{}
foreach ($side in $sides) {
    if ($baseSha) { $base[$side] = $baseSha }
    # The kit probes the frontend itself on a real run; the backend it does not.
    elseif ($side -eq "backend" -or $skipUnchanged -or $DryRun) { $base[$side] = Read-ProductionCommit $side }
}
if ($Backend -and -not $base["backend"]) {
    Fail "the running backend image has no org.amphive.git-sha label - pass -BaseRef <commit production runs>."
}

if ($skipUnchanged) {
    $sides = @(foreach ($side in $sides) {
        if ($base[$side]) {
            git -C $repo diff --quiet $base[$side] $sha -- "$side/"
            if ($LASTEXITCODE -eq 0) {
                Write-Host "$side/ is the same as in production: skipped." -ForegroundColor Yellow
                continue
            }
        }
        $side
    })
    if (-not $sides) { Write-Host "Nothing to deploy."; exit 3 }
}

$envNames = "VM", "SSH_KEY", "REPO", "DRY_RUN", "BASE_REF"
$saved = @{}
foreach ($name in $envNames) { $saved[$name] = [Environment]::GetEnvironmentVariable($name) }
$warnings = $false
try {
    $env:VM = $VmTarget
    $env:SSH_KEY = $VmKeyFile.Replace('\', '/')
    $env:REPO = $repo.Replace('\', '/')
    $env:DRY_RUN = if ($DryRun) { "1" } else { "0" }
    foreach ($side in $sides) {
        $env:BASE_REF = $base[$side]   # $null removes it
        Write-Host "`n== $side ==" -ForegroundColor Cyan
        & $bash (Join-Path $KitDir "deploy_${side}_thin.sh").Replace('\', '/') $sha
        $rc = $LASTEXITCODE
        if ($rc -eq 10) { $warnings = $true }
        elseif ($rc -ne 0) {
            Write-Host "STOPPED: the $side deploy exited $rc (see its output above)." -ForegroundColor Red
            exit $rc
        }
    }
} finally {
    foreach ($name in $envNames) { [Environment]::SetEnvironmentVariable($name, $saved[$name]) }
}

if ($DryRun) {
    Write-Host "`nDry run: nothing was sent to the server." -ForegroundColor Green
} else {
    $statusUrl = "$AppUrl/api/status"
    try { $code = (Invoke-WebRequest -Uri $statusUrl -UseBasicParsing -TimeoutSec 20).StatusCode }
    catch { $code = $_.Exception.Message }
    if ($code -ne 200) {
        Fail "deployed, but $statusUrl did not answer 200: $code. The kit has rollback_backend.sh and rollback_frontend.sh."
    }
    Write-Host "`nDeployed $($sha.Substring(0, 7)) ($($sides -join ', ')); $statusUrl answers 200." -ForegroundColor Green
}
if ($warnings) { exit 10 }
exit 0
