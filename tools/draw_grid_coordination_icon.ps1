Add-Type -AssemblyName System.Drawing
$target = Join-Path $PSScriptRoot '../IN_TOOL.tab/COORD.panel/GridCoordination.pushbutton'
New-Item -ItemType Directory -Force -Path $target | Out-Null
foreach ($variant in @('icon.png', 'icon.dark.png')) {
    $bitmap = New-Object System.Drawing.Bitmap 96, 96
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $graphics.Clear([System.Drawing.Color]::Transparent)
    $ink = if ($variant -eq 'icon.dark.png') { [System.Drawing.Color]::FromArgb(226, 232, 240) } else { [System.Drawing.Color]::FromArgb(51, 65, 85) }
    $axis = New-Object System.Drawing.Pen ($ink, 3.5)
    $axis.StartCap = $axis.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
    $orange = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(245, 130, 32))
    $focus = New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(245, 130, 32), 4)
    foreach ($x in @(31, 62)) {
        $graphics.DrawLine($axis, $x, 21, $x, 84)
        $graphics.DrawEllipse($axis, ($x - 7), 5, 14, 14)
    }
    foreach ($y in @(31, 62)) {
        $graphics.DrawLine($axis, 21, $y, 84, $y)
        $graphics.DrawEllipse($axis, 5, ($y - 7), 14, 14)
    }
    $graphics.DrawRectangle($focus, 30, 30, 32, 32)
    $points = [System.Drawing.Point[]]@((New-Object System.Drawing.Point 58, 68), (New-Object System.Drawing.Point 90, 68), (New-Object System.Drawing.Point 79, 80), (New-Object System.Drawing.Point 79, 89), (New-Object System.Drawing.Point 70, 93), (New-Object System.Drawing.Point 70, 80))
    $graphics.FillPolygon($orange, $points)
    $bitmap.Save((Join-Path $target $variant), [System.Drawing.Imaging.ImageFormat]::Png)
    $focus.Dispose(); $orange.Dispose(); $axis.Dispose(); $graphics.Dispose(); $bitmap.Dispose()
}
