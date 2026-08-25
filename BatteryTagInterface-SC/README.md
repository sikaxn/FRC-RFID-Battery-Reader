# Battery Tag Interface for Systemcore

This package adds an ACR122U-backed battery-tag interface to Systemcore at
`http://<systemcore-ip>:7520/`. It is designed for MIFARE Classic 1K cards
formatted with the NFC Forum NDEF key (`D3F7D3F7D3F7`) or the factory key.
The package tile uses `overlay/usr/share/battery-tag-interface.png`, a cover
derived from the iOS app icon.

## Included dependencies

Systemcore beta 13 has USB support for the ACR122U but does not include its
PC/SC userspace stack. The build script downloads these ARM64 runtime packages
from Debian and embeds their runtime files in the resulting IPK:

- `pcscd` and `libpcsclite` 2.5.1 (PC/SC-Lite)
- `libccid` 1.8.2 (the ACR122U CCID driver)

The third-party `.deb` archives and extracted files are deliberately ignored by
Git (`.vendor/`); only the source/build recipe is committed. The package starts
`pcscd` and `battery-tag-interface` automatically. It does
not install a kernel driver: CCID is a userspace USB driver and the CM5 kernel
already exposes the reader as USB device `072f:2200`.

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

The package is built on Systemcore because it already provides `opkg-build`.
From Windows, run the included helper (PuTTY `pscp.exe`/`plink.exe` required):

```powershell
cd .\BatteryTagInterface-SC
.\build.ps1
```

`build.ps1` downloads missing archives into the ignored `.vendor/` cache,
reuses valid cached archives on later builds, and invokes the target-side build.
This is necessary because the supplied Systemcore currently has no DNS/HTTPS
client support. If building directly on a Systemcore with Internet access, run
`sudo ./build-on-systemcore.sh`; it uses the same cache and only downloads a
missing archive.

Install `battery-tag-interface_1.0.0_aarch64.ipk` in the Systemcore Package
Manager or with `sudo opkg install --force-reinstall <file>.ipk`.

Before a new release, increment `Version:` in `control/control`. `build.ps1`
reads that value and downloads the matching versioned IPK; do not reuse an old
IPK with a newer source tree.

## Verify and troubleshoot

```sh
sudo systemctl status pcscd battery-tag-interface
sudo journalctl -u pcscd -u battery-tag-interface -n 100 --no-pager
lsusb                         # should show 072f:2200 ACS ACR122U
curl http://localhost:7520/api/status
```

If `pcscd` logs `LIBUSB_ERROR_TIMEOUT` during initial reader discovery, unplug
and reconnect the ACR122U (or reset its USB port) and restart `pcscd`. The
driver has successfully initialized when `/api/status` lists `ACS ACR122U PICC
Interface`; a no-card reader then reports `cardPresent: false`.

The app can read/write blocks 4–63 (excluding sector trailers), giving 768
bytes of usable NDEF storage. It deliberately never changes sector trailers or
keys. A card using a different key cannot be read or overwritten.
