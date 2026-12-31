[CmdletBinding()]
param([switch]$LibraryOnly)
$ErrorActionPreference = 'Stop'

function Assert-NoReparseAncestors {
    param([string]$Path)
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    while ($null -ne $item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Links or junctions in the source or destination ancestry are not supported.'
        }
        if ($item.PSIsContainer) { $item = $item.Parent } else { $item = $item.Directory }
    }
}

function New-UpdatedInstallation {
    param([string]$Source, [string]$Destination, [string]$Version, [string]$Package, [string]$Checksums)
    if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw 'Use a version such as 1.9.1.' }
    $sourcePath = (Resolve-Path -LiteralPath $Source).Path
    $destPath = [IO.Path]::GetFullPath($Destination)
    if (Test-Path -LiteralPath $destPath) { throw 'Destination already exists. Choose a new folder.' }
    $parent = Split-Path -Parent $destPath
    if (!(Test-Path -LiteralPath $parent -PathType Container)) { throw 'The destination parent folder must already exist.' }
    Assert-NoReparseAncestors -Path $sourcePath
    Assert-NoReparseAncestors -Path $parent
    if ($destPath.StartsWith($sourcePath.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Choose a destination outside the existing installation.' }
    $envFile = Join-Path $sourcePath '.env'
    $data = Join-Path $sourcePath 'data'
    if (!(Test-Path -LiteralPath $envFile -PathType Leaf) -or !(Test-Path -LiteralPath $data -PathType Container)) { throw 'Existing .env and data folder are required.' }
    $sourceItems = @(Get-Item -LiteralPath $sourcePath, $envFile, $data -Force) + @(Get-ChildItem -LiteralPath $data -Force -Recurse)
    if (@($sourceItems | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }).Count) { throw 'Links or junctions in the installation or data folder are not supported. Make a manual backup.' }
    $bytes = [long](($sourceItems | Where-Object { -not $_.PSIsContainer } | Measure-Object -Property Length -Sum).Sum)
    $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($destPath))
    if ($drive.AvailableFreeSpace -lt ($bytes + 10485760)) { throw 'Not enough free disk space for the data copy. Free space and retry.' }
    $lines = [IO.File]::ReadAllLines($envFile)
    $tagLines = @($lines | Where-Object { $_ -match '^\s*IMAGE_TAG\s*=' })
    if ($tagLines.Count -ne 1 -or $tagLines[0] -notmatch '^IMAGE_TAG=\d+\.\d+\.\d+(-essentials|-full|-images|-pdf)?$') { throw 'IMAGE_TAG must be one pinned versioned profile. Keep the old folder and update manually.' }
    $oldTag = $tagLines[0].Substring(10)
    if ($oldTag -notmatch '^(\d+\.\d+\.\d+)(-essentials|-full|-images|-pdf)?$') { throw 'Unsupported image tag.' }
    $oldVersion = [version]$Matches[1]
    $suffix = $Matches[2]
    if ([version]$Version -le $oldVersion) { throw 'Choose a newer version. Restore the matching backup to roll back.' }
    if (([version]$Version).Major -ne $oldVersion.Major) { throw 'Major upgrades require the release migration guide. Keep this installation and update manually.' }
    $packageName = "i-love-open-converter-$Version-quick-start.zip"
    if ([IO.Path]::GetFileName($Package) -ne $packageName) { throw 'The ZIP filename does not match the requested version.' }
    $checksumLines = @(Get-Content -LiteralPath $Checksums | Where-Object { $_ -match ('^[0-9a-fA-F]{64}  ' + [regex]::Escape($packageName) + '$') })
    if ($checksumLines.Count -ne 1 -or (Get-FileHash -Algorithm SHA256 -LiteralPath $Package).Hash -ne $checksumLines[0].Substring(0,64)) { throw 'ZIP checksum mismatch or missing unique checksum.' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $Package).Path)
    try {
        $prefix = "i-love-open-converter-$Version/"
        $required = @('Start.cmd','Stop.cmd','converter.sh','compose.yaml','.env.essentials','.env.example','LICENSE','SECURITY.md','START-HERE.txt')
        $optional = @('Update.cmd','Update.ps1','compose.url-access.yaml','compose.https-proxy.yaml','docker/local-gateway.conf','docker/local-gateway-https.conf')
        $gatewayFiles = @('compose.url-access.yaml','compose.https-proxy.yaml','docker/local-gateway.conf','docker/local-gateway-https.conf')
        $names = @($archive.Entries | ForEach-Object { $_.FullName })
        if (@($archive.Entries | Where-Object { (($_.ExternalAttributes -shr 16) -band 0xF000) -eq 0xA000 }).Count) { throw 'ZIP links are not supported.' }
        foreach ($name in $names) {
            if (!$name.StartsWith($prefix, [StringComparison]::Ordinal) -or ($required + $optional) -cnotcontains $name.Substring($prefix.Length)) { throw 'Unexpected ZIP entry.' }
        }
        foreach ($name in $required) { if (@($names | Where-Object { $_ -ceq ($prefix + $name) }).Count -ne 1) { throw "Missing or duplicate ZIP entry: $name" } }
        $gatewayCount = @($gatewayFiles | Where-Object { $names -ccontains ($prefix + $_) }).Count
        if ($gatewayCount -ne 0 -and $gatewayCount -ne $gatewayFiles.Count) { throw 'Incomplete gateway files in package.' }
        if (@($names | Select-Object -Unique).Count -ne $names.Count -or ($archive.Entries | Measure-Object -Property Length -Sum).Sum -gt 1048576) { throw 'Invalid package contents.' }
        foreach ($name in @('.env.essentials', '.env.example', 'compose.yaml')) {
            $reader = [IO.StreamReader]::new($archive.GetEntry($prefix + $name).Open())
            try { $content = $reader.ReadToEnd() } finally { $reader.Dispose() }
            if ($name -eq '.env.essentials' -and $content -notmatch ('(?m)^IMAGE_TAG=' + [regex]::Escape($Version) + '-essentials\r?$')) { throw 'Package Essentials version mismatch.' }
            if ($name -eq '.env.example' -and $content -notmatch ('(?m)^IMAGE_TAG=' + [regex]::Escape($Version) + '\r?$')) { throw 'Package Full version mismatch.' }
            if ($name -eq 'compose.yaml' -and $content -notmatch ('IMAGE_TAG:-' + [regex]::Escape($Version) + '\}')) { throw 'Package Compose version mismatch.' }
            if ($name -eq 'compose.yaml' -and $content -match '(?m)^  gateway:\s*\r?$' -and $gatewayCount -ne $gatewayFiles.Count) { throw 'Gateway configuration requires all gateway files.' }
        }
        New-Item -ItemType Directory -Path $destPath | Out-Null
        foreach ($entry in $archive.Entries) {
            $file = Join-Path $destPath $entry.FullName.Substring($prefix.Length)
            $directory = Split-Path -Parent $file
            if (!(Test-Path -LiteralPath $directory)) { New-Item -ItemType Directory -Path $directory | Out-Null }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $file, $false)
        }
    } finally { $archive.Dispose() }
    Copy-Item -LiteralPath $data -Destination (Join-Path $destPath 'data') -Recurse
    $newLines = foreach ($line in $lines) { if ($line -ceq $tagLines[0]) { "IMAGE_TAG=$Version$suffix" } else { $line } }
    [IO.File]::WriteAllLines((Join-Path $destPath '.env'), [string[]]$newLines, [Text.UTF8Encoding]::new($false))
    return $destPath
}

function Assert-DrainedQueue {
    param([string]$DataPath, [string]$Image)
    $tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
    $scratch = [IO.Path]::GetFullPath((Join-Path $tempRoot ('iloc-queue-' + [guid]::NewGuid().ToString('N'))))
    if (!$scratch.StartsWith($tempRoot, [StringComparison]::OrdinalIgnoreCase)) { throw 'Invalid temporary folder.' }
    New-Item -ItemType Directory -Path $scratch | Out-Null
    try {
        foreach ($suffix in @('', '-wal', '-shm', '-journal')) {
            $file = Join-Path $DataPath ('i-love-open-converter.sqlite3' + $suffix)
            if (Test-Path -LiteralPath $file -PathType Leaf) { Copy-Item -LiteralPath $file -Destination $scratch }
        }
        $dataMount = 'type=bind,src=' + $scratch + ',dst=/data'
    $query = @'
import sqlite3,sys
c=sqlite3.connect("file:/data/i-love-open-converter.sqlite3?mode=ro",uri=True)
n=c.execute("SELECT count(*) FROM conversion_jobs WHERE state IN ('queued','processing')").fetchone()[0]
print(n)
sys.exit(0 if n==0 else 3)
'@
        & docker --context desktop-linux run --rm --pull never --network none --read-only --mount $dataMount --entrypoint python $Image -c $query
        if ($LASTEXITCODE -ne 0) { throw 'Queued work remains or the job database could not be checked. Restart the old installation, finish jobs, then retry.' }
    } finally {
        $scratchItem = Get-Item -LiteralPath $scratch -Force -ErrorAction Stop
        if ($scratchItem.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Temporary folder changed to a link. Remove it manually.' }
        Remove-Item -LiteralPath $scratch -Recurse -Force
    }
}

function Assert-NoRunningDataMounts {
    param([string]$DataPath, [string]$Image)
    Assert-NoReparseAncestors -Path $DataPath
    $actualData = (Get-Item -LiteralPath $DataPath -Force).FullName.TrimEnd('\')
    $containerIds = @(& docker --context desktop-linux ps -q)
    if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect running containers. No backup was made.' }
    foreach ($id in $containerIds) {
        $json = & docker --context desktop-linux inspect --format '{{json .Mounts}}' $id
        if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect a running container. No backup was made.' }
        foreach ($mount in @($json | ConvertFrom-Json)) {
            if ($mount.Type -ne 'bind') { continue }
            $mountSource = [string]$mount.Source
            if ($mountSource -match '^/(?:run/desktop/mnt/host|host_mnt|mnt)/([a-zA-Z])/(.*)$') {
                $mountSource = $Matches[1] + ':\' + $Matches[2].Replace('/', '\')
            }
            if ($mountSource -eq '/var/run/docker.sock') {
                # Confirm this exact Linux-only bind is a Unix socket, not a directory
                # that could contain the Windows data folder.
                if (!$Image) { throw 'Cannot verify Docker socket without a cached application image.' }
                & docker --context desktop-linux run --rm --pull never --network none --read-only `
                    --mount 'type=bind,src=/var/run/docker.sock,dst=/probe,readonly' `
                    --entrypoint python $Image -c 'import os,stat,sys; sys.exit(0 if stat.S_ISSOCK(os.stat("/probe").st_mode) else 1)'
                if ($LASTEXITCODE -ne 0) { throw 'Cannot verify Docker socket. Stop the container and retry.' }
                continue
            }
            Assert-NoReparseAncestors -Path $mountSource
            $item = Get-Item -LiteralPath $mountSource -Force -ErrorAction Stop
            $path = $item.FullName.TrimEnd('\')
            if ($path -ieq $actualData -or $path.StartsWith($actualData + '\', [StringComparison]::OrdinalIgnoreCase) -or $actualData.StartsWith($path + '\', [StringComparison]::OrdinalIgnoreCase)) {
                throw 'Another running container can access the data folder. Stop it before retrying.'
            }
        }
    }
}

if ($LibraryOnly) { return }
$copyLocks = [Collections.Generic.List[IO.FileStream]]::new()
try {
    $source = $PSScriptRoot
    Write-Host "Default installation folder: $source"
    $chosenSource = Read-Host 'Existing folder / Pasta atual (Enter = padrao)'
    if (![string]::IsNullOrWhiteSpace($chosenSource)) { $source = $chosenSource }
    Write-Host 'This creates a separate updated copy. Finish queued jobs and downloads first.'
    Write-Host 'Choose a private folder outside cloud sync with enough free disk space for a full copy.'
    Write-Host 'The old installation is stopped and kept intact. Never run both copies together.'
    Write-Host 'Before continuing, stop all other containers, WSL processes, sync tools and programs that can write to the old folder.'
    Write-Host 'Keep them stopped until copying finishes. The updater cannot prevent a new writer from starting.'
    Write-Host 'If anything writes during the copy, discard the new copy and retry after stopping all writers.'
    Write-Host 'Pare outros conteineres, processos WSL, sincronizadores e programas que possam escrever na pasta antiga.'
    Write-Host 'Mantenha-os parados ate o fim da copia. O atualizador nao impede novas escritas.'
    Write-Host 'Se houver escrita durante a copia, descarte a nova copia e tente novamente.'
    $version = Read-Host 'New version / Nova versao (exemplo 1.9.1)'
    if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid version.' }
    $destination = Read-Host 'New destination folder / Caminho da nova pasta'
    if ([string]::IsNullOrWhiteSpace($destination)) { throw 'No destination supplied.' }
    $source = (Resolve-Path -LiteralPath $source).Path
    $answer = Read-Host 'Are all other writers stopped until copying ends? / Os outros processos ficarao parados ate o fim da copia? Type YES / Digite YES para continuar'
    if ($answer -cne 'YES') { Write-Host 'Cancelled / Cancelado. Nenhum servico ou arquivo foi alterado.'; exit 0 }
    & docker --context desktop-linux info *> $null
    if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop in Linux containers mode and retry.' }
    $temp = Join-Path ([IO.Path]::GetTempPath()) ('iloc-update-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $temp | Out-Null
    $package = Join-Path $temp "i-love-open-converter-$version-quick-start.zip"
    $checksums = Join-Path $temp 'SHA256SUMS'
    $base = "https://github.com/paladini/i-love-open-converter/releases/download/v$version"
    Write-Host 'Downloading ZIP and checksums from GitHub. They do not provide an independent signature.'
    Write-Host 'Baixando ZIP e checksums do GitHub. Eles nao fornecem assinatura independente.'
    Invoke-WebRequest -UseBasicParsing -Uri "$base/$(Split-Path $package -Leaf)" -OutFile $package
    Invoke-WebRequest -UseBasicParsing -Uri "$base/SHA256SUMS" -OutFile $checksums
    Push-Location $source
    try {
        & docker --context desktop-linux compose -f compose.yaml stop
        if ($LASTEXITCODE -ne 0) { throw 'Could not stop services. Check Docker and retry.' }
        $running = & docker --context desktop-linux compose -f compose.yaml ps --status running -q
        if ($LASTEXITCODE -ne 0 -or $running) { throw 'Services are still running. Stop them before copying.' }
        $images = @(& docker --context desktop-linux compose -f compose.yaml config --images web | Select-Object -Unique)
        if ($LASTEXITCODE -ne 0 -or $images.Count -ne 1) { throw 'Cannot identify the existing image to inspect queued work.' }
        Assert-NoRunningDataMounts -DataPath (Join-Path $source 'data') -Image $images[0]
        $database = Join-Path $source 'data/i-love-open-converter.sqlite3'
        # Hold read-only Windows sharing locks throughout the copy. A process that
        # already has one of these files open for writing makes the update fail.
        foreach ($lockedFile in @((Join-Path $source '.env'), $database, ($database + '-wal'), ($database + '-shm'), ($database + '-journal'))) {
            if (Test-Path -LiteralPath $lockedFile -PathType Leaf) {
                $copyLocks.Add([IO.File]::Open($lockedFile, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read))
            }
        }
        if (Test-Path -LiteralPath $database -PathType Leaf) {
            & docker --context desktop-linux image inspect $images[0] *> $null
            if ($LASTEXITCODE -ne 0) { throw 'The existing image is not cached. Restart it and finish queued jobs before updating.' }
            Assert-DrainedQueue -DataPath (Join-Path $source 'data') -Image $images[0]
        }
    } finally { Pop-Location }
    $result = New-UpdatedInstallation -Source $source -Destination $destination -Version $version -Package $package -Checksums $checksums
    Write-Host "Updated copy ready at $result. Open Start.cmd there."
    Write-Host 'If startup fails, stop the new copy, then start the old folder. The old files, configuration and data remain unchanged.'
    Write-Host 'Changes made in the new copy after updating are not included in the old copy.'
    Write-Host 'Se falhar, pare a copia nova e inicie a pasta antiga. Resultados novos nao estarao na pasta antiga.'
} catch {
    Write-Error "Update stopped / Atualizacao interrompida: $($_.Exception.Message). The updater did not remove the old folder. If services stopped, run Start.cmd in the old folder. A partial new folder may need manual removal. / O atualizador nao removeu a pasta antiga. Se os servicos pararam, execute Start.cmd na pasta antiga. A nova pasta parcial pode exigir remocao manual."
    exit 1
} finally {
    foreach ($lock in $copyLocks) { $lock.Dispose() }
}
