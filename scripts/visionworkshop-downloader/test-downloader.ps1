#requires -Version 5.1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'download.ps1')
function Assert-True($Condition, [string]$Message) { if (-not $Condition) { throw $Message } }
$root = Join-Path ([IO.Path]::GetTempPath()) ('vw-downloader-' + [guid]::NewGuid().ToString('N'))
try {
    $old = Join-Path $root 'v1.0.43-preview.1'
    $new = Join-Path $root 'v1.0.44-preview.1'
    New-Item -ItemType Directory -Force -Path $old,$new | Out-Null
    $name = 'runtime.torch-1.0.42.zip'
    $file = Join-Path $old $name
    [IO.File]::WriteAllBytes($file,[byte[]](1,2,3,4))
    $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    $module = [pscustomobject]@{name=$name;bytes=4;sha256=$hash}
    $core = [pscustomobject]@{name='VisionWorkshop-Core-1.0.44.zip';bytes=4;sha256=$hash}
    $plan = @(Get-PackagePlan $root $new @($module,$core))
    Assert-True ($plan.Count -eq 2 -and $plan[0].Action -eq 'Reuse' -and $plan[1].Action -eq 'Download') 'Upgrade plan must reuse the identical module only'
    Save-ReleaseFile 'v1.0.44-preview.1' $new $module $plan[0].Source
    Assert-True (Test-VerifiedFile (Join-Path $new $name) $module) 'Copied module not verified'
    Assert-True (Test-VerifiedFile $file $module) 'Original module was modified'
    $plan = @(Get-PackagePlan $root $new @($module))
    Assert-True ($plan[0].Action -eq 'Present') 'Verified destination should not be downloaded'
    [IO.File]::WriteAllBytes((Join-Path $new $name),[byte[]](9,9,9,9))
    $plan = @(Get-PackagePlan $root $new @($module))
    Assert-True ($plan[0].Action -eq 'Reuse') 'Same-size corrupt file must be rejected'
    Save-ReleaseFile 'v1.0.44-preview.1' $new $module $plan[0].Source
    Assert-True (Test-VerifiedFile (Join-Path $new $name) $module) 'Replacement failed'

    # Local transport fixture: verify interrupted bytes are kept and can be resumed.
    $script:attempt = 0
    function Invoke-Transfer([string]$Url,[string]$Part) {
        $script:attempt++
        if ($script:attempt -eq 1) {
            [IO.File]::WriteAllBytes($Part,[byte[]](1,2))
            throw 'fixture interrupted'
        }
        Assert-True ((Get-Item -LiteralPath $Part).Length -eq 2) 'Partial bytes were not preserved'
        [IO.File]::WriteAllBytes($Part,[byte[]](1,2,3,4))
    }
    $interrupted = $false
    try { Save-ReleaseFile 'v1.0.44-preview.1' $new $core } catch { $interrupted = $_.Exception.Message -eq 'fixture interrupted' }
    Assert-True $interrupted 'Expected interrupted transfer'
    Assert-True (-not (Test-Path -LiteralPath (Join-Path $new $core.name))) 'Partial must not be accepted as final'
    Save-ReleaseFile 'v1.0.44-preview.1' $new $core
    Assert-True (Test-VerifiedFile (Join-Path $new $core.name) $core) 'Resumed result not verified'
    Write-Host 'PASS: module reuse, corrupt replacement, interrupted download and verified final file'
} finally { Remove-Item -LiteralPath $root -Recurse -Force }
