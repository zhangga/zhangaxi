[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Slug,
    [string]$QueueDir = 'C:\work\github\zhangaxi',
    [string]$AiRoot = 'D:\ai',
    [string]$H3ComfyDir,
    [string]$SampleDir,
    [string]$SampleTag,
    [ValidateSet('768p', '640p', '544p')][string]$Resolution = '768p',
    [ValidateSet('int8', 'fp8')][string]$Dit = 'int8',
    [ValidateSet('nvfp4', 'int8')][string]$TextEncoder = 'nvfp4',
    [ValidateSet('fp16', 'int8')][string]$VideoVae = 'fp16',
    [int]$Steps = 0,
    [switch]$Turbo,
    [switch]$Upscale,
    [double]$UpscaleFactor = 1.5,
    [switch]$ContextWindows,
    [switch]$RawPrompt,
    [switch]$KeepNativeAudio
)

$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'

$worker = Join-Path $PSScriptRoot 'worker.py'
if (!(Test-Path -LiteralPath $worker)) {
    throw "worker.py not found at $worker"
}
if (-not $H3ComfyDir) {
    $H3ComfyDir = Join-Path $AiRoot 'ComfyUI-h3'
}
if (-not $SampleDir) {
    $SampleDir = Join-Path $AiRoot 'zhangaxi-samples'
}

$options = @(
    '-u', $worker,
    '--queue-dir', $QueueDir,
    '--ai-root', $AiRoot,
    '--engine', 'minimax_h3',
    '--once',
    '--slug', $Slug,
    '--sample-dir', $SampleDir,
    '--h3-comfy-dir', $H3ComfyDir,
    '--h3-resolution', $Resolution,
    '--h3-dit', $Dit,
    '--h3-text-encoder', $TextEncoder,
    '--h3-video-vae', $VideoVae
)
if ($SampleTag) { $options += @('--sample-tag', $SampleTag) }
if ($Steps -gt 0) { $options += @('--h3-steps', "$Steps") }
if ($Turbo) { $options += '--h3-turbo' }
if ($Upscale) { $options += @('--h3-upscale', '--h3-upscale-factor', "$UpscaleFactor") }
if ($ContextWindows) { $options += '--h3-context-windows' }
if ($RawPrompt) { $options += '--h3-raw-prompt' }
if ($KeepNativeAudio) { $options += '--h3-keep-native-audio' }

Write-Host "Running isolated MiniMax H3 sample for '$Slug' -> $SampleDir" -ForegroundColor Cyan
& python @options
exit $LASTEXITCODE
