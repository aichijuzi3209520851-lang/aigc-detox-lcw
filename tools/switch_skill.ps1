# One Windows client at a time. Only rename verified junctions, never their target directories.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$SkillsRoot,
    [Parameter(Mandatory)][string]$PreviousSource,
    [ValidateSet('Check','Switch','Restore')][string]$Mode = 'Check'
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'This helper requires Windows junctions.' }
function Get-LcwFolder([string]$Path) {
    $item = Get-Item -Force -LiteralPath $Path
    if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected an ordinary local directory: $Path"
    }
    return $item.FullName
}
function Assert-LcwJunction([string]$Path, [string]$Source) {
    $item = Get-Item -Force -LiteralPath $Path
    if ($item.LinkType -ne 'Junction' -or ([string]$item.Target).TrimEnd('\') -ine $Source.TrimEnd('\')) {
        throw "Unexpected registration: $Path"
    }
}
function Assert-LcwId([string]$Folder, [string]$Id) {
    $head = Get-Content -Encoding UTF8 -LiteralPath (Join-Path $Folder 'SKILL.md') -TotalCount 5
    if ($head -notcontains "name: $Id") { throw "Unexpected skill ID at $Folder" }
}
$root = Get-LcwFolder $SkillsRoot
$oldSource = Get-LcwFolder $PreviousSource
$source = Get-LcwFolder (Split-Path -Parent $PSScriptRoot)
if ($root -notmatch '^[a-zA-Z]:\\.+\\skills$' -or $oldSource -eq $source) { throw 'Check root and source paths.' }
$old = Join-Path $root 'aigc-detox-lcw'
$new = Join-Path $root 'lcw-writing-check'
$parent = Get-LcwFolder (Split-Path -Parent $root)
$saved = Join-Path $parent '.lcw-previous-junction'
$parked = Join-Path $parent '.lcw-rc7-junction'
Assert-LcwId $oldSource 'aigc-detox-lcw'
Assert-LcwId $source 'lcw-writing-check'
if ($Mode -eq 'Restore') {
    Assert-LcwJunction $saved $oldSource
    Assert-LcwJunction $new $source
    if ((Test-Path -LiteralPath $old) -or (Test-Path -LiteralPath $parked)) { throw 'Restore destination occupied.' }
    [IO.Directory]::Move($new, $parked)
    try { [IO.Directory]::Move($saved, $old) }
    catch { [IO.Directory]::Move($parked, $new); throw }
    Assert-LcwJunction $old $oldSource
    Write-Output "Restored $old"
    return
}
Assert-LcwJunction $old $oldSource
if ((Test-Path -LiteralPath $new) -or (Test-Path -LiteralPath $saved)) { throw 'Destination or backup occupied.' }
if (Test-Path -LiteralPath $parked) { Assert-LcwJunction $parked $source }
if ($Mode -eq 'Check') {
    [pscustomobject]@{ Old=$old; New=$new; Backup=$saved; Target=$source }
    return
}
if (!(Test-Path -LiteralPath $parked)) {
    New-Item -ItemType Junction -Path $parked -Target $source -ErrorAction Stop | Out-Null
}
Assert-LcwJunction $parked $source
Assert-LcwJunction $old $oldSource
[IO.Directory]::Move($old, $saved)
try { [IO.Directory]::Move($parked, $new) }
catch { [IO.Directory]::Move($saved, $old); throw }
Assert-LcwJunction $new $source
Write-Output "Switched $new. Verify in a new client session."
