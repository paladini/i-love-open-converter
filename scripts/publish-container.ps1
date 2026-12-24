[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$Version,

    [Parameter()]
    [string]$DockerHubImage = "paladini/i-love-open-converter",

    [Parameter()]
    [string]$GitHubImage = "ghcr.io/paladini/i-love-open-converter"
)

$ErrorActionPreference = "Stop"

if ($Version -notmatch '^\d+\.\d+\.\d+$') {
    throw "Version must use semantic versioning, for example 1.0.0."
}

$profiles = @("full", "images", "pdf")
if ([version]$Version -ge [version]"1.9.0") { $profiles += "essentials" }

function Get-PlatformEntries {
    param([Parameter(Mandatory)]$Manifest)

    # Buildx can add OCI attestation descriptors to an index. They are not
    # runnable image platforms and must not make the two-platform check fail.
    return @($Manifest.manifests | Where-Object {
        $platform = $_.platform
        $referenceType = $null
        if ($null -ne $_.annotations) {
            $referenceType = $_.annotations.'vnd.docker.reference.type'
        }
        $isAttestation = $referenceType -eq "attestation-manifest"
        -not $isAttestation
    })
}

function Get-ImageManifest {
    param([Parameter(Mandatory)][string]$Image)
    $output = & docker buildx imagetools inspect $Image --format '{{json .Manifest}}'
    if ($LASTEXITCODE -ne 0) {
        throw "Could not inspect image: $Image"
    }
    $manifest = ($output -join "`n") | ConvertFrom-Json
    if (-not $manifest.digest -or -not $manifest.manifests) {
        throw "Expected a multi-platform image index: $Image"
    }
    $entries = @(Get-PlatformEntries -Manifest $manifest)
    if ($entries.Count -ne 2) {
        throw "Expected exactly linux/amd64 and linux/arm64 in $Image; found $($entries.Count) runnable platform entries."
    }
    foreach ($architecture in @("amd64", "arm64")) {
        $matches = @($entries | Where-Object {
            $_.platform.os -eq "linux" -and $_.platform.architecture -eq $architecture
        })
        if ($matches.Count -ne 1 -or -not $matches[0].digest) {
            throw "Expected exactly one linux/$architecture image in $Image"
        }
    }
    return $manifest
}

function Assert-SamePlatforms {
    param($Expected, $Actual, [string]$Image)
    foreach ($architecture in @("amd64", "arm64")) {
        $expectedEntry = @(Get-PlatformEntries -Manifest $Expected | Where-Object {
            $_.platform.os -eq "linux" -and $_.platform.architecture -eq $architecture
        })
        $actualEntry = @(Get-PlatformEntries -Manifest $Actual | Where-Object {
            $_.platform.os -eq "linux" -and $_.platform.architecture -eq $architecture
        })
        if ($expectedEntry.Count -ne 1 -or $actualEntry.Count -ne 1 -or
            $expectedEntry[0].digest -ne $actualEntry[0].digest) {
            throw "linux/$architecture digest does not match the GHCR image: $Image"
        }
    }
}

function Copy-Image {
    param(
        [Parameter(Mandatory)][string]$Source,
        [Parameter(Mandatory)][string[]]$Destinations
    )
    $dockerArgs = @("buildx", "imagetools", "create")
    foreach ($destination in $Destinations) {
        $dockerArgs += @("--tag", $destination)
    }
    $dockerArgs += $Source
    & docker @dockerArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Could not copy $Source to $($Destinations -join ', ')"
    }
}

# Preflight all source indexes before writing any tag to Docker Hub. The bare
# version is also checked against the explicit full profile for compatibility.
$minorVersion = ($Version.Split('.')[0..1] -join '.')
$sourceManifests = @{}
foreach ($profile in $profiles) {
    $sourceManifests[$profile] = Get-ImageManifest -Image "${GitHubImage}:${Version}-${profile}"
}
$bareFullSource = Get-ImageManifest -Image "${GitHubImage}:${Version}"
Assert-SamePlatforms -Expected $sourceManifests["full"] -Actual $bareFullSource -Image "${GitHubImage}:${Version}"

# Copy every versioned profile before promoting any moving minor or floating
# tag. Pin each copy to the already inspected GHCR index digest.
$versionDestinations = @{
    full = @("${DockerHubImage}:${Version}", "${DockerHubImage}:${Version}-full")
    images = @("${DockerHubImage}:${Version}-images")
    pdf = @("${DockerHubImage}:${Version}-pdf")
    essentials = @("${DockerHubImage}:${Version}-essentials")
}
foreach ($profile in $profiles) {
    $sourceByDigest = "${GitHubImage}@$($sourceManifests[$profile].digest)"
    Copy-Image -Source $sourceByDigest -Destinations $versionDestinations[$profile]
}

# Validate all copied version tags before touching any moving aliases.
foreach ($profile in $profiles) {
    foreach ($destination in $versionDestinations[$profile]) {
        $copied = Get-ImageManifest -Image $destination
        Assert-SamePlatforms -Expected $sourceManifests[$profile] -Actual $copied -Image $destination
    }
}

$aliasDestinations = @{
    full = @("${DockerHubImage}:${minorVersion}", "${DockerHubImage}:${minorVersion}-full", "${DockerHubImage}:latest", "${DockerHubImage}:full")
    images = @("${DockerHubImage}:${minorVersion}-images", "${DockerHubImage}:images")
    pdf = @("${DockerHubImage}:${minorVersion}-pdf", "${DockerHubImage}:pdf")
    essentials = @("${DockerHubImage}:${minorVersion}-essentials", "${DockerHubImage}:essentials")
}
foreach ($profile in $profiles) {
    $verifiedVersionTag = $versionDestinations[$profile][0]
    $verified = Get-ImageManifest -Image $verifiedVersionTag
    $verifiedSource = "${DockerHubImage}@$($verified.digest)"
    Copy-Image -Source $verifiedSource -Destinations $aliasDestinations[$profile]
    # Validate this profile's aliases before promoting another profile.
    foreach ($destination in $aliasDestinations[$profile]) {
        $actual = Get-ImageManifest -Image $destination
        Assert-SamePlatforms -Expected $sourceManifests[$profile] -Actual $actual -Image $destination
    }
}

Write-Host "Published and verified Docker Hub multi-platform tags for $DockerHubImage version $Version ($($profiles -join ', '))."
