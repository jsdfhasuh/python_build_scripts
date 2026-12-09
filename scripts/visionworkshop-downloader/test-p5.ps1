#requires -Version 5.1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'download.ps1')
function Assert($Ok, [string]$Why) { if (-not $Ok) { throw $Why } }
function Reject([scriptblock]$Test, [string]$Why) {
    $hit = $false
    try { & $Test | Out-Null } catch { $hit = $true }
    Assert $hit $Why
}
$root = Join-Path ([IO.Path]::GetTempPath()) ('vw-p5-media-' + [guid]::NewGuid().ToString('N'))
$created = [IO.Directory]::CreateDirectory($root)
$old = [pscustomobject]@{id=11;tag_name='v1.1.0-preview.1-r1';draft=$false;prerelease=$true}
$current = [pscustomobject]@{id=29;tag_name='v1.1.0-preview.1-r2';draft=$false;prerelease=$true}
$allAssets = @{'11'=@();'29'=@()}
$allBytes = @{}
$script:counter = 1000
$script:received = @()
$script:requests = @()
function Hex([byte[]]$Data) {
    $h = [Security.Cryptography.SHA256]::Create()
    try { [BitConverter]::ToString($h.ComputeHash($Data)).Replace('-','').ToLowerInvariant() }
    finally { $h.Dispose() }
}
function AddPart($Owner, [string]$Name, [byte[]]$Content) {
    $script:counter++
    $id = $script:counter; $hash = Hex $Content
    $allBytes[[string]$id] = $Content
    $allAssets[[string]$Owner.id] += [pscustomobject]@{name=$Name;id=$id;state='uploaded';size=$Content.Length;digest="sha256:$hash"}
    [pscustomobject]@{name=$Name;size=$Content.Length;sha256=$hash;source=@{kind='github';repository=$ReleaseRepo;release_id=$Owner.id;asset_id=$id;tag=$Owner.tag_name}}
}
function Archive([string]$Format, $Parts) {
    $data=[Collections.Generic.List[byte]]::new()
    foreach ($p in $Parts) {$data.AddRange([byte[]]$allBytes[[string]$p.source.asset_id])}
    [pscustomobject]@{format=$Format;size=$data.Count;sha256=(Hex $data.ToArray());expanded_size=17;file_count=2;parts=@($Parts)}
}
function Get-ReleaseJson([string]$Path) {
    $script:requests += $Path
    if ($Path -eq ('/releases/tags/'+$current.tag_name)) { return $current }
    if ($Path -eq '/releases/11') { return $old }
    if ($Path -match '^/releases/(11|29)/assets\?per_page=100&page=1$') {
        foreach ($i in $allAssets[$Matches[1]]) { $i }; return
    }
    throw "Unexpected API route: $Path"
}
function Invoke-Transfer([string]$Url,[string]$Part,[bool]$ApiAsset=$false) {
    if (-not $ApiAsset -or $Url -notmatch '^https://api\.github\.com/repos/jsdfhasuh/emo-vision-train-release/releases/assets/(\d+)$') {
        throw "Not an exact official asset API endpoint: $Url"
    }
    $id = $Matches[1]
    $script:received += $id
    if (-not $allBytes.ContainsKey($id)) { throw "Missing material $id" }
    [IO.File]::WriteAllBytes($Part,$allBytes[$id])
}
try {
    $a=AddPart $current 'root.zip.part001' ([byte[]](1,2)); $b=AddPart $current 'root.zip.part002' ([byte[]](3,4))
    $c=AddPart $current 'core.tar.zst' ([byte[]](5,6)); $m=AddPart $old 'module.tar.zst' ([byte[]](7,8))
    $d=AddPart $current 'VisionWorkshop-Downloader.zip' ([byte[]](9))
    $boot=AddPart $current 'VisionWorkshop-Setup.ps1' ([byte[]](10))
    $src=@{app_sha=('a'*40);packager_sha=('b'*40)}
    $doc = [ordered]@{protocol_version=5;launcher_api=1;state_format=1;channel='preview';core_version='1.1.0';release_revision=2
        source=$src;release_notes='actual notes';python=@{version='3.12.10';abi='cp312';platform='win_amd64'};entrypoint='VisionWorkshopCore.exe'
        core=@{source=$src;core_build_id='b1';manifest_sha256=('a'*64);inventory_sha256=('b'*64);archive=(Archive 'tar.zst' @($c))}
        modules=@{'feature.test'=@{content_sha256=('c'*64);contract_sha256=('d'*64);archive=(Archive 'tar.zst' @($m))}}
        baseline=(Archive 'zip' @($a,$b));downloader=$d;baseline_bootstrap=$boot}
    $raw=[Text.Encoding]::UTF8.GetBytes(($doc|ConvertTo-Json -Depth 15 -Compress))
    $man=AddPart $current 'release-manifest.json' $raw; $off=AddPart $current 'offline-bundle.json' $raw
    $sums= @{}
    foreach ($p in @($a,$b,$c,$m,$d,$boot,$man,$off)) {$sums[$p.name]=$p.sha256}
    $lines=[string]::Join([char]10,@($sums.GetEnumerator()|ForEach-Object {$_.Value+'  '+$_.Key}))
    $sum=AddPart $current 'SHA256SUMS.txt' ([Text.Encoding]::UTF8.GetBytes($lines))
    $Tag=$current.tag_name; $Destination=$root; $Yes=$true; $PlanOnly=$true
    Invoke-Downloader
    Assert ($received.Count -eq 3) 'Plan-only must not download payload files'
    $target=Join-Path $root $Tag
    $cache=[IO.Directory]::CreateDirectory((Join-Path $root $old.tag_name))
    [IO.File]::WriteAllBytes((Join-Path $cache.FullName $m.name),$allBytes[[string]$m.source.asset_id])
    $PlanOnly=$false
    Invoke-Downloader
    Assert ((Get-FileHash (Join-Path $target $m.name)).Hash.ToLowerInvariant() -ceq $m.sha256) 'Reused historical bytes differ'
    Assert ($received -notcontains ([string]$m.source.asset_id)) 'Historical cache was redownloaded'
    Assert ($requests -contains '/releases/11/assets?per_page=100&page=1') 'Actual history membership was not checked'
    [IO.File]::Delete((Join-Path $target $m.name)); [IO.File]::Delete((Join-Path $cache.FullName $m.name))
    Invoke-Downloader
    Assert ($received[-1] -eq [string]$m.source.asset_id) 'History download used the current tag or wrong ID'
    $v=$doc|ConvertTo-Json -Depth 15 -Compress|ConvertFrom-Json
    $tab=@{'29'=@{tag=$Tag;assets=(Get-P5AssetTable $current)}}
    $v.modules.'feature.test'.archive.parts[0].source.asset_id=999
    Reject { Get-P5Plan $current $v $sums $tab } 'Wrong asset id accepted'
    $v.modules.'feature.test'.archive.parts[0].source.asset_id=$m.source.asset_id
    $v.modules.'feature.test'.archive.parts[0].source.repository='other/repo'
    Reject { Get-P5Plan $current $v $sums $tab } 'Foreign repository accepted'
    $v.modules.'feature.test'.archive.parts[0].source.repository=$ReleaseRepo
    $v.baseline_bootstrap=$null
    Reject { Get-P5Plan $current $v $sums $tab } 'Split root without bootstrap accepted'
    $v.baseline.parts=@($b,$a)
    Reject { Test-P5Streams $target $v } 'Reversed parts accepted despite whole digest mismatch'
    $v.baseline.parts=@($a,$b); [IO.File]::Delete((Join-Path $target $b.name))
    Reject { Test-P5Streams $target $v } 'Missing split part accepted'
    Write-Host 'PASS: P5 offline plan/download, indexed current and historical IDs, verified local reuse, split order, missing shard, foreign source and bootstrap rejection.'
} finally {
    if ([IO.Path]::GetDirectoryName($root) -eq [IO.Path]::GetTempPath().TrimEnd('\') -and
        [IO.Path]::GetFileName($root) -match '^vw-p5-media-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $root -Recurse -Force
    }
}
