param(
    [Parameter(Mandatory)] [string] $Stage
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$registries = Join-Path $repo 'src/main/java/net/povstalec/sgjourney/common/init'
$sourceAssets = Join-Path $repo 'src/main/resources/assets/sgjourney'
$stage = (Resolve-Path -LiteralPath $Stage).Path
$assetRoot = Join-Path $stage 'assets/sgjourney'
$dataRoot = Join-Path $stage 'data/sgjourney'

function Write-Json($Path, $Value) {
    New-Item -ItemType Directory -Path (Split-Path $Path -Parent) -Force | Out-Null
    [IO.File]::WriteAllText($Path, ($Value | ConvertTo-Json -Depth 8 -Compress))
}

function Read-Registrations($File, $Pattern) {
    $source = Get-Content -LiteralPath (Join-Path $registries $File) -Raw
    $source = [regex]::Replace($source, '(?s)/\*.*?\*/|(?m)//[^\r\n]*', '')
    [regex]::Matches($source, $Pattern) | ForEach-Object { $_.Groups['id'].Value }
}

function Find-PreviewTexture([string] $Id, [string] $Kind = 'item') {
    $modelPath = "$Kind/$Id"
    $visited = @()
    $candidates = @()

    while ($modelPath -and $modelPath -notin $visited) {
        $visited += $modelPath
        $file = Join-Path $sourceAssets "models/$modelPath.json"
        if (!(Test-Path -LiteralPath $file -PathType Leaf)) { break }
        $model = Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($key in 'layer0', 'all', 'side', 'front', 'top', 'particle', 'north', 'east', 'south', 'west', 'up', 'down') {
            if ($model.textures.$key -match '^sgjourney:((?:item|block)/[a-z0-9_/-]+)$') {
                $candidates += $Matches[1]
            }
        }
        $parent = $model.parent
        if ($model.perspectives.gui.parent) { $parent = $model.perspectives.gui.parent }
        elseif ($model.base.parent) { $parent = $model.base.parent }
        $modelPath = if ($parent -match '^sgjourney:((?:item|block)/[a-z0-9_/-]+)$') { $Matches[1] }
    }

    $candidates += "$Kind/$Id"
    if ($Kind -eq 'item') { $candidates += "block/$Id" }
    foreach ($texture in $candidates) {
        if (Test-Path -LiteralPath (Join-Path $sourceAssets "textures/$texture.png") -PathType Leaf) {
            return $texture
        }
    }
}

function Copy-PreviewTexture([string] $Texture) {
    $relativeTexture = "textures/$Texture.png"
    $targetTexture = Join-Path $assetRoot $relativeTexture
    New-Item -ItemType Directory -Path (Split-Path $targetTexture -Parent) -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $sourceAssets $relativeTexture) -Destination $targetTexture -Force
    $metadata = Join-Path $sourceAssets "$relativeTexture.mcmeta"
    if (Test-Path -LiteralPath $metadata -PathType Leaf) {
        Copy-Item -LiteralPath $metadata -Destination "$targetTexture.mcmeta" -Force
    }
    return "sgjourney:$Texture"
}

$items = @(Read-Registrations 'ItemInit.java' '\bITEMS\.register\s*\(\s*"(?<id>[a-z0-9_]+)"')
# The BlockInit helpers register a matching BlockItem. Direct BLOCKS.register
# calls, such as the uncollectible segments of a gate, have no inventory item.
$blockItems = @(Read-Registrations 'BlockInit.java' '=\s*register(?:Block|CartoucheBlock|DHDBlock|EnergyBlock|InterfaceBlock|StargateBlock|SymbolBlock|TransporterBlock|TransporterControllerBlock)\s*\(\s*"(?<id>[a-z0-9_]+)"')
$ids = @($items + $blockItems | Sort-Object -Unique)
if (!$items.Count -or !$blockItems.Count -or $ids.Count -ne ($items.Count + $blockItems.Count)) {
    throw 'Stargate Journey registrations are missing or contain duplicate item ids.'
}

foreach ($path in $assetRoot, $dataRoot) {
    if (Test-Path -LiteralPath $path) {
        $resolved = (Resolve-Path -LiteralPath $path).Path
        $prefix = $stage.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
        if (!$resolved.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -or
            ((Get-Item -LiteralPath $resolved).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            ((Get-Item -LiteralPath (Split-Path $resolved -Parent)).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Generated inventory path is outside the stage: $resolved"
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}

$fallbacks = 0
foreach ($id in $ids) {
    $model = 'minecraft:item/paper'
    if ($id -in $blockItems) {
        Write-Json (Join-Path $dataRoot "horizon/block/$id.json") ([ordered]@{
            template = 'minecraft:stone'
            properties = @{ requires_tool = $false }
            item = $true
        })
        $blockModel = "sgjourney:block/horizon_fallback/$id"
        # An item sprite is a flat icon, even when the Java model uses it as
        # a particle. Keep it in the inventory and off the placeholder cube.
        $blockTexture = 'minecraft:block/iron_block'
        $preview = Find-PreviewTexture $id 'block'
        if ($preview -like 'block/*') { $blockTexture = Copy-PreviewTexture $preview }
        Write-Json (Join-Path $assetRoot "models/block/horizon_fallback/$id.json") ([ordered]@{
            parent = 'minecraft:block/cube_all'
            textures = @{ all = $blockTexture }
        })
        Write-Json (Join-Path $assetRoot "blockstates/$id.json") @{
            variants = @{ '' = @{ model = $blockModel } }
        }
        Write-Json (Join-Path $dataRoot "loot_table/blocks/$id.json") ([ordered]@{
            type = 'minecraft:block'
            pools = @([ordered]@{
                rolls = 1
                entries = @([ordered]@{ type = 'minecraft:item'; name = "sgjourney:$id" })
                condition = @{ type = 'minecraft:survives_explosion' }
            })
        })
        $model = $blockModel
    } else {
        Write-Json (Join-Path $dataRoot "horizon/item/$id.json") @{ template = 'minecraft:paper' }
    }
    $texture = Find-PreviewTexture $id
    if ($texture) {
        $itemTexture = Copy-PreviewTexture $texture
        $model = "sgjourney:item/$id"
        Write-Json (Join-Path $assetRoot "models/item/$id.json") ([ordered]@{
            parent = 'minecraft:item/generated'
            textures = @{ layer0 = $itemTexture }
        })
    } else {
        $fallbacks++
    }
    Write-Json (Join-Path $assetRoot "items/$id.json") @{
        model = [ordered]@{ type = 'minecraft:model'; model = $model }
    }
}

foreach ($locale in 'en_us', 'cs_cz') {
    $original = Get-Content -LiteralPath (Join-Path $sourceAssets "lang/$locale.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    $names = [ordered]@{}
    foreach ($id in $ids) {
        $key = "item.sgjourney.$id"
        $displayName = $original.$key
        if (!$displayName) { $displayName = $original."block.sgjourney.$id" }
        if (!$displayName -and $locale -eq 'en_us') { $displayName = $id.Replace('_', ' ') }
        if ($displayName) {
            $names[$key] = $displayName
            if ($id -in $blockItems) { $names["block.sgjourney.$id"] = $displayName }
        }
    }
    Write-Json (Join-Path $assetRoot "lang/$locale.json") $names
}

Write-Host "Staged $($items.Count) items and $($blockItems.Count) placeable blocks ($fallbacks fallback icons)."
