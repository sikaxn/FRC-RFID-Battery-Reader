#!/bin/sh
# Build against the SystemCore beta SDK, then package only private runtime files.
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$root"
sdk_dir=${SDK_DIR:-/opt/systemcorebeta-aarch64-toolchain}
sdk_dir=$(readlink -f "$sdk_dir")
target=aarch64-buildroot-linux-gnu
sysroot=$sdk_dir/$target/sysroot
prefix=/opt/battery-tag-interface
build_dir=$root/build
vendor=$build_dir/vendor
dist_dir=$root/dist
test -f "$root/web/out/index.html" || {
    echo "Next.js export missing. Run build.ps1 or build web with npm ci && npm run build first." >&2
    exit 1
}

test -x "$sdk_dir/bin/$target-gcc" || {
    echo "SystemCore beta SDK not found at $sdk_dir" >&2
    exit 1
}
test -d "$sysroot" || { echo "SDK sysroot missing: $sysroot" >&2; exit 1; }
test "$(cat "$sdk_dir/share/buildroot/sdk-location")" = "$sdk_dir" || {
    echo "Run $sdk_dir/relocate-sdk.sh before building" >&2
    exit 1
}
for tool in meson ninja flex curl sha256sum ar tar python3; do
    command -v "$tool" >/dev/null || { echo "Missing build tool: $tool" >&2; exit 1; }
done

package_version=$(sed -n 's/^Version: //p' control/control)
driver_version=$(sed -n 's/.*DRIVER_VERSION = "\([^"]*\)".*/\1/p' \
    service/driver-example/src/main/java/frc/robot/drivers/BatteryTracker.java)
web_version=$(python3 -c 'import json; print(json.load(open("web/package.json"))["version"])')
test -n "$package_version" && test "$package_version" = "$driver_version" \
    && test "$package_version" = "$web_version" || {
    echo "Package, web, and robot driver versions must match: $package_version / $web_version / $driver_version" >&2
    exit 1
}

mkdir -p "$vendor" "$dist_dir"
python3 -m pip download 'pyntcore==2027.0.0a7' \
    --platform manylinux_2_39_aarch64 --python-version 313 \
    --implementation cp --abi cp313 --only-binary=:all: \
    --dest "$vendor/pyntcore"
fetch_source() {
    archive=$1
    url=$2
    digest=$3
    if ! (cd "$vendor" && printf '%s  %s\n' "$digest" "$archive" | sha256sum -c --status); then
        curl -fL --retry 3 -o "$vendor/$archive" "$url"
    fi
    (cd "$vendor" && printf '%s  %s\n' "$digest" "$archive" | sha256sum -c)
}
fetch_source pcsc-lite-2.5.1.tar.xz \
    https://pcsclite.apdu.fr/files/pcsc-lite-2.5.1.tar.xz \
    bfcfe38a20afc49849c6bf55325e38f449fc4b26d3923fdc32b969ae41a8741b
fetch_source ccid-1.8.2.tar.xz \
    https://ccid.apdu.fr/files/ccid-1.8.2.tar.xz \
    d74294e23d436546c3e719c95a4da180b17f5e7ffdd36efca53f75351cb0de75

work=$(mktemp -d "$build_dir/work.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT HUP INT TERM
tar -xJf "$vendor/pcsc-lite-2.5.1.tar.xz" -C "$work"
tar -xJf "$vendor/ccid-1.8.2.tar.xz" -C "$work"

# The compiler and sysroot follow systemcore-os-public/crosscomp_examples/cpp.
cat > "$work/cross.ini" <<EOF
[binaries]
c = '$sdk_dir/bin/$target-gcc'
ar = '$sdk_dir/bin/$target-ar'
strip = '$sdk_dir/bin/$target-strip'
pkg-config = '$sdk_dir/bin/pkg-config'

[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'

[properties]
sys_root = '$sysroot'
pkg_config_libdir = ['$sysroot/usr/lib/pkgconfig', '$sysroot/usr/share/pkgconfig']
needs_exe_wrapper = true
EOF

meson setup "$work/pcsc-build" "$work/pcsc-lite-2.5.1" \
    --cross-file "$work/cross.ini" --buildtype release \
    --prefix "$prefix" --libdir lib --sbindir sbin \
    --sysconfdir "$prefix/etc" \
    -Dusbdropdir="$prefix/drivers" \
    -Dserialconfdir="$prefix/etc/reader.conf.d" \
    -Dipcdir=/run/battery-tag-pcscd \
    -Dlibsystemd=false -Dlibudev=true -Dlibusb=false \
    -Dpolkit=false -Dusb=true -Dserial=false -Ddefault_library=shared
meson compile -C "$work/pcsc-build"
meson install -C "$work/pcsc-build" --destdir "$work/pcsc-install"

# CCID needs PC/SC headers and its driver path. Keep this build-only .pc file
# out of the IPK; libusb and zlib still resolve from the SystemCore sysroot.
mkdir -p "$work/pkgconfig"
cat > "$work/pkgconfig/libpcsclite.pc" <<EOF
prefix=$prefix
usbdropdir=$prefix/drivers
serialconfdir=$prefix/etc/reader.conf.d
Name: libpcsclite
Description: PC/SC headers for the Battery Tag CCID build
Version: 2.5.1
Libs:
Cflags:
EOF
PKG_CONFIG_PATH="$work/pkgconfig" meson setup "$work/ccid-build" "$work/ccid-1.8.2" \
    --cross-file "$work/cross.ini" --buildtype release \
    --prefix "$prefix" --libdir lib \
    -Dc_args="-I$work/pcsc-install$prefix/include/PCSC" \
    -Dserial=false -Dudev-rules=false -Denable-extras=false
meson compile -C "$work/ccid-build"
meson install -C "$work/ccid-build" --destdir "$work/ccid-install"

stage=$work/package
mkdir -p "$stage$prefix/app" "$stage$prefix/web" "$stage$prefix/lib" "$stage$prefix/sbin" \
    "$stage$prefix/drivers" "$stage$prefix/licenses" \
    "$stage/etc/systemd/system" "$stage/CONTROL"
python3 -m pip install 'pyntcore==2027.0.0a7' \
    --no-index --find-links "$vendor/pyntcore" \
    --platform manylinux_2_39_aarch64 --python-version 313 \
    --implementation cp --abi cp313 --only-binary=:all: --no-compile \
    --target "$stage$prefix/python"
for file in overlay/opt/battery-tag-interface/app/*.py; do
    sed 's/\r$//' "$file" > "$stage$prefix/app/$(basename "$file")"
done
python3 scripts/bundle-driver-example.py service/driver-example \
    web/out/downloads/battery-tracker-wpilib-example.zip
cp service/NETWORKTABLES.md web/out/downloads/networktables.md
cp -a web/out/. "$stage$prefix/web/"
sed -n 's/^Version: //p' control/control > "$stage$prefix/app/version.txt"
cp -a overlay/opt/battery-tag-interface/icon.png "$stage$prefix/icon.png"
cp -a "$work/pcsc-lite-2.5.1/COPYING" "$stage$prefix/licenses/pcsc-lite-COPYING"
cp -a "$work/ccid-1.8.2/COPYING" "$stage$prefix/licenses/ccid-COPYING"
cp -a "$work/pcsc-install$prefix/sbin/pcscd" "$stage$prefix/sbin/"
cp -a "$work/pcsc-install$prefix/lib/"libpcsclite.so.1* "$stage$prefix/lib/"
cp -a "$work/pcsc-install$prefix/lib/"libpcsclite_real.so.1* "$stage$prefix/lib/"
cp -a "$work/ccid-install$prefix/drivers/ifd-ccid.bundle" "$stage$prefix/drivers/"
# This private CCID instance needs PC_to_RDR_Escape for ACR122U feedback
# without a tag. The distro's CCID configuration is not changed.
python3 - "$stage$prefix/drivers/ifd-ccid.bundle/Contents/Info.plist" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1])
text = path.read_text()
old = '<key>ifdDriverOptions</key>\n\t<string>0x0000</string>'
assert text.count(old) == 1, 'Unexpected CCID Info.plist layout'
path.write_text(text.replace(old, '<key>ifdDriverOptions</key>\n\t<string>0x0001</string>'))
PY
for file in overlay/etc/systemd/system/*.service; do
    sed 's/\r$//' "$file" > "$stage/etc/systemd/system/$(basename "$file")"
done
for file in control/control control/postinst control/prerm control/postrm; do
    sed 's/\r$//' "$file" > "$stage/CONTROL/$(basename "$file")"
done
chmod 0755 "$stage$prefix/app/server.py" "$stage$prefix/sbin/pcscd" \
    "$stage/CONTROL/postinst" "$stage/CONTROL/prerm" "$stage/CONTROL/postrm"
chmod 0644 "$stage$prefix/icon.png" "$stage/etc/systemd/system/"*.service \
    "$stage/CONTROL/control"

for file in "$stage$prefix/sbin/pcscd" "$stage$prefix/lib/libpcsclite.so.1" \
    "$stage$prefix/drivers/ifd-ccid.bundle/Contents/Linux/libccid.so"; do
    "$sdk_dir/bin/$target-readelf" -h "$file" | grep -q 'Machine:.*AArch64' || {
        echo "Not an AArch64 binary: $file" >&2
        exit 1
    }
done

name=$(sed -n 's/^Package: //p' "$stage/CONTROL/control")
version=$(sed -n 's/^Version: //p' "$stage/CONTROL/control")
test -n "$name" && test -n "$version"
output=$dist_dir/${name}_${version}_aarch64.ipk
printf '2.0\n' > "$work/debian-binary"
tar --sort=name --owner=0 --group=0 --numeric-owner \
    -czf "$work/control.tar.gz" -C "$stage/CONTROL" .
tar --sort=name --owner=0 --group=0 --numeric-owner \
    -czf "$work/data.tar.gz" -C "$stage" \
    etc/systemd/system/battery-tag-interface.service \
    etc/systemd/system/battery-tag-pcscd.service \
    opt/battery-tag-interface
rm -f -- "$output"
ar q "$output" "$work/debian-binary" "$work/control.tar.gz" "$work/data.tar.gz"
echo "Built $output"
