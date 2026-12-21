param()

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

$brandRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Resolve-Path (Join-Path $brandRoot '../..')
$staticBrand = Join-Path $repoRoot 'src/i_love_open_converter/static/brand'
$mediaRoot = Join-Path $brandRoot 'media'
$sourceLockup = Join-Path $staticBrand 'lockup.png'
$sourceMark = Join-Path $staticBrand 'mark.png'
$lightMaster = Join-Path $mediaRoot 'background-light-master.png'
$darkMaster = Join-Path $mediaRoot 'background-dark-master.png'
$portraitMaster = Join-Path $mediaRoot 'background-portrait-master.png'

foreach ($requiredPath in @($sourceLockup, $sourceMark, $lightMaster, $darkMaster, $portraitMaster)) {
    if (-not (Test-Path -LiteralPath $requiredPath)) {
        throw "Required brand source is missing: $requiredPath"
    }
}

$exportRoot = Join-Path $staticBrand 'exports'
New-Item -ItemType Directory -Force -Path $exportRoot | Out-Null

function New-Graphics($bitmap, $backgroundColor) {
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.Clear($backgroundColor)
    $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $graphics.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $graphics.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $graphics.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
    return $graphics
}

function Save-Png($bitmap, $path) {
    $bitmap.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
}

function Get-MatteCoverage($pixel, $matte, $foreground) {
    $mr = [double]($matte.R - $foreground.R)
    $mg = [double]($matte.G - $foreground.G)
    $mb = [double]($matte.B - $foreground.B)
    $pr = [double]($matte.R - $pixel.R)
    $pg = [double]($matte.G - $pixel.G)
    $pb = [double]($matte.B - $pixel.B)
    $denominator = ($mr * $mr) + ($mg * $mg) + ($mb * $mb)
    if ($denominator -lt 1) { return 0.0 }
    $coverage = (($pr * $mr) + ($pg * $mg) + ($pb * $mb)) / $denominator
    return [Math]::Max(0.0, [Math]::Min(1.0, $coverage))
}

function Remove-Matte($pixel, $matte, $coverage) {
    if ($coverage -le 0.015) { return [System.Drawing.Color]::FromArgb(0, 0, 0, 0) }
    $inverse = 1.0 - $coverage
    $red = [int][Math]::Round(($pixel.R - ($matte.R * $inverse)) / $coverage)
    $green = [int][Math]::Round(($pixel.G - ($matte.G * $inverse)) / $coverage)
    $blue = [int][Math]::Round(($pixel.B - ($matte.B * $inverse)) / $coverage)
    $red = [Math]::Max(0, [Math]::Min(255, $red))
    $green = [Math]::Max(0, [Math]::Min(255, $green))
    $blue = [Math]::Max(0, [Math]::Min(255, $blue))
    $alpha = [int][Math]::Round($coverage * 255)
    return [System.Drawing.Color]::FromArgb($alpha, $red, $green, $blue)
}

function New-TransparentMark($lockup, $outputPath) {
    $crop = [System.Drawing.Rectangle]::new(29, 42, 462, 394)
    $matte = $lockup.GetPixel(0, 0)
    $bitmap = [System.Drawing.Bitmap]::new($crop.Width, $crop.Height, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)

    for ($y = 0; $y -lt $crop.Height; $y++) {
        $ranges = [System.Collections.Generic.List[System.Drawing.Rectangle]]::new()
        $inRun = $false
        $runStart = 0
        for ($x = 0; $x -lt $crop.Width; $x++) {
            $pixel = $lockup.GetPixel($crop.X + $x, $crop.Y + $y)
            $chroma = [Math]::Max($pixel.R, [Math]::Max($pixel.G, $pixel.B)) - [Math]::Min($pixel.R, [Math]::Min($pixel.G, $pixel.B))
            $isGradient = $chroma -gt 18
            if ($isGradient -and -not $inRun) {
                $runStart = $x
                $inRun = $true
            } elseif (-not $isGradient -and $inRun) {
                $ranges.Add([System.Drawing.Rectangle]::new($runStart, $y, $x - $runStart, 1))
                $inRun = $false
            }
        }
        if ($inRun) { $ranges.Add([System.Drawing.Rectangle]::new($runStart, $y, $crop.Width - $runStart, 1)) }
        if ($ranges.Count -eq 0) { continue }

        if ($y -ge 65 -and $ranges.Count -gt 1) {
            $left = $ranges[0].X
            $right = $ranges[$ranges.Count - 1].Right - 1
            $ranges.Clear()
            $ranges.Add([System.Drawing.Rectangle]::new($left, $y, $right - $left + 1, 1))
        }

        foreach ($range in $ranges) {
            $left = $range.X
            $right = $range.Right - 1
            $leftForegroundX = [Math]::Min($right, $left + 3)
            $rightForegroundX = [Math]::Max($left, $right - 3)
            $leftForeground = $lockup.GetPixel($crop.X + $leftForegroundX, $crop.Y + $y)
            $rightForeground = $lockup.GetPixel($crop.X + $rightForegroundX, $crop.Y + $y)
            $firstX = [Math]::Max(0, $left - 2)
            $lastX = [Math]::Min($crop.Width - 1, $right + 2)

            for ($x = $firstX; $x -le $lastX; $x++) {
                $sourcePixel = $lockup.GetPixel($crop.X + $x, $crop.Y + $y)
                if ($x -lt ($left + 2)) {
                    $coverage = Get-MatteCoverage $sourcePixel $matte $leftForeground
                    $result = Remove-Matte $sourcePixel $matte $coverage
                } elseif ($x -gt ($right - 2)) {
                    $coverage = Get-MatteCoverage $sourcePixel $matte $rightForeground
                    $result = Remove-Matte $sourcePixel $matte $coverage
                } else {
                    $result = [System.Drawing.Color]::FromArgb(255, $sourcePixel.R, $sourcePixel.G, $sourcePixel.B)
                }
                $bitmap.SetPixel($x, $y, $result)
            }
        }
    }

    Save-Png $bitmap $outputPath
    $bitmap.Dispose()
}

function New-Wordmark($lockup, $targetColor) {
    $minX = $lockup.Width
    $minY = $lockup.Height
    $maxX = 0
    $maxY = 0
    $inkCounts = @{}

    for ($y = 430; $y -lt $lockup.Height; $y++) {
        for ($x = 0; $x -lt $lockup.Width; $x++) {
            $pixel = $lockup.GetPixel($x, $y)
            if ($pixel.R -lt 90 -and $pixel.G -lt 115 -and $pixel.B -lt 165) {
                $minX = [Math]::Min($minX, $x)
                $minY = [Math]::Min($minY, $y)
                $maxX = [Math]::Max($maxX, $x)
                $maxY = [Math]::Max($maxY, $y)
                $key = '{0:X2}{1:X2}{2:X2}' -f $pixel.R, $pixel.G, $pixel.B
                if (-not $inkCounts.ContainsKey($key)) { $inkCounts[$key] = 0 }
                $inkCounts[$key]++
            }
        }
    }

    if ($maxX -le $minX -or $maxY -le $minY) {
        throw 'Could not identify the source wordmark in lockup.png.'
    }

    $dominantInkKey = $inkCounts.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 1 -ExpandProperty Key
    $sourceInk = [System.Drawing.Color]::FromArgb(
        [Convert]::ToInt32($dominantInkKey.Substring(0, 2), 16),
        [Convert]::ToInt32($dominantInkKey.Substring(2, 2), 16),
        [Convert]::ToInt32($dominantInkKey.Substring(4, 2), 16)
    )
    $bounds = [System.Drawing.Rectangle]::FromLTRB(
        [Math]::Max(0, $minX - 2),
        [Math]::Max(0, $minY - 2),
        [Math]::Min($lockup.Width, $maxX + 3),
        [Math]::Min($lockup.Height, $maxY + 3)
    )
    $background = $lockup.GetPixel(0, 0)
    $denominator = [double](($background.R - $sourceInk.R) * ($background.R - $sourceInk.R) +
        ($background.G - $sourceInk.G) * ($background.G - $sourceInk.G) +
        ($background.B - $sourceInk.B) * ($background.B - $sourceInk.B))
    $wordmark = [System.Drawing.Bitmap]::new($bounds.Width, $bounds.Height, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)

    for ($y = 0; $y -lt $bounds.Height; $y++) {
        for ($x = 0; $x -lt $bounds.Width; $x++) {
            $pixel = $lockup.GetPixel($bounds.X + $x, $bounds.Y + $y)
            $dr = [double]($background.R - $pixel.R)
            $dg = [double]($background.G - $pixel.G)
            $db = [double]($background.B - $pixel.B)
            $coverage = (($dr * ($background.R - $sourceInk.R)) +
                ($dg * ($background.G - $sourceInk.G)) +
                ($db * ($background.B - $sourceInk.B))) / $denominator
            $coverage = [Math]::Max(0.0, [Math]::Min(1.0, $coverage))
            $alpha = [int][Math]::Round($coverage * 255)
            if ($alpha -gt 0) {
                $wordmark.SetPixel($x, $y, [System.Drawing.Color]::FromArgb($alpha, $targetColor.R, $targetColor.G, $targetColor.B))
            }
        }
    }

    return [pscustomobject]@{ Bitmap = $wordmark; Bounds = $bounds; SourceInk = $sourceInk }
}

function New-StackedLogo($mark, $wordmark, $wordmarkBounds, $outputPath) {
    $bitmap = [System.Drawing.Bitmap]::new(520, 620, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = New-Graphics $bitmap ([System.Drawing.Color]::Transparent)
    $graphics.DrawImage($mark, 29, 42, 462, 394)
    $graphics.DrawImage($wordmark, $wordmarkBounds.X, $wordmarkBounds.Y, $wordmark.Width, $wordmark.Height)
    Save-Png $bitmap $outputPath
    $graphics.Dispose()
    $bitmap.Dispose()
}

function New-HorizontalLogo($mark, $wordmark, $outputPath) {
    $canvasWidth = 1080
    $canvasHeight = 360
    $markHeight = 250.0
    $markWidth = $markHeight * $mark.Width / $mark.Height
    $wordHeight = 150.0
    $wordWidth = $wordHeight * $wordmark.Width / $wordmark.Height
    $gap = 52.0
    $contentWidth = $markWidth + $gap + $wordWidth
    $left = ($canvasWidth - $contentWidth) / 2.0

    $bitmap = [System.Drawing.Bitmap]::new($canvasWidth, $canvasHeight, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = New-Graphics $bitmap ([System.Drawing.Color]::Transparent)
    $graphics.DrawImage($mark, [single]$left, [single](($canvasHeight - $markHeight) / 2.0), [single]$markWidth, [single]$markHeight)
    $graphics.DrawImage($wordmark, [single]($left + $markWidth + $gap), [single](($canvasHeight - $wordHeight) / 2.0), [single]$wordWidth, [single]$wordHeight)
    Save-Png $bitmap $outputPath
    $graphics.Dispose()
    $bitmap.Dispose()
}

function New-LogoOnBackground($sourcePath, $outputPath, $backgroundColor) {
    $source = [System.Drawing.Bitmap]::FromFile($sourcePath)
    $bitmap = [System.Drawing.Bitmap]::new($source.Width, $source.Height, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = New-Graphics $bitmap $backgroundColor
    $graphics.DrawImage($source, 0, 0, $source.Width, $source.Height)
    Save-Png $bitmap $outputPath
    $graphics.Dispose()
    $source.Dispose()
    $bitmap.Dispose()
}

function Get-HeartContour($mark) {
    $rows = [object[]]::new($mark.Height)
    $top = -1
    $merge = -1
    $bottom = -1
    for ($y = 0; $y -lt $mark.Height; $y++) {
        $ranges = [System.Collections.Generic.List[System.Drawing.Rectangle]]::new()
        $inRun = $false
        $start = 0
        for ($x = 0; $x -lt $mark.Width; $x++) {
            $visible = $mark.GetPixel($x, $y).A -gt 127
            if ($visible -and -not $inRun) { $start = $x; $inRun = $true }
            elseif (-not $visible -and $inRun) { $ranges.Add([System.Drawing.Rectangle]::new($start, $y, $x - $start, 1)); $inRun = $false }
        }
        if ($inRun) { $ranges.Add([System.Drawing.Rectangle]::new($start, $y, $mark.Width - $start, 1)) }
        $rows[$y] = $ranges.ToArray()
        if ($ranges.Count -gt 0) { $bottom = $y }
        if ($top -lt 0 -and $ranges.Count -ge 2) { $top = $y }
        if ($top -ge 0 -and $merge -lt 0 -and $y -gt $top -and $ranges.Count -eq 1 -and $ranges[0].Width -gt ($mark.Width * 0.75)) { $merge = $y }
    }
    if ($top -lt 0 -or $merge -lt 0 -or $bottom -le $merge) { throw 'Could not derive the favicon silhouette from the approved heart mark.' }

    $points = [System.Collections.Generic.List[System.Drawing.PointF]]::new()
    $step = 2
    $leftTop = $rows[$top][0]
    $rightTop = $rows[$top][$rows[$top].Count - 1]
    $addPoint = { param($x, $y) $points.Add([System.Drawing.PointF]::new([single]$x, [single]$y)) }
    & $addPoint $leftTop.X $top

    for ($y = $top + $step; $y -le $bottom; $y += $step) {
        if ($rows[$y].Count -gt 0) { & $addPoint $rows[$y][0].X $y }
    }
    if ($points[$points.Count - 1].Y -ne $bottom) { & $addPoint $rows[$bottom][0].X $bottom }

    for ($y = $bottom - $step; $y -ge $top; $y -= $step) {
        if ($rows[$y].Count -gt 0) { & $addPoint ($rows[$y][$rows[$y].Count - 1].Right - 1) $y }
    }
    & $addPoint ($rightTop.Right - 1) $top

    $rightInnerTop = $rightTop.X
    $rightOuterTop = $rightTop.Right - 1
    $rightMid = ($rightOuterTop + $rightInnerTop) / 2.0
    & $addPoint ($rightOuterTop - 2) ($top - 1)
    & $addPoint $rightMid ($top - 2)
    & $addPoint ($rightInnerTop + 2) ($top - 1)
    & $addPoint $rightInnerTop $top

    for ($y = $top + $step; $y -lt $merge; $y += $step) {
        if ($rows[$y].Count -ge 2) { & $addPoint $rows[$y][$rows[$y].Count - 1].X $y }
    }
    $notchY = $merge - 1
    $notchLeft = $rows[$notchY][0].Right - 1
    $notchRight = $rows[$notchY][$rows[$notchY].Count - 1].X
    & $addPoint (($notchLeft + $notchRight) / 2.0) $notchY

    for ($y = $notchY - $step; $y -gt $top; $y -= $step) {
        if ($rows[$y].Count -ge 2) { & $addPoint ($rows[$y][0].Right - 1) $y }
    }
    $leftInnerTop = $leftTop.Right - 1
    $leftOuterTop = $leftTop.X
    $leftMid = ($leftOuterTop + $leftInnerTop) / 2.0
    & $addPoint ($leftInnerTop - 2) ($top - 1)
    & $addPoint $leftMid ($top - 2)
    & $addPoint ($leftOuterTop + 2) ($top - 1)
    & $addPoint $leftOuterTop $top

    $pathData = [System.Text.StringBuilder]::new()
    for ($i = 0; $i -lt $points.Count; $i++) {
        $point = $points[$i]
        if ($i -eq 0) { [void]$pathData.Append('M ') } else { [void]$pathData.Append(' L ') }
        [void]$pathData.AppendFormat([System.Globalization.CultureInfo]::InvariantCulture, '{0:0.##} {1:0.##}', $point.X, $point.Y)
    }
    [void]$pathData.Append(' Z')

    $path = [System.Drawing.Drawing2D.GraphicsPath]::new()
    $path.AddPolygon($points.ToArray())
    return [pscustomobject]@{ Points = $points.ToArray(); Path = $path; PathData = $pathData.ToString(); Width = $mark.Width; Height = $mark.Height }
}

function New-SmallFavicon($geometry, $size, $outputPath) {
    $supersample = 8
    $largeSize = $size * $supersample
    $large = [System.Drawing.Bitmap]::new($largeSize, $largeSize, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = New-Graphics $large ([System.Drawing.Color]::Transparent)
    $scale = [Math]::Min(($largeSize * 0.94) / $geometry.Width, ($largeSize * 0.94) / $geometry.Height)
    $drawWidth = $geometry.Width * $scale
    $drawHeight = $geometry.Height * $scale
    $offsetX = ($largeSize - $drawWidth) / 2.0
    $offsetY = ($largeSize - $drawHeight) / 2.0
    $scaledPoints = [System.Collections.Generic.List[System.Drawing.PointF]]::new()
    foreach ($point in $geometry.Points) {
        $scaledPoints.Add([System.Drawing.PointF]::new([single]($offsetX + ($point.X * $scale)), [single]($offsetY + ($point.Y * $scale))))
    }
    $path = [System.Drawing.Drawing2D.GraphicsPath]::new()
    $path.AddPolygon($scaledPoints.ToArray())
    $brush = [System.Drawing.Drawing2D.LinearGradientBrush]::new(
        [System.Drawing.Rectangle]::new(0, 0, $largeSize, $largeSize),
        [System.Drawing.Color]::FromArgb(255, 238, 64, 84),
        [System.Drawing.Color]::FromArgb(255, 91, 83, 207),
        [System.Drawing.Drawing2D.LinearGradientMode]::Horizontal
    )
    $graphics.FillPath($brush, $path)
    $graphics.Dispose()
    $path.Dispose()
    $brush.Dispose()

    $bitmap = [System.Drawing.Bitmap]::new($size, $size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $smallGraphics = New-Graphics $bitmap ([System.Drawing.Color]::Transparent)
    $smallGraphics.DrawImage($large, 0, 0, $size, $size)
    Save-Png $bitmap $outputPath
    $smallGraphics.Dispose()
    $bitmap.Dispose()
    $large.Dispose()
}

function New-SquareIcon($source, $size, $outputPath, $background, $silhouetteSource) {
    $bitmap = [System.Drawing.Bitmap]::new($size, $size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = New-Graphics $bitmap $background
    $image = $source
    if ($silhouetteSource) { $image = $silhouetteSource }
    $contentHeight = [Math]::Round($size * 0.76)
    $contentWidth = [Math]::Round($contentHeight * $image.Width / $image.Height)
    if ($contentWidth -gt [Math]::Round($size * 0.82)) {
        $contentWidth = [Math]::Round($size * 0.82)
        $contentHeight = [Math]::Round($contentWidth * $image.Height / $image.Width)
    }
    $x = [Math]::Round(($size - $contentWidth) / 2.0)
    $y = [Math]::Round(($size - $contentHeight) / 2.0)
    $graphics.DrawImage($image, $x, $y, $contentWidth, $contentHeight)
    Save-Png $bitmap $outputPath
    $graphics.Dispose()
    $bitmap.Dispose()
}

function Draw-Cover($graphics, $imagePath, $targetWidth, $targetHeight) {
    $image = [System.Drawing.Bitmap]::FromFile($imagePath)
    $scale = [Math]::Max($targetWidth / $image.Width, $targetHeight / $image.Height)
    $width = $image.Width * $scale
    $height = $image.Height * $scale
    $x = ($targetWidth - $width) / 2.0
    $y = ($targetHeight - $height) / 2.0
    $graphics.DrawImage($image, [single]$x, [single]$y, [single]$width, [single]$height)
    $image.Dispose()
}

function Draw-BrandText($graphics, $text, $x, $y, $width, $height, $size, $color, $bold) {
    $style = [System.Drawing.FontStyle]::Regular
    if ($bold) { $style = [System.Drawing.FontStyle]::Bold }
    $font = [System.Drawing.Font]::new('Segoe UI', [single]$size, $style, [System.Drawing.GraphicsUnit]::Pixel)
    $brush = [System.Drawing.SolidBrush]::new($color)
    $format = [System.Drawing.StringFormat]::GenericTypographic
    $format.Trimming = [System.Drawing.StringTrimming]::None
    $graphics.DrawString($text, $font, $brush, [System.Drawing.RectangleF]::new($x, $y, $width, $height), $format)
    $format.Dispose()
    $brush.Dispose()
    $font.Dispose()
}

function Draw-BrandLine($graphics, $text, $x, $y, $maxWidth, $size, $color, $bold) {
    $style = [System.Drawing.FontStyle]::Regular
    if ($bold) { $style = [System.Drawing.FontStyle]::Bold }
    $font = [System.Drawing.Font]::new('Segoe UI', [single]$size, $style, [System.Drawing.GraphicsUnit]::Pixel)
    while ($graphics.MeasureString($text, $font).Width -gt $maxWidth -and $size -gt 20) {
        $font.Dispose()
        $size -= 2
        $font = [System.Drawing.Font]::new('Segoe UI', [single]$size, $style, [System.Drawing.GraphicsUnit]::Pixel)
    }
    $brush = [System.Drawing.SolidBrush]::new($color)
    $format = [System.Drawing.StringFormat]::GenericTypographic
    $graphics.DrawString($text, $font, $brush, [System.Drawing.PointF]::new($x, $y), $format)
    $format.Dispose()
    $brush.Dispose()
    $font.Dispose()
}

function New-SocialPiece($backgroundPath, $outputPath, $width, $height, $logoPath, $logoRect, $headline, $headlineRect, $headlineSize, $support, $supportRect, $supportSize, $textColor) {
    $bitmap = [System.Drawing.Bitmap]::new($width, $height, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = New-Graphics $bitmap ([System.Drawing.Color]::White)
    Draw-Cover $graphics $backgroundPath $width $height
    $logo = [System.Drawing.Bitmap]::FromFile($logoPath)
    $graphics.DrawImage($logo, [System.Drawing.Rectangle]::new($logoRect.X, $logoRect.Y, $logoRect.Width, $logoRect.Height))
    $logo.Dispose()

    $accentX = $headlineRect.X
    $accentY = $headlineRect.Y - [Math]::Max(26, [int]($headlineSize * 0.32))
    $accentWidth = [Math]::Min(132, [int]($width * 0.14))
    $accent = [System.Drawing.Drawing2D.LinearGradientBrush]::new(
        [System.Drawing.Rectangle]::new($accentX, $accentY, $accentWidth, 7),
        [System.Drawing.Color]::FromArgb(255, 238, 64, 84),
        [System.Drawing.Color]::FromArgb(255, 91, 83, 207),
        [System.Drawing.Drawing2D.LinearGradientMode]::Horizontal
    )
    $graphics.FillRectangle($accent, $accentX, $accentY, $accentWidth, 7)
    $accent.Dispose()

    $headlineLines = $headline -split '[\r\n]+'
    $lineHeight = [Math]::Ceiling($headlineSize * 1.2)
    for ($lineIndex = 0; $lineIndex -lt $headlineLines.Count; $lineIndex++) {
        Draw-BrandLine $graphics $headlineLines[$lineIndex] $headlineRect.X ($headlineRect.Y + ($lineIndex * $lineHeight)) $headlineRect.Width $headlineSize $textColor $true
    }
    Draw-BrandText $graphics $support $supportRect.X $supportRect.Y $supportRect.Width $supportRect.Height $supportSize $textColor $false
    Save-Png $bitmap $outputPath
    $graphics.Dispose()
    $bitmap.Dispose()
}

function New-Ico($pngPaths, $outputPath) {
    $entries = @()
    foreach ($path in $pngPaths) {
        $bytes = [System.IO.File]::ReadAllBytes($path)
        $bitmap = [System.Drawing.Bitmap]::FromFile($path)
        $size = $bitmap.Width
        $bitmap.Dispose()
        $entries += [pscustomobject]@{ Bytes = $bytes; Size = $size }
    }

    $stream = [System.IO.MemoryStream]::new()
    $writer = [System.IO.BinaryWriter]::new($stream)
    $writer.Write([UInt16]0)
    $writer.Write([UInt16]1)
    $writer.Write([UInt16]$entries.Count)
    $offset = 6 + (16 * $entries.Count)
    foreach ($entry in $entries) {
        $dimensionByte = if ($entry.Size -eq 256) { [byte]0 } else { [byte]$entry.Size }
        $writer.Write($dimensionByte)
        $writer.Write($dimensionByte)
        $writer.Write([byte]0)
        $writer.Write([byte]0)
        $writer.Write([UInt16]1)
        $writer.Write([UInt16]32)
        $writer.Write([UInt32]$entry.Bytes.Length)
        $writer.Write([UInt32]$offset)
        $offset += $entry.Bytes.Length
    }
    foreach ($entry in $entries) { $writer.Write($entry.Bytes) }
    $writer.Flush()
    [System.IO.File]::WriteAllBytes($outputPath, $stream.ToArray())
    $writer.Dispose()
    $stream.Dispose()
}

$lockup = [System.Drawing.Bitmap]::FromFile($sourceLockup)
New-TransparentMark $lockup $sourceMark
$mark = [System.Drawing.Bitmap]::FromFile($sourceMark)
$lightWordmarkInfo = New-Wordmark $lockup ([System.Drawing.Color]::FromArgb(255, 11, 31, 68))
$darkWordmarkInfo = New-Wordmark $lockup ([System.Drawing.Color]::FromArgb(255, 255, 255, 255))
$lightWordmark = $lightWordmarkInfo.Bitmap
$darkWordmark = $darkWordmarkInfo.Bitmap
$wordmarkBounds = $lightWordmarkInfo.Bounds

$lightWordmarkPath = Join-Path $staticBrand 'wordmark-transparent.png'
$darkWordmarkPath = Join-Path $exportRoot 'wordmark-white.png'
$stackedLightPath = Join-Path $exportRoot 'logo-stacked-transparent.png'
$stackedDarkPath = Join-Path $exportRoot 'logo-stacked-dark.png'
$horizontalLightPath = Join-Path $exportRoot 'logo-horizontal-light.png'
$horizontalDarkPath = Join-Path $exportRoot 'logo-horizontal-dark.png'
$paperLogoPath = Join-Path $exportRoot 'logo-horizontal-paper.png'
$midnightLogoPath = Join-Path $exportRoot 'logo-horizontal-midnight.png'
$stackedMidnightPath = Join-Path $exportRoot 'logo-stacked-midnight.png'

Save-Png $lightWordmark $lightWordmarkPath
Save-Png $darkWordmark $darkWordmarkPath
New-StackedLogo $mark $lightWordmark $wordmarkBounds $stackedLightPath
New-StackedLogo $mark $darkWordmark $wordmarkBounds $stackedDarkPath
New-HorizontalLogo $mark $lightWordmark $horizontalLightPath
New-HorizontalLogo $mark $darkWordmark $horizontalDarkPath
New-LogoOnBackground $horizontalLightPath $paperLogoPath ([System.Drawing.Color]::FromArgb(255, 253, 248, 242))
New-LogoOnBackground $horizontalDarkPath $midnightLogoPath ([System.Drawing.Color]::FromArgb(255, 12, 22, 60))
New-LogoOnBackground $stackedDarkPath $stackedMidnightPath ([System.Drawing.Color]::FromArgb(255, 12, 22, 60))

$heartGeometry = Get-HeartContour $mark
$favicon16 = Join-Path $exportRoot 'favicon-16.png'
$favicon32 = Join-Path $exportRoot 'favicon-32.png'
$favicon48 = Join-Path $exportRoot 'favicon-48.png'
$favicon64 = Join-Path $exportRoot 'favicon-64.png'
New-SmallFavicon $heartGeometry 16 $favicon16
New-SmallFavicon $heartGeometry 32 $favicon32
New-SquareIcon $mark 48 $favicon48 ([System.Drawing.Color]::Transparent) $null
New-SquareIcon $mark 64 $favicon64 ([System.Drawing.Color]::Transparent) $null
New-Ico @($favicon16, $favicon32, $favicon48, $favicon64) (Join-Path $staticBrand 'favicon.ico')

$faviconSvg = @"
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 462 394" role="img" aria-label="I Love Open Converter">
  <defs>
    <linearGradient id="heart-gradient" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#ee4054" />
      <stop offset="1" stop-color="#5b53cf" />
    </linearGradient>
  </defs>
  <path d="$($heartGeometry.PathData)" fill="url(#heart-gradient)" />
</svg>
"@
Set-Content -LiteralPath (Join-Path $staticBrand 'favicon.svg') -Value $faviconSvg -Encoding utf8

$paper = [System.Drawing.Color]::FromArgb(255, 253, 248, 242)
foreach ($spec in @(@{ Size = 180; Name = 'apple-touch-icon.png' }, @{ Size = 192; Name = 'android-chrome-192.png' }, @{ Size = 512; Name = 'android-chrome-512.png' })) {
    New-SquareIcon $mark $spec.Size (Join-Path $staticBrand $spec.Name) $paper $null
}

$mediaExports = Join-Path $mediaRoot 'exports'
New-Item -ItemType Directory -Force -Path $mediaExports | Out-Null
$ink = [System.Drawing.Color]::FromArgb(255, 11, 31, 68)
$white = [System.Drawing.Color]::FromArgb(255, 255, 255, 255)

New-SocialPiece $darkMaster (Join-Path $mediaExports 'cover-wide-en.png') 1920 1080 $horizontalDarkPath ([System.Drawing.Rectangle]::new(112, 82, 640, 213)) "Your files.`nYour server." ([System.Drawing.RectangleF]::new(124, 430, 780, 250)) 98 'A private, self-hosted toolkit for PDF and image tasks.' ([System.Drawing.RectangleF]::new(130, 735, 780, 100)) 34 $white
New-SocialPiece $lightMaster (Join-Path $mediaExports 'og-image-en.png') 1200 630 $horizontalLightPath ([System.Drawing.Rectangle]::new(62, 48, 550, 183)) "Your files.`nYour server." ([System.Drawing.RectangleF]::new(70, 300, 610, 170)) 64 'Private PDF and image workflows, self-hosted.' ([System.Drawing.RectangleF]::new(78, 496, 630, 70)) 27 $ink
New-SocialPiece $darkMaster (Join-Path $mediaExports 'social-post-en.png') 1080 1080 $horizontalDarkPath ([System.Drawing.Rectangle]::new(64, 82, 620, 207)) "PDFs & images.`nOn your server." ([System.Drawing.RectangleF]::new(76, 405, 770, 210)) 76 'Simple conversions, with your files under your control.' ([System.Drawing.RectangleF]::new(83, 675, 810, 120)) 34 $white
New-SocialPiece $portraitMaster (Join-Path $mediaExports 'social-story-en.png') 1080 1920 $horizontalLightPath ([System.Drawing.Rectangle]::new(90, 150, 690, 230)) "Your files.`nYour server." ([System.Drawing.RectangleF]::new(96, 670, 860, 280)) 100 'PDF, image, and document tools, hosted by you.' ([System.Drawing.RectangleF]::new(105, 1015, 820, 160)) 42 $ink

$lockup.Dispose()
$mark.Dispose()
$lightWordmark.Dispose()
$darkWordmark.Dispose()
$heartGeometry.Path.Dispose()

Write-Output 'Brand assets built:'
Get-ChildItem -LiteralPath $staticBrand -File | Select-Object Name, Length
Get-ChildItem -LiteralPath $exportRoot -File | Select-Object Name, Length
Get-ChildItem -LiteralPath $mediaExports -File | Select-Object Name, Length
