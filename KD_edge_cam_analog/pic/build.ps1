param(
    [ValidateRange(1, 1099)][int]$ThresholdMv = 220,
    [ValidateRange(1, 255)][int]$ConfirmSamples = 3,
    [ValidateRange(1, 3599)][int]$CenterMv = 1100,
    [ValidateRange(3000, 3600)][int]$VddMv = 3300,
    [string]$Compiler = 'xc8-cc',
    [string]$DevicePack = 'C:/Program Files/Microchip/MPLABX/v6.30/packs/Microchip/PIC16F1xxxx_DFP/1.29.444/xc8'
)
$ErrorActionPreference = 'Stop'
if (!(Test-Path -LiteralPath $DevicePack)) { throw 'Specify installed pack xc8 directory using -DevicePack' }
if ($ThresholdMv -ge $CenterMv -or ($CenterMv + $ThresholdMv) -ge $VddMv) { throw 'Thresholds must fit inside the ADC range' }
$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '../..')
$outputDir = Join-Path $repoRoot ".build/pic-analog-$ThresholdMv-$ConfirmSamples-$CenterMv-$VddMv"
New-Item -ItemType Directory -Force -Path $outputDir | Out-Null
Push-Location $outputDir
try {
    & $Compiler -mcpu=16LF18313 "-mdfp=$DevicePack" -O2 `
        "-DPIR_THRESHOLD_MV=$($ThresholdMv)UL" "-DPIR_CONFIRM_SAMPLES=$ConfirmSamples" `
        "-DPIR_CENTER_MV=$($CenterMv)UL" "-DADC_VDD_MV=$($VddMv)UL" `
        -o kd_analog.elf (Join-Path $PSScriptRoot 'main.c')
    if ($LASTEXITCODE -ne 0) { throw 'PIC build failed' }
    Write-Output "Firmware: $outputDir/kd_analog.hex"
} finally { Pop-Location }
