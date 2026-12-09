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
$P5TagPattern = '^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-preview\.([1-9]\d*))?-r([1-9]\d*)$'
$TagPattern = '^v\d+\.\d+\.\d+(?:-preview\.[1-9]\d*)?(?:-r[1-9]\d*)?$'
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
    # The selected P5 release loads and verifies the paginated asset list by release ID.
    if ($Release.tag_name -cmatch $P5TagPattern) { return [long]$Release.id -gt 0 }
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
    $releases | Sort-Object -Property @{Expression = { [version]($_.tag_name -replace '^v','' -replace '[-].*$','') }; Descending = $true},
        @{Expression = { if ($_.prerelease) { 0 } else { 1 } }; Descending = $true},
        @{Expression = { if ($_.tag_name -match '-r([1-9]\d*)$') { [long]$Matches[1] } elseif ($_.tag_name -match '-preview\.([1-9]\d*)$') { [long]$Matches[1] } else { 1 } }; Descending = $true}
}

function Format-Bytes([long]$Bytes) {
    if ($Bytes -ge 1000000000) { return ('{0:F2} GB' -f ($Bytes / 1000000000)) }
    return ('{0:F2} MB' -f ($Bytes / 1000000))
}

function Test-VerifiedFile([string]$Path, $Descriptor) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    $stream = [IO.File]::OpenRead($Path)
    try {
        if ($stream.Length -ne [long]$Descriptor.bytes) { return $false }
        $h = [Security.Cryptography.SHA256]::Create()
        try { return [BitConverter]::ToString($h.ComputeHash($stream)).Replace('-','').ToLowerInvariant() -ceq $Descriptor.sha256 }
        finally { $h.Dispose() }
    } finally { $stream.Dispose() }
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

function Invoke-Transfer([string]$Url, [string]$Part, [bool]$ApiAsset = $false) {
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($null -ne $curl) {
        $resume = Test-Path -LiteralPath $Part -PathType Leaf
        $argsList = @('--fail','--location','--proto','=https','--proto-redir','=https',
            '--connect-timeout','30','--progress-bar','--output',$Part,'--continue-at','-',$Url)
        if ($ApiAsset) { $argsList = @('--header','Accept: application/octet-stream') + $argsList }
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
        $headers = if ($ApiAsset) { @{'Accept'='application/octet-stream'} } else { @{} }
        Invoke-WebRequest -UseBasicParsing -Uri $Url -Headers $headers -OutFile $Part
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
            if ($Descriptor.asset_id) {
                $url = "https://api.github.com/repos/$ReleaseRepo/releases/assets/$($Descriptor.asset_id)"
                Invoke-Transfer $url $part $true
            } else { Invoke-Transfer $url $part }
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

function Get-P5AssetTable($Release) {
    $map = @{}
    for ($p = 1; ; $p++) {
        $items = @(Get-ReleaseJson "/releases/$($Release.id)/assets?per_page=100&page=$p")
        foreach ($a in $items) {
            if ($map.ContainsKey($a.name)) { throw "Duplicate asset in release: $($a.name)" }
            $desc = Get-AssetDescriptor $a
            if ([long]$a.id -le 0 -or $desc.name -match '^(?:CON|NUL|PRN|AUX|(?:COM|LPT)[1-9])(?:\.|$)' -or $desc.name.EndsWith('.')) { throw 'Invalid asset ID or Windows filename' }
            $desc | Add-Member -NotePropertyName asset_id -NotePropertyValue ([long]$a.id)
            $map[$a.name] = $desc
        }
        if ($items.Count -lt 100) { break }
    }
    return $map
}

function Get-P5Plan($Release, $Manifest, $Sums, $Tables) {
    if ($Release.tag_name -cnotmatch $P5TagPattern) { throw 'Invalid P5 release tag' }
    $version = "$($Matches[1]).$($Matches[2]).$($Matches[3])"; $revision = [long]$Matches[5]
    $preview = [bool]$Matches[4]; $channel = if ($preview) { 'preview' } else { 'stable' }
    if ($Release.draft -ne $false -or $Release.prerelease -ne $preview -or
        $Manifest.protocol_version -ne 5 -or $Manifest.launcher_api -ne 1 -or $Manifest.state_format -ne 1 -or
        $Manifest.channel -cne $channel -or $Manifest.core_version -cne $version -or $Manifest.release_revision -ne $revision -or
        $Manifest.entrypoint -cne 'VisionWorkshopCore.exe' -or $Manifest.python.version -cne '3.12.10' -or
        $Manifest.python.abi -cne 'cp312' -or $Manifest.python.platform -cne 'win_amd64' -or
        $Manifest.source.app_sha -cnotmatch '^[a-f0-9]{40}$' -or $Manifest.source.packager_sha -cnotmatch '^[a-f0-9]{40}$' -or
        $Manifest.core.source.app_sha -cnotmatch '^[a-f0-9]{40}$' -or $Manifest.core.source.packager_sha -cnotmatch '^[a-f0-9]{40}$' -or
        $Manifest.core.manifest_sha256 -cnotmatch '^[a-f0-9]{64}$' -or $Manifest.core.inventory_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
        $Manifest.core.core_build_id -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._+-]{0,95}$' -or
        $Manifest.downloader.name -cne 'VisionWorkshop-Downloader.zip' -or $Manifest.baseline.format -cne 'zip' -or
        $Manifest.core.archive.format -cne 'tar.zst') { throw 'P5 protocol, tag, source or baseline identity differs' }
    $archives = @($Manifest.baseline, $Manifest.core.archive)
    foreach ($m in $Manifest.modules.psobject.Properties) {
        if ($m.Name -cnotmatch '^[a-z][a-z0-9._-]{0,127}$' -or $m.Value.archive.format -cne 'tar.zst' -or
            $m.Value.content_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
            $m.Value.contract_sha256 -cnotmatch '^[a-f0-9]{64}$') { throw 'Invalid P5 module identity' }
        $archives += $m.Value.archive
    }
    if (@($Manifest.baseline.parts).Count -gt 1 -and $Manifest.baseline_bootstrap.name -cne 'VisionWorkshop-Setup.ps1') {
        throw 'Split baseline is missing its verified bootstrap'
    }
    $extra = @($Manifest.downloader)
    if ($Manifest.baseline_bootstrap) {
        if ($Manifest.baseline_bootstrap.name -cne 'VisionWorkshop-Setup.ps1') { throw 'Unexpected bootstrap asset' }
        $extra += $Manifest.baseline_bootstrap
    }
    $all = @()
    foreach ($a in $archives) {
        if ([long]$a.size -le 0 -or [long]$a.file_count -le 0 -or [long]$a.expanded_size -le 0 -or
            $a.sha256 -cnotmatch '^[a-f0-9]{64}$' -or @($a.parts).Count -lt 1 -or @($a.parts).Count -gt 256) { throw 'Invalid archive descriptor' }
        $length = 0L
        foreach ($part in $a.parts) { $length += [long]$part.size; $all += $part }
        if ($length -ne [long]$a.size -or (@($a.parts).Count -eq 1 -and $a.parts[0].sha256 -cne $a.sha256)) { throw 'Archive length or single part digest differs' }
    }
    $seen = @{}
    foreach ($part in @($all) + $extra) {
        $s = $part.source
        if ($s.kind -cne 'github' -or $s.repository -cne $ReleaseRepo -or $s.tag -cnotmatch $P5TagPattern -or
            [long]$s.release_id -le 0 -or [long]$s.asset_id -le 0 -or
            $seen.ContainsKey([string]$part.name) -or $Sums[$part.name] -cne $part.sha256) { throw "Untrusted or duplicate shard: $($part.name)" }
        $seen[$part.name] = $true
        $rid = [string]$s.release_id
        if (-not $Tables.ContainsKey($rid)) {
            $owner = Get-ReleaseJson "/releases/$rid"
            if ([long]$owner.id -ne [long]$s.release_id -or $owner.draft -ne $false -or $owner.tag_name -cne $s.tag -or
                [bool]$owner.prerelease -ne ($s.tag -match '-preview\.')) { throw "Historical release ID/tag differs: $rid" }
            $Tables[$rid] = @{tag=$owner.tag_name; assets=(Get-P5AssetTable $owner)}
        }
        $entry = $Tables[$rid]; $item = $entry.assets[$part.name]
        if ($entry.tag -cne $s.tag -or $null -eq $item -or $item.name -cne $part.name -or [long]$item.asset_id -ne [long]$s.asset_id -or
            [long]$item.bytes -ne [long]$part.size -or $item.sha256 -cne $part.sha256) { throw "Shard identity mismatch: $($part.name)" }
        $item
    }
}

function Test-P5Streams([string]$Target, $Manifest) {
    $archives = @($Manifest.baseline, $Manifest.core.archive)
    foreach ($m in $Manifest.modules.psobject.Properties) { $archives += $m.Value.archive }
    foreach ($a in $archives) {
        if (@($a.parts).Count -eq 1) { continue } # Each single-part stream was already verified.
        $h = [Security.Cryptography.SHA256]::Create()
        try {
            $buffer = New-Object byte[] (1024*1024)
            foreach ($part in $a.parts) {
                $stream = [IO.File]::OpenRead((Join-Path $Target $part.name))
                try {
                    while (($n = $stream.Read($buffer,0,$buffer.Length)) -gt 0) { $null = $h.TransformBlock($buffer,0,$n,$buffer,0) }
                } finally { $stream.Dispose() }
            }
            $null = $h.TransformFinalBlock([byte[]]@(),0,0)
            if ([BitConverter]::ToString($h.Hash).Replace('-','').ToLowerInvariant() -cne $a.sha256) { throw 'Ordered archive checksum mismatch' }
        } finally { $h.Dispose() }
    }
}

function Invoke-P5Downloader($Release, [string]$Root, [string]$Target) {
    $assets = Get-P5AssetTable $Release
    $meta = @('SHA256SUMS.txt','release-manifest.json','offline-bundle.json')
    foreach ($name in $meta) {
        if (-not $assets.ContainsKey($name) -or [long]$assets[$name].bytes -gt 4194304) { throw "Missing or oversized metadata: $name" }
        Save-ReleaseFile $Release.tag_name $Target $assets[$name]
    }
    $sums = Get-Checksums (Join-Path $Target $meta[0])
    foreach ($name in $meta[1..2]) {
        if ($sums[$name] -cne $assets[$name].sha256) { throw "Metadata checksum differs: $name" }
    }
    if ($assets[$meta[1]].sha256 -cne $assets[$meta[2]].sha256) { throw 'Offline descriptor differs from its release catalog' }
    $doc = Get-Content -LiteralPath (Join-Path $Target $meta[1]) -Raw -Encoding UTF8 | ConvertFrom-Json
    $tables = @{}
    $tables[[string]$Release.id] = @{tag=$Release.tag_name; assets=$assets}
    $parts = @(Get-P5Plan $Release $doc $sums $tables)
    $plan = @(Get-PackagePlan $Root $Target $parts)
    $needed = 0L
    foreach ($step in $plan) {
        if ($step.Action -eq 'Download') { $needed += $step.Archive.bytes }
        Write-Host ('{0,-9} {1,12}  {2}' -f $step.Action,(Format-Bytes $step.Archive.bytes),$step.Archive.name)
    }
    Write-Host ("{0} files, download upper bound before resume: {1}" -f $plan.Count,(Format-Bytes $needed))
    if ($PlanOnly -or (-not $Yes -and (Read-Host 'Prepare verified offline media? [Y/n]') -match '^(n|no)$')) { return }
    foreach ($step in $plan) {
        if ($step.Action -ne 'Present') { Save-ReleaseFile $Release.tag_name $Target $step.Archive $step.Source }
    }
    Test-P5Streams $Target $doc
    Write-Host 'Offline media verified. Copy the entire folder. Unzip the root ZIP to a new folder, or use its supplied Setup script for split ZIPs. Launch VisionWorkshop.exe.'
}

function Invoke-Downloader {
    Write-Host 'Vision Workshop Downloader - standalone Windows offline packages' -ForegroundColor Cyan
    if ($Tag) {
        if ($Tag -notmatch $TagPattern) { throw 'Use an exact modular release tag, e.g. v1.0.44-preview.1' }
        $release = Get-ReleaseJson "/releases/tags/$Tag"
        if ($release.tag_name -ne $Tag -or -not (Test-ModularRelease $release)) { throw 'Not a published modular Release' }
    } else {
        $available = @(Get-SelectableReleases)
        if ($available.Count -eq 0) { throw 'No published VisionWorkshop releases found' }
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
    if ($release.tag_name -cmatch $P5TagPattern) {
        Invoke-P5Downloader $release $root $target
        return
    }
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
