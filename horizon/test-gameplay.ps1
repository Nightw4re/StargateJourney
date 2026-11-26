[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('MaTok', 'HeavyMaTok', 'PlasmaRender', 'GeneratedGate', 'Abydos', 'Rima', 'RingPanelPower', 'Oasis', 'RingTravel', 'RingNetwork', 'RingFrequencies', 'RingPower', 'RingIdentity', 'SurvivalGatePlacement', 'Liquidizers', 'Crystallizers', 'Machines', 'Tanks', 'FirePit', 'Automation', 'Combined')]
    [string] $Feature,
    [long] $Seed = 42,
    [ValidatePattern('^[a-z0-9_.-]+:[a-z0-9_./-]+$')]
    [string] $GateWorld = 'sgjourney:chulak',
    [ValidateCount(2, 2)]
    [int[]] $GateChunk,
    [switch] $ValidateOnly,
    [string] $LauncherHome = $(if ($env:HORIZON_LAUNCHER_HOME) {
        $env:HORIZON_LAUNCHER_HOME
    } else {
        Join-Path $env:APPDATA 'horizon-launcher'
    })
)

$ErrorActionPreference = 'Stop'
if (!$ValidateOnly -and $Feature -eq 'GeneratedGate' -and !$PSBoundParameters.ContainsKey('GateChunk')) {
    throw 'Pass the two Java-selected chunk coordinates with -GateChunk.'
}
if (!$ValidateOnly -and $Feature -in 'Combined', 'Abydos', 'Rima' -and $Seed -ne 42) {
    throw 'This fixture uses seed 42. Use GeneratedGate to check a different seed.'
}
$world = 'StargateJourney-Gameplay-Test'
$testRoot = Join-Path ([IO.Path]::GetTempPath()) ('sgj-gameplay-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
$socket = Join-Path $testRoot 'gameplay.sock'
$instances = Get-Content -LiteralPath (Join-Path $LauncherHome 'instances.json') -Raw | ConvertFrom-Json
$tag = $instances.instances.'stargatejourney-dev'.version
if ($tag -notmatch '^native-[a-f0-9]+-[a-f0-9]+$') {
    throw 'Build the native stargatejourney-dev instance first.'
}
$version = Join-Path $LauncherHome "versions/$tag"
$installedMod = Join-Path $version 'horizon-native-mods/stargatejourney_dev'
$conversionRoot = Join-Path $PSScriptRoot 'target/horizon-dev'
$coveragePath = Join-Path $conversionRoot 'conversion-coverage.installed.json'
$reportPath = Join-Path $conversionRoot 'conversion-report.installed.json'
$selectionPath = Join-Path $conversionRoot 'installed-package.json'
if (!(Test-Path -LiteralPath $coveragePath -PathType Leaf) -or !(Test-Path -LiteralPath $reportPath -PathType Leaf)) {
    throw 'Install and verify the staging package with run-dev.ps1 before testing gameplay.'
}
$hasSelection = Test-Path -LiteralPath $selectionPath -PathType Leaf
if ($hasSelection) {
    $selection = Get-Content -LiteralPath $selectionPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($selection.schema -ne 1 -or $selection.version -cne $tag -or
        $selection.coverage_sha256 -cne (Get-FileHash -LiteralPath $coveragePath -Algorithm SHA256).Hash -or
        $selection.report_sha256 -cne (Get-FileHash -LiteralPath $reportPath -Algorithm SHA256).Hash) {
        throw 'The installed conversion reports do not match the selected development build.'
    }
}
if ($ValidateOnly -or !$hasSelection) {
    & python (Join-Path $PSScriptRoot 'check-native-metadata.py') --verify-install $coveragePath --package $installedMod
    if ($LASTEXITCODE -ne 0) { throw 'The selected development build does not match its installed coverage.' }
}
$conversionReport = Get-Content -LiteralPath $reportPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($ValidateOnly) { return }
$manifest = Get-Content -LiteralPath (Join-Path $version 'native-mods.json') -Raw | ConvertFrom-Json
$resources = Join-Path $LauncherHome "versions/$($manifest.base)/.local/horizon-client/26.3"
$control = Join-Path $version 'horizon-ctl.exe'
$game = Join-Path $version 'horizon-client.exe'

function Invoke-Control {
    $raw = & $control --socket $socket @args
    if ($LASTEXITCODE -ne 0) {
        throw "Horizon control failed ($($args[0])): $raw"
    }
    $reply = $raw | ConvertFrom-Json
    if ($reply.error -or $reply.ok -eq $false) {
        throw "Horizon control failed ($($args[0])): $($reply.error)"
    }
    $reply
}

function Invoke-GameCommand([string] $Command) {
    (Invoke-Control command $Command).chat
}

function Get-TargetHealth {
    $reply = Invoke-GameCommand 'data get entity @e[type=minecraft:iron_golem,limit=1] Health'
    if (($reply -join ' ') -notmatch '(?:data: )([0-9]+(?:\.[0-9]+)?)f?\s*$') {
        throw "Expected the test target's health: $reply"
    }
    [double]::Parse($Matches[1], [Globalization.CultureInfo]::InvariantCulture)
}

function Set-UpPlasmaRange {
    $null = Invoke-GameCommand 'execute in minecraft:overworld run tp @s 0.5 191 -6.5'
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand 'fill -5 190 -15 5 190 15 minecraft:stone'
    $null = Invoke-GameCommand 'fill -5 191 -15 5 196 15 minecraft:air'
    $null = Invoke-GameCommand 'tp @s 0.5 191 -6.5'
    $null = Invoke-Control select 1
}

function Give-FueledMaTok($Report, [string] $Fluid, [int] $Amount) {
    $staff = $Report.matok
    $components = @{
        $Report.power_cell.components.fluid = @{id = $Fluid; amount = $Amount}
    }
    $vial = @{slot = 0; item = @{id = $staff.vial; count = 1; components = $components}}
    $container = ConvertTo-Json -InputObject @($vial) -Depth 8 -Compress
    $item = '{0}[{1}=1b,minecraft:container={2}]' -f $staff.item, $staff.open_component, $container
    $gave = Invoke-GameCommand "item replace entity @s weapon.mainhand with $item"
    if ($gave -notmatch 'Replaced') {
        throw "Could not equip the test staff: $gave"
    }
}

function Test-MaTok {
    $report = $conversionReport
    $staff = $report.matok
    $initialFuel = 42
    $remainingFuel = $initialFuel - $staff.fuel.regular.depletion
    Set-UpPlasmaRange
    $null = Invoke-GameCommand 'summon minecraft:iron_golem 0.5 191 0.5 {NoAI:1b}'
    Give-FueledMaTok $report $staff.fuel.regular.fluid $initialFuel
    $null = Invoke-GameCommand 'gamemode survival'
    $null = Invoke-Control look-at 0.5 192.3 0.5
    $null = Invoke-Control wait 10
    $before = Get-TargetHealth
    $null = Invoke-Control mouse right click
    $null = Invoke-Control wait 20
    $after = Get-TargetHealth
    if ($before - $after -ne $staff.projectile.damage) {
        $inventory = Invoke-GameCommand 'data get entity @s Inventory'
        throw "Expected $($staff.projectile.damage) plasma damage, observed $($before - $after). Inventory: $inventory"
    }
    $inventory = Invoke-GameCommand 'data get entity @s Inventory'
    if ($inventory -notmatch "amount: $remainingFuel[,}]") {
        throw "Expected $remainingFuel units in the vial after one shot: $inventory"
    }
    Write-Host "Passed: the Ma'Tok hit for $($before - $after) damage and left $remainingFuel units of fuel."

    $null = Invoke-GameCommand 'kill @e[type=minecraft:iron_golem,limit=1]'
    $null = Invoke-GameCommand 'setblock 0 192 0 minecraft:oak_planks'
    $null = Invoke-Control wait ($staff.cooldown.shoot + 5)
    $null = Invoke-Control mouse right click
    $null = Invoke-Control wait 8
    $fire = (Invoke-Control block 0 192 -1).state
    if ($fire -notmatch '^minecraft:fire(?:\[|$)') {
        throw "Expected the Ma'Tok to ignite the air beside oak planks, found $fire."
    }
    Write-Host "Passed: the Ma'Tok ignited the air on the hit face of a flammable block."
}

function Test-HeavyMaTok {
    $report = $conversionReport
    $staff = $report.matok
    Set-UpPlasmaRange
    $null = Invoke-GameCommand 'gamemode survival'
    $null = Invoke-Control look-at 0.5 192.5 -0.5
    $cases = @(
        @{name = 'regular'; grief = 'true'; fuel = $staff.fuel.regular; initial = 42; destroys = $false}
        @{name = 'heavy with mob griefing disabled'; grief = 'false'; fuel = $staff.fuel.heavy; initial = 42; destroys = $false}
        @{name = 'last heavy charge'; grief = 'true'; fuel = $staff.fuel.heavy; initial = $staff.fuel.heavy.depletion; destroys = $false}
        @{name = 'heavy'; grief = 'true'; fuel = $staff.fuel.heavy; initial = 42; destroys = $true}
    )
    foreach ($case in $cases) {
        $rule = Invoke-GameCommand "gamerule minecraft:mob_griefing $($case.grief)"
        if ($rule -notmatch $case.grief) {
            throw "Could not set the explosion's mob_griefing rule: $rule"
        }
        $null = Invoke-GameCommand 'setblock 0 192 -1 minecraft:snow_block'
        Give-FueledMaTok $report $case.fuel.fluid $case.initial
        $null = Invoke-Control wait ($staff.cooldown.shoot + 5)
        $null = Invoke-Control mouse right click
        $null = Invoke-Control wait 8
        $block = (Invoke-Control block 0 192 -1).state
        $expected = if ($case.destroys) { 'minecraft:air' } else { 'minecraft:snow_block' }
        if ($block -ne $expected) {
            throw "Ma'Tok blast ($($case.name)) should leave $expected, found $block."
        }
        $inventory = Invoke-GameCommand 'data get entity @s Inventory'
        $remaining = $case.initial - $case.fuel.depletion
        $observedFuel = if ($inventory -match 'amount: (\d+)[,}]') { [int] $Matches[1] } else { 0 }
        if ($observedFuel -ne $remaining) {
            throw "Expected $remaining mB in the vial after the $($case.name) shot: $inventory"
        }
        Write-Host "Passed: $($case.name) plasma left $block and consumed $($case.fuel.depletion) mB."
    }
}

function Test-PlasmaRender {
    Test-MaTok
    $log = Get-Content -LiteralPath (Join-Path $testRoot 'gameplay.log') -Raw
    if ($log -notmatch 'submitted original plasma geometry') {
        throw 'The Horizon renderer did not submit any geometry for the original Java plasma model.'
    }
    Write-Host 'Passed: the Horizon renderer submitted the original plasma geometry.'
}

function Test-GeneratedGate([string] $Dimension, [int[]] $Chunk, [switch] $PassThru) {
    $x, $z = $Chunk | ForEach-Object { 16 * $_ + 8 }
    $travel = Invoke-GameCommand "execute in $Dimension run tp @s $x 220 $z"
    $null = Invoke-Control wait-ready 120
    if ((Invoke-Control state).dimension -ne $Dimension) {
        throw "Could not enter $($Dimension): $travel"
    }
    $deadline = (Get-Date).AddSeconds(60)
    do {
        $found = @(Invoke-GameCommand "sgjourney stargateNetwork getAllStargates $Dimension" |
            Where-Object { $_ -match '^-[0-9-]+-\s+at -?\d+, -?\d+, -?\d+\s+\[idle\]$' })
        if ($found.Count -eq 1) {
            $position = [regex]::Match($found[0], 'at (-?\d+), (-?\d+), (-?\d+)').Groups
            $data = Invoke-GameCommand "data get block $($position[1]) $($position[2]) $($position[3])"
            if ($data -notmatch 'sgjourney:generated_gate' -or $data -notmatch 'primary:\s*1b') {
                throw "The generated gate did not retain its Java structure metadata: $data"
            }
            Write-Host "Passed: $Dimension naturally generated and registered $($found[0])."
            if ($PassThru) {
                1..3 | ForEach-Object { [int] $position[$_].Value }
            }
            return
        }
        $null = Invoke-Control wait 20
    } until ((Get-Date) -ge $deadline)
    throw "No assembled gate registered near chunk $($Chunk -join ',') in $Dimension."
}

function Test-OasisLake {
    $null = Invoke-GameCommand 'execute in sgjourney:abydos run tp @s 0.5 201 0.5'
    $null = Invoke-Control wait-ready 120
    if ((Invoke-Control state).dimension -ne 'sgjourney:abydos') { throw 'Could not enter Abydos.' }
    $null = Invoke-GameCommand 'fill -10 176 -10 20 195 20 minecraft:stone'
    # The pinned command parser resolves named features against the vanilla registry.
    # Use its inline holder form with the exact feature from the installed data pack.
    $pack = Join-Path $version 'horizon-native-mods/stargatejourney_dev/assets/sgjourney/datapacks/worldgen/data/sgjourney/worldgen'
    $lake = Get-Content -Raw -LiteralPath (Join-Path $pack 'feature/lake_water.json') | ConvertFrom-Json | ConvertTo-Json -Depth 16 -Compress
    $placed = (Invoke-GameCommand "place feature $lake 0 188 0") -join ' '
    $warnings = Select-String -LiteralPath (Join-Path $testRoot 'logs/latest.log') -Pattern 'WARN.*sgjourney:lake_water_surface'
    if ($warnings) { throw "The registered placed feature could not compile: $warnings" }
    if ($placed -notmatch '(?i)placed.*feature') {
        # The live command on this SDK cannot query biome freezing at the end
        # of lake placement. Verify the resulting water and barrier below.
        $liveQuery = Select-String -LiteralPath (Join-Path $testRoot 'gameplay.log') -SimpleMatch 'placing an inline feature failed: placement world query is unavailable'
        if (!$liveQuery) { throw "Could not generate the oasis lake: $placed" }
    }
    foreach ($block in 'water', 'sand') {
        $changed = (Invoke-GameCommand "fill -10 176 -10 20 195 20 minecraft:glass replace minecraft:$block") -join ' '
        if ($changed -notmatch '(?i)filled\s+[1-9][\d,]*\s+block') {
            throw "The generated oasis lake contained no $block in the fixture: $changed"
        }
    }
    Write-Host 'Passed: the original Abydos oasis lake generated source water and a sand barrier.'
}

function Test-SurvivalGatePlacement {
    $null = Invoke-GameCommand 'execute in minecraft:overworld run tp @s 48.5 191 -2.5'
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand 'fill 44 190 -4 52 190 4 minecraft:stone'
    $null = Invoke-GameCommand 'fill 44 191 -4 52 198 4 minecraft:air'
    $null = Invoke-GameCommand 'tp @s 48.5 191 -2.5'
    $null = Invoke-GameCommand 'clear @s'
    $null = Invoke-GameCommand 'gamemode survival'
    try {
        $null = Invoke-Control select 1
        $null = Invoke-GameCommand 'give @s sgjourney:milky_way_stargate 1'
        $inventory = (Invoke-GameCommand 'data get entity @s Inventory') -join ' '
        if ($inventory -notmatch 'sgjourney:milky_way_stargate') { throw 'Gate item was not given.' }
        $null = Invoke-GameCommand 'setblock 48 197 0 minecraft:stone'
        $null = Invoke-GameCommand 'setblock 49 190 0 minecraft:dirt'
        $null = Invoke-GameCommand 'setblock 49 191 0 minecraft:short_grass'
        foreach ($blocked in @($true, $false)) {
            if (!$blocked) { $null = Invoke-GameCommand 'setblock 48 197 0 minecraft:air' }
            $null = Invoke-Control look-at 48.5 190.99 0.5
            $null = Invoke-Control mouse right click
            $null = Invoke-Control wait 15
            $base = (Invoke-Control block 48 191 0).state
            $top = (Invoke-Control block 48 197 0).state
            $inventory = (Invoke-GameCommand 'data get entity @s Inventory') -join ' '
            if ($blocked) {
                if ($base -ne 'minecraft:air' -or $top -ne 'minecraft:stone' -or $inventory -notmatch 'sgjourney:milky_way_stargate') {
                    throw "Obstructed placement changed the world or lost the gate item: $base / $top / $inventory"
                }
            } elseif ($base -notmatch '^sgjourney:milky_way_stargate\[.*assembled=true' -or $top -notmatch '^sgjourney:milky_way_ring\[' -or $inventory -match 'sgjourney:milky_way_stargate') {
                throw "Clear Survival placement failed to exchange the held item for the gate: $base / $top / $inventory"
            }
        }
        Write-Host 'Passed: Survival keeps the gate when blocked and places its base and crown with one right-click when clear.'
    } finally {
        $null = Invoke-GameCommand 'gamemode creative'
    }
}

function Test-RingTravel([switch] $Network) {
    $null = Invoke-GameCommand 'execute in minecraft:overworld run tp @s 0.5 191 0.5'
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand 'fill -4 189 -4 16 189 4 minecraft:stone'
    $null = Invoke-GameCommand 'fill -4 190 -4 16 199 4 minecraft:air'
    $null = Invoke-GameCommand 'fill -3 190 -3 15 190 3 minecraft:stone'
    $report = $conversionReport
    foreach ($device in @(
        @{id='sgjourney:ancient_transport_rings'; pos=@(12,190,0)}
        @{id='sgjourney:goauld_transport_rings'; pos=@(0,190,0)}
        @{id='sgjourney:goauld_ring_panel'; pos=@(0,192,2)}
    )) {
        $entry = @($report.ring_creative_variants | Where-Object item -eq $device.id)
        if ($entry.Count -ne 1) { throw "Missing original creative loadout for $($device.id)." }
        $x,$y,$z = $device.pos
        $null = Invoke-GameCommand "setblock $x $y $z minecraft:air"
        if ($y -eq 192) { $null = Invoke-GameCommand 'setblock 0 192 3 minecraft:stone' }
        $null = Invoke-GameCommand "tp @s $($x+0.5) 191 $($z-2.5)"
        $stack = "$($device.id)[minecraft:block_entity_data=$($entry[0].block_entity_data)]"
        $gave = Invoke-GameCommand "item replace entity @s weapon.mainhand with $stack"
        if ($gave -notmatch 'Replaced') { throw "Failed to equip $($device.id): $gave" }
        $null = Invoke-Control place $x $y $z
        $data = (Invoke-GameCommand "data get block $x $y $z") -join ' '
        if ($data -notmatch 'sgjourney:naquadah_power_cell' -or $data -notmatch 'energy: [1-9][0-9]*L') {
            throw "Placement lost the configured $($device.id) loadout: $data"
        }
    }
    $null = Invoke-GameCommand 'clear @s'
    $null = Invoke-GameCommand 'tp @s 0.5 191 0.5'
    if ($Network) {
        # A nearer ring on another network must not occupy the crystal page's first button.
        $null = Invoke-GameCommand 'setblock 6 190 0 sgjourney:goauld_transport_rings[facing=up]'
        $null = Invoke-GameCommand 'data merge block 6 190 0 {networks:[I;41],energy:200000L}'
        $null = Invoke-GameCommand 'data merge block 12 190 0 {networks:[I;42]}'
        $gave = Invoke-GameCommand 'item replace entity @s hotbar.0 with sgjourney:communication_crystal[sgjourney:frequency=42]'
        if (($gave | Select-Object -Last 1) -notmatch 'Replaced') { throw "Could not prepare a frequency-42 crystal: $gave" }
        $null = Invoke-Control select 9
    }
    $null = Invoke-GameCommand 'summon minecraft:armor_stand 12.5 191 0.5 {Tags:["ring_probe"]}'
    try {
        $null = Invoke-Control wait 30
        $null = Invoke-Control look-at 0.5 192.5 2.9
        $null = Invoke-Control mouse right click
        $null = Invoke-Control wait-for screen container --timeout 10
        $slot = @((Invoke-Control ui).widgets | Where-Object id -eq 'slot-9')
        if ($slot.Count -ne 1) { throw 'Ring panel did not open its inventory.' }
        # First Java button center relative to the first player inventory slot.
        $panel = $report.transport_ring_renderers.panel
        $bx, $by, $bw, $bh = $panel.button_rects[0]
        $left = $slot[0].bounds[0] - $panel.inventory_origin[0]
        $top = $slot[0].bounds[1] - $panel.inventory_origin[1]
        if ($Network) {
            Move-MenuStack 0 300
            $null = Invoke-Control wait 10
            $click = {
                param([int] $Index)
                $x0, $y0, $width, $height = $panel.button_rects[$Index]
                $null = Invoke-Control click-at ($left + $x0 + $width / 2) ($top + $y0 + $height / 2)
                $null = Invoke-Control wait 8
                if (!((Invoke-Control ui).widgets | Where-Object id -eq 'slot-9')) {
                    throw "Navigation button $Index closed the ring menu."
                }
            }
            & $click 0
            $null = Invoke-Control screenshot (Join-Path $testRoot 'ring-network.png')
            & $click $panel.network_page.return_slot
            & $click 0
            $bx, $by, $bw, $bh = $panel.button_rects[$panel.network_page.slots[0]]
        }
        $null = Invoke-Control screenshot (Join-Path $testRoot 'ring-panel.png')
        $null = Invoke-Control click-at ($left + $bx + $bw / 2) ($top + $by + $bh / 2)
        $null = Invoke-Control wait 4
        foreach ($x in 0, 12) {
            $block = (Invoke-Control block $x 190 0).state
            if ($block -notmatch 'activated=true') { throw "Ring at $x did not activate after panel use: $block" }
        }
        $null = Invoke-Control wait 140
        $x, $y, $z = (Invoke-Control state).player.position
        if ([math]::Abs($x - 12.5) -gt 0.5 -or [math]::Abs($y - 191) -gt 1 -or [math]::Abs($z - 0.5) -gt 0.5) {
            throw "Ring passenger did not arrive on the second platform: $x $y $z"
        }
        foreach ($x in 0, 12) {
            $block = (Invoke-Control block $x 190 0).state
            if ($block -notmatch 'activated=false') { throw "Ring at $x stayed active after transport: $block" }
        }
        $returned = (Invoke-GameCommand 'execute if entity @e[tag=ring_probe,x=0.5,y=191,z=0.5,distance=..1] run say ring-passenger-returned') -join ' '
        if ($returned -notmatch 'ring-passenger-returned') { throw 'The reverse passenger did not arrive at the sending rings.' }
        Write-Host 'Passed: using the Goauld panel activated both platforms, transported the player and reset both endpoints.'
    } finally {
        if ($Network) { $null = Invoke-GameCommand 'execute in minecraft:overworld run setblock 6 190 0 minecraft:stone' }
        # This stand arrives in the plasma firing lane during the combined run.
        $null = Invoke-GameCommand 'execute in minecraft:overworld run kill @e[type=minecraft:armor_stand,tag=ring_probe]'
    }
}

function Test-RingFrequencies {
    $report = $conversionReport
    $panel = $report.transport_ring_renderers.panel
    $null = Invoke-GameCommand 'gamemode creative'
    $null = Invoke-GameCommand 'effect give @s minecraft:slow_falling 60 0 true'
    $null = Invoke-GameCommand 'execute in minecraft:overworld run tp @s 80.5 191 0.5'
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand 'fill 77 189 -3 95 198 4 minecraft:air'
    $null = Invoke-GameCommand 'fill 77 190 -3 95 190 4 minecraft:stone'
    foreach ($x in 80,86,92) {
        $null = Invoke-GameCommand "setblock $x 190 0 sgjourney:goauld_transport_rings[facing=up]"
        $null = Invoke-GameCommand "data merge block $x 190 0 {energy:200000L}"
    }
    $null = Invoke-GameCommand 'data merge block 86 190 0 {networks:[I;99]}'
    $null = Invoke-GameCommand 'data merge block 92 190 0 {restrict_network:1b}'
    foreach ($x in 80,92) {
        $null = Invoke-GameCommand "setblock $x 192 3 minecraft:stone"
        $null = Invoke-GameCommand "setblock $x 192 2 sgjourney:goauld_ring_panel[facing=north]"
        $null = Invoke-GameCommand "data merge block $x 192 2 {energy:200000L}"
    }
    $null = Invoke-GameCommand 'clear @s'
    $null = Invoke-GameCommand 'gamemode survival'
    $open = {
        param([int]$x)
        $null = Invoke-GameCommand "tp @s $($x+0.5) 191 0.5"
        $null = Invoke-Control select 9
        $null = Invoke-Control look-at ($x+0.5) 192.5 2.9
        $null = Invoke-Control mouse right click
        $null = Invoke-Control wait-for screen container --timeout 10
    }
    $click = {
        param([int]$i, [bool]$stayOpen)
        $slot = (Invoke-Control ui).widgets | Where-Object id -eq 'slot-9'
        if (!$slot) { throw "Missing panel before frequency button $i." }
        $x,$y,$w,$h = $panel.button_rects[$i]
        $null = Invoke-Control click-at ($slot.bounds[0]-$panel.inventory_origin[0]+$x+$w/2) ($slot.bounds[1]-$panel.inventory_origin[1]+$y+$h/2)
        $null = Invoke-Control wait 8
        if ($stayOpen -and !((Invoke-Control ui).widgets | Where-Object id -eq 'slot-9')) {
            throw "Frequency navigation or disabled button $i unexpectedly closed the menu."
        }
    }
    try {
        # A physically inserted destination controller crystal supplies the ring's
        # only frequency. Network zero is a present component, unlike an empty crystal.
        $given = Invoke-GameCommand 'item replace entity @s hotbar.0 with sgjourney:communication_crystal[sgjourney:frequency=0]'
        if (($given | Select-Object -Last 1) -notmatch 'Replaced') { throw "Cannot create destination communication crystal: $given" }
        & $open 92
        Move-MenuStack 0 300
        $null = Invoke-Control wait 8
        $null = Invoke-Control close
        foreach ($slot in 0..2) {
            $component = @('[sgjourney:frequency=42]','','[sgjourney:frequency=0]')[$slot]
            $given = Invoke-GameCommand "item replace entity @s hotbar.$slot with sgjourney:communication_crystal$component"
            if (($given | Select-Object -Last 1) -notmatch 'Replaced') { throw "Cannot create source communication crystal for slot ${slot}: $given" }
        }
        & $open 80
        foreach ($slot in 0..2) { Move-MenuStack $slot (300+$slot) }
        $null = Invoke-Control wait 10
        & $click 1 $true  # Unconfigured crystal has no network page.
        & $click 0 $true  # Configured network 42 exists but has no destination.
        & $click $panel.network_page.slots[0] $true
        foreach ($x in 80,86,92) {
            if ((Invoke-Control block $x 190 0).state -match 'activated=true') { throw "Unmatched frequency activated ring $x." }
        }
        & $click $panel.network_page.return_slot $true
        & $click 2 $true  # A configured zero frequency has a destination.
        & $click $panel.network_page.slots[0] $false
        foreach ($x in 80,92) {
            if ((Invoke-Control block $x 190 0).state -notmatch 'activated=true') { throw "Matched frequency did not activate ring $x." }
        }
        if ((Invoke-Control block 86 190 0).state -match 'activated=true') { throw 'A nearer ring on a different frequency activated.' }
        $null = Invoke-Control wait 140
        $actual = (Invoke-Control state).player.position
        if ([math]::Abs($actual[0]-92.5) -gt 0.5 -or [math]::Abs($actual[1]-191) -gt 1 -or [math]::Abs($actual[2]-0.5) -gt 0.5) {
            throw "Physical restricted-network trip ended at $actual, expected 92.5 191 0.5."
        }
        Write-Host 'Passed: unset crystal and unmatched frequency kept the panel open; zero-frequency crystals in the two panels allowed travel past a nearer ring on another network.'
    } finally {
        if ((Invoke-Control ui).widgets | Where-Object id -eq 'slot-9') { $null = Invoke-Control close }
        $null = Invoke-GameCommand 'gamemode creative'
        $null = Invoke-GameCommand 'fill 77 190 -3 95 198 4 minecraft:air'
    }
}

function Test-RimaPedestal {
    $x, $y, $z = Test-GeneratedGate 'sgjourney:rima' @(25, 57) -PassThru
    $directions = @('north', 'east', 'south', 'west')
    $base = (Invoke-Control block $x $y $z).state
    if ($base -notmatch 'facing=(north|east|south|west)') { throw "Invalid generated Rima gate: $base" }
    $turns = $directions.IndexOf($Matches[1])
    $panelFacing = $directions[($turns + 1) % 4]
    $probes = @(
        @{dx=4; dy=0; dz=-11; block='sgjourney:milky_way_dhd'; facing=$directions[$turns]; nbt=@('sgjourney:generated_dhd')}
        @{dx=0; dy=-2; dz=-12; block='sgjourney:goauld_transport_rings'; facing='up'; nbt=@('transporter.sgjourney.stargate_pedestal')}
        @{dx=-3; dy=1; dz=-12; block='sgjourney:goauld_ring_panel'; facing=$panelFacing; nbt=@('energy:\s*200000[Ll]', 'sgjourney:naquadah_power_cell', 'sgjourney:liquid_naquadah')}
    )
    foreach ($probe in $probes) {
        $dx, $dz = $probe.dx, $probe.dz
        for ($i = 0; $i -lt $turns; $i++) { $dx, $dz = (-$dz), $dx }
        $px, $py, $pz = ($x + $dx), ($y + $probe.dy), ($z + $dz)
        $placed = (Invoke-Control block $px $py $pz).state
        if (!$placed.StartsWith($probe.block + '[') -or $placed -notmatch "facing=$($probe.facing)") {
            throw "Expected $($probe.block) facing $($probe.facing) at $px,$py,$pz, found $placed"
        }
        $saved = (Invoke-GameCommand "data get block $px $py $pz") -join ' '
        foreach ($pattern in $probe.nbt) {
            if ($saved -notmatch $pattern) { throw "Missing Rima template data $pattern at $px,$py,$pz in $saved" }
        }
    }
    Write-Host 'Passed: Rima generated its gate, linked DHD, transport rings and oriented panel with its original energy cell.'
}

function Test-AbydosPyramid {
    $x, $y, $z = Test-GeneratedGate 'sgjourney:abydos' @(-27, -32) -PassThru
    $base = (Invoke-Control block $x $y $z).state
    if ($x -ne -420 -or $z -ne -527 -or $base -notmatch 'facing=west') {
        throw "Abydos pyramid's base has unexpected coordinates or orientation: $x,$y,$z $base."
    }
    $dhd = Invoke-GameCommand "data get block -428 $($y - 1) -527"
    if ($dhd -notmatch 'sgjourney:generated_dhd') {
        throw "The original Abydos DHD did not generate beside the gate: $dhd"
    }
    $probes = @(
        @{part = 'transport rings'; pos = @(-431, ($y + 8), -527); state = '^sgjourney:goauld_transport_rings\['}
        @{part = 'fire pit'; pos = @(-429, $y, -524); state = '^sgjourney:fire_pit\[lit=false\]$'}
        @{part = 'front'; pos = @(-440, ($y + 5), -527); state = '^sgjourney:sandstone_with_lapis\[axis=y\]$'}
        @{part = 'entrance'; pos = @(-494, ($y - 6), -527); state = '^minecraft:smooth_sandstone_slab\[.*type=bottom'}
        @{part = 'cap'; pos = @(-417, ($y + 40), -527); state = '^minecraft:smooth_sandstone_slab\[.*type=bottom'}
        @{part = 'corner'; pos = @(-433, ($y + 24), -511); state = '^minecraft:smooth_sandstone_stairs\['}
    )
    foreach ($probe in $probes) {
        $px, $py, $pz = $probe.pos
        $state = (Invoke-Control block $px $py $pz).state
        if ($state -notmatch $probe.state) {
            throw "Abydos pyramid's $($probe.part) has an unexpected block at ${px},${py},${pz}: $state"
        }
    }
    Write-Host "Passed: the Abydos gate, DHD, rings, fire pit, front, entrance, cap and corner match their source positions."
    $view = "tp @s $($x - 58) $($y + 58) $($z + 52)"
    $null = Invoke-GameCommand $view
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand $view
    $null = Invoke-Control look-at ($x - 10) ($y + 19) $z
    $null = Invoke-Control key f1 tap
    try {
        $null = Invoke-Control screenshot (Join-Path $testRoot 'abydos-pyramid.png')
    } finally {
        $null = Invoke-Control key f1 tap
    }
}

function Set-UpMachine([string] $Block, [int] $X) {
    $null = Invoke-GameCommand 'clear @s'
    $null = Invoke-GameCommand "execute in minecraft:overworld run tp @s $($X + 0.5) 191 -3.5"
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand "fill $($X - 2) 190 -5 $($X + 2) 190 2 minecraft:stone"
    $null = Invoke-GameCommand "setblock $X 191 0 $Block"
    $null = Invoke-GameCommand "tp @s $($X + 0.5) 191 -2.5 0 0"
}

function Test-RingPanelPower {
    $null = Invoke-GameCommand 'gamemode creative'
    $null = Invoke-GameCommand 'effect give @s minecraft:slow_falling 60 0 true'
    $null = Invoke-GameCommand 'execute in minecraft:overworld run tp @s 40.5 191 0.5'
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand 'gamemode creative'
    $null = Invoke-GameCommand 'clear @s'
    $null = Invoke-GameCommand 'fill 37 189 -3 44 198 4 minecraft:air'
    $null = Invoke-GameCommand 'fill 37 190 -3 44 190 4 minecraft:stone'
    $null = Invoke-GameCommand 'setblock 40 190 0 sgjourney:goauld_transport_rings[facing=up]'
    $null = Invoke-GameCommand 'setblock 40 192 3 minecraft:stone'
    $null = Invoke-GameCommand 'setblock 40 192 2 sgjourney:goauld_ring_panel[facing=north]'
    $null = Invoke-GameCommand 'data merge block 40 190 0 {energy:0L}'
    $null = Invoke-GameCommand 'data merge block 40 192 2 {energy:0L}'
    $null = Invoke-GameCommand 'item replace entity @s hotbar.0 with sgjourney:energy_crystal'
    $null = Invoke-GameCommand 'item replace entity @s hotbar.1 with sgjourney:transfer_crystal'
    $null = Invoke-GameCommand 'item replace entity @s hotbar.2 with sgjourney:naquadah_power_cell[sgjourney:energy=5000L]'
    $null = Invoke-GameCommand 'tp @s 40.5 191 0.5'
    $null = Invoke-GameCommand 'gamemode survival'
    $open = {
        $null = Invoke-Control select 9
        $null = Invoke-Control look-at 40.5 192.5 2.9
        $null = Invoke-Control mouse right click
        $null = Invoke-Control wait-for screen container --timeout 10
    }
    try {
        & $open
        try {
            Move-MenuStack 2 306
            $null = Invoke-Control wait 12
            $energy = (Invoke-GameCommand 'data get block 40 192 2 energy') -join ' '
            if ($energy -notmatch 'data:\s*5000L\b') { throw "Panel did not extract the cell buffer: $energy" }
            Move-MenuStack 306 2
        } finally { $null = Invoke-Control close }
        $count = ((Invoke-GameCommand 'data get entity @s Inventory') -join ' ')
        if ([regex]::Matches($count, 'sgjourney:naquadah_power_cell').Count -ne 1) {
            throw "Panel charging lost or duplicated the removable cell: $count"
        }
        $null = Invoke-GameCommand 'data merge block 40 192 2 {energy:200000L}'
        & $open
        try {
            Move-MenuStack 0 300
            $null = Invoke-Control wait 12
            $initial = (Invoke-GameCommand 'data get block 40 190 0 energy') -join ' '
            if ($initial -notmatch 'data:\s*0L\b') { throw "An energy crystal alone powered the rings: $initial" }
            Move-MenuStack 1 301
            $null = Invoke-Control wait 45
            $null = Invoke-Control key f3 down
            $null = Invoke-Control key d tap
            $null = Invoke-Control key f3 up
            $null = Invoke-Control wait 5
            $null = Invoke-Control screenshot (Join-Path $testRoot 'ring-panel-live.png')
            $live = Invoke-Control ui
            $live | ConvertTo-Json -Depth 10 | Set-Content (Join-Path $testRoot 'ring-panel-ui.json')
            foreach ($pair in @(@('slot-300','energy_crystal'), @('slot-301','transfer_crystal'), @('slot-2','naquadah_power_cell'))) {
                $actual = @($live.widgets | Where-Object { $_.stack.item -eq "sgjourney:$($pair[1])" })
                if ($actual.Count -ne 1 -or $actual[0].id -ne $pair[0]) {
                    throw "The live panel must show $($pair[1]) only in $($pair[0]); visible at $($actual.id -join ', ')."
                }
            }
            $report = $conversionReport
            $panel = $report.transport_ring_renderers.panel
            $layout = Get-Content (Join-Path $installedMod 'src/ring_panel_generated.rs') -Raw
            if ($layout -notmatch 'const GAUGE: \[f32; 6\] = \[([0-9., ]+)\]') { throw 'Missing generated panel gauge geometry.' }
            $gx,$gy,$gw,$gh = @($Matches[1].Split(',')[0..3] | ForEach-Object { [double]::Parse($_,[cultureinfo]::InvariantCulture) })
            $anchor = $live.widgets | Where-Object id -eq 'slot-9'
            Add-Type -AssemblyName System.Drawing
            $bitmap = [Drawing.Bitmap]::new((Join-Path $testRoot 'ring-panel-live.png'))
            try {
                $scale = [math]::Round($bitmap.Width / $live.gui_size[0])
                $px = [int](($anchor.bounds[0] - $panel.inventory_origin[0] + $gx + $gw / 2) * $scale)
                $py = [int](($anchor.bounds[1] - $panel.inventory_origin[1] + $gy) * $scale)
                $height = [int]($gh * $scale)
                $filled = 0
                for ($dy=0; $dy -lt $height; $dy++) {
                    $color = $bitmap.GetPixel($px, $py + $dy)
                    if ($color.R -gt 100 -and $color.G -lt 20 -and $color.B -lt 20) { $filled++ }
                }
                if ([math]::Abs($filled - $height * 0.75) -gt 2 * $scale) {
                    throw "The live panel gauge rendered $filled/$height filled pixels; expected 75%."
                }
            } finally { $bitmap.Dispose() }
            $dest = (Invoke-GameCommand 'data get block 40 190 0 energy') -join ' '
            $source = (Invoke-GameCommand 'data get block 40 192 2 energy') -join ' '
            if ($dest -notmatch 'data:\s*50000L\b' -or $source -notmatch 'data:\s*150000L\b') {
                throw "Unexpected energy balance after the Java 50000 FE target. Panel: $source. Rings: $dest"
            }
            $null = Invoke-Control close
            & $open
            $null = Invoke-Control wait 8
            $null = Invoke-Control screenshot (Join-Path $testRoot 'ring-panel-reopened.png')
            Move-MenuStack 300 0
            Move-MenuStack 301 1
        } finally { $null = Invoke-Control close }
        $items = (Invoke-GameCommand 'data get entity @s Inventory') -join ' '
        foreach ($id in 'energy_crystal','transfer_crystal') {
            if ([regex]::Matches($items,"sgjourney:$id").Count -ne 1) { throw "Panel lost or duplicated $id. $items" }
        }
        Write-Host 'Passed: the panel accepted and returned its cell and both crystals in Survival. It drew 5000 FE from the cell and delivered exactly 50000 FE to its linked rings.'
    } finally { $null = Invoke-GameCommand 'gamemode creative' }
}

function Test-FirePit {
    Set-UpMachine 'sgjourney:fire_pit' 0
    $null = Invoke-GameCommand 'gamemode survival'
    try {
        foreach ($tool in 'fire_charge', 'flint_and_steel') {
            $null = Invoke-GameCommand "item replace entity @s hotbar.0 with minecraft:$tool"
            $null = Invoke-Control select 1
            $null = Invoke-Control look-at 0.5 191.05 0.5
            $null = Invoke-Control mouse right click
            $null = Invoke-Control wait 4
            if ((Invoke-Control block 0 191 0).state -ne 'sgjourney:fire_pit[lit=true]') {
                throw "The fire pit did not ignite with $tool."
            }
            $remaining = (Invoke-GameCommand 'data get entity @s Inventory') -join ' '
            if (($tool -eq 'fire_charge' -and $remaining -match 'minecraft:fire_charge') -or
                ($tool -eq 'flint_and_steel' -and $remaining -notmatch 'minecraft:damage"?\s*:\s*1\b')) {
                throw "The fire pit did not charge the original item cost for ${tool}: $remaining"
            }
            $null = Invoke-Control select 9
            $null = Invoke-Control look-at 0.5 191.05 0.5
            $null = Invoke-Control mouse right click
            $null = Invoke-Control wait 4
            if ((Invoke-Control block 0 191 0).state -ne 'sgjourney:fire_pit[lit=false]') {
                throw 'The fire pit did not go out when used with an empty hand.'
            }
        }
        Write-Host 'Passed: both original ignition items lit the fire pit at their Survival cost, and an empty hand extinguished it.'
    } finally {
        $null = Invoke-GameCommand 'gamemode creative'
    }
}

function Test-RingPowerRefusal {
    $null = Invoke-GameCommand 'gamemode creative'
    $null = Invoke-GameCommand 'fill -3 189 -3 15 189 4 minecraft:stone'
    $null = Invoke-GameCommand 'fill -3 190 -3 15 198 4 minecraft:air'
    $null = Invoke-GameCommand 'fill -3 190 -3 15 190 4 minecraft:stone'
    $null = Invoke-GameCommand 'setblock 0 190 0 sgjourney:goauld_transport_rings[facing=up]'
    $null = Invoke-GameCommand 'setblock 12 190 0 sgjourney:ancient_transport_rings[facing=up]'
    $null = Invoke-GameCommand 'setblock 0 192 3 minecraft:stone'
    $null = Invoke-GameCommand 'setblock 0 192 2 sgjourney:goauld_ring_panel[facing=north]'
    foreach ($pos in '0 190 0', '0 192 2') {
        $null = Invoke-GameCommand "data merge block $pos {energy:200000L}"
    }
    $null = Invoke-GameCommand 'tp @s 0.5 191 0.5'
    $null = Invoke-Control select 9
    $null = Invoke-Control wait 20
    $null = Invoke-Control look-at 0.5 192.5 2.9
    $null = Invoke-Control mouse right click
    $null = Invoke-Control wait-for screen container --timeout 10
    $slot = @((Invoke-Control ui).widgets | Where-Object id -eq 'slot-9')
    $report = $conversionReport
    $panel = $report.transport_ring_renderers.panel
    $x,$y,$w,$h = $panel.button_rects[0]
    $null = Invoke-Control click-at ($slot[0].bounds[0] - $panel.inventory_origin[0] + $x + $w/2) ($slot[0].bounds[1] - $panel.inventory_origin[1] + $y + $h/2)
    $null = Invoke-Control wait 10
    $messages = ((Invoke-Control messages 10).chat -join ' ')
    if ($messages -notmatch 'Not enough power in target') { throw "Expected refusal from the unfueled target: $messages" }
    $source = (Invoke-GameCommand 'data get block 0 190 0 energy') -join ' '
    if ($source -notmatch 'data:\s*200000L' -or (Invoke-Control block 0 190 0).state -notmatch 'activated=false') {
        throw "A refused transport debited or activated the sending rings: $source"
    }
    Write-Host 'Passed: an unfueled destination refused transport and kept the charged source unchanged.'
}

function Test-RingPower {
    try {
        foreach ($kind in 'ancient_transport_rings','goauld_transport_rings') {
            $null = Invoke-GameCommand 'gamemode creative'
            # The passenger from Test-RingTravel exits at x=0. Exercise the
            # menus on a separate platform with a clear interaction sightline.
            $null = Invoke-GameCommand 'execute in minecraft:overworld run tp @s 40.5 191 -3.5'
            $null = Invoke-Control wait-ready 120
            $null = Invoke-GameCommand 'fill 38 191 -4 42 194 1 minecraft:air'
            Set-UpMachine "sgjourney:$kind" 40
            $null = Invoke-GameCommand 'gamemode survival'
            Give-MachinePower 0
            Open-Machine 40
            try {
                Move-MenuStack 0 309
                $null = Invoke-Control wait 20
                $read = (Invoke-GameCommand 'data get block 40 191 0 energy') -join ' '
                if ($read -notmatch 'data:\s*([1-9]\d*)L') { throw "$kind failed to charge its energy buffer from a cell in slot 9: $read" }
                $energy = $Matches[1]
                Move-MenuStack 309 0
            } finally {
                $null = Invoke-Control close
            }
            $items = (Invoke-GameCommand 'data get entity @s Inventory') -join ' '
            if ([regex]::Matches($items,'sgjourney:naquadah_power_cell').Count -ne 1) {
                throw "Expected one removable power cell after charging ${kind}: $items"
            }
            if ($items -match 'amount:\s*100\b') { throw "Charging $kind left all 100 mB in the cell: $items" }
            Write-Host "Passed: $kind charged to $energy from its Survival menu and returned the spent cell."
        }
        Test-RingPowerRefusal
    } finally {
        $null = Invoke-GameCommand 'gamemode creative'
    }
}

function Give-MachinePower([int] $HotbarSlot) {
    $cell = 'sgjourney:naquadah_power_cell[minecraft:container=[{slot:0,item:{id:"sgjourney:vial",count:1,components:{"sgjourney:fluid":{id:"sgjourney:liquid_naquadah",amount:100}}}}]]'
    $gave = Invoke-GameCommand "item replace entity @s hotbar.$HotbarSlot with $cell"
    if ($gave -notmatch 'Replaced') {
        throw "Could not equip the test Power Cell: $gave"
    }
}

function Open-Machine([int] $X) {
    $null = Invoke-Control select 9
    $null = Invoke-Control interact $X 191 0 up
    $null = Invoke-Control wait-for screen container --timeout 10
}

function Move-MenuStack([int] $From, [int] $To) {
    $null = Invoke-Control click-slot $From
    $null = Invoke-Control wait 2
    $null = Invoke-Control click-slot $To
    $null = Invoke-Control wait 2
}

function Get-TankPoint([string] $Family, [string] $Tank, [string] $Region) {
    $report = $conversionReport
    $controlRect = @($report.machine_recipes.tank_controls.$Family | Where-Object tank -eq $Tank)
    $anchor = @($report.machine_recipes.tank_control_anchors.$Family)
    $slot = @((Invoke-Control ui).widgets | Where-Object id -eq 'slot-300')
    if ($controlRect.Count -ne 1 -or $slot.Count -ne 1 -or $anchor.Count -ne 2) {
        throw "Missing the original $Family $Tank tank control or the menu position."
    }
    $left = $slot[0].bounds[0] - $anchor[0]
    $top = $slot[0].bounds[1] - $anchor[1]
    $x, $y, $width, $height = $controlRect[0].$Region
    ($left + $x + $width / 2), ($top + $y + $height / 2)
}

function Click-TankDump([string] $Family, [string] $Tank) {
    $x, $y = Get-TankPoint $Family $Tank 'button_rect'
    $null = Invoke-Control click-at $x $y
    $null = Invoke-Control wait 6
}

function Test-LiquidizerTankControls([string] $Block, [string] $Recipe, [string] $InputBucket, [int] $X) {
    $source = Join-Path $PSScriptRoot "../src/main/resources/data/sgjourney/recipe/$Recipe.json"
    $original = Get-Content -LiteralPath $source -Raw | ConvertFrom-Json
    $solid = $original.ingredient.item
    $fluid = [regex]::Escape($original.output_fluid.id)
    Set-UpMachine $Block $X
    $null = Invoke-GameCommand "item replace entity @s hotbar.0 with $solid"
    $null = Invoke-GameCommand "item replace entity @s hotbar.1 with $InputBucket"
    Give-MachinePower 2
    Open-Machine $X
    try {
        Move-MenuStack 0 300
        Move-MenuStack 1 301
        Move-MenuStack 2 305
        $null = Invoke-Control wait ($original.progress + 50)
        if ($Block -eq 'sgjourney:naquadah_liquidizer') {
            $null = Invoke-Control screenshot (Join-Path $testRoot 'liquidizer-tanks.png')
            $tooltipX, $tooltipY = Get-TankPoint 'liquidizers' 'input' 'tooltip_rect'
            $null = Invoke-Control click-at $tooltipX $tooltipY
            $null = Invoke-Control wait 2
            $null = Invoke-Control screenshot (Join-Path $testRoot 'liquidizer-tooltip.png')
        }
        Click-TankDump 'liquidizers' 'output'
    } finally {
        $null = Invoke-Control close
    }

    foreach ($mode in 'output dumped', 'input retained', 'input dumped') {
        $null = Invoke-GameCommand 'item replace entity @s hotbar.8 with sgjourney:vial'
        if ($mode -ne 'output dumped') {
            $null = Invoke-GameCommand "item replace entity @s hotbar.0 with $solid"
        }
        Open-Machine $X
        try {
            Move-MenuStack 8 302
            if ($mode -ne 'output dumped') {
                Move-MenuStack 0 300
                $null = Invoke-Control wait ($original.progress + 50)
            } else {
                $null = Invoke-Control wait 10
            }
            Move-MenuStack 302 8
            if ($mode -eq 'input retained') {
                Click-TankDump 'liquidizers' 'input'
            }
        } finally {
            $null = Invoke-Control close
        }
        $inventory = Invoke-GameCommand 'data get entity @s Inventory'
        if ([bool]($inventory -match "id:\s*`"$fluid`"") -ne ($mode -eq 'input retained')) {
            throw "$Block on step '$mode' returned an unexpected vial: $inventory"
        }
    }
    Write-Host "Passed: $Block dumps each tank independently."
}

function Test-CrystallizerTankControl([string] $Block, [string] $Recipe, [string] $InputBucket, [int] $X) {
    $source = Join-Path $PSScriptRoot "../src/main/resources/data/sgjourney/recipe/$Recipe.json"
    $original = Get-Content -LiteralPath $source -Raw | ConvertFrom-Json
    Set-UpMachine $Block $X
    $ingredients = @($original.crystal_base, $original.primary_ingredient, $original.secondary_ingredient)
    for ($i = 0; $i -lt $ingredients.Count; $i++) {
        $null = Invoke-GameCommand "item replace entity @s hotbar.$i with $($ingredients[$i].ingredient.item) $($ingredients[$i].amount)"
    }
    $null = Invoke-GameCommand "item replace entity @s hotbar.3 with $InputBucket"
    Give-MachinePower 4
    Open-Machine $X
    try {
        Move-MenuStack 0 300
        Move-MenuStack 1 301
        Move-MenuStack 2 302
        Move-MenuStack 3 305
        $null = Invoke-Control wait 10
        Click-TankDump 'crystallizers' 'input'
        Move-MenuStack 4 306
        $null = Invoke-Control wait ($original.progress + 50)
    } finally {
        $null = Invoke-Control close
    }
    $data = Invoke-GameCommand "data get block $X 191 0"
    $result = [regex]::Escape($original.output.id)
    if ($data -match "id:\s*`"$result`"") {
        throw "$Block made a crystal after its tank was emptied: $data"
    }

    $null = Invoke-GameCommand "item replace entity @s hotbar.3 with $InputBucket"
    Open-Machine $X
    try {
        Move-MenuStack 3 305
        $null = Invoke-Control wait ($original.progress + 50)
    } finally {
        $null = Invoke-Control close
    }
    $data = Invoke-GameCommand "data get block $X 191 0"
    if ($data -notmatch "id:\s*`"$result`"") {
        throw "$Block did not produce a crystal after refilling its tank: $data"
    }
    Write-Host "Passed: $Block stops with an emptied tank and resumes when refilled."
}

function Test-TankControls {
    Test-LiquidizerTankControls 'sgjourney:naquadah_liquidizer' 'naquadah_liquidizing/liquid_naquadah_from_raw_naquadah' 'minecraft:lava_bucket' 20
    Test-LiquidizerTankControls 'sgjourney:heavy_naquadah_liquidizer' 'naquadah_heavy_liquidizing/heavy_liquid_naquadah_from_pure_naquadah' 'sgjourney:liquid_naquadah_bucket' 24
    Test-CrystallizerTankControl 'sgjourney:crystallizer' 'crystallizing/energy_crystal' 'sgjourney:liquid_naquadah_bucket' 28
    Test-CrystallizerTankControl 'sgjourney:advanced_crystallizer' 'advanced_crystallizing/advanced_energy_crystal' 'sgjourney:heavy_liquid_naquadah_bucket' 32
}

function Test-Liquidizer([string] $Block, [string] $Recipe, [string] $InputBucket, [int] $X) {
    $source = Join-Path $PSScriptRoot "../src/main/resources/data/sgjourney/recipe/$Recipe.json"
    $original = Get-Content -LiteralPath $source -Raw | ConvertFrom-Json
    $solid = $original.ingredient.item
    $fluid = [regex]::Escape($original.output_fluid.id)
    $amount = $original.output_fluid.amount
    Set-UpMachine $Block $X
    $null = Invoke-GameCommand "item replace entity @s hotbar.0 with $solid"
    $null = Invoke-GameCommand "item replace entity @s hotbar.1 with $InputBucket"
    $null = Invoke-GameCommand 'item replace entity @s hotbar.3 with sgjourney:vial'
    Give-MachinePower 2
    Open-Machine $X
    try {
        $null = Invoke-Control click-slot 0
        $null = Invoke-Control click-slot 300
        $null = Invoke-Control click-slot 1
        $null = Invoke-Control click-slot 301
        $null = Invoke-Control click-slot 2
        $null = Invoke-Control click-slot 305
        $null = Invoke-Control click-slot 3
        $null = Invoke-Control click-slot 302
        $null = Invoke-Control wait ($original.progress + 50)
        $null = Invoke-Control click-slot 302
        $null = Invoke-Control wait 3
        $null = Invoke-Control click-slot 8
        $null = Invoke-Control wait 3
    } finally {
        $null = Invoke-Control close
    }
    $inventory = Invoke-GameCommand 'data get entity @s Inventory'
    if ($inventory -notmatch "id:\s*`"$fluid`"" -or $inventory -notmatch "amount:\s*$amount[,}]") {
        $details = Invoke-GameCommand "data get block $X 191 0"
        throw "$Block did not fill the vial with the original recipe's $amount units. Items: $inventory Block: $details"
    }
    Write-Host "Passed: $Block produced $amount units of $($original.output_fluid.id)."
}

function Test-MachineAutomation {
    $null = Invoke-GameCommand 'gamemode creative'
    foreach ($block in 'naquadah_liquidizer', 'heavy_naquadah_liquidizer', 'crystallizer', 'advanced_crystallizer') {
        # Face east so the crystallizers' two ingredient ports are south and north.
        $crystal = $block.EndsWith('crystallizer')
        Set-UpMachine "sgjourney:$block" 0
        if ($crystal) { $null = Invoke-GameCommand "setblock 0 191 0 sgjourney:${block}[facing=east]" }
        $null = Invoke-GameCommand 'setblock 0 192 0 minecraft:hopper[facing=down]'
        $null = Invoke-GameCommand 'setblock 0 191 1 minecraft:hopper[facing=north]'
        $null = Invoke-GameCommand 'setblock 0 191 -1 minecraft:hopper[facing=south]'
        $null = Invoke-GameCommand 'item replace block 0 192 0 container.0 with minecraft:copper_ingot'
        $null = Invoke-GameCommand 'item replace block 0 191 1 container.0 with minecraft:redstone'
        $null = Invoke-GameCommand 'item replace block 0 191 -1 container.0 with minecraft:lapis_lazuli'
        $null = Invoke-Control wait 40
        $expect = if ($crystal) { @('copper_ingot', 'redstone', 'lapis_lazuli') } else { @('copper_ingot') }
        foreach ($item in $expect) {
            $slot = [array]::IndexOf($expect, $item)
            $reply = (Invoke-GameCommand "execute if items block 0 191 0 container.$slot minecraft:$item run say passed-automation-$slot") -join ' '
            if ($reply -notmatch "passed-automation-$slot") {
                $details = Invoke-GameCommand 'data get block 0 191 0'
                throw "Hopper did not insert $item into ${block} slot ${slot}: $details"
            }
        }
        if (!$crystal) {
            $blocked = (Invoke-GameCommand 'data get block 0 191 1 Items') -join ' '
            if ($blocked -notmatch 'redstone') {
                throw "The liquidizer accepted a solid in its fluid side port. Hopper inventory: $blocked"
            }
            $bucket = if ($block -eq 'naquadah_liquidizer') { 'minecraft:lava_bucket' } else { 'sgjourney:liquid_naquadah_bucket' }
            $null = Invoke-GameCommand "item replace block 0 191 1 container.0 with $bucket"
            $null = Invoke-GameCommand 'setblock 0 190 0 minecraft:hopper[facing=west]'
            $null = Invoke-Control wait 48
            $out = (Invoke-GameCommand 'execute if items block 0 190 0 container.* minecraft:bucket run say passed-fluid-container') -join ' '
            if ($out -notmatch 'passed-fluid-container') {
                $details = Invoke-GameCommand 'data get block 0 190 0'
                throw "$block failed to drain the side bucket and return its empty container to the bottom hopper: $details"
            }
        }
        foreach ($pos in '0 192 0', '0 191 1', '0 191 -1', '0 191 0', '0 190 0') {
            $null = Invoke-GameCommand "setblock $pos minecraft:air"
        }
        $null = Invoke-GameCommand 'kill @e[type=minecraft:item,distance=..12]'
        Write-Host "Passed: hopper access to $block follows its Java side routing."
    }
}

function Test-Liquidizers {
    Test-Liquidizer 'sgjourney:naquadah_liquidizer' 'naquadah_liquidizing/liquid_naquadah_from_raw_naquadah' 'minecraft:lava_bucket' 0
    Test-Liquidizer 'sgjourney:heavy_naquadah_liquidizer' 'naquadah_heavy_liquidizing/heavy_liquid_naquadah_from_pure_naquadah' 'sgjourney:liquid_naquadah_bucket' 4
}

function Test-Crystallizer([string] $Block, [string] $Recipe, [string] $Bucket, [int] $X, [switch] $Advanced) {
    $source = Join-Path $PSScriptRoot "../src/main/resources/data/sgjourney/recipe/$Recipe.json"
    $original = Get-Content -LiteralPath $source -Raw | ConvertFrom-Json
    Set-UpMachine $Block $X
    $ingredients = @($original.crystal_base, $original.primary_ingredient, $original.secondary_ingredient)
    for ($i = 0; $i -lt $ingredients.Count; $i++) {
        $ingredient = $ingredients[$i]
        $item = $ingredient.ingredient.item
        if ($Advanced -and $i -gt 0) {
            $item += '[sgjourney:energy=500L]'
        }
        $null = Invoke-GameCommand "item replace entity @s hotbar.$i with $item $($ingredient.amount)"
    }
    $null = Invoke-GameCommand "item replace entity @s hotbar.3 with $Bucket"
    Give-MachinePower 4
    Open-Machine $X
    try {
        $slots = @(300, 301, 302, 305, 306)
        for ($i = 0; $i -lt $slots.Count; $i++) {
            $null = Invoke-Control click-slot $i
            $null = Invoke-Control click-slot ($slots[$i])
        }
        $null = Invoke-Control wait ($original.progress + 70)
        $null = Invoke-Control click-slot 303
        $null = Invoke-Control wait 3
        $null = Invoke-Control click-slot 8
        $null = Invoke-Control wait 3
    } finally {
        $null = Invoke-Control close
    }
    $inventory = Invoke-GameCommand 'data get entity @s Inventory'
    $result = [regex]::Escape($original.output.id)
    if ($inventory -notmatch "id:\s*`"$result`"" -or ($Advanced -and $inventory -notmatch 'sgjourney:energy"?\s*:\s*1000L')) {
        $details = Invoke-GameCommand "data get block $X 191 0"
        throw "$Block did not produce the original recipe output in the player inventory. Items: $inventory Block: $details"
    }
    Write-Host "Passed: $Block produced $($original.output.id) from the original recipe."
}

function Test-Crystallizers {
    Test-Crystallizer 'sgjourney:crystallizer' 'crystallizing/energy_crystal' 'sgjourney:liquid_naquadah_bucket' 8
    Test-Crystallizer 'sgjourney:advanced_crystallizer' 'advanced_crystallizing/advanced_energy_crystal' 'sgjourney:heavy_liquid_naquadah_bucket' 12 -Advanced
}

function Invoke-Checks([scriptblock[]] $Checks) {
    $failed = 0
    foreach ($check in $Checks) {
        try { & $check } catch { Write-Warning $_; $failed++ }
    }
    if ($failed) { throw "$failed gameplay check(s) failed." }
}

New-Item -ItemType Directory -Path $testRoot | Out-Null
Set-Content -LiteralPath (Join-Path $testRoot 'options.txt') -Encoding ascii -Value @(
    'soundCategory_master:0.0'
    'tutorialStep:none'
)
$oldHome = $env:HORIZON_HOME
$oldPlasmaTrace = $env:SGJ_TRACE_MATOK
$env:HORIZON_HOME = $testRoot
if ($Feature -in 'PlasmaRender', 'Combined') {
    $env:SGJ_TRACE_MATOK = '1'
}
Write-Host "Isolated Horizon test data: $testRoot"
try {
    $launch = Invoke-Control launch --game $game --resources $resources --game-dir $testRoot --world $world --seed $Seed --creative --offscreen --render-distance 5
    $null = Invoke-Control wait-ready 180
    if ((Invoke-Control options-get soundCategory_master).options.soundCategory_master.value -ne 0) {
        throw 'The test profile is not muted.'
    }
    switch ($Feature) {
        'MaTok' { Test-MaTok }
        'HeavyMaTok' { Test-HeavyMaTok }
        'PlasmaRender' { Test-PlasmaRender }
        'GeneratedGate' { Test-GeneratedGate $GateWorld $GateChunk }
        'Abydos' { Test-AbydosPyramid }
        'RingPanelPower' { Test-RingPanelPower }
        'Oasis' { Test-OasisLake }
        'RingNetwork' { Test-RingTravel -Network }
        'RingFrequencies' { Test-RingFrequencies }
        'RingTravel' { Test-RingTravel }
        'SurvivalGatePlacement' { Test-SurvivalGatePlacement }
        'RingPower' { Test-RingPower }
        'RingIdentity' { . (Join-Path $PSScriptRoot 'test-ring-identity.ps1'); Test-RingIdentity }
        'Rima' { Test-RimaPedestal }
        'Liquidizers' { Test-Liquidizers }
        'Crystallizers' { Test-Crystallizers }
        'Machines' { Invoke-Checks @({ Test-Liquidizers }, { Test-Crystallizers }) }
        'FirePit' { Test-FirePit }
        'Automation' { Test-MachineAutomation }
        'Tanks' { Test-TankControls }
        'Combined' {
            Invoke-Checks @(
                { Test-Liquidizers }
                { Test-Crystallizers }
                { Test-GeneratedGate 'sgjourney:chulak' @(25, 57) }
                { Test-GeneratedGate 'sgjourney:unitas' @(25, 57) }
                { Test-RimaPedestal }
                { Test-RingPanelPower }
                { Test-RingTravel }
                { Test-RingTravel -Network }
                { Test-RingFrequencies }
                { Test-RingPower }
                { Test-OasisLake }
                { Test-AbydosPyramid }
                { Test-PlasmaRender }
                { Test-HeavyMaTok }
                { Test-FirePit }
                { Test-TankControls }
                { Test-MachineAutomation }
            )
        }
    }
} finally {
    try { $null = Invoke-Control quit } catch { Write-Verbose $_ }
    $env:HORIZON_HOME = $oldHome
    $env:SGJ_TRACE_MATOK = $oldPlasmaTrace
}
