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
    foreach ($architecture in @("amd64", "arm64")) {
        $entries = @($manifest.manifests | Where-Object {
            $_.platform.os -eq "linux" -and $_.platform.architecture -eq $architecture
        })
        if ($entries.Count -ne 1 -or -not $entries[0].digest) {
            throw "Expected exactly one linux/$architecture image in $Image"
        }
    }
    return $manifest
}

function Assert-SamePlatforms {
    param($Expected, $Actual, [string]$Image)
    foreach ($architecture in @("amd64", "arm64")) {
        $expectedEntry = $Expected.manifests | Where-Object {
            $_.platform.os -eq "linux" -and $_.platform.architecture -eq $architecture
        }
        $actualEntry = $Actual.manifests | Where-Object {
            $_.platform.os -eq "linux" -and $_.platform.architecture -eq $architecture
        }
        if ($expectedEntry.digest -ne $actualEntry.digest) {
            throw "linux/$architecture digest does not match the GHCR image: $Image"
        }
    }
}

function Copy-Image {
    param([string]$Source, [string]$Destination)
    & docker buildx imagetools create --tag $Destination $Source
    if ($LASTEXITCODE -ne 0) {
        throw "Could not copy $Source to $Destination"
    }
}

# The release workflow builds and smoke-tests both native architectures in GHCR.
# Pin the source digest so a moving tag cannot change the image during copying.
$source = Get-ImageManifest -Image "${GitHubImage}:${Version}"
$sourceByDigest = "${GitHubImage}@$($source.digest)"
$versionTag = "${DockerHubImage}:${Version}"
Copy-Image -Source $sourceByDigest -Destination $versionTag
$copied = Get-ImageManifest -Image $versionTag
Assert-SamePlatforms -Expected $source -Actual $copied -Image $versionTag

# Promote only the verified version image to the moving tags.
$minorVersion = ($Version.Split('.')[0..1] -join '.')
$verifiedSource = "${DockerHubImage}@$($copied.digest)"
foreach ($tag in @($minorVersion, "latest")) {
    $destination = "${DockerHubImage}:${tag}"
    Copy-Image -Source $verifiedSource -Destination $destination
    $actual = Get-ImageManifest -Image $destination
    Assert-SamePlatforms -Expected $source -Actual $actual -Image $destination
}

Write-Host "Published and verified Docker Hub multi-platform tags for $DockerHubImage version $Version."
