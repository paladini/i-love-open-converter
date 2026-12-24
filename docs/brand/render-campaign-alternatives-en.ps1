$ErrorActionPreference = 'Stop'

$sourceRoot = Join-Path $PSScriptRoot 'media/campaign-alt-en'
$edgePath = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
$profilePath = Join-Path $env:TEMP 'iloc-campaign-alternatives-render-profile'

if (-not (Test-Path -LiteralPath $edgePath)) {
    throw "Microsoft Edge was not found at $edgePath."
}

$assets = @(
    @{ Variant = 'violet-type'; Source = 'hero.svg'; Output = 'hero.png'; Width = 1920; Height = 1080 },
    @{ Variant = 'violet-type'; Source = 'open-graph.svg'; Output = 'open-graph.png'; Width = 1200; Height = 630 },
    @{ Variant = 'violet-type'; Source = 'square.svg'; Output = 'square.png'; Width = 1080; Height = 1080 },
    @{ Variant = 'violet-type'; Source = 'story.svg'; Output = 'story.png'; Width = 1080; Height = 1920 },
    @{ Variant = 'violet-editorial'; Source = 'hero.svg'; Output = 'hero.png'; Width = 1920; Height = 1080 },
    @{ Variant = 'violet-editorial'; Source = 'open-graph.svg'; Output = 'open-graph.png'; Width = 1200; Height = 630 },
    @{ Variant = 'violet-editorial'; Source = 'square.svg'; Output = 'square.png'; Width = 1080; Height = 1080 },
    @{ Variant = 'violet-editorial'; Source = 'story.svg'; Output = 'story.png'; Width = 1080; Height = 1920 }
)

foreach ($asset in $assets) {
    $variantRoot = Join-Path $sourceRoot $asset.Variant
    $sourcePath = Join-Path $variantRoot $asset.Source
    $outputPath = Join-Path $variantRoot $asset.Output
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
        throw "Could not render $($asset.Variant)/$($asset.Source)."
    }
}
