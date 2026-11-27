param(
    [ValidateRange(1, 1099)][int]$ThresholdMv = 220,
    [ValidateRange(1, 100)][int]$ThresholdPercent = 10,
    [ValidateRange(1, 3599)][int]$CenterMv = 1100,
    [ValidateRange(3000, 3600)][int]$VddMv = 3300,
    [ValidateRange(2, 100)][int]$SampleMs = 10,
    [ValidateRange(2, 10000)][int]$WindowMs = 3000,
    [string]$Compiler = 'xc8-cc',
    [string]$DevicePack = 'C:/Program Files/Microchip/MPLABX/v6.30/packs/Microchip/PIC16F1xxxx_DFP/1.29.444/xc8'
)
$ErrorActionPreference = 'Stop'
if (!(Test-Path -LiteralPath $DevicePack)) { throw 'Specify the installed pack xc8 directory using -DevicePack' }
if ($ThresholdMv -ge $CenterMv -or ($CenterMv + $ThresholdMv) -ge $VddMv) { throw 'Thresholds must fit inside ADC range' }
if ($WindowMs -lt $SampleMs -or $WindowMs % $SampleMs -ne 0) { throw 'Window must contain a whole number of samples' }
$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '../../..')
$outputDir = Join-Path $repoRoot ".build/pic-analog-ratio-$ThresholdMv-$ThresholdPercent-$CenterMv-$VddMv-$SampleMs-$WindowMs"
New-Item -ItemType Directory -Force -Path $outputDir | Out-Null
Push-Location $outputDir
try {
    & $Compiler -mcpu=16LF18313 "-mdfp=$DevicePack" -O2 `
        "-DPIR_THRESHOLD_MV=$($ThresholdMv)UL" "-DPIR_THRESHOLD_PERCENT=$($ThresholdPercent)UL" `
        "-DPIR_CENTER_MV=$($CenterMv)UL" "-DADC_VDD_MV=$($VddMv)UL" `
        "-DPIR_SAMPLE_MS=$($SampleMs)UL" "-DPIR_WINDOW_MS=$($WindowMs)UL" `
        -o pir_ratio_test.elf (Join-Path $PSScriptRoot 'main.c')
    if ($LASTEXITCODE -ne 0) { throw 'Analog ratio test build failed' }
    Write-Output "Firmware: $outputDir/pir_ratio_test.hex"
} finally { Pop-Location }
