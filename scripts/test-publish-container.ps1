$ErrorActionPreference = "Stop"
$global:dockerCalls = @()
$global:dockerMode = "success"
$global:dockerMappings = @{}

function Get-TestIndexDigest {
    param([string]$Image)
    if ($Image -match '@(sha256:index-(?:full|images|pdf|essentials))$') {
        return $Matches[1]
    }
    if ($Image -match ':1\.9\.0-images$') { return "sha256:index-images" }
    if ($Image -match ':1\.9\.0-pdf$') { return "sha256:index-pdf" }
    if ($Image -match ':1\.9\.0-essentials$') { return "sha256:index-essentials" }
    return "sha256:index-full"
}

function global:docker {
    $call = @($args)
    $global:dockerCalls += [pscustomobject]@{ Args = $call }
    $global:LASTEXITCODE = 0
    $command = $call[0..2] -join " "

    if ($command -eq "buildx imagetools create") {
        if ($global:dockerMode -eq "copy-fails" -and
            @($global:dockerCalls | Where-Object { $_.Args[2] -eq "create" }).Count -eq 1) {
            $global:LASTEXITCODE = 1
            return
        }
        $source = $call[-1]
        $digest = Get-TestIndexDigest -Image $source
        for ($index = 3; $index -lt $call.Count - 1; $index++) {
            if ($call[$index] -eq "--tag") {
                $global:dockerMappings[$call[$index + 1]] = $digest
                $index++
            }
        }
        return
    }

    if ($command -ne "buildx imagetools inspect") {
        throw "Unexpected Docker command: $($call -join ' ')"
    }

    $image = $call[3]
    $digest = if ($global:dockerMappings.ContainsKey($image)) {
        $global:dockerMappings[$image]
    } else {
        Get-TestIndexDigest -Image $image
    }
    $platforms = @(
        @{ digest = "sha256:amd64-$($digest.Split('-')[-1])"; platform = @{ os = "linux"; architecture = "amd64" } }
        @{ digest = "sha256:arm64-$($digest.Split('-')[-1])"; platform = @{ os = "linux"; architecture = "arm64" } }
    )

    if ($global:dockerMode -eq "missing-arm" -and $image -like "ghcr.io/*") {
        $platforms = @($platforms[0])
    }
    if ($global:dockerMode -eq "missing-pdf-arm" -and $image -like "ghcr.io/*:1.9.0-pdf") {
        $platforms = @($platforms[0])
    }
    if ($global:dockerMode -eq "missing-essentials-arm" -and $image -like "ghcr.io/*:1.9.0-essentials") {
        $platforms = @($platforms[0])
    }
    if ($global:dockerMode -eq "extra-platform" -and $image -like "ghcr.io/*") {
        $platforms += @{ digest = "sha256:armv7-extra"; platform = @{ os = "linux"; architecture = "arm"; variant = "v7" } }
    }
    if ($global:dockerMode -eq "duplicate-platform" -and $image -like "ghcr.io/*") {
        $platforms += @{ digest = "sha256:amd64-duplicate"; platform = @{ os = "linux"; architecture = "amd64" } }
    }
    if ($global:dockerMode -eq "attestation" -and $image -like "ghcr.io/*") {
        $platforms += @{ digest = "sha256:attestation"; platform = @{ os = "unknown"; architecture = "unknown" }; annotations = @{ "vnd.docker.reference.type" = "attestation-manifest" } }
    }
    if ($global:dockerMode -eq "unknown-platform" -and $image -like "ghcr.io/*") {
        $platforms += @{ digest = "sha256:unknown-platform"; platform = @{ os = "unknown"; architecture = "unknown" } }
    }
    if (($global:dockerMode -eq "version-mismatch" -and $image -eq "paladini/i-love-open-converter:1.9.0-images") -or
        ($global:dockerMode -eq "alias-mismatch" -and $image -eq "paladini/i-love-open-converter:1.9")) {
        $platforms[1].digest = "sha256:arm64-different"
    }

    @{ digest = $digest; manifests = $platforms } | ConvertTo-Json -Depth 8 -Compress
}

function Reset-DockerMock {
    param([string]$Mode = "success")
    $global:dockerCalls = @()
    $global:dockerMappings = @{}
    $global:dockerMode = $Mode
}

function Get-CreateCalls {
    return @($global:dockerCalls | Where-Object { $_.Args.Count -ge 3 -and ($_.Args[0..2] -join " ") -eq "buildx imagetools create" })
}

function Get-CreateTags {
    param([Parameter(Mandatory)][object[]]$Call)
    $tags = @()
    for ($index = 3; $index -lt $Call.Count - 1; $index++) {
        if ($Call[$index] -eq "--tag") {
            $tags += $Call[$index + 1]
            $index++
        }
    }
    return $tags
}

$script = Join-Path $PSScriptRoot "publish-container.ps1"
Reset-DockerMock
& $script -Version "1.9.0"
$creates = @(Get-CreateCalls)
if ($creates.Count -ne 8) {
    throw "Expected four version copies followed by four alias promotions."
}
$expectedTagGroups = @(
    "paladini/i-love-open-converter:1.9.0|paladini/i-love-open-converter:1.9.0-full"
    "paladini/i-love-open-converter:1.9.0-images"
    "paladini/i-love-open-converter:1.9.0-pdf"
    "paladini/i-love-open-converter:1.9.0-essentials"
    "paladini/i-love-open-converter:1.9|paladini/i-love-open-converter:1.9-full|paladini/i-love-open-converter:latest|paladini/i-love-open-converter:full"
    "paladini/i-love-open-converter:1.9-images|paladini/i-love-open-converter:images"
    "paladini/i-love-open-converter:1.9-pdf|paladini/i-love-open-converter:pdf"
    "paladini/i-love-open-converter:1.9-essentials|paladini/i-love-open-converter:essentials"
)
$expectedSources = @(
    "ghcr.io/paladini/i-love-open-converter@sha256:index-full"
    "ghcr.io/paladini/i-love-open-converter@sha256:index-images"
    "ghcr.io/paladini/i-love-open-converter@sha256:index-pdf"
    "ghcr.io/paladini/i-love-open-converter@sha256:index-essentials"
    "paladini/i-love-open-converter@sha256:index-full"
    "paladini/i-love-open-converter@sha256:index-images"
    "paladini/i-love-open-converter@sha256:index-pdf"
    "paladini/i-love-open-converter@sha256:index-essentials"
)
for ($index = 0; $index -lt $creates.Count; $index++) {
    $actualTags = @(Get-CreateTags -Call $creates[$index].Args)
    if (($actualTags -join "|") -ne $expectedTagGroups[$index]) {
        throw "Unexpected destination tags in create call $($index + 1): $($actualTags -join ', ')"
    }
    if ($creates[$index].Args[-1] -ne $expectedSources[$index]) {
        throw "Expected digest-pinned source in create call $($index + 1)."
    }
}

# The previous release has no Essentials manifest.
Reset-DockerMock
& $script -Version "1.8.0"
if (@(Get-CreateCalls).Count -ne 6 -or ($global:dockerCalls.Args -match 'essentials')) {
    throw "Legacy releases must retain their three-profile layout."
}

# Source preflight failures must not publish any Docker Hub version or alias.
foreach ($mode in @("missing-arm", "missing-pdf-arm", "missing-essentials-arm", "extra-platform", "duplicate-platform", "unknown-platform")) {
    Reset-DockerMock -Mode $mode
    $failed = $false
    try { & $script -Version "1.9.0" } catch { $failed = $true }
    if (-not $failed -or @(Get-CreateCalls).Count -ne 0) {
        throw "Expected $mode to fail before any Docker Hub write."
    }
}

# Attestation descriptors are not runnable platforms and remain acceptable.
Reset-DockerMock -Mode "attestation"
& $script -Version "1.9.0"
if (@(Get-CreateCalls).Count -ne 8) { throw "Expected attestation descriptors to be ignored." }

# All version tags are copied before they are validated; aliases must wait for
# every profile's copied version manifests to match GHCR.
Reset-DockerMock -Mode "version-mismatch"
$failed = $false
try { & $script -Version "1.9.0" } catch { $failed = $true }
if (-not $failed -or @(Get-CreateCalls).Count -ne 4) {
    throw "A mismatched version profile must fail before moving aliases are promoted."
}
$versionCalls = @(Get-CreateCalls)
foreach ($call in $versionCalls) {
    if ((Get-CreateTags -Call $call.Args | Where-Object { $_ -in @(
        "paladini/i-love-open-converter:1.9", "paladini/i-love-open-converter:1.9-full",
        "paladini/i-love-open-converter:1.9-images", "paladini/i-love-open-converter:1.9-pdf",
        "paladini/i-love-open-converter:1.9-essentials", "paladini/i-love-open-converter:essentials",
        "paladini/i-love-open-converter:latest", "paladini/i-love-open-converter:full",
        "paladini/i-love-open-converter:images", "paladini/i-love-open-converter:pdf"
    ) }).Count -gt 0) {
        throw "A moving alias was published before all version tags passed verification."
    }
}

# A failed/mismatched first alias blocks later profile aliases.
Reset-DockerMock -Mode "alias-mismatch"
$failed = $false
try { & $script -Version "1.9.0" } catch { $failed = $true }
$aliasCreates = @(Get-CreateCalls)
if (-not $failed -or $aliasCreates.Count -ne 5) {
    throw "A full-profile alias verification failure must stop subsequent profile alias publication."
}

foreach ($mode in @("copy-fails")) {
    Reset-DockerMock -Mode $mode
    $failed = $false
    try { & $script -Version "1.9.0" } catch { $failed = $true }
    if (-not $failed -or @(Get-CreateCalls).Count -ne 1) {
        $callsText = @($global:dockerCalls | ForEach-Object { $_.Args -join " " }) -join "`n"
        throw "Expected $mode to stop after its failing Docker Hub copy (failed=$failed, creates=$(@(Get-CreateCalls).Count), mode=$global:dockerMode).`n$callsText"
    }
}

Reset-DockerMock
$failed = $false
try { & $script -Version "1.9" } catch { $failed = $true }
if (-not $failed -or $global:dockerCalls.Count -ne 0) {
    throw "Invalid versions must fail before calling Docker."
}
$global:LASTEXITCODE = 0
Write-Host "Container publishing script checks passed."
