$ErrorActionPreference = "Stop"
$global:dockerCalls = @()
$global:dockerMode = "success"

function global:docker {
    $global:dockerCalls += ,@($args)
    $global:LASTEXITCODE = 0
    if ($args[0..2] -join " " -eq "buildx imagetools create") {
        if ($global:dockerMode -eq "copy-fails") { $global:LASTEXITCODE = 1 }
        return
    }
    if ($args[0..2] -join " " -ne "buildx imagetools inspect") {
        throw "Unexpected Docker command: $args"
    }
    $image = $args[3]
    $platforms = @(
        @{ digest = "sha256:amd64"; platform = @{ os = "linux"; architecture = "amd64" } }
        @{ digest = "sha256:arm64"; platform = @{ os = "linux"; architecture = "arm64" } }
    )
    if ($global:dockerMode -eq "missing-arm" -and $image -like "ghcr.io/*") {
        $platforms = @($platforms[0])
    }
    if (($global:dockerMode -eq "mismatch" -and $image -like "paladini/*") -or
        ($global:dockerMode -eq "minor-mismatch" -and $image -eq "paladini/i-love-open-converter:1.2")) {
        $platforms[1].digest = "sha256:different"
    }
    @{ digest = "sha256:index"; manifests = $platforms } | ConvertTo-Json -Depth 8 -Compress
}

$script = Join-Path $PSScriptRoot "publish-container.ps1"
& $script -Version "1.2.3"
$creates = @($global:dockerCalls | Where-Object { $_[2] -eq "create" })
if ($creates.Count -ne 3 -or $creates[0][4] -ne "paladini/i-love-open-converter:1.2.3" -or
    $creates[1][4] -ne "paladini/i-love-open-converter:1.2" -or
    $creates[2][4] -ne "paladini/i-love-open-converter:latest") {
    throw "Expected version, minor and latest tags in order."
}
if ($creates[0][5] -ne "ghcr.io/paladini/i-love-open-converter@sha256:index" -or
    $creates[1][5] -ne "paladini/i-love-open-converter@sha256:index") {
    throw "Expected digest-pinned source images."
}

foreach ($mode in @("missing-arm", "mismatch", "minor-mismatch", "copy-fails")) {
    $global:dockerCalls = @()
    $global:dockerMode = $mode
    $failed = $false
    try { & $script -Version "1.2.3" } catch { $failed = $true }
    if (-not $failed) { throw "Expected failure for $mode" }
    $creates = @($global:dockerCalls | Where-Object { $_[2] -eq "create" })
    $expectedCount = if ($mode -eq "missing-arm") { 0 } elseif ($mode -eq "minor-mismatch") { 2 } else { 1 }
    if ($creates.Count -ne $expectedCount) {
        throw "Unexpected publication after $mode"
    }
}
$global:dockerCalls = @()
$failed = $false
try { & $script -Version "1.2" } catch { $failed = $true }
if (-not $failed -or $global:dockerCalls.Count -ne 0) { throw "Invalid versions must fail before calling Docker." }
$global:LASTEXITCODE = 0
Write-Host "Container publishing script checks passed."
