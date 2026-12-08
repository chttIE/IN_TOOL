Add-Type -AssemblyName System.Drawing
$iconFolder = Join-Path $PSScriptRoot '..\IN_TOOL.tab\COORD.panel\WhoDidThat.pushbutton'
foreach ($dark in @($false, $true)) {
    $bitmap = New-Object System.Drawing.Bitmap 32, 32
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $teal = if ($dark) { '#5EEAD4' } else { '#087C75' }
    $ink = if ($dark) { '#E2F8F5' } else { '#19484A' }
    $pen = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml($teal)), 2.4
    $line = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml($ink)), 1.8
    $brush = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml($teal))
    $graphics.DrawRectangle($line, 5, 3, 17, 24)
    $graphics.DrawLine($line, 9, 8, 18, 8)
    $graphics.DrawLine($line, 9, 12, 17, 12)
    $graphics.DrawLine($line, 9, 16, 15, 16)
    $graphics.FillEllipse($brush, 17, 16, 11, 11)
    $white = New-Object System.Drawing.Pen ([System.Drawing.Color]::White), 1.5
    $graphics.DrawEllipse($white, 20, 19, 4, 4)
    $graphics.DrawLine($white, 23, 23, 25, 25)
    $name = if ($dark) { 'icon.dark.png' } else { 'icon.png' }
    $bitmap.Save((Join-Path $iconFolder $name), [System.Drawing.Imaging.ImageFormat]::Png)
    $white.Dispose(); $brush.Dispose(); $line.Dispose(); $pen.Dispose(); $graphics.Dispose(); $bitmap.Dispose()
}
