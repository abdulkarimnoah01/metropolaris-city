<#
.SYNOPSIS
  Installs (or updates, or removes) Metropolaris for every Houdini 22.x and 20.5 on this PC.

.DESCRIPTION
  Copies the release (the HDAs, the demo scenes with their buildings and fixtures, the
  sources and the documentation) into %LOCALAPPDATA%\Metropolaris\versions\<version> and writes one small package
  file, metropolaris.json, into each Houdini preferences folder (Documents\houdiniX.Y\packages). The package puts that
  folder on Houdini's path, so the HDAs load and the Metropolaris menu appears. Running a newer release the same way
  updates it; the previous version is kept for a rollback. Scenes and Houdini settings are never touched. No
  administrator rights are needed.

  Double-click "Install Metropolaris.cmd" for the normal case. Options:
    -Houdini 22.0     only these versions (default: every supported one found; 20.5 gets its own build of the
                      HDAs, from h20.5/otls)
    -CreatePrefs      also prepare versions whose preferences folder does not exist yet
    -Uninstall        remove Metropolaris
    -Quiet            no prompts or pause (used by the Update button and by tests)
    -Documents, -InstallRoot   other locations (tests; the METROPOLARIS_DOCUMENTS and METROPOLARIS_INSTALL_ROOT
                               variables set their defaults)
#>
[CmdletBinding()]
param(
    [string]$Documents = $(if ($env:METROPOLARIS_DOCUMENTS) { $env:METROPOLARIS_DOCUMENTS } else { [Environment]::GetFolderPath('MyDocuments') }),
    [string]$InstallRoot = $(if ($env:METROPOLARIS_INSTALL_ROOT) { $env:METROPOLARIS_INSTALL_ROOT } else { Join-Path $env:LOCALAPPDATA 'Metropolaris' }),
    [string[]]$Houdini = @(),
    [switch]$CreatePrefs,
    [switch]$Uninstall,
    [switch]$Quiet
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$payload = Join-Path $here 'payload'
$Utf8 = New-Object System.Text.UTF8Encoding($false)

function Say($text) { Write-Host $text }
function Parse-Version([string]$text) {
    if ($text -match '^\s*v?(\d+)\.(\d+)(?:\.(\d+))?') {
        return [version]::new([int]$Matches[1], [int]$Matches[2], $(if ($Matches[3]) { [int]$Matches[3] } else { 0 }))
    }
    return $null
}
function Build-Folder([int]$major, [int]$minor, $info) {
    # the payload folder of this Houdini's build ("" = top level), $null when there is none; releases before 1.11 have
    # no builds list: every version in the range uses the top level
    $builds = $info.houdini.builds
    if (-not $builds) { return '' }
    foreach ($key in @(('{0}.{1}' -f $major, $minor), ('{0}' -f $major))) {
        if ($builds.PSObject.Properties.Name -contains $key) { return [string]$builds.$key }
    }
    return $null
}
function Supported([int]$major, [int]$minor, $info) {
    if ($null -eq (Build-Folder $major $minor $info)) { return $false }
    $low = Parse-Version $info.houdini.min; $high = Parse-Version $info.houdini.max_exclusive
    $v = [version]::new($major, $minor, 0)
    return ($v -ge [version]::new($low.Major, $low.Minor, 0)) -and ($v -lt [version]::new($high.Major, $high.Minor, 0))
}
function Find-Prefs($info) {
    $found = @()
    if (Test-Path $Documents) {
        foreach ($dir in Get-ChildItem -Path $Documents -Directory -ErrorAction SilentlyContinue) {
            if ($dir.Name -match '^houdini(\d+)\.(\d+)$') {
                $label = '{0}.{1}' -f $Matches[1], $Matches[2]
                if ($Houdini.Count -gt 0 -and $Houdini -notcontains $label) { continue }
                if (Supported ([int]$Matches[1]) ([int]$Matches[2]) $info) {
                    $found += [pscustomobject]@{ Label = $label; Path = $dir.FullName }
                }
            }
        }
    }
    if ($CreatePrefs) {
        foreach ($label in $Houdini) {
            $path = Join-Path $Documents ("houdini$label")
            if (-not (Test-Path $path) -and $label -match '^(\d+)\.(\d+)$' -and (Supported ([int]$Matches[1]) ([int]$Matches[2]) $info)) {
                New-Item -ItemType Directory -Path $path -Force | Out-Null
                $found += [pscustomobject]@{ Label = $label; Path = $path }
            }
        }
    }
    return $found
}
function Finish([int]$code) {
    if (-not $Quiet) { Read-Host 'Press Enter to close' | Out-Null }
    exit $code
}

# ---------------------------------------------------------------- uninstall
if ($Uninstall) {
    $record = Join-Path $InstallRoot 'installed.json'
    $targets = @()
    if (Test-Path $record) { $targets += (Get-Content $record -Raw | ConvertFrom-Json).prefs }
    if (Test-Path $Documents) {
        foreach ($dir in Get-ChildItem -Path $Documents -Directory -ErrorAction SilentlyContinue) {
            if ($dir.Name -match '^houdini\d+\.\d+$') { $targets += $dir.FullName }
        }
    }
    foreach ($prefs in ($targets | Select-Object -Unique)) {
        $file = Join-Path $prefs 'packages\metropolaris.json'
        if (Test-Path $file) { Remove-Item $file -Force; Say "Removed $file" }
    }
    if (Test-Path $InstallRoot) {
        for ($try = 1; $try -le 5 -and (Test-Path $InstallRoot); $try++) {
            try { Remove-Item $InstallRoot -Recurse -Force -ErrorAction Stop } catch { Start-Sleep -Seconds 2 }
        }
        if (Test-Path $InstallRoot) { Say "Could not remove $InstallRoot (a file is in use: close Houdini and run this again)."; Finish 1 }
        Say "Removed $InstallRoot"
    }
    Say 'Metropolaris is removed. Your scenes were not touched. Restart Houdini.'
    Finish 0
}

# ------------------------------------------------------------------ install
if (-not (Test-Path (Join-Path $payload 'VERSION.json'))) {
    Say 'This installer must be run from the unpacked Metropolaris release (payload\VERSION.json is missing).'
    Finish 1
}
$info = Get-Content (Join-Path $payload 'VERSION.json') -Raw | ConvertFrom-Json
Say ("Installing Metropolaris {0}" -f $info.version)

$prefsList = @(Find-Prefs $info)
if ($prefsList.Count -eq 0) {
    Say ("No Houdini {0} to {1} preferences folder was found in {2}." -f $info.houdini.min, $info.houdini.max_exclusive, $Documents)
    Say 'Start Houdini once so it creates its preferences folder, then run this again,'
    Say 'or run it with  -CreatePrefs -Houdini 22.0  to prepare a version in advance.'
    Finish 1
}

$destination = Join-Path $InstallRoot ('versions\' + $info.version)
if (Test-Path $destination) {
    try { Remove-Item $destination -Recurse -Force -ErrorAction Stop }
    catch { Say "Could not replace $destination (a file is in use: close Houdini and run this again)."; Finish 1 }
}
New-Item -ItemType Directory -Path $destination -Force | Out-Null
Copy-Item -Path (Join-Path $payload '*') -Destination $destination -Recurse -Force

$posix = $destination -replace '\\', '/'
$done = @()
foreach ($prefs in $prefsList) {
    $major, $minor = $prefs.Label.Split('.') | ForEach-Object { [int]$_ }
    $sub = Build-Folder $major $minor $info  # each Houdini loads only its own build of the HDAs
    $hpath = if ($sub) { "`$METROPOLARIS/$sub" } else { "`$METROPOLARIS" }
    $byMinor = $info.houdini.builds -and ($info.houdini.builds.PSObject.Properties.Name -contains $prefs.Label)
    $low = if ($byMinor) { $prefs.Label } elseif ($info.houdini.builds) { '{0}.0' -f $major } else { $info.houdini.min }
    $high = if ($byMinor) { '{0}.{1}' -f $major, ($minor + 1) } elseif ($info.houdini.builds) { '{0}.0' -f ($major + 1) } else { $info.houdini.max_exclusive }
    $package = @"
{
    "enable": "houdini_version >= '$low' and houdini_version < '$high'",
    "env": [
        {"METROPOLARIS": "$posix"}
    ],
    "hpath": "$hpath"
}
"@
    $packages = Join-Path $prefs.Path 'packages'
    New-Item -ItemType Directory -Path $packages -Force | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $packages 'metropolaris.json'), $package, $Utf8)
    Say ("  Houdini {0}: ready ({1})" -f $prefs.Label, $packages)
    $done += $prefs.Path
}

# Keep this version and the one before it (a one-step rollback); remove older ones that are not in use.
$versionsRoot = Join-Path $InstallRoot 'versions'
$kept = Get-ChildItem $versionsRoot -Directory | Where-Object { Parse-Version $_.Name } | Sort-Object { Parse-Version $_.Name } -Descending
foreach ($old in ($kept | Select-Object -Skip 2)) { Remove-Item $old.FullName -Recurse -Force -ErrorAction SilentlyContinue }

$record = [ordered]@{ version = $info.version; path = $posix; prefs = $done; installed = (Get-Date -Format 'yyyy-MM-dd HH:mm') } | ConvertTo-Json
[System.IO.File]::WriteAllText((Join-Path $InstallRoot 'installed.json'), $record, $Utf8)

Say ''
Say ("Metropolaris {0} is installed for Houdini {1}." -f $info.version, (($prefsList | ForEach-Object { $_.Label }) -join ', '))
if (Get-Process houdini, houdinifx, houdinicore -ErrorAction SilentlyContinue) { Say 'Houdini is running: restart it to load this version.' }
Say 'In a Solaris (LOPs) network press Tab and type Metropolaris. Updates: the Metropolaris menu, or the Update tab of the node.'
Say ("Demo scenes: {0}\demos (start with metropolaris_manhattan.hip)." -f $destination)
Finish 0
