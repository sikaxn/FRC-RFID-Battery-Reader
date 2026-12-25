<# Build with the SystemCore beta cross-compilation SDK in WSL. #>
[CmdletBinding()]
param(
    [string]$Distro = 'Ubuntu',
    [string]$SdkDir = '/opt/systemcorebeta-aarch64-toolchain'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSCommandPath
Push-Location (Join-Path $root 'web')
try {
    & npm.cmd ci
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed with exit code $LASTEXITCODE." }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Next.js build failed with exit code $LASTEXITCODE." }
}
finally { Pop-Location }
$wslInputPath = $root -replace '\\', '/'
$linuxPathOutput = & wsl.exe -d $Distro -- wslpath -a $wslInputPath
if ($LASTEXITCODE -ne 0 -or !$linuxPathOutput) { throw 'Could not locate this project in WSL.' }
$linuxRoot = ($linuxPathOutput | Select-Object -Last 1).Trim()
& wsl.exe -d $Distro -- env "SDK_DIR=$SdkDir" sh "$linuxRoot/build-cross.sh"
if ($LASTEXITCODE -ne 0) { throw "Cross build failed with exit code $LASTEXITCODE." }
