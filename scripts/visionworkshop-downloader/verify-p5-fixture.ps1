#requires -Version 5.1
param([string]$Fixture, [string]$Output)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'download.ps1')
$remote = Get-Content -LiteralPath (Join-Path $Fixture 'fixture.json') -Raw -Encoding UTF8 | ConvertFrom-Json
function Get-ReleaseJson([string]$Path) {
    if ($Path -ceq ('/releases/tags/'+$remote.release.tag_name)) { return $remote.release }
    if ($Path -ceq ('/releases/'+$remote.release.id+'/assets?per_page=100&page=1')) {
        foreach ($row in $remote.assets) { $row }; return
    }
    throw "Unmodelled release API request: $Path"
}
function Invoke-Transfer([string]$Url, [string]$Part, [bool]$ApiAsset=$false) {
    if (-not $ApiAsset -or $Url -cnotmatch '^https://api\.github\.com/repos/jsdfhasuh/emo-vision-train-release/releases/assets/([1-9]\d*)$') {
        throw 'Unmodelled asset URL'
    }
    [IO.File]::Copy((Join-Path $Fixture $Matches[1]),$Part,$false)
}
$Tag=$remote.release.tag_name; $Yes=$true; $PlanOnly=$false; $Destination=$Output
Invoke-Downloader
