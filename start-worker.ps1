[CmdletBinding()]
param(
    [string]$CodeRoot,
    [string]$AiRoot = 'D:\ai',
    [switch]$Once,
    [switch]$DryRun,
    [string]$Slug,
    [string]$SampleDir,
    [ValidateSet('wan21','wan22')][string]$Engine = 'wan22'
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
# Windows PowerShell 5.1 may not set PSScriptRoot until parameter binding is complete.
if (-not $CodeRoot) {
    $CodeRoot = Join-Path (Split-Path -Parent $PSScriptRoot) 'zhangaxi-main'
}
$worker = Join-Path $CodeRoot 'auto-media-ops\gpu-worker\worker.py'
if (!(Test-Path -LiteralPath $worker)) {
    throw "Worker not found. Check out main in $CodeRoot first (see README.md)."
}
if ((git -C $CodeRoot branch --show-current) -ne 'main') {
    throw "Use the main branch as CodeRoot."
}
$options = @('-u', $worker, '--queue-dir', $PSScriptRoot, '--ai-root', $AiRoot, '--engine', $Engine)
if ($Once) { $options += '--once' }
if ($DryRun) { $options += '--dry-run' }
if ($Slug) { $options += @('--slug', $Slug) }
if ($SampleDir) { $options += @('--sample-dir', $SampleDir) }
& python @options
exit $LASTEXITCODE
