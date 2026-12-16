#requires -Version 5.1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'download.ps1')
function Assert-True($Condition, [string]$Message) { if (-not $Condition) { throw $Message } }
$stable = [pscustomobject]@{id=31;tag_name='v1.1.3-r1';draft=$false;prerelease=$false}
$preview = [pscustomobject]@{id=30;tag_name='v1.1.3-preview.1-r1';draft=$false;prerelease=$true}
$legacy = [pscustomobject]@{id=29;tag_name='v1.0.44-preview.1';draft=$false;prerelease=$true}
Assert-True (Test-ModularRelease $stable) 'Missing P5 Stable'
Assert-True (Test-ModularRelease $preview) 'Missing P5 Preview'
Assert-True (-not (Test-ModularRelease $legacy)) 'Legacy release must not be selectable'
$stable.draft = $true
Assert-True (-not (Test-ModularRelease $stable)) 'Draft must not be selectable'
$root = Join-Path ([IO.Path]::GetTempPath()) ('vw-downloader-' + [guid]::NewGuid().ToString('N'))
try {
    $old = Join-Path $root 'v1.1.0-r1'
    $new = Join-Path $root 'v1.1.3-r1'
    New-Item -ItemType Directory -Force -Path $old,$new | Out-Null
    $name = 'runtime.torch.tar.zst.part1'
    $file = Join-Path $old $name
    [IO.File]::WriteAllBytes($file,[byte[]](1,2,3,4))
    $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    $module = [pscustomobject]@{name=$name;bytes=4;sha256=$hash}
    $core = [pscustomobject]@{name='VisionWorkshop-Core-1.1.3.tar.zst';bytes=4;sha256=$hash}
    $plan = @(Get-PackagePlan $root $new @($module,$core))
    Assert-True ($plan.Count -eq 2 -and $plan[0].Action -eq 'Reuse' -and $plan[1].Action -eq 'Download') 'Upgrade plan must reuse the identical module only'
    Save-ReleaseFile 'v1.1.3-r1' $new $module $plan[0].Source
    Assert-True (Test-VerifiedFile (Join-Path $new $name) $module) 'Copied module not verified'
    Assert-True (Test-VerifiedFile $file $module) 'Original module was modified'
    $plan = @(Get-PackagePlan $root $new @($module))
    Assert-True ($plan[0].Action -eq 'Present') 'Verified destination should not be downloaded'
    [IO.File]::WriteAllBytes((Join-Path $new $name),[byte[]](9,9,9,9))
    $plan = @(Get-PackagePlan $root $new @($module))
    Assert-True ($plan[0].Action -eq 'Reuse') 'Same-size corrupt file must be rejected'
    Save-ReleaseFile 'v1.1.3-r1' $new $module $plan[0].Source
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
    try { Save-ReleaseFile 'v1.1.3-r1' $new $core } catch { $interrupted = $_.Exception.Message -eq 'fixture interrupted' }
    Assert-True $interrupted 'Expected interrupted transfer'
    Assert-True (-not (Test-Path -LiteralPath (Join-Path $new $core.name))) 'Partial must not be accepted as final'
    Save-ReleaseFile 'v1.1.3-r1' $new $core
    Assert-True (Test-VerifiedFile (Join-Path $new $core.name) $core) 'Resumed result not verified'
    Write-Host 'PASS: module reuse, corrupt replacement, interrupted download and verified final file'
} finally { Remove-Item -LiteralPath $root -Recurse -Force }
