[CmdletBinding()]
param(
    [ValidatePattern('^[a-z0-9_]+$')]
    [string] $Area
)

$ErrorActionPreference = 'Stop'
$pattern = if ($Area) { "test_stage_$Area.py" } else { 'test_*.py' }
if (-not (Get-ChildItem -LiteralPath $PSScriptRoot -File -Filter $pattern)) {
    throw "No conversion tests match $pattern."
}
& python -B -m unittest discover -s $PSScriptRoot -p $pattern -v
exit $LASTEXITCODE
