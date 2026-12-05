param(
    [int]$ThresholdPercent = 10,
    [string]$DevicePack = 'C:/Program Files/Microchip/MPLABX/v6.30/packs/Microchip/PIC10-12Fxxx_DFP/1.8.184/xc8'
)
$ErrorActionPreference = 'Stop'
if ($ThresholdPercent -lt 1 -or $ThresholdPercent -gt 100) { throw 'Threshold must be 1..100' }
if (!(Test-Path -LiteralPath $DevicePack)) { throw 'Specify the installed pack xc8 directory with -DevicePack' }
$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '../../..')
$outputDir = Join-Path $repoRoot ".build/pic-pir-ratio-$ThresholdPercent"
New-Item -ItemType Directory -Force $outputDir | Out-Null
Push-Location $outputDir
try {
    & xc8-cc -mcpu=12F629 "-mdfp=$DevicePack" -O2 "-DPIR_THRESHOLD_PERCENT=$ThresholdPercent" `
        -o pir_ratio_test.elf (Join-Path $PSScriptRoot 'main.c')
    if ($LASTEXITCODE -ne 0) { throw 'PIC build failed' }
} finally { Pop-Location }
