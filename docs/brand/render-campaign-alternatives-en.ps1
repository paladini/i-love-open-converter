$ErrorActionPreference = 'Stop'

$sourceRoot = Join-Path $PSScriptRoot 'media/campaign-alt-en'
$edgePath = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
$profilePath = Join-Path $env:TEMP 'iloc-campaign-alternatives-render-profile'
$utf8NoBom = [System.Text.UTF8Encoding]::new($false)

if (-not (Test-Path -LiteralPath $edgePath)) {
    throw "Microsoft Edge was not found at $edgePath."
}

function Escape-Xml([string]$Value) {
    return [System.Security.SecurityElement]::Escape($Value)
}

$campaigns = @(
    @{
        Id = 'toolkit'
        Title = 'PDF + image tools. Free forever.'
        Description = 'Free, open-source PDF and image tools that you can self-host.'
        Line1 = 'PDF + image tools.'
        Line2 = 'Free forever.'
        Supporting = 'Open source. Self-hosted.'
        Background = '#fdf8f2'
        TitleColor = '#0b1f44'
        Accent = '#e84d69'
        Logo = 'logo-horizontal-light.png'
        Screenshot = 'home.jpg'
        ScreenshotWidth = 1440
        ScreenshotHeight = 980
        StoryScreenshot = 'image-compress-result.jpg'
        StoryScreenshotWidth = 1440
        StoryScreenshotHeight = 1100
        Crops = @{
            hero = @(0, 100, 1440, 810)
            'open-graph' = @(0, 0, 1440, 980)
            square = @(0, 340, 1440, 625)
            story = @(720, 350, 720, 585)
        }
    },
    @{
        Id = 'actions'
        Title = 'Convert. Compress. Done.'
        Description = 'A simple campaign for everyday PDF and image tasks, using the real compression result screen.'
        Line1 = 'Convert. Compress.'
        Line2 = 'Done.'
        Supporting = 'Free tools for PDFs and images.'
        Background = '#f7f8fc'
        TitleColor = '#101c3b'
        Accent = '#3e63e9'
        Logo = 'logo-horizontal-light.png'
        Screenshot = 'image-compress-result.jpg'
        ScreenshotWidth = 1440
        ScreenshotHeight = 1100
        Crops = @{
            hero = @(560, 420, 880, 495)
            'open-graph' = @(700, 420, 700, 480)
            square = @(520, 430, 900, 390)
            story = @(700, 360, 720, 600)
        }
    },
    @{
        Id = 'one-place'
        Title = 'All your file tools. One place.'
        Description = 'An all-in-one, open-source PDF and image toolkit for your server.'
        Line1 = 'All your file tools.'
        Line2 = 'One place.'
        Supporting = 'Open source. Free to self-host.'
        Background = '#4f318f'
        TitleColor = '#fffaf6'
        Accent = '#ffd267'
        Logo = 'logo-horizontal-dark.png'
        Screenshot = 'home.jpg'
        ScreenshotWidth = 1440
        ScreenshotHeight = 980
        StoryScreenshot = 'image-compress-result.jpg'
        StoryScreenshotWidth = 1440
        StoryScreenshotHeight = 1100
        Crops = @{
            hero = @(0, 100, 1440, 810)
            'open-graph' = @(0, 0, 1440, 980)
            square = @(0, 340, 1440, 625)
            story = @(720, 350, 720, 585)
        }
    }
)

$formats = @(
    @{ Id = 'hero'; Width = 1920; Height = 1080; Logo = @(72, 38, 360, 120); TextX = 90; FirstY = 401; SecondY = 503; SupportingY = 590; Panel = @(835, 300, 1025, 575); TitleSize = 82; SecondSize = 88; SupportingSize = 30 },
    @{ Id = 'open-graph'; Width = 1200; Height = 630; Logo = @(22, 5, 300, 100); TextX = 49; FirstY = 254; SecondY = 320; SupportingY = 374; Panel = @(644, 126, 524, 360); TitleSize = 53; SecondSize = 56; SupportingSize = 20 },
    @{ Id = 'square'; Width = 1080; Height = 1080; Logo = @(35, 21, 320, 107); TextX = 55; FirstY = 302; SecondY = 389; SupportingY = 458; Panel = @(46, 555, 988, 430); TitleSize = 70; SecondSize = 75; SupportingSize = 25 },
    @{ Id = 'story'; Width = 1080; Height = 1920; Logo = @(38, 31, 365, 122); TextX = 62; FirstY = 356; SecondY = 463; SupportingY = 548; Panel = @(54, 650, 972, 790); TitleSize = 84; SecondSize = 88; SupportingSize = 29 }
)

foreach ($campaign in $campaigns) {
    $variantRoot = Join-Path $sourceRoot $campaign.Id
    [System.IO.Directory]::CreateDirectory($variantRoot) | Out-Null
    $line1 = Escape-Xml $campaign.Line1
    $line2 = Escape-Xml $campaign.Line2
    $supporting = Escape-Xml $campaign.Supporting
    $title = Escape-Xml $campaign.Title
    $description = Escape-Xml $campaign.Description
    $logoHref = "../../../../../src/i_love_open_converter/static/brand/exports/$($campaign.Logo)"

    foreach ($format in $formats) {
        $logo = $format.Logo
        $panel = $format.Panel
        $crop = $campaign.Crops[$format.Id]
        $activeScreenshot = $campaign.Screenshot
        $activeWidth = $campaign.ScreenshotWidth
        $activeHeight = $campaign.ScreenshotHeight
        if ($format.Id -eq 'story' -and $campaign.ContainsKey('StoryScreenshot')) {
            $activeScreenshot = $campaign.StoryScreenshot
            $activeWidth = $campaign.StoryScreenshotWidth
            $activeHeight = $campaign.StoryScreenshotHeight
        }
        $screenshotHref = "../../../../screenshots/$activeScreenshot"
        $scale = [Math]::Max($panel[2] / $crop[2], $panel[3] / $crop[3])
        $imageWidth = $activeWidth * $scale
        $imageHeight = $activeHeight * $scale
        $imageX = $panel[0] - ($crop[0] * $scale) + (($panel[2] - ($crop[2] * $scale)) / 2)
        $imageY = $panel[1] - ($crop[1] * $scale) + (($panel[3] - ($crop[3] * $scale)) / 2)
        $panelRadius = if ($format.Id -eq 'story') { 28 } else { 24 }
        $fontFamily = 'Segoe UI, Arial, sans-serif'
        $footer = if ($format.Id -eq 'story') {
            '<text x="62" y="1515" fill="{0}" font-family="{1}" font-size="27" font-weight="650">Your files stay on your server.</text>' -f $campaign.TitleColor, $fontFamily
        } else {
            ''
        }

        $svg = @"
<svg xmlns="http://www.w3.org/2000/svg" width="$($format.Width)" height="$($format.Height)" viewBox="0 0 $($format.Width) $($format.Height)" role="img" aria-labelledby="title description">
  <title id="title">$title</title>
  <desc id="description">$description</desc>
  <defs>
    <filter id="panel-shadow" x="-12%" y="-12%" width="124%" height="132%"><feDropShadow dx="0" dy="18" stdDeviation="22" flood-color="#17152b" flood-opacity=".16"/></filter>
    <clipPath id="screen"><rect x="$($panel[0])" y="$($panel[1])" width="$($panel[2])" height="$($panel[3])" rx="$panelRadius"/></clipPath>
  </defs>
  <rect width="100%" height="100%" fill="$($campaign.Background)"/>
  <circle cx="$($format.Width - 30)" cy="35" r="165" fill="$($campaign.Accent)" opacity=".08"/>
  <image href="$logoHref" x="$($logo[0])" y="$($logo[1])" width="$($logo[2])" height="$($logo[3])" preserveAspectRatio="xMinYMid meet"/>
  <text x="$($format.TextX)" y="$($format.FirstY)" fill="$($campaign.TitleColor)" font-family="$fontFamily" font-size="$($format.TitleSize)" font-weight="750" letter-spacing="-2.8">$line1</text>
  <text x="$($format.TextX)" y="$($format.SecondY)" fill="$($campaign.Accent)" font-family="$fontFamily" font-size="$($format.SecondSize)" font-weight="750" letter-spacing="-2.8">$line2</text>
  <text x="$($format.TextX + 4)" y="$($format.SupportingY)" fill="$($campaign.TitleColor)" opacity=".86" font-family="$fontFamily" font-size="$($format.SupportingSize)" font-weight="500">$supporting</text>
  <g filter="url(#panel-shadow)"><rect x="$($panel[0] - 8)" y="$($panel[1] - 8)" width="$($panel[2] + 16)" height="$($panel[3] + 16)" rx="$($panelRadius + 8)" fill="#fff"/></g>
  <g clip-path="url(#screen)"><image href="$screenshotHref" x="$imageX" y="$imageY" width="$imageWidth" height="$imageHeight" preserveAspectRatio="none"/></g>
  <rect x="$($panel[0] + .5)" y="$($panel[1] + .5)" width="$($panel[2] - 1)" height="$($panel[3] - 1)" rx="$panelRadius" fill="none" stroke="#d8dce5"/>
  $footer
</svg>
"@
        $svgPath = Join-Path $variantRoot "$($format.Id).svg"
        [System.IO.File]::WriteAllText($svgPath, $svg, $utf8NoBom)

        $sourceUri = [Uri]::new((Resolve-Path -LiteralPath $svgPath).Path).AbsoluteUri
        $windowSize = "--window-size=$($format.Width),$($format.Height)"
        $outputPath = Join-Path $variantRoot "$($format.Id).png"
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
            throw "Could not render $($campaign.Id)/$($format.Id).svg."
        }
    }
}

$headlineOptions = @(
    @{ Group = 'PRODUCT FIRST'; Lines = @('PDF + image tools. Free forever.', 'All your file tools. One place.', 'The tools you need for PDFs and images.', 'Your everyday file toolkit.') },
    @{ Group = 'GET IT DONE'; Lines = @('Convert. Compress. Done.', 'Edit, convert, compress. Done.', 'Make more of your PDFs and images.', 'A simpler way to handle files.') },
    @{ Group = 'FREE + IN YOUR CONTROL'; Lines = @('Open-source file tools. Free forever.', 'Free tools. On your server.', 'Work with files. Keep control.', 'Free to self-host. Open source.') }
)
$supportingOptions = @(
    'Open source. Free to self-host.',
    'Your files stay on your server.',
    'No usage analytics. No third-party telemetry.',
    'A free, open-source PDF and image toolkit.',
    'Self-host your PDF and image tools.',
    'Convert, compress, edit, and organize.'
)

$boardRows = [System.Text.StringBuilder]::new()
for ($column = 0; $column -lt $headlineOptions.Count; $column++) {
    $x = 90 + ($column * 590)
    [void]$boardRows.AppendLine("<text x=`"$x`" y=`"288`" fill=`"#665a76`" font-family=`"Segoe UI, Arial, sans-serif`" font-size=`"18`" font-weight=`"750`" letter-spacing=`"2`">$($headlineOptions[$column].Group)</text>")
    for ($row = 0; $row -lt $headlineOptions[$column].Lines.Count; $row++) {
        $y = 365 + ($row * 139)
        $copy = Escape-Xml $headlineOptions[$column].Lines[$row]
        $fontSize = if ($copy.Length -gt 31) { 24 } else { 31 }
        [void]$boardRows.AppendLine("<text x=`"$x`" y=`"$y`" fill=`"#0b1f44`" font-family=`"Segoe UI, Arial, sans-serif`" font-size=`"$fontSize`" font-weight=`"650`" letter-spacing=`"-.6`">$copy</text>")
        [void]$boardRows.AppendLine("<rect x=`"$x`" y=`"$($y + 30)`" width=`"520`" height=`"1`" fill=`"#ded8d2`"/>")
    }
}
$supportRows = [System.Text.StringBuilder]::new()
for ($index = 0; $index -lt $supportingOptions.Count; $index++) {
    $x = 90 + (($index % 3) * 590)
    $y = 968 + ([Math]::Floor($index / 3) * 48)
    $copy = Escape-Xml $supportingOptions[$index]
    [void]$supportRows.AppendLine("<text x=`"$x`" y=`"$y`" fill=`"#514c5c`" font-family=`"Segoe UI, Arial, sans-serif`" font-size=`"22`" font-weight=`"500`">$copy</text>")
}
$board = @"
<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080" role="img" aria-labelledby="title description">
  <title id="title">English headline and supporting-copy options</title>
  <desc id="description">A clear, grouped copy review with twelve headline ideas and six supporting lines for the open-source PDF and image toolkit.</desc>
  <rect width="1920" height="1080" fill="#fdf8f2"/>
  <image href="../../../../src/i_love_open_converter/static/brand/exports/logo-horizontal-light.png" x="68" y="33" width="380" height="127" preserveAspectRatio="xMinYMid meet"/>
  <text x="90" y="224" fill="#0b1f44" font-family="Segoe UI, Arial, sans-serif" font-size="49" font-weight="750" letter-spacing="-1.4">Headline options</text>
  <text x="91" y="258" fill="#59657a" font-family="Segoe UI, Arial, sans-serif" font-size="21">Short lines for campaign graphics, social posts, and the README.</text>
  $($boardRows.ToString())
  <rect x="90" y="895" width="1740" height="2" fill="#d8d1cb"/>
  <text x="90" y="930" fill="#665a76" font-family="Segoe UI, Arial, sans-serif" font-size="17" font-weight="750" letter-spacing="2">SUPPORTING LINES</text>
  $($supportRows.ToString())
  <text x="90" y="1060" fill="#0b1f44" font-family="Segoe UI, Arial, sans-serif" font-size="23" font-weight="600">A free, open-source and private alternative to iLovePDF and iLoveIMG.</text>
</svg>
"@
$boardPath = Join-Path $sourceRoot 'headline-options.svg'
[System.IO.File]::WriteAllText($boardPath, $board, $utf8NoBom)
$boardOutput = Join-Path $sourceRoot 'headline-options.png'
$boardUri = [Uri]::new((Resolve-Path -LiteralPath $boardPath).Path).AbsoluteUri
$boardArguments = @('--headless=new','--disable-gpu','--disable-extensions','--hide-scrollbars','--no-first-run','--allow-file-access-from-files',"--user-data-dir=`"$profilePath`"",'--window-size=1920,1080','--force-device-scale-factor=1',"--screenshot=`"$boardOutput`"","`"$boardUri`"") -join ' '
Start-Process -FilePath $edgePath -ArgumentList $boardArguments -Wait -PassThru -WindowStyle Hidden | Out-Null
if (-not (Test-Path -LiteralPath $boardOutput) -or (Get-Item -LiteralPath $boardOutput).Length -eq 0) {
    throw 'Could not render headline-options.svg.'
}
