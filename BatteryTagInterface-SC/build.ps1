<#!
Build the IPK from Windows. The downloaded ARM64 .deb files are cached in
.vendor/ (which is gitignored), then copied to Systemcore for opkg-build.
#>
[CmdletBinding()]
param(
    [string]$Systemcore = '172.26.0.1',
    [string]$Username = 'systemcore',
    [string]$Password = 'systemcore'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSCommandPath
$cache = Join-Path $root '.vendor'
$control = Get-Content (Join-Path $root 'control\control')
$packageName = (($control | Where-Object { $_ -match '^Package:\s*' }) -replace '^Package:\s*', '').Trim()
$packageVersion = (($control | Where-Object { $_ -match '^Version:\s*' }) -replace '^Version:\s*', '').Trim()
if (!$packageName -or !$packageVersion) { throw 'control/control must define Package and Version.' }
$packageFile = "$packageName`_$packageVersion`_aarch64.ipk"
$pscp = 'C:\Program Files (x86)\PuTTY\pscp.exe'
$plink = 'C:\Program Files (x86)\PuTTY\plink.exe'
if (!(Test-Path $pscp) -or !(Test-Path $plink)) { throw 'PuTTY pscp.exe and plink.exe are required.' }
New-Item -ItemType Directory -Force -Path $cache | Out-Null
$packages = @{
 'libccid_1.8.2-1_arm64.deb' = 'https://deb.debian.org/debian/pool/main/c/ccid/libccid_1.8.2-1_arm64.deb'
 'libpcsclite1_2.5.1-1_arm64.deb' = 'https://deb.debian.org/debian/pool/main/p/pcsc-lite/libpcsclite1_2.5.1-1_arm64.deb'
 'pcscd_2.5.1-1_arm64.deb' = 'https://deb.debian.org/debian/pool/main/p/pcsc-lite/pcscd_2.5.1-1_arm64.deb'
 'libpolkit-gobject-1-0_127-3_arm64.deb' = 'https://deb.debian.org/debian/pool/main/p/policykit-1/libpolkit-gobject-1-0_127-3_arm64.deb'
}
foreach ($package in $packages.GetEnumerator()) {
    $path = Join-Path $cache $package.Key
    if (!(Test-Path $path) -or (Get-Item $path).Length -eq 0) {
        Invoke-WebRequest -UseBasicParsing -Uri $package.Value -OutFile $path
    }
}
& $plink -batch -ssh -pw $Password "$Username@$Systemcore" 'mkdir -p /tmp/BatteryTagInterface-SC/.vendor /tmp/BatteryTagInterface-SC/overlay/etc /tmp/BatteryTagInterface-SC/overlay/usr && echo systemcore | sudo -S chown -R systemcore:wheel /tmp/BatteryTagInterface-SC'
& $pscp -batch -r -pw $Password (Join-Path $root 'control') "$root\build-on-systemcore.sh" "$Username@$Systemcore`:/tmp/BatteryTagInterface-SC/"
# Copy only authored overlay content. Driver binaries are added by the build
# script from .vendor, so ignored cache artifacts can never be uploaded.
& $pscp -batch -r -pw $Password "$root\overlay\etc\systemd" "$Username@$Systemcore`:/tmp/BatteryTagInterface-SC/overlay/etc/"
& $pscp -batch -r -pw $Password "$root\overlay\usr\local" "$Username@$Systemcore`:/tmp/BatteryTagInterface-SC/overlay/usr/"
& $pscp -batch -r -pw $Password "$root\overlay\usr\share" "$Username@$Systemcore`:/tmp/BatteryTagInterface-SC/overlay/usr/"
& $pscp -batch -pw $Password "$cache\*.deb" "$Username@$Systemcore`:/tmp/BatteryTagInterface-SC/.vendor/"
& $plink -batch -ssh -pw $Password "$Username@$Systemcore" 'echo systemcore | sudo -S sh -c "cd /tmp/BatteryTagInterface-SC && chmod +x build-on-systemcore.sh && ./build-on-systemcore.sh"'
& $pscp -batch -pw $Password "$Username@$Systemcore`:/tmp/BatteryTagInterface-SC/$packageFile" $root
Write-Host "Built $(Join-Path $root $packageFile)"
