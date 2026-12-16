param(
  [string]$Target = '',
  [Parameter(Mandatory = $true)][string]$ReleaseTag,
  [string]$ReleaseRepo = '',
  [string]$SourceRoot = $env:SOURCE_ROOT,
  [string]$SourceRef = 'local',
  [string]$PreviousSourceRef = '',
  [string]$ReleaseBodyPath = '',
  [string]$Notes = '',
  [string]$ManifestName = 'manifest.json',
  [string]$OutputDirectory = '',
  [switch]$Mandatory,
  [switch]$SkipBuild,
  [switch]$NotesOnly,
  [switch]$BuildOnly,
  [string]$BrandingProfile,
  [string]$ProgramName,
  [string]$IconPath,
  [string]$ReleaseAssetName,
  [string]$BuildRecordPath,
  [switch]$DryRun,
  [switch]$Publish,
  [string]$PythonExecutable = 'python'
)

$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($Target) -or $Target -eq 'emo-vision-train') {
  throw 'Specify another product. VisionWorkshop uses P5: scripts/release_wizard_emo_vision_train.py'
}
$brandingFields = @('BrandingProfile', 'ProgramName', 'IconPath', 'ReleaseAssetName')
$hasBranding = $false
foreach ($field in $brandingFields) {
  if ($PSBoundParameters.ContainsKey($field)) { $hasBranding = $true }
}
$hasPortableArgument = $hasBranding
foreach ($field in @('DryRun', 'Publish', 'BuildRecordPath', 'PythonExecutable')) {
  if ($field -eq 'Publish' -and $Target -eq 'emo-master-runtime') { continue }
  if ($PSBoundParameters.ContainsKey($field)) { $hasPortableArgument = $true }
}
if ($NotesOnly -and ($hasPortableArgument -or $BuildOnly -or $SkipBuild)) {
  throw 'NotesOnly cannot be combined with branding, build or preview arguments'
}
if ($Publish -and $BuildOnly) { throw 'Publish and BuildOnly cannot be combined' }
if ($hasPortableArgument) {
  throw 'Portable arguments retired. VisionWorkshop uses the dedicated P5 wizard.'
}

$legacyArguments = @{}
foreach ($field in $PSBoundParameters.Keys) {
  if ($field -ne 'Publish') { $legacyArguments[$field] = $PSBoundParameters[$field] }
}
if ($Target -eq 'emo-master-runtime' -and $Publish) { $legacyArguments['Publish'] = $true }
& (Join-Path $PSScriptRoot 'publish-local-release-legacy.ps1') @legacyArguments
