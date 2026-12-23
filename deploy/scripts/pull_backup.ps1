<#
.SYNOPSIS
Copy the newest AmpHive backup set from the server to this laptop, so that one
copy sits outside Oracle.

.DESCRIPTION
Copies the newest database dump with its config archive and photo archive (if
there is one) into a folder in your home, keeps the newest 14 sets, and fails
with exit code 1 when anything is wrong, above all when the newest dump is older
than 26 hours. The config archive holds secrets, so the folder is restricted to
your user. The folder must not be inside a git repository.

Schedule it daily with this one command (PowerShell 7, adjust the path to your
checkout; -StartWhenAvailable runs a missed day when the laptop is next on):

  Register-ScheduledTask -TaskName 'AmpHive pull backup' -Trigger (New-ScheduledTaskTrigger -Daily -At 10:00) -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries) -Action (New-ScheduledTaskAction -Execute 'pwsh.exe' -Argument '-NoProfile -File "C:\path\to\AmpHive\deploy\scripts\pull_backup.ps1" -Popup')

.PARAMETER Popup
Also show failures in a message box, for the scheduled run where nobody reads
the console.
#>
param(
    [string]$Server = 'ubuntu@mqtt.amphive.app',
    [string]$KeyFile = (Join-Path $HOME '.ssh\oci_amphive'),
    [string]$Destination = (Join-Path $HOME 'amphive-backups'),
    [switch]$Popup
)

$ErrorActionPreference = 'Stop'
$remoteDir = '/home/ubuntu/amphive-relay/backups'
$keepSets = 14
$maxAgeHours = 26
$pattern = '^(?:amphive|config|plug-photos)-(\d{8}-\d{6})\.(?:dump|tar\.gz)$'

try {
    $knownHosts = (Resolve-Path (Join-Path $PSScriptRoot '..\config\prod_known_hosts')).Path
    # ssh splits this option on spaces, so a path with one has to stay quoted.
    if ($knownHosts -match '\s') { $knownHosts = "`"$knownHosts`"" }
    $sshOptions = @(
        '-i', $KeyFile,
        '-o', 'IdentitiesOnly=yes',
        '-o', "UserKnownHostsFile=$knownHosts",
        '-o', 'StrictHostKeyChecking=yes',
        '-o', 'ConnectTimeout=15',
        '-o', 'BatchMode=yes'   # never wait at a prompt in a scheduled run
    )

    # This user only, inherited by every file copied in.
    # FullName: the .NET file calls below do not follow PowerShell's current folder.
    $Destination = (New-Item -ItemType Directory -Force $Destination).FullName
    $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    icacls $Destination /inheritance:r /grant:r "*${sid}:(OI)(CI)F" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "could not restrict $Destination to your user (icacls exit $LASTEXITCODE)" }

    $listing = @(ssh @sshOptions $Server "ls -1 $remoteDir")
    if ($LASTEXITCODE -ne 0) { throw "could not list $remoteDir on $Server (ssh exit $LASTEXITCODE)" }
    # The names carry the UTC time, so the last by name is the newest.
    $dump = $listing | Where-Object { $_ -match '^amphive-\d{8}-\d{6}\.dump$' } | Sort-Object | Select-Object -Last 1
    if (-not $dump) { throw "there is no database dump in $remoteDir on the server" }
    $stamp = $dump -replace '^amphive-|\.dump$'

    $wanted = @($dump, "config-$stamp.tar.gz", "plug-photos-$stamp.tar.gz") | Where-Object { $listing -contains $_ }
    foreach ($name in $wanted) {
        $target = Join-Path $Destination $name
        if (Test-Path -LiteralPath $target) { continue }
        # Copy under another name first: a broken transfer must not look like a backup.
        scp @sshOptions "${Server}:$remoteDir/$name" "$target.part"
        if ($LASTEXITCODE -ne 0) { throw "copying $name failed (scp exit $LASTEXITCODE)" }
        Move-Item -LiteralPath "$target.part" -Destination $target -Force
        Write-Host "copied $name"
    }

    # Keep the newest sets. Only files named like a backup are ever removed.
    Get-ChildItem -LiteralPath $Destination -File |
        Where-Object Name -Match $pattern |
        Group-Object { $_.Name -replace $pattern, '$1' } |
        Sort-Object Name -Descending |
        Select-Object -Skip $keepSets |
        ForEach-Object { $_.Group | Remove-Item -Confirm:$false }

    $header = [byte[]]::new(5)
    $stream = [System.IO.File]::OpenRead((Join-Path $Destination $dump))
    try { $null = $stream.Read($header, 0, 5) } finally { $stream.Dispose() }
    if ([System.Text.Encoding]::ASCII.GetString($header) -ne 'PGDMP') { throw "$dump is not a PostgreSQL dump" }
    if ($wanted -notcontains "config-$stamp.tar.gz") { throw "the newest set ($stamp) has no config archive" }

    $taken = [datetime]::ParseExact($stamp, 'yyyyMMdd-HHmmss', [cultureinfo]::InvariantCulture,
        [System.Globalization.DateTimeStyles]'AssumeUniversal, AdjustToUniversal')
    $age = ([datetime]::UtcNow - $taken).TotalHours
    if ($age -gt $maxAgeHours) {
        throw ("the newest dump is {0:N0} hours old (limit {1}): the nightly backup on the server is not running" -f $age, $maxAgeHours)
    }
    Write-Host ("OK: {0}, {1:N1} hours old, in {2}" -f $dump, $age, $Destination)
}
catch {
    $message = "AmpHive backup pull FAILED: $($_.Exception.Message)"
    [Console]::Error.WriteLine($message)
    if ($Popup) {
        $null = (New-Object -ComObject WScript.Shell).Popup($message, 0, 'AmpHive backup', 48)
    }
    exit 1
}
