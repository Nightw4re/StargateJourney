# Runs inside test-gameplay.ps1's private, muted test instance.
function Test-RingIdentity {
    $far = 320
    $known = '1,2,2,4,5,6,8'
    $null = Invoke-GameCommand "tp @s $($far+0.5) 191 0.5"
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand "fill $($far-3) 190 -3 $($far+3) 190 3 minecraft:stone"
    $null = Invoke-GameCommand "setblock $far 190 0 sgjourney:ancient_transport_rings[facing=up]"
    $null = Invoke-GameCommand "data merge block $far 190 0 {transporter_id:[I;$known],energy:1000000L}"
    $null = Invoke-Control wait 30
    $readId = {
        param([int]$X)
        $response = (Invoke-GameCommand "data get block $X 190 0 transporter_id") -join ' '
        if ($response -notmatch '\[I;\s*([1-8](?:,\s*[1-8]){6})\]') {throw "Missing seven-symbol ID at $X. $response"}
        $Matches[1] -replace '\s',''
    }
    if ((& $readId $far) -ne $known) {throw 'A valid original repeating-symbol ID changed.'}
    $null = Invoke-GameCommand 'tp @s 0.5 191 0.5'
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand 'fill -3 190 -3 3 190 3 minecraft:stone'
    $null = Invoke-GameCommand 'setblock 0 190 0 sgjourney:goauld_transport_rings[facing=up]'
    $null = Invoke-GameCommand "data merge block 0 190 0 {transporter_id:[I;$known],energy:1000000L}"
    $null = Invoke-GameCommand 'setblock 0 192 3 minecraft:stone'
    $null = Invoke-GameCommand 'setblock 0 192 2 sgjourney:goauld_ring_panel[facing=north]'
    $null = Invoke-GameCommand 'data merge block 0 192 2 {energy:200000L}'
    $null = Invoke-GameCommand 'tp @s 0.5 191 0.5'
    $null = Invoke-Control wait 30
    $sourceId = & $readId 0
    if ($sourceId -eq $known) {throw 'The sending device kept a duplicate ID.'}
    $null = Invoke-Control save
    $null = Invoke-Control quit
    if (Get-Process -Id $launch.pid -ErrorAction SilentlyContinue) {Wait-Process -Id $launch.pid -Timeout 20}
    $null = Invoke-Control launch --game $game --resources $resources --game-dir $testRoot --world $world --offscreen --render-distance 5
    $null = Invoke-Control wait-ready 180
    if ((Invoke-Control options-get soundCategory_master).options.soundCategory_master.value -ne 0) {throw 'Reloaded profile lost mute.'}
    $null = Invoke-Control wait 30
    if ((& $readId 0) -ne $sourceId) {throw 'The source ID changed at restart.'}
    $before = (Invoke-GameCommand "data get block $far 190 0 transporter_id") -join ' '
    if (!$before -or $before -match '\[I;') {throw "Expected the saved remote platform to be unreadable before dialing. $before"}
    $null = Invoke-Control look-at 0.5 192.5 2.9
    $null = Invoke-Control mouse right click
    $null = Invoke-Control wait-for screen container --timeout 10
    $slot = @((Invoke-Control ui).widgets | Where-Object id -eq 'slot-9')
    if ($slot.Count -ne 1) {throw 'The reloaded panel did not open.'}
    $report = Get-Content (Join-Path $PSScriptRoot 'target/horizon-dev/conversion-report.json') -Raw | ConvertFrom-Json
    $panel = $report.transport_ring_renderers.panel
    $x,$y,$width,$height = $panel.button_rects[0]
    $null = Invoke-Control click-at ($slot[0].bounds[0]-$panel.inventory_origin[0]+$x+$width/2) ($slot[0].bounds[1]-$panel.inventory_origin[1]+$y+$height/2)
    $deadline = (Get-Date).AddSeconds(75)
    do {
        $null = Invoke-Control wait 10
        $current = (Invoke-Control state).player.position
        if ([math]::Abs($current[0]-($far+0.5)) -lt 1) {break}
    } while ((Get-Date) -lt $deadline)
    if ([math]::Abs($current[0]-($far+0.5)) -ge 1) {throw "No transport to the indexed remote ring. Position $current"}
    if ((& $readId $far) -ne $known) {throw 'The receiving ID was lost during reload.'}
    Write-Host "Passed: duplicate reassigned, IDs preserved at restart, unloaded ring discovered, loaded and reached by panel at $far."
}
