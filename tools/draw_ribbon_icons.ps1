Add-Type -AssemblyName System.Drawing
$root = Join-Path $PSScriptRoot '../IN_TOOL.tab'
$items = @{
 Update='SERVICE.panel/Update.pushbutton'; WhoDidThat='COORD.panel/WhoDidThat.pushbutton'; GridCoordination='COORD.panel/GridCoordination.pushbutton'; ScheduleSplit='COORD.panel/ScheduleSplit.pushbutton'; ParameterConstructor='PARAMETER.panel/ParameterConstructor.pushbutton'; LookupTableEditor='FAMILY.panel/LookupTableEditor.pushbutton'; Tools='OTHER.panel/Tools.pulldown'; PipeDiameterCheck='OTHER.panel/Tools.pulldown/PipeDiameterCheck.pushbutton'; SchedulePower='OTHER.panel/Tools.pulldown/SchedulePower.pushbutton'; FillFloor='OTHER.panel/Tools.pulldown/FillFloor.pushbutton'
}
$sheet = New-Object Drawing.Bitmap 640, 320
$sg = [Drawing.Graphics]::FromImage($sheet); $sg.Clear([Drawing.Color]::FromArgb(225,225,230))
$i=0
foreach ($key in @('Update','WhoDidThat','GridCoordination','ScheduleSplit','ParameterConstructor','LookupTableEditor','Tools','PipeDiameterCheck','SchedulePower','FillFloor')) {
 foreach ($dark in @($false,$true)) {
  $b=New-Object Drawing.Bitmap 96,96; $g=[Drawing.Graphics]::FromImage($b); $g.SmoothingMode=[Drawing.Drawing2D.SmoothingMode]::AntiAlias; $g.Clear([Drawing.Color]::Transparent)
  $c=if($dark){'#9ADFFF'}else{'#087EBB'}; $a=if($dark){'#5DC9F5'}else{'#22A7DF'}
  $p=New-Object Drawing.Pen ([Drawing.ColorTranslator]::FromHtml($c)),5; $p.StartCap='Round'; $p.EndCap='Round'; $p.LineJoin='Round'
  $q=New-Object Drawing.Pen ([Drawing.ColorTranslator]::FromHtml($a)),6; $q.StartCap='Round'; $q.EndCap='Round'; $q.LineJoin='Round'
  switch($key) {
   Update { $g.DrawArc($p,16,15,62,62,145,250); $g.DrawLine($p,74,14,78,33); $g.DrawLine($p,78,33,60,29); $g.DrawLine($q,47,30,47,58); $g.DrawLine($q,36,49,47,60); $g.DrawLine($q,47,60,58,49) }
   WhoDidThat { $g.DrawEllipse($p,22,14,25,25); $g.DrawArc($p,12,43,45,38,190,160); $g.DrawEllipse($q,48,42,25,25); $g.DrawLine($q,69,63,82,77) }
   GridCoordination { foreach($x in @(26,48,70)){$g.DrawLine($p,$x,14,$x,82)}; foreach($y in @(26,48,70)){$g.DrawLine($p,14,$y,82,$y)}; $g.DrawEllipse($q,42,42,12,12) }
   ScheduleSplit { $g.DrawRectangle($p,14,16,68,64); foreach($y in @(32,48,64)){$g.DrawLine($p,14,$y,82,$y)}; $g.DrawLine($p,35,16,35,80); $g.DrawLine($q,58,20,58,76); $g.DrawLine($q,51,43,58,50); $g.DrawLine($q,58,50,65,43) }
   ParameterConstructor { foreach($y in @(25,48,71)){$g.DrawLine($p,16,$y,80,$y)}; foreach($pt in @(@(34,25),@(61,48),@(42,71))){$g.FillEllipse((New-Object Drawing.SolidBrush ([Drawing.ColorTranslator]::FromHtml($a))),($pt[0]-6),($pt[1]-6),12,12)} }
   LookupTableEditor { $g.DrawRectangle($p,12,15,65,60); $g.DrawLine($p,12,32,77,32); $g.DrawLine($p,12,48,60,48); $g.DrawLine($p,32,32,32,75); $g.DrawLine($p,51,32,51,61); $g.DrawEllipse($q,55,53,20,20); $g.DrawLine($q,72,70,83,81) }
   Tools { $g.DrawRectangle($p,14,30,68,49); $g.DrawArc($p,32,16,32,27,180,180); $g.DrawLine($p,14,50,82,50); $g.DrawLine($q,42,49,54,49); $g.DrawLine($q,48,44,48,57) }
   PipeDiameterCheck { $g.DrawEllipse($p,19,19,58,58); $g.DrawEllipse($p,31,31,34,34); $g.DrawLine($q,22,74,74,22); $g.DrawLine($q,22,62,22,74); $g.DrawLine($q,62,22,74,22) }
   SchedulePower { $g.DrawRectangle($p,13,16,70,64); $g.DrawLine($p,13,32,83,32); $g.DrawLine($p,33,16,33,80); $g.DrawLine($q,68,41,49,41); $g.DrawLine($q,49,41,61,55); $g.DrawLine($q,61,55,49,70); $g.DrawLine($q,49,70,68,70) }
   FillFloor { $g.DrawLine($p,15,27,48,13); $g.DrawLine($p,48,13,81,27); $g.DrawLine($p,81,27,48,41); $g.DrawLine($p,48,41,15,27); $g.DrawLine($p,15,43,48,57); $g.DrawLine($p,48,57,81,43); $g.DrawLine($q,15,60,48,74); $g.DrawLine($q,48,74,81,60); $g.DrawLine($q,48,42,48,72) }
  }
  $dest=Join-Path $root $items[$key]; if (!(Test-Path $dest)) { throw "Missing $dest" }; $name=if($dark){'icon.dark.png'}else{'icon.png'}; $b.Save((Join-Path $dest $name),[Drawing.Imaging.ImageFormat]::Png)
  $x=($i%5)*128; $y=[math]::Floor($i/5)*160; $bg=if($dark){[Drawing.Brushes]::Black}else{[Drawing.Brushes]::White}; $sg.FillRectangle($bg,($x+$(if($dark){64}else{0})),$y,64,160); $sg.DrawImage($b,($x+$(if($dark){64}else{0})),$y,64,64); $sg.DrawImage($b,($x+$(if($dark){80}else{16})),($y+74),32,32)
  $p.Dispose(); $q.Dispose(); $g.Dispose(); $b.Dispose()
 }
 $i++
}
$sheet.Save((Join-Path $env:TEMP 'ribbon-icons-preview.png'),[Drawing.Imaging.ImageFormat]::Png); $sg.Dispose(); $sheet.Dispose()
