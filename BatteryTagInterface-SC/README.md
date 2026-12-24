# Battery Tag Interface for Systemcore

This package adds an ACR122U-backed battery-tag interface to Systemcore at
`http://<systemcore-ip>:7520/`. It is designed for MIFARE Classic 1K cards
formatted with the NFC Forum NDEF key (`D3F7D3F7D3F7`) or the factory key.
The package tile uses `overlay/opt/battery-tag-interface/icon.png`, a cover
derived from the iOS app icon.

## Runtime and removal safety

The IPK contains PC/SC-Lite 2.5.1 and the CCID 1.8.2 USB driver, compiled
against the SystemCore beta SDK. Its app, daemon, libraries, and CCID driver
live under `/opt/battery-tag-interface`. The only files outside that directory
are two package-owned systemd service units. The daemon uses a private
`/run/battery-tag-pcscd` socket and a private driver directory; it does not
install a kernel module, a global library, or a generic `pcscd.service`.

Before removal, `prerm` stops and disables both package-owned services. The
earlier 1.0.x package left `pcscd.service` enabled, so an uninstall left a
dangling service link.

The ACR122U is a userspace USB CCID device (`072f:2200`). CTRE's CANivore IPKs
provide kernel modules for CAN hardware, so their module loading steps are not
needed here. Their explicit `prerm` cleanup pattern informs this package's
service lifecycle.

## Use

Open the package from Systemcore's Package Manager, or browse directly to port
7520. **Refresh reader test** shows whether PC/SC sees an ACR122U and whether a
card is present. **Read NDEF** returns the UID, raw NDEF message hex, decoded
text record when applicable, and the complete MIFARE user area.

For a raw NDEF write, paste a complete NDEF message in hexadecimal. For example
`D1010B5402656E48656C6C6F` is a Text record containing `Hello`. The app adds
the NDEF TLV and terminator; do not paste the TLV wrapper. The text writer is
useful for the compact JSON battery records used by BatteryTagReader-python.

## Battery-tag workflow

- **Initialize tag** is the destructive new-card flow: it preserves the card's
  UID, clears MIFARE Classic data blocks, rebuilds the NDEF MAD entry, applies
  the NFC Forum NDEF key, and writes an empty battery record.
- **Read battery tag** validates and displays the established schema: serial,
  first-use time, cycle count, status (`0` normal, `1` practice, `2` scrap,
  `3` other), and the newest 14 usage records.
- **Record robot use** appends a robot event; **Record charged** appends a
  charger event and increments cycle count. Both optionally record voltage.
- The JSON editor supports controlled metadata/history correction, while raw
  NDEF tools remain available for interoperability testing.

## Build the IPK

Use the SDK from the
[2027.1.0 SystemCore beta release](https://github.com/LimelightVision/systemcore-os-public/releases/tag/limelightosr-2027.1.0-beta-release-271).
Extract `systemcorebeta-aarch64-toolchain.tar.gz` to
`/opt/systemcorebeta-aarch64-toolchain` in WSL Ubuntu and run its
`relocate-sdk.sh`. This follows the compiler/sysroot setup in
`systemcore-os-public/crosscomp_examples/cpp`. Install the host tools once:

```sh
sudo apt-get install meson ninja-build pkg-config flex curl binutils
```

Then, from Windows:

```powershell
cd .\BatteryTagInterface-SC
.\build.ps1
```

On Linux, run `./build-cross.sh` with `SDK_DIR` set if the SDK is elsewhere.
The build downloads pinned PC/SC-Lite and CCID source archives into the ignored
`.vendor/` cache, verifies their SHA-256 hashes, compiles them with the SDK,
and produces `battery-tag-interface_1.1.0_aarch64.ipk` locally.

Install the IPK in the SystemCore Package Manager or with `sudo opkg install`
on the target.

Before a new release, increment `Version:` in `control/control` and rebuild.
The package filename comes from that value.

## Verify and troubleshoot

```sh
sudo systemctl status battery-tag-pcscd battery-tag-interface
sudo journalctl -u battery-tag-pcscd -u battery-tag-interface -n 100 --no-pager
lsusb                         # should show 072f:2200 ACS ACR122U
curl http://localhost:7520/api/status
```

If `battery-tag-pcscd` logs `LIBUSB_ERROR_TIMEOUT` during initial reader
discovery, unplug and reconnect the ACR122U (or reset its USB port) and restart
`battery-tag-pcscd`. The
driver has successfully initialized when `/api/status` lists `ACS ACR122U PICC
Interface`; a no-card reader then reports `cardPresent: false`.

The app can read/write blocks 4–63 (excluding sector trailers), giving 768
bytes of usable NDEF storage. It deliberately never changes sector trailers or
keys. A card using a different key cannot be read or overwritten.
