[CmdletBinding()]
param(
    [switch] $Play,
    [switch] $DataOnly,
    [string] $ScratchRoot,
    [string] $InstallPrepared,
    [switch] $ConvertOnly,
    [string] $CompareCoverage,
    [switch] $FailOnNewGaps,
    [string] $Launcher = (Join-Path $env:LOCALAPPDATA 'Programs/Horizon Launcher/horizon-launcher.exe'),
    [string] $WorldgenConfig
)

$ErrorActionPreference = 'Stop'
$instance = 'stargatejourney-dev'
$horizonVersion = 'nightly-2026-11-22-2b77287'
$launcherHome = if ($env:HORIZON_LAUNCHER_HOME) {
    $env:HORIZON_LAUNCHER_HOME
} else {
    Join-Path $env:APPDATA 'horizon-launcher'
}
$resources = Join-Path $launcherHome "versions/$horizonVersion/.local/horizon-client/26.3"
$template = Join-Path $PSScriptRoot 'native-dev'
$installedReports = Join-Path $PSScriptRoot 'target/horizon-dev'
$outputRoot = $installedReports
function Assert-LauncherIdle {
    # An independently opened launcher can outlive or bypass the script's mutex.
    $launcherNames = @('horizon-launcher', [IO.Path]::GetFileNameWithoutExtension($Launcher)) |
        Select-Object -Unique
    $runningLauncher = Get-Process -Name $launcherNames -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($runningLauncher) {
        throw "Horizon Launcher is already running (PID $($runningLauncher.Id)). This request was skipped."
    }
}

function Install-DevelopmentPackage($stage, $coverage, $report) {
    if (!(Test-Path -LiteralPath $Launcher -PathType Leaf)) {
        throw "Horizon Launcher not found at $Launcher. Pass its executable path with -Launcher."
    }
    Assert-LauncherIdle
    & python (Join-Path $PSScriptRoot 'check-native-metadata.py') --verify-prepared $coverage --package $stage
    if ($LASTEXITCODE -ne 0) {
        throw 'The prepared Stargate Journey package changed or has no verified Java translation.'
    }
    Assert-LauncherIdle
    $buildProcess = Start-Process -FilePath $Launcher -ArgumentList @(
        'native-build', ('"{0}"' -f $stage), '--instance', $instance,
        '--version', $horizonVersion, '--trust-native-code'
    ) -NoNewWindow -Wait -PassThru
    if ($buildProcess.ExitCode -ne 0) {
        throw "Horizon native build failed (launcher exit $($buildProcess.ExitCode))."
    }

    $instancesFile = Join-Path $launcherHome 'instances.json'
    $instances = Get-Content -LiteralPath $instancesFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $nativeVersion = $instances.instances.$instance.version
    if ($nativeVersion -notmatch '^native-[a-f0-9]+-[a-f0-9]+$') {
        throw "Horizon Launcher did not select a native build for $instance."
    }
    $installedBuild = Join-Path $launcherHome "versions/$nativeVersion/horizon-native-mods/stargatejourney_dev"
    & python (Join-Path $PSScriptRoot 'check-native-metadata.py') --verify-install $coverage --package $installedBuild
    if ($LASTEXITCODE -ne 0) {
        throw "The selected Horizon build does not match the verified Stargate Journey staging package."
    }
    New-Item -ItemType Directory -Path $installedReports -Force | Out-Null
    $publishedCoverage = Join-Path $installedReports 'conversion-coverage.installed.json'
    $publishedReport = Join-Path $installedReports 'conversion-report.installed.json'
    Copy-Item -LiteralPath $coverage -Destination $publishedCoverage -Force
    Copy-Item -LiteralPath $report -Destination $publishedReport -Force
    $selection = [ordered]@{
        schema = 1
        version = $nativeVersion
        coverage_sha256 = (Get-FileHash -LiteralPath $publishedCoverage -Algorithm SHA256).Hash
        report_sha256 = (Get-FileHash -LiteralPath $publishedReport -Algorithm SHA256).Hash
    }
    $selection | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $installedReports 'installed-package.json') -Encoding UTF8
    if ($Play) {
        Assert-LauncherIdle
        $playProcess = Start-Process -FilePath $Launcher -ArgumentList @(
            "play", "--instance", $instance, "--version", $nativeVersion
        ) -NoNewWindow -PassThru
        $playProcess.WaitForExit()
        if ($playProcess.ExitCode -ne 0) {
            throw "Horizon could not play $instance (launcher exit $($playProcess.ExitCode))."
        }
    }
}

if ($InstallPrepared -and ($ScratchRoot -or $DataOnly -or $ConvertOnly -or $CompareCoverage -or $FailOnNewGaps -or $WorldgenConfig)) {
    throw '-InstallPrepared takes a directory produced by -ConvertOnly and can be combined with -Launcher or -Play.'
}
if ($ScratchRoot -and !$DataOnly -and !$ConvertOnly) {
    throw '-ScratchRoot requires -DataOnly or -ConvertOnly.'
}

# Different worktrees and scratch destinations use the same launcher cache and instance.
# Protect the shared staging directory too, from its first write through installation.
$lock = $null
$ownsLock = $false
try {
    if (!$ScratchRoot) {
        $lock = [Threading.Mutex]::new($false, 'Global\StargateJourney.HorizonDevLauncher')
        try {
            $ownsLock = $lock.WaitOne(0)
        } catch [Threading.AbandonedMutexException] {
            $ownsLock = $true
        }
        if (!$ownsLock) {
            throw 'A Stargate Journey development build already holds the Horizon Launcher lock. This request was skipped.'
        }
    }
    if ($InstallPrepared) {
        $prepared = (Resolve-Path -LiteralPath $InstallPrepared).Path
        $stage = Join-Path $prepared 'stargatejourney'
        $coverage = Join-Path $prepared 'conversion-coverage.json'
        $report = Join-Path $prepared 'conversion-report.json'
        foreach ($file in $coverage, $report, (Join-Path $stage 'horizon-mod.toml'), (Join-Path $stage 'src/lib.rs')) {
            if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Prepared conversion is missing $file." }
        }
        Install-DevelopmentPackage $stage $coverage $report
        return
    }
    if ($ScratchRoot) {
        $scratch = Get-Item -LiteralPath $ScratchRoot -Force -ErrorAction Stop
        if (!$scratch.PSIsContainer -or ($scratch.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Get-ChildItem -LiteralPath $scratch.FullName -Force | Select-Object -First 1)) {
            throw 'Conversion verification requires an empty scratch directory.'
        }
        $outputRoot = $scratch.FullName
    }
    $stage = Join-Path $outputRoot 'stargatejourney'
    $stageSource = Join-Path $stage 'src'

    if (@($Play, $DataOnly, $ConvertOnly).Where({ $_ }).Count -gt 1) {
        throw 'Use at most one of -DataOnly, -ConvertOnly or -Play.'
    }
    if ($CompareCoverage) {
        $CompareCoverage = (Resolve-Path -LiteralPath $CompareCoverage).Path
    }
    if ($FailOnNewGaps -and !$CompareCoverage) {
        throw '-FailOnNewGaps requires -CompareCoverage.'
    }
    if (!$DataOnly -and !$ConvertOnly -and -not (Test-Path -LiteralPath $Launcher -PathType Leaf)) {
        throw "Horizon Launcher not found at $Launcher. Pass its executable path with -Launcher."
    }
    if (-not (Test-Path -LiteralPath (Join-Path $resources 'registries.json') -PathType Leaf)) {
        throw "Prepare Horizon $horizonVersion in the launcher before converting mod data."
    }

    $scriptRoot = (Resolve-Path -LiteralPath $PSScriptRoot).Path
    $expectedStage = [IO.Path]::GetFullPath((Join-Path $scriptRoot 'target/horizon-dev/stargatejourney'))
    foreach ($folder in (Join-Path $scriptRoot 'target'), $outputRoot, $stage) {
        if (Test-Path -LiteralPath $folder) {
            $entry = Get-Item -LiteralPath $folder -Force
            if (!$entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "Generated package path is not a regular directory: $folder"
            }
        }
    }
    if (Test-Path -LiteralPath $stage) {
        if ($ScratchRoot) { throw 'Temporary staging directory already exists.' }
        $resolvedStage = (Resolve-Path -LiteralPath $stage).Path
        if ($resolvedStage -ne $expectedStage) {
            throw "Generated package path is outside its expected directory: $resolvedStage"
        }
        if ($CompareCoverage -and $CompareCoverage.StartsWith($resolvedStage + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Keep the comparison report outside the regenerated package directory.'
        }
        Remove-Item -LiteralPath $resolvedStage -Recurse -Force
    }
    New-Item -ItemType Directory -Path $stageSource -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $template 'Cargo.toml'), (Join-Path $template 'horizon-mod.toml') -Destination $stage
    Copy-Item -LiteralPath (Join-Path $scriptRoot '../LICENSE.txt') -Destination $stage
    Copy-Item -LiteralPath (Join-Path $template 'assets'), (Join-Path $template 'data') -Destination $stage -Recurse -Force
    & (Join-Path $PSScriptRoot 'stage-inventory.ps1') -Stage $stage
    $report = Join-Path $outputRoot 'conversion-report.json'
    & python (Join-Path $PSScriptRoot 'stage-data.py') --resources $resources --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate Journey data conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-retaining-recipes.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate data-preserving recipe conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-machine-recipes.py') --stage $stage --report $report --liquidizers --crystallizers
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate machine recipe conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-milky-way.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Milky Way gate conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage_internal_gate_blocks.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Internal gate block conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-transport-rings.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Transport ring conversion failed (Python exit $LASTEXITCODE)."
    }
    $searchArgs = @('--stage',$stage,'--report',$report)
    if ($WorldgenConfig) { $searchArgs += @('--generation-config',(Resolve-Path -LiteralPath $WorldgenConfig).Path) }
    & python (Join-Path $PSScriptRoot 'stage-universe.py') @searchArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate universe conversion failed (Python exit $LASTEXITCODE)."
    }
    $worldgen = Join-Path $stage 'assets/sgjourney/datapacks/worldgen'
    $worldgenArgs = @('--stage', $stage, '--resources', $resources, '--report', $report, '--datapack', $worldgen)
    if ($WorldgenConfig) {
        $worldgenArgs += @('--generation-config', (Resolve-Path -LiteralPath $WorldgenConfig).Path)
    }
    & python (Join-Path $PSScriptRoot 'stage-worldgen.py') @worldgenArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate world generation conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-energy.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate energy conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage_naquadah_generators.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Naquadah generator conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-matok.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate Ma'Tok conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-dhd-ui.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "DHD screen conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-crystal-computer.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Pocket crystal computer conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage_symbol_paper.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Symbol paper conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage_gravers.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Graver conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage_villager_professions.py') @searchArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Villager profession conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-commands.py') --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate Journey command conversion failed (Python exit $LASTEXITCODE)."
    }
    & python (Join-Path $PSScriptRoot 'stage-data.py') --final-tags-only --resources $resources --stage $stage --report $report
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate block tag conversion failed (Python exit $LASTEXITCODE)."
    }
    if (!$DataOnly) {
        $manifest = Join-Path $PSScriptRoot 'Cargo.toml'
        $cargoCommand = if ($ConvertOnly) { 'check' } else { 'build' }
        $messages = & cargo $cargoCommand --manifest-path $manifest --message-format=json-render-diagnostics
        if ($LASTEXITCODE -ne 0) {
            throw "Stargate Journey shared rules build failed (Cargo exit $LASTEXITCODE)."
        }

        $build = $messages |
            ForEach-Object { ConvertFrom-Json -InputObject $_ } |
            Where-Object { $_.reason -eq 'build-script-executed' -and $_.package_id -match '[/#]sgjourney-address(?:@|#)' } |
            Select-Object -Last 1
        if (-not $build) {
            throw 'Cargo did not report the generated address rules directory.'
        }

        Get-ChildItem -LiteralPath (Join-Path $template 'src') -Filter '*.rs' -File |
            Copy-Item -Destination $stageSource
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'crates/sgjourney-address/src/address.rs') -Destination $stageSource
        foreach ($generated in (Get-Content -LiteralPath (Join-Path $build.out_dir 'generated-modules.txt'))) {
            if ($generated -cnotmatch '^[a-z][a-z0-9_]*\.rs$') {
                throw "Unexpected generated Rust module name: $generated"
            }
            Copy-Item -LiteralPath (Join-Path $build.out_dir $generated) -Destination $stageSource
        }
    }

    $coverage = Join-Path $outputRoot 'conversion-coverage.json'
    $coverageArgs = @('--report', $report, '--stage', $stage, '--output', $coverage)
    if (!$DataOnly) {
        $coverageArgs += @('--generated-sources', (Join-Path $build.out_dir 'generated-sources.tsv'))
    }
    if ($CompareCoverage) {
        $coverageArgs += @('--compare', $CompareCoverage)
    }
    if ($FailOnNewGaps) {
        $coverageArgs += '--fail-on-new-gaps'
    }
    & python (Join-Path $PSScriptRoot 'report-conversion.py') @coverageArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Stargate Journey coverage reporting failed (Python exit $LASTEXITCODE)."
    }
    if ($DataOnly -or $ConvertOnly) { return }
    Install-DevelopmentPackage $stage $coverage $report
} finally {
    if ($ownsLock) { $lock.ReleaseMutex() }
    if ($lock) { $lock.Dispose() }
}
