#!/bin/sh
# Build on a Systemcore, which includes opkg-build. Run from this directory.
set -eu
name=$(sed -n 's/^Package: //p' control/control)
version=$(sed -n 's/^Version: //p' control/control)
test -n "$name" && test -n "$version"
stage=.package-stage/"$name"
vendor=.vendor
rm -rf .package-stage
mkdir -p "$stage"/CONTROL "$vendor"

# Systemcore beta 13 omits PC/SC and the ACR122U's CCID driver. Keep the
# archives out of the repository; retrieve known ARM64 releases at build time.
fetch_deb() {
    file=$1
    url=$2
    test -f "$vendor/$file" || wget -q -O "$vendor/$file" "$url"
}
unpack_deb() {
    file=$1
    dir="$vendor/${file%.deb}"
    rm -rf "$dir"
    mkdir -p "$dir"
    (cd "$dir" && ar x "../$file" && tar -xJf data.tar.xz)
}
fetch_deb libccid_1.8.2-1_arm64.deb https://deb.debian.org/debian/pool/main/c/ccid/libccid_1.8.2-1_arm64.deb
fetch_deb libpcsclite1_2.5.1-1_arm64.deb https://deb.debian.org/debian/pool/main/p/pcsc-lite/libpcsclite1_2.5.1-1_arm64.deb
fetch_deb pcscd_2.5.1-1_arm64.deb https://deb.debian.org/debian/pool/main/p/pcsc-lite/pcscd_2.5.1-1_arm64.deb
fetch_deb libpolkit-gobject-1-0_127-3_arm64.deb https://deb.debian.org/debian/pool/main/p/policykit-1/libpolkit-gobject-1-0_127-3_arm64.deb
for deb in "$vendor"/*.deb; do unpack_deb "$(basename "$deb")"; done

cp -a overlay/. "$stage"/
cp -a control/. "$stage"/CONTROL/
mkdir -p "$stage"/usr/lib "$stage"/usr/sbin "$stage"/etc/reader.conf.d
cp -a "$vendor/libccid_1.8.2-1_arm64/usr/lib/pcsc" "$stage"/usr/lib/
cp -a "$vendor/libccid_1.8.2-1_arm64/etc/libccid_Info.plist" "$stage"/etc/
cp -a "$vendor/libccid_1.8.2-1_arm64/etc/reader.conf.d/." "$stage"/etc/reader.conf.d/
cp -a "$vendor/libpcsclite1_2.5.1-1_arm64/usr/lib/aarch64-linux-gnu/." "$stage"/usr/lib/
cp -a "$vendor/pcscd_2.5.1-1_arm64/usr/sbin/pcscd" "$stage"/usr/sbin/
cp -a "$vendor/libpolkit-gobject-1-0_127-3_arm64/usr/lib/aarch64-linux-gnu/." "$stage"/usr/lib/
cp -a "$vendor/libccid_1.8.2-1_arm64/etc/libccid_Info.plist" "$stage"/usr/lib/pcsc/drivers/ifd-ccid.bundle/Contents/Info.plist
chmod 0755 "$stage"/usr/local/bin/battery-tag-interface/server.py "$stage"/usr/sbin/pcscd
chmod 0755 "$stage"/CONTROL/postinst "$stage"/CONTROL/prerm "$stage"/CONTROL/postrm
opkg-build "$stage" .
mv "$name"_*.ipk "$name"_"$version"_aarch64.ipk
echo "Built $name"_"$version"_aarch64.ipk
