[CmdletBinding()]
param(
    [switch] $GeneratedAbydos,
    [switch] $ManualLoading,
    [switch] $Extragalactic,
    [ValidatePattern('^[a-z0-9_.-]+:[a-z0-9_./-]+$')]
    [string] $Destination = 'minecraft:the_nether',
    [string] $LauncherHome = $(if ($env:HORIZON_LAUNCHER_HOME) {
        $env:HORIZON_LAUNCHER_HOME
    } else {
        Join-Path $env:APPDATA 'horizon-launcher'
    })
)

$ErrorActionPreference = 'Stop'
$worldName = 'StargateJourney-Gate-Test'
$testRoot = Join-Path ([IO.Path]::GetTempPath()) ('sgj-gates-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
$socket = Join-Path $testRoot 'gate.sock'
$instances = Get-Content -LiteralPath (Join-Path $LauncherHome 'instances.json') -Raw | ConvertFrom-Json
$tag = $instances.instances.'stargatejourney-dev'.version
if ($tag -notmatch '^native-[a-f0-9]+-[a-f0-9]+$') {
    throw 'Build the native stargatejourney-dev instance before running this test.'
}
$version = Join-Path $LauncherHome "versions/$tag"
$manifest = Get-Content -LiteralPath (Join-Path $version 'native-mods.json') -Raw | ConvertFrom-Json
$resources = Join-Path $LauncherHome "versions/$($manifest.base)/.local/horizon-client/26.3"
$control = Join-Path $version 'horizon-ctl.exe'
$game = Join-Path $version 'horizon-client.exe'

if ($GeneratedAbydos) {
    if ($PSBoundParameters.ContainsKey('Destination') -and $Destination -ne 'sgjourney:abydos') {
        throw 'GeneratedAbydos requires the Abydos destination.'
    }
    $Destination = 'sgjourney:abydos'
}

function Invoke-Control {
    $raw = & $control --socket $socket @args
    if ($LASTEXITCODE -ne 0) {
        throw "Horizon control failed ($($args[0])): $raw"
    }
    $result = $raw | ConvertFrom-Json
    if ($result.error -or $result.ok -eq $false) {
        throw "Horizon control failed ($($args[0])): $($result.error)"
    }
    return $result
}

function Invoke-GameCommand([string] $Command) {
    (Invoke-Control command $Command).chat
}

function Assert-Advancement([string] $Name, [bool] $Expected) {
    $marker = 'StargateJourney advancement check passed'
    $result = Invoke-GameCommand "execute if entity @s[advancements={sgjourney:adventure/$Name=true}] run say $marker"
    if ([bool]($result -match $marker) -ne $Expected) {
        throw "Expected advancement $Name completed=$Expected."
    }
}

function Get-GateLine([string] $Dimension, [int] $X, [int] $Y, [int] $Z = 0) {
    $entry = @(Invoke-GameCommand "sgjourney stargateNetwork getAllStargates $Dimension" |
        Where-Object { $_ -match "^-[0-9-]+-\s+at $X, $Y, $Z\s+\[" })
    if ($entry.Count -ne 1) {
        throw "Expected one registered gate at $X, $Y, 0 in $Dimension."
    }
    return $entry[0]
}

function Open-Keypad {
    $null = Invoke-GameCommand 'tp @s 0.5 111 -2.5 0 0'
    $null = Invoke-Control wait 8
    $null = Invoke-Control select 9
    $null = Invoke-Control interact 2 110 -2 up
    $null = Invoke-Control wait-for screen container --timeout 5
}

function Dial-Gate([string] $Address, [string] $TargetDimension, [int] $TargetX, [int] $TargetY, [int] $TargetZ = 0) {
    Open-Keypad
    foreach ($glyph in $Address.Trim('-').Split('-')) {
        $null = Invoke-Control click-slot (300 + [int]$glyph)
    }
    $null = Invoke-Control click-slot 353
    $deadline = (Get-Date).AddSeconds(65)
    do {
        $entry = Get-GateLine $TargetDimension $TargetX $TargetY $TargetZ
        if ($entry.EndsWith('[connected]')) {
            return
        }
        $null = Invoke-Control wait 20
    } until ((Get-Date) -ge $deadline)
    $feedback = (Invoke-Control messages 100).chat | Where-Object { $_ -like 'DHD:*' } | Select-Object -First 4
    throw "The receiving gate did not finish opening: $entry. Recent keypad feedback: $($feedback -join ' / ')"
}

function Cross-Gate([string] $ExpectedDimension, [int] $ExpectedX, [int] $ExpectedY, [int] $ExpectedZ = 0, [string] $Facing = 'north') {
    $null = Invoke-GameCommand 'tp @s 0.5 111 -1.6 0 0'
    $null = Invoke-Control wait 10
    $null = Invoke-Control move forward 1.1
    $state = Invoke-Control state
    $x, $y, $z = $state.player.position
    $dx = $x - $ExpectedX - 0.5
    $dz = $z - $ExpectedZ - 0.5
    $atExit = switch ($Facing) {
        'north' { [math]::Abs($dx) -le 1 -and $dz -lt 0 -and $dz -gt -5 }
        'west' { [math]::Abs($dz) -le 1 -and $dx -lt 0 -and $dx -gt -5 }
    }
    if ($state.dimension -ne $ExpectedDimension -or [math]::Abs($y - $ExpectedY) -gt 1 -or !$atExit) {
        throw "Unexpected wormhole exit in $($state.dimension) at $x, $y, $z."
    }
    Write-Host "Passed: walked through to $ExpectedDimension near $ExpectedX, $ExpectedY, $ExpectedZ."
}

function Place-Gate([int] $X, [int] $Y) {
    $null = Invoke-GameCommand "tp @s $($X + 0.5) $Y -2.5 0 0"
    $null = Invoke-Control place $X $Y 0 --item sgjourney:milky_way_stargate
    $null = Invoke-Control wait 8
    $state = (Invoke-Control block $X $Y 0).state
    if ($state -notmatch 'assembled=true.*facing=north') {
        throw "The Milky Way gate did not assemble facing north at $X, $Y, 0 ($state)."
    }
    $null = Invoke-GameCommand "fill $($X - 1) $Y -4 $($X + 1) $Y -1 minecraft:stone"
}

New-Item -ItemType Directory -Path $testRoot | Out-Null
Set-Content -LiteralPath (Join-Path $testRoot 'options.txt') -Encoding ascii -Value 'soundCategory_master:0.0'
$oldHome = $env:HORIZON_HOME
$env:HORIZON_HOME = $testRoot
Write-Host "Isolated Horizon test data: $testRoot"
try {
    $launch = Invoke-Control launch --game $game --resources $resources --game-dir $testRoot --world $worldName --seed 42 --creative --offscreen --render-distance 5
    $null = Invoke-Control wait-ready 120
    $null = Invoke-GameCommand 'fill -6 109 -7 22 109 7 minecraft:stone'
    $null = Invoke-Control give sgjourney:milky_way_stargate 3
    $null = Invoke-Control give sgjourney:milky_way_dhd 1
    Place-Gate 0 110
    Place-Gate 16 110
    $null = Invoke-GameCommand 'tp @s 2.5 110 -4.5 0 0'
    $null = Invoke-Control place 2 110 -2 --item sgjourney:milky_way_dhd
    $null = Invoke-Control wait 8
    $localAddress = (Get-GateLine 'minecraft:overworld' 16 110).Split(' ')[0]
    Dial-Gate $localAddress 'minecraft:overworld' 16 110
    Cross-Gate 'minecraft:overworld' 16 111
    Assert-Advancement 'use_stargate' $true
    $null = Invoke-GameCommand 'advancement revoke @s only sgjourney:adventure/use_stargate'
    Open-Keypad
    $null = Invoke-Control click-slot 353

    $null = Invoke-GameCommand "execute in $Destination run tp @s 0.5 150 -2.5 0 0"
    $null = Invoke-Control wait-ready 120
    if ((Invoke-Control state).dimension -ne $Destination) {
        throw "The game could not open $Destination."
    }
    Assert-Advancement 'use_stargate' $false
    $planet = $Destination -replace '^sgjourney:', ''
    if ($Destination.StartsWith('sgjourney:') -and
        (Test-Path -LiteralPath (Join-Path $version "horizon-native-mods/stargatejourney_dev/data/sgjourney/advancement/adventure/visit_$planet.json"))) {
        Assert-Advancement "visit_$planet" $true
    }
    $targetX, $targetY, $targetZ = 0, 150, 0
    $facing = 'north'
    if ($GeneratedAbydos) {
        $targetX, $targetZ = -420, -527
        $facing = 'west'
        $null = Invoke-GameCommand "tp @s $targetX 160 $targetZ"
        $null = Invoke-Control wait-ready 120
        $deadline = (Get-Date).AddSeconds(75)
        do {
            $lines = Invoke-GameCommand "sgjourney stargateNetwork getAllStargates $Destination"
            $found = ($lines -join " ") -match "at $targetX, (-?\d+), $targetZ\s+\[idle\]"
            if ($found) {
                $targetY = [int] $Matches[1]
                break
            }
            $null = Invoke-Control wait 10
        } until ((Get-Date) -ge $deadline)
        if (!$found) { throw "The naturally generated Abydos gate was not registered: $lines" }
        if ($ManualLoading) { $null = Invoke-GameCommand "forceload add $targetX $targetZ" }
    } else {
        $null = Invoke-GameCommand 'forceload add -4 -4 4 4'
        $null = Invoke-Control wait 40
        $null = Invoke-GameCommand 'fill -6 149 -7 6 149 7 minecraft:stone'
        Place-Gate 0 150
        $null = Invoke-Control wait 8
        $null = Get-GateLine $Destination 0 150
        if (!$ManualLoading) {
            $null = Invoke-GameCommand 'forceload remove -4 -4 4 4'
        }
    }
    $null = Invoke-GameCommand 'execute in minecraft:overworld run tp @s 0.5 111 -2.5 0 0'
    $null = Invoke-Control save
    if (!$ManualLoading) {
        $null = Invoke-Control quit
        if (Get-Process -Id $launch.pid -ErrorAction SilentlyContinue) {
            Wait-Process -Id $launch.pid -Timeout 15
        }
        $null = Invoke-Control launch --game $game --resources $resources --game-dir $testRoot --world $worldName --offscreen --render-distance 5
        $null = Invoke-Control wait-ready 120
        if ((Invoke-Control state).dimension -ne 'minecraft:overworld') {
            throw 'Expected to restart in the Overworld with the destination dimension closed.'
        }
    }
    $addressCommand = if ($Extragalactic) { 'extragalacticAddress' } else { 'address' }
    $chevrons = if ($Extragalactic) { 8 } else { 7 }
    $destinationAddress = @(Invoke-GameCommand "sgjourney stargateNetwork $addressCommand $Destination" |
        ForEach-Object { if ($_ -match "-(?:\d+-){$chevrons}") { $Matches[0] } })
    if ($destinationAddress.Count -ne 1) {
        throw "Expected exactly one galactic address for $Destination."
    }
    Dial-Gate $destinationAddress[0] $Destination $targetX $targetY $targetZ
    Cross-Gate $Destination $targetX ($targetY + 1) $targetZ $facing
    $null = Invoke-Control wait 20
    Assert-Advancement 'use_stargate' $true
    if ($Extragalactic) {
        Assert-Advancement 'intergalactic_travel' $true
    }
    if ($ManualLoading) {
        if ($GeneratedAbydos) {
            $null = Invoke-GameCommand "forceload remove $targetX $targetZ"
        } else {
            $null = Invoke-GameCommand 'forceload remove -4 -4 4 4'
        }
    }
    $null = Invoke-GameCommand 'execute in minecraft:overworld run tp @s 0.5 111 -2.5 0 0'
    $null = Invoke-Control wait 20
    $null = Invoke-GameCommand 'summon minecraft:armor_stand 6.5 110 -4.5'
    $null = Invoke-GameCommand 'summon minecraft:armor_stand 8.5 110 -4.5'
    $null = Invoke-GameCommand 'item replace entity @e[type=minecraft:armor_stand,x=6.5,y=110,z=-4.5,distance=..1,limit=1] armor.head with sgjourney:falcon_helmet'
    $null = Invoke-GameCommand 'item replace entity @e[type=minecraft:armor_stand,x=8.5,y=110,z=-4.5,distance=..1,limit=1] armor.head with sgjourney:jackal_helmet'
    $null = Invoke-GameCommand 'setworldspawn 0 111 -3'
    $null = Invoke-GameCommand 'gamerule minecraft:respawn_radius 0'
    $null = Invoke-Control save
    Write-Host "Reusable test world: $(Join-Path $testRoot "saves/$worldName")"
} finally {
    try { $null = Invoke-Control quit } catch { Write-Verbose $_ }
    $env:HORIZON_HOME = $oldHome
}
