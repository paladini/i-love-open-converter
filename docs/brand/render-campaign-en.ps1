$ErrorActionPreference = 'Stop'

$sourceRoot = Join-Path $PSScriptRoot 'media/campaign-en'
$exportRoot = Join-Path $PSScriptRoot 'media/exports'
$edgePath = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
$profilePath = Join-Path $env:TEMP 'iloc-campaign-render-profile'

if (-not (Test-Path -LiteralPath $edgePath)) {
    throw "Microsoft Edge was not found at $edgePath."
}

New-Item -ItemType Directory -Path $exportRoot -Force | Out-Null

$assets = @(
    @{ Source = 'hero.svg'; Output = 'campaign-hero-en.png'; Width = 1920; Height = 1080 },
    @{ Source = 'open-graph.svg'; Output = 'campaign-open-graph-en.png'; Width = 1200; Height = 630 },
    @{ Source = 'social-post.svg'; Output = 'campaign-social-post-en.png'; Width = 1080; Height = 1080 },
    @{ Source = 'social-story.svg'; Output = 'campaign-social-story-en.png'; Width = 1080; Height = 1920 }
)

foreach ($asset in $assets) {
    $sourcePath = Join-Path $sourceRoot $asset.Source
    $outputPath = Join-Path $exportRoot $asset.Output
    $sourceUri = [Uri]::new((Resolve-Path -LiteralPath $sourcePath).Path).AbsoluteUri
    $windowSize = "--window-size=$($asset.Width),$($asset.Height)"
    $argumentList = @(
        '--headless=new',
        '--disable-gpu',
        '--disable-extensions',
        '--hide-scrollbars',
        '--no-first-run',
        '--allow-file-access-from-files',
        "--user-data-dir=`"$profilePath`"",
        $windowSize,
        '--force-device-scale-factor=1',
        "--screenshot=`"$outputPath`"",
        "`"$sourceUri`""
    ) -join ' '

    Start-Process -FilePath $edgePath -ArgumentList $argumentList -Wait -PassThru -WindowStyle Hidden | Out-Null

    if (-not (Test-Path -LiteralPath $outputPath) -or (Get-Item -LiteralPath $outputPath).Length -eq 0) {
        throw "Could not render $($asset.Source)."
    }
}
