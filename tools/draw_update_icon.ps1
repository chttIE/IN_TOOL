Add-Type -AssemblyName System.Drawing
$iconFolder = Join-Path $PSScriptRoot '..\IN_TOOL.tab\SERVICE.panel\Update.pushbutton'
foreach ($dark in @($false, $true)) {
    $bitmap = New-Object System.Drawing.Bitmap 32, 32
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $color = if ($dark) { '#5EEAD4' } else { '#087C75' }
    $pen = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml($color)), 3
    $brush = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml($color))
    $graphics.DrawArc($pen, 5, 5, 22, 22, 35, 285)
    $points = [System.Drawing.Point[]]@((New-Object System.Drawing.Point 21,3),(New-Object System.Drawing.Point 28,5),(New-Object System.Drawing.Point 26,12))
    $graphics.FillPolygon($brush, $points)
    $graphics.DrawLine($pen, 16, 10, 16, 21)
    $graphics.DrawLine($pen, 11, 17, 16, 22)
    $graphics.DrawLine($pen, 16, 22, 21, 17)
    $name = if ($dark) { 'icon.dark.png' } else { 'icon.png' }
    $bitmap.Save((Join-Path $iconFolder $name), [System.Drawing.Imaging.ImageFormat]::Png)
    $brush.Dispose(); $pen.Dispose(); $graphics.Dispose(); $bitmap.Dispose()
}
