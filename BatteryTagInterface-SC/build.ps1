<# Build with the SystemCore beta cross-compilation SDK in WSL. #>
[CmdletBinding()]
param(
    [string]$Distro = 'Ubuntu',
    [string]$SdkDir = '/opt/systemcorebeta-aarch64-toolchain'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSCommandPath
$wslInputPath = $root -replace '\\', '/'
$linuxPathOutput = & wsl.exe -d $Distro -- wslpath -a $wslInputPath
if ($LASTEXITCODE -ne 0 -or !$linuxPathOutput) { throw 'Could not locate this project in WSL.' }
$linuxRoot = ($linuxPathOutput | Select-Object -Last 1).Trim()
& wsl.exe -d $Distro -- env "SDK_DIR=$SdkDir" sh "$linuxRoot/build-cross.sh"
if ($LASTEXITCODE -ne 0) { throw "Cross build failed with exit code $LASTEXITCODE." }
