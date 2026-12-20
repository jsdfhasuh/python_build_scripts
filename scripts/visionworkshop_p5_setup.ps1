# Reconstruct a sealed split VisionWorkshop ZIP, offline, using only Windows PowerShell/.NET.
[CmdletBinding(DefaultParameterSetName='Install')]
param(
  [Parameter(ParameterSetName='Install')][string]$Destination = (Join-Path (Get-Location) 'VisionWorkshop'),
  [Parameter(Mandatory,ParameterSetName='Zip')][string]$OutputZip
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$manifest = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__PINNED_PARTS_BASE64__')) | ConvertFrom-Json
$result = if ($PSCmdlet.ParameterSetName -eq 'Zip') { $OutputZip } else { $Destination }
$result = [IO.Path]::GetFullPath($result)
if (Test-Path -LiteralPath $result) { throw "Destination exists; choose a new path: $result" }
$parent = [IO.Path]::GetDirectoryName($result)
if (-not [IO.Directory]::Exists($parent)) { throw "Create the parent directory first: $parent" }
$tmp = Join-Path $parent ('.vw-' + [Guid]::NewGuid().ToString('N') + '.zip')
$stage = $null
$ownStage = $false
$ownZip = $false
$hash = [Security.Cryptography.SHA256]::Create()
try {
  $output = [IO.File]::Open($tmp,'CreateNew','Write','None')
  $ownZip = $true
  try {
    $buf = New-Object byte[] 1048576
    foreach ($part in $manifest.parts) {
      if ([IO.Path]::GetFileName($part.name) -cne $part.name) { throw 'Invalid part name.' }
      $s = [IO.File]::OpenRead((Join-Path $PSScriptRoot $part.name))
      $partHash = [Security.Cryptography.SHA256]::Create()
      try {
        if ($s.Length -ne $part.size) { throw "Wrong size: $($part.name)" }
        while (($n = $s.Read($buf,0,$buf.Length)) -gt 0) {
          $null = $partHash.TransformBlock($buf,0,$n,$null,0)
          $null = $hash.TransformBlock($buf,0,$n,$null,0)
          $output.Write($buf,0,$n)
        }
        $null = $partHash.TransformFinalBlock([byte[]]@(),0,0)
        if (([BitConverter]::ToString($partHash.Hash) -replace '-') -ne $part.sha256) { throw "Damaged part: $($part.name)" }
      } finally { $partHash.Dispose(); $s.Dispose() }
    }
    $null = $hash.TransformFinalBlock([byte[]]@(),0,0)
    if ($output.Length -ne $manifest.size -or (([BitConverter]::ToString($hash.Hash) -replace '-') -ne $manifest.sha256)) { throw 'Ordered ZIP checksum mismatch.' }
  } finally { $output.Dispose() }
  if ($PSCmdlet.ParameterSetName -eq 'Zip') {
    [IO.File]::Move($tmp,$result)
    $ownZip = $false
  } else {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $stage = Join-Path $parent ('.vw-setup-' + [Guid]::NewGuid().ToString('N'))
    if (Test-Path -LiteralPath $stage) { throw 'Temporary directory already exists.' }
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    # Windows PowerShell 5.1 needs both the extended prefix and native separators.
    $ioStage = if ($stage.StartsWith('\\')) { '\\?\UNC\' + $stage.Substring(2) } else { '\\?\' + $stage }
    $ownStage = $true
    $zip = [IO.Compression.ZipFile]::OpenRead($tmp)
    try {
      foreach ($entry in $zip.Entries) {
        $name = $entry.FullName
        # Only canonical relative names under the fixed ZIP root. Also reject dot segments.
        if (-not $name.StartsWith('VisionWorkshop/',[StringComparison]::Ordinal) -or
            $name -match '[\\:\x00]|//|[. ](?:/|$)') { throw "Invalid ZIP entry: $name" }
        $file = $ioStage + '\' + $name.Replace('/','\')
        $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($file))
        if ($name.EndsWith('/')) {
          if ($entry.Length -ne 0) { throw "Invalid directory entry: $name" }
        } else {
          [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$file,$false)
        }
      }
    } finally { $zip.Dispose() }
    $root = Join-Path $stage 'VisionWorkshop'
    if (-not [IO.File]::Exists((Join-Path $root 'VisionWorkshop.exe')) -or -not [IO.File]::Exists((Join-Path $root 'state/boot.ini'))) { throw 'Incomplete root package.' }
    [IO.Directory]::Move($root,$result)
  }
  Write-Output $result
} finally {
  $hash.Dispose()
  if ($ownZip -and [IO.File]::Exists($tmp)) { [IO.File]::Delete($tmp) }
  if ($ownStage -and (Test-Path -LiteralPath $stage)) {
    $s = (Get-Item -LiteralPath $stage -Force)
    if ($s.Parent.FullName -eq $parent -and $s.Name -match '^\.vw-setup-[a-f0-9]{32}$' -and -not ($s.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
      [IO.Directory]::Delete($ioStage,$true)
    }
  }
}
