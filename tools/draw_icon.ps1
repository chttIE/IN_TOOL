Add-Type -AssemblyName System.Drawing
$bitmap = New-Object System.Drawing.Bitmap 96, 96
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$graphics.Clear([System.Drawing.Color]::Transparent)
$orange = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(245,130,32))
$dark = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(215,105,20))
foreach ($y in @(24, 43, 62)) {
    $points = [System.Drawing.Point[]]@((New-Object System.Drawing.Point 7,$y), (New-Object System.Drawing.Point 38,($y - 10)), (New-Object System.Drawing.Point 67,$y), (New-Object System.Drawing.Point 38,($y + 10)))
    $graphics.FillPolygon($dark, $points)
}
$graphics.FillRectangle($orange, 75, 23, 9, 48)
$points = [System.Drawing.Point[]]@((New-Object System.Drawing.Point 66,34), (New-Object System.Drawing.Point 79,16), (New-Object System.Drawing.Point 93,34))
$graphics.FillPolygon($orange, $points)
$path = Join-Path $PSScriptRoot '../IN_TOOL.extension/IN_TOOL.tab/COORD.panel/FillFloor.pushbutton/icon.png'
$bitmap.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
$graphics.Dispose(); $orange.Dispose(); $dark.Dispose(); $bitmap.Dispose()
