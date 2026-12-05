param([switch]$InstallLibraries)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$buildRoot = Join-Path $repoRoot '.build'
$previousUserDir = $env:ARDUINO_DIRECTORIES_USER
try {
    # Keep project dependencies separate from the Arduino IDE sketchbook.
    $env:ARDUINO_DIRECTORIES_USER = Join-Path $buildRoot 'arduino'
    if ($InstallLibraries) {
        & arduino-cli lib install 'LibSSH-ESP32@5.9.0' 'ArduinoJson@7.0.4'
        if ($LASTEXITCODE -ne 0) { throw 'Library installation failed' }
    }
    # Core 3.2.0 XIAO definition exposes 8MB flash only. This checks compilation;
    # it is not a verified Plus 16MB flash layout or camera wiring configuration.
    & arduino-cli compile --fqbn 'esp32:esp32:XIAO_ESP32S3:PSRAM=opi' `
        --build-path (Join-Path $buildRoot 'camera-sftp') `
        (Join-Path $PSScriptRoot 'esp/camera')
    if ($LASTEXITCODE -ne 0) { throw 'Camera compilation failed' }
} finally {
    $env:ARDUINO_DIRECTORIES_USER = $previousUserDir
}
