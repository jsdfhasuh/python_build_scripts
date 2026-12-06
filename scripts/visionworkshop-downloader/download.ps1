#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Tag,
    [string]$Destination,
    [switch]$Yes,
    [switch]$PlanOnly
)

$ErrorActionPreference = 'Stop'
$ReleaseRepo = 'jsdfhasuh/emo-vision-train-release'
$TagPattern = '^v\d+\.\d+\.\d+(?:-preview\.[1-9]\d*)?$'
$MetadataNames = @('module-index.json', 'SHA256SUMS.txt',
    'visionworkshop-modular-release-identity.json', 'INSTALL.md')

function Get-ReleaseJson([string]$Path) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $result = Invoke-RestMethod -Uri ("https://api.github.com/repos/$ReleaseRepo" + $Path) -Headers @{'Accept'='application/vnd.github+json'; 'X-GitHub-Api-Version'='2022-11-28'} -UserAgent 'VisionWorkshop-Downloader/1.0'
    foreach ($item in $result) { $item }
}

function Test-ModularRelease($Release) {
    if ($Release.draft -ne $false -or $Release.tag_name -notmatch $TagPattern) { return $false }
    if ([bool]$Release.prerelease -ne ($Release.tag_name -match '-preview\.')) { return $false }
    $names = @($Release.assets | ForEach-Object { $_.name })
    foreach ($name in $MetadataNames) {
        if ($names -notcontains $name) { return $false }
    }
    return $true
}

function Get-SelectableReleases {
    $releases = @()
    for ($page = 1; ; $page++) {
        $batch = @(Get-ReleaseJson "/releases?per_page=100&page=$page")
        $releases += @($batch | Where-Object { Test-ModularRelease $_ })
        if ($batch.Count -lt 100) { break }
    }
    $releases | Sort-Object -Property @{Expression = { [version](($_.tag_name -replace '^v','') -replace '-preview\.\d+$','') }; Descending = $true},
        @{Expression = { if ($_.prerelease) { [int]($_.tag_name -replace '^.*-preview\.','') } else { [int]::MaxValue } }; Descending = $true}
}

function Format-Bytes([long]$Bytes) {
    if ($Bytes -ge 1000000000) { return ('{0:F2} GB' -f ($Bytes / 1000000000)) }
    return ('{0:F2} MB' -f ($Bytes / 1000000))
}

function Test-VerifiedFile([string]$Path, $Descriptor) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    if ((Get-Item -LiteralPath $Path).Length -ne [long]$Descriptor.bytes) { return $false }
    return ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $Descriptor.sha256)
}

function Get-AssetDescriptor($Asset) {
    if ($Asset.name -notmatch '^[A-Za-z0-9][A-Za-z0-9._+-]{0,199}$' -or
        $Asset.state -ne 'uploaded' -or [long]$Asset.size -le 0 -or
        $Asset.digest -cnotmatch '^sha256:[a-f0-9]{64}$') {
        throw "Invalid release asset: $($Asset.name)"
    }
    [pscustomobject]@{name=[string]$Asset.name; bytes=[long]$Asset.size; sha256=$Asset.digest.Substring(7)}
}

function Get-AssetMap($Release) {
    $map = @{}
    foreach ($asset in $Release.assets) {
        if ($map.ContainsKey($asset.name)) { throw "Duplicate release asset: $($asset.name)" }
        $map[$asset.name] = Get-AssetDescriptor $asset
    }
    return $map
}

function Get-Checksums([string]$Path) {
    $sums = @{}
    foreach ($line in (Get-Content -LiteralPath $Path -Encoding UTF8)) {
        if (-not $line) { continue }
        if ($line -cnotmatch '^([a-f0-9]{64})  ([A-Za-z0-9][A-Za-z0-9._+-]{0,199})$') { throw 'Invalid SHA256SUMS.txt line' }
        $hash = $Matches[1]; $name = $Matches[2]
        if ($sums.ContainsKey($name)) { throw "Duplicate checksum: $name" }
        $sums[$name] = $hash
    }
    return $sums
}

function Get-ReleaseArchives($Release, $Index, $Identity, $Assets, $Checksums) {
    $channel = if ($Release.prerelease) { 'preview' } else { 'stable' }
    $qualification = if ($Release.prerelease) { 'NOT_QUALIFIED' } else { 'QUALIFIED' }
    $version = ($Release.tag_name -replace '^v','') -replace '-preview\.\d+$',''
    if ($Index.type -ne 'visionworkshop-module-index' -or $Index.schema_version -ne 1 -or
        $Index.protocol_version -ne 4 -or $Index.module_api -ne 1 -or
        $Index.python.abi -ne 'cp312' -or $Index.python.platform -ne 'win_amd64' -or
        $Index.core.version -ne $version -or $Index.qualification.release -ne $qualification -or
        $Identity.schema_version -ne 1 -or $Identity.product -ne 'VisionWorkshop' -or
        $Identity.release_tag -ne $Release.tag_name -or $Identity.release_channel -ne $channel -or
        $Identity.core_version -ne $version -or $Identity.release_qualification -ne $qualification -or
        $Identity.build_id -ne $Index.build.build_id -or
        $Identity.application_commit -ne $Index.build.app_sha -or
        $Identity.builder_commit -ne $Index.build.packager_sha) {
        throw 'Release identity, protocol, Windows ABI or channel mismatch'
    }
    if ($Release.prerelease) {
        $preview = $Release.tag_name -replace '^.*-preview\.',''
        if ($Index.build.build_id -ne ($version + '+preview' + $preview)) { throw 'Preview build identity mismatch' }
    } elseif ($Index.build.build_id -match '\+preview\d+$') { throw 'Preview build is not Stable' }
    $archives = @($Index.core.archive) + @($Index.modules | ForEach-Object { $_.archive })
    if ($archives.Count -lt 2 -or $Index.asset_count -ne $archives.Count) { throw 'Incomplete archive index' }
    $seen = @{}; $total = 0L
    foreach ($archive in $archives) {
        $name = [string]$archive.name
        if ($name -notmatch '^[A-Za-z0-9][A-Za-z0-9._+-]{0,195}\.zip$' -or $seen.ContainsKey($name) -or
            -not $Assets.ContainsKey($name) -or $archive.sha256 -cnotmatch '^[a-f0-9]{64}$' -or
            [long]$archive.bytes -le 0 -or $Assets[$name].bytes -ne [long]$archive.bytes -or
            $Assets[$name].sha256 -cne $archive.sha256 -or $Checksums[$name] -cne $archive.sha256) {
            throw "Archive metadata mismatch: $name"
        }
        $seen[$name] = $true
        $total += [long]$archive.bytes
    }
    if ($total -ne [long]$Index.total_archive_bytes) { throw 'Archive total size mismatch' }
    return $archives
}

function Invoke-Transfer([string]$Url, [string]$Part) {
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($null -ne $curl) {
        $resume = Test-Path -LiteralPath $Part -PathType Leaf
        $argsList = @('--fail','--location','--proto','=https','--proto-redir','=https',
            '--connect-timeout','30','--progress-bar','--output',$Part,'--continue-at','-',$Url)
        & $curl.Source @argsList
        $code = $LASTEXITCODE
        if ($resume -and ($code -eq 33 -or $code -eq 36)) {
            Write-Host 'Server cannot resume this file; restarting this file only.'
            Remove-Item -LiteralPath $Part -Force
            & $curl.Source @argsList
            $code = $LASTEXITCODE
        }
        if ($code -ne 0) { throw "Download interrupted (curl exit $code). Run again to resume: $Part" }
    } else {
        Write-Host 'curl.exe unavailable: PowerShell download fallback (this file restarts if interrupted).'
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Part
    }
}

function Save-ReleaseFile([string]$ReleaseTag, [string]$Target, $Descriptor, [string]$ReusePath = '') {
    $path = Join-Path $Target $Descriptor.name
    if (Test-VerifiedFile $path $Descriptor) { return }
    $part = "$path.$($Descriptor.sha256).part"
    if ($ReusePath -and (Test-VerifiedFile $ReusePath $Descriptor)) {
        Write-Host "Reuse: $($Descriptor.name)" -ForegroundColor Green
        Copy-Item -LiteralPath $ReusePath -Destination $part -Force
    } else {
        if (Test-Path -LiteralPath $part -PathType Leaf) {
            $length = (Get-Item -LiteralPath $part).Length
            if ($length -ge [long]$Descriptor.bytes -and -not (Test-VerifiedFile $part $Descriptor)) {
                Remove-Item -LiteralPath $part -Force
            }
        }
        if (-not (Test-VerifiedFile $part $Descriptor)) {
            $url = "https://github.com/$ReleaseRepo/releases/download/$ReleaseTag/$($Descriptor.name)"
            Invoke-Transfer $url $part
        }
    }
    if (-not (Test-VerifiedFile $part $Descriptor)) {
        if ((Test-Path -LiteralPath $part -PathType Leaf) -and
            (Get-Item -LiteralPath $part).Length -ge [long]$Descriptor.bytes) {
            Remove-Item -LiteralPath $part -Force
        }
        throw "Size/SHA-256 verification failed: $($Descriptor.name)"
    }
    # The original destination remains untouched until the replacement is verified.
    Move-Item -LiteralPath $part -Destination $path -Force
}

function Get-PackagePlan([string]$Root, [string]$Target, $Archives) {
    $sources = @($Root) + @(Get-ChildItem -LiteralPath $Root -Directory |
        Where-Object { $_.Name -match $TagPattern -and $_.FullName -ne $Target } |
        ForEach-Object { $_.FullName })
    foreach ($archive in $Archives) {
        if (Test-VerifiedFile (Join-Path $Target $archive.name) $archive) {
            [pscustomobject]@{Archive=$archive; Action='Present'; Source=''}
            continue
        }
        $source = ''
        foreach ($folder in $sources) {
            $candidate = Join-Path $folder $archive.name
            if (Test-VerifiedFile $candidate $archive) { $source = $candidate; break }
        }
        $action = if ($source) { 'Reuse' } else { 'Download' }
        [pscustomobject]@{Archive=$archive; Action=$action; Source=$source}
    }
}

function Invoke-Downloader {
    Write-Host 'Vision Workshop Downloader - Protocol 4 Windows offline packages' -ForegroundColor Cyan
    if ($Tag) {
        if ($Tag -notmatch $TagPattern) { throw 'Use an exact modular release tag, e.g. v1.0.44-preview.1' }
        $release = Get-ReleaseJson "/releases/tags/$Tag"
        if ($release.tag_name -ne $Tag -or -not (Test-ModularRelease $release)) { throw 'Not a published modular Release' }
    } else {
        $available = @(Get-SelectableReleases)
        if ($available.Count -eq 0) { throw 'No public Protocol 4 releases found' }
        for ($i = 0; $i -lt $available.Count; $i++) {
            $kind = if ($available[$i].prerelease) { 'Preview' } else { 'Stable' }
            Write-Host ("[{0}] {1} ({2})" -f ($i+1),$available[$i].tag_name,$kind)
        }
        $number = 1
        if (-not $Yes) {
            $choice = Read-Host 'Select version [1]'
            if ($choice -and (-not [int]::TryParse($choice, [ref]$number) -or $number -lt 1 -or $number -gt $available.Count)) {
                throw 'Invalid version choice'
            }
        }
        $release = $available[$number-1]
    }
    $root = $Destination
    if (-not $root) {
        $root = Join-Path $PSScriptRoot 'VisionWorkshop-Packages'
        if (-not $Yes) {
            $choice = Read-Host "Package folder [$root]"
            if ($choice) { $root = $choice.Trim('"') }
        }
    }
    $root = [IO.Path]::GetFullPath($root)
    $target = Join-Path $root $release.tag_name
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    Write-Host "Selected: $($release.tag_name)"
    Write-Host "Destination: $target"
    $assets = Get-AssetMap $release
    $sumsName = 'SHA256SUMS.txt'
    Save-ReleaseFile $release.tag_name $target $assets[$sumsName]
    $sums = Get-Checksums (Join-Path $target $sumsName)
    foreach ($name in ($MetadataNames | Where-Object { $_ -ne $sumsName })) {
        if ($sums[$name] -cne $assets[$name].sha256) { throw "Metadata checksum mismatch: $name" }
        Save-ReleaseFile $release.tag_name $target $assets[$name]
    }
    $index = Get-Content -LiteralPath (Join-Path $target 'module-index.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $identity = Get-Content -LiteralPath (Join-Path $target 'visionworkshop-modular-release-identity.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $archives = @(Get-ReleaseArchives $release $index $identity $assets $sums)
    $plan = @(Get-PackagePlan $root $target $archives)
    $needed = 0L; $reused = 0L
    foreach ($entry in $plan) {
        Write-Host ('{0,-9} {1,12}  {2}' -f $entry.Action,(Format-Bytes $entry.Archive.bytes),$entry.Archive.name)
        if ($entry.Action -eq 'Download') { $needed += [long]$entry.Archive.bytes }
        else { $reused += [long]$entry.Archive.bytes }
    }
    Write-Host ("Archives: {0}; locally available: {1}; download upper bound before resume: {2}" -f $plan.Count,(Format-Bytes $reused),(Format-Bytes $needed))
    if ($PlanOnly) { return }
    if (-not $Yes -and (Read-Host 'Prepare complete offline package? [Y/n]') -match '^(n|no)$') { return }
    for ($i = 0; $i -lt $plan.Count; $i++) {
        $entry = $plan[$i]
        if ($entry.Action -eq 'Present') { continue }
        Write-Host ("[{0}/{1}] {2} {3}" -f ($i+1),$plan.Count,$entry.Action,$entry.Archive.name)
        Save-ReleaseFile $release.tag_name $target $entry.Archive $entry.Source
    }
    Write-Host "Complete: $($plan.Count) verified Core/module ZIPs. Copy the entire folder to the offline PC." -ForegroundColor Green
    Write-Host "Read: $(Join-Path $target 'INSTALL.md')"
}

if ($MyInvocation.InvocationName -ne '.') {
    try { Invoke-Downloader }
    catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
}
