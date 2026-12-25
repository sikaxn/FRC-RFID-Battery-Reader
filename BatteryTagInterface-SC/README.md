# Battery Tracker for SystemCore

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
dangling service link. The IPK data archive lists only package-owned paths, so
opkg does not register `.` or shared parent directories such as `/etc` and
`/opt` as package files.

The ACR122U is a userspace USB CCID device (`072f:2200`). The package uses no
kernel module or bus device for battery telemetry.

## Use

Open the package from SystemCore's Package Manager, or browse directly to port
7520. The Next.js interface is exported as static files and served
by the existing Python service. There is no Node.js process on SystemCore.

- **Status** shows the tag record, reader, robot, and service signals, plus a
  rolling event log, authentication failures, successful writes, package
  version, session ID, and instantaneous power. Fields without a live source
  show `—` or `Unavailable`; the optional Java driver is neutral.
- **Battery Tag** reads the card and sets Normal, Practice, Scrap, or Other.
  When the tag is removed, Status and Battery Tag keep the last validated
  battery record visible as read-only data. The UTC/Local control changes only
  displayed times; tag records remain UTC.
- **Tag Maintenance** initializes tags, edits battery records and usage history,
  records manual usage, exports and restores JSON backups, and verifies a
  read-back. Raw NDEF and user-area diagnostics are collapsed under Advanced.
- **Settings** saves operating mode, boot and disable writes, reader
  selection, read-back verification, and logging. Other write triggers are planned.
- **Help** links the phone apps and legacy tag references and downloads the
  bundled WPILib robot example ZIP.

For raw NDEF writing, enter a complete NDEF message in hexadecimal without the
TLV wrapper. The service adds the NDEF TLV and terminator.

## Battery-tag workflow

- **Initialize tag** is the destructive new-card flow: it preserves the card's
  UID, clears MIFARE Classic data blocks, rebuilds the NDEF MAD entry, applies
  the NFC Forum NDEF key, and writes an empty battery record. The team field is
  prefilled from SystemCore's team API and can be changed. Team and battery ID
  suggest a serial such as `5516-003`; the final serial can also be edited.
- **Read battery tag** validates and displays the established schema: serial,
  first-use time, cycle count, status (`0` normal, `1` practice, `2` scrap,
  `3` other), and the newest 14 usage records.
- **Record robot use** appends a robot event; **Record charged** appends a
  charger event and increments cycle count. Both optionally record voltage.
- The record editor supports metadata/history correction. The web interface
  and API reject manual writes while the robot is enabled or its enable state
  is unavailable. Writes are serialized and read-back verification is on by
  default. A shared, persistent limiter permits one tag write operation every
  10 seconds, including initialization, manual, raw, and automatic writes.
  A free write slot is used immediately. Battery record edits and automatic
  usage are queued per tag UID when another write used the slot; newer edits
  merge into the desired record and only that record is written.
  Reader movement or temporary tag removal leaves the queued job intact. It
  resumes only after the same validated UID returns and the robot is disabled.
  Initialization and raw NDEF actions wait for a write slot. A queued write or
  more than five write attempts in a rolling minute shows a Status warning.
- Every non-initialization write validates the current card as a battery tag.
  The first valid tag seen in each SystemCore boot becomes the active UID.
  Swapping to another UID blocks writes until the user explicitly overrides it
  on Battery Tag. Initialization can prepare a compatible blank tag and makes
  it active. The active UID persists across service restarts in the same boot.
  `GET /api/battery/last` returns the last validated UID and battery record
  even when no card is present. This record is stored in
  `/var/lib/battery-tag-interface/last-battery.json` and never authorizes a
  write. NetworkTables keeps the same data published with `Tag/Present=false`
  and `Tag/LastKnown=true`; a new valid tag replaces it when read.
- The ACR122U's automatic card-detection buzzer is disabled when the reader
  connects. Solid green means a tag is ready; solid red with no tag means the
  reader is idle in tag management mode. Solid amber means writing. Slow amber
  pulses mean the service is waiting for a tag or queued work needs attention.
  Fast fault pulses mean a tag, write, driver version, or robot-state fault.
  The Status page gives the exact reason and Help contains the full legend.
  A valid tag gives one short beep, a successful write two short beeps, and a
  tag/read/write fault one long beep (limited to one every 30 seconds).
  Waiting and queued work are silent. Settings has test beep and LED color
  controls that work without a tag. Feedback commands are
  serialized with tag operations; a reader control failure cannot fail a tag
  read or write. `POST /api/reader/feedback` accepts `{ "action": "beep" }`
  or `{ "action": "led", "color": "green" }` (also red, amber, off),
  or `{ "action": "flash", "color": "amber" }` (also red).
  `{ "action": "state" }` reads the reader-reported LED color without changing
  it. With no tag, the ACR122U's automatic tag polling restores its default
  red light. The indicator uses that red as the background for short amber
  pulses rather than continuously reasserting a color. Slow pulses signal a
  wait; fast pulses signal a fault. With a tag present, the light persists and
  commands are sent only when the color or flash phase changes. Tag I/O takes
  priority over light commands; polling remains enabled.
  This uses the private CCID driver's escape option for no-card control and
  does not change the SystemCore-wide PC/SC driver.
- **New usage entry each boot** is on by default in automatic mode. Like the
  ESP32 firmware, the service writes a zeroed robot entry when it detects the
  tag, then updates that entry after disable. A hard power cut leaves the
  initial entry on the tag; on the next boot, the service finishes a saved
  pending entry before allocating the new boot's ID. The shared 10-second
  physical write limit still applies. If the tag's latest usage ID no longer
  matches the saved entry, recovery is skipped and Status warns that the
  battery may have been used elsewhere.

## SystemCore status and time

`GET /api/systemcore/status` returns three independent, read-only signals:

- `robotEnabled.enabled` comes from `/dev/mrccan/enabledro` (`true`, `false`, or
  `null` if unreadable). It does not initialize WPILib HAL.
- `robotService.running` comes from the `robot.service` systemd process state.
  It does not prove that the robot code's periodic loop is healthy.
- `clock.valid` and `clock.source` come from SystemCore's local
  `http://127.0.0.1:4802/api/time` endpoint. `clock_valid` is authoritative;
  an RTC can be valid when `ntp_synced` is false.

`GET /api/systemcore/team` reads the configured team number from
`http://127.0.0.1:4800/api/team` for the initialization form.

The WPILib example in `service/README.md` is copied under `service/`. It uses
the local NetworkTables server on port 6810 to exchange state and optional
voltage, power, or cumulative energy measurements with the Python service.
The bundled robot driver and service check exact version equality in both
directions; the Status page reports a mismatch and ignores incompatible
measurements. Teams using a custom NT client can disable service-side version
enforcement in Settings.
[`service/NETWORKTABLES.md`](service/NETWORKTABLES.md) documents the topics for
teams writing their own client, and Help serves the same guide.

Status and Tag Maintenance refresh these signals every three seconds. Failed reads report
`null` rather than incorrectly treating an unavailable source as disabled or
stopped. Initializing a tag and recording manual usage use the legacy
`0000000000` timestamp when the SystemCore clock is untrusted or its time API
is unavailable. The battery JSON format is unchanged.

Automatic tracking is opt-in in Settings. The service allocates a usage session
when a valid battery tag is present at robot enable. It updates the same usage
entry across enable cycles and writes on confirmed disable, after rechecking
the tag UID and serial. Pending sessions survive service restarts. If the robot
program supplies power or cumulative energy, the service integrates it; if it
supplies voltage, the service tracks minimum voltage. No robot program is
required to track the session itself.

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

Install Node.js on the build PC. Then, from Windows:

```powershell
cd .\BatteryTagInterface-SC
.\build.ps1
```

`build.ps1` runs `npm ci` and exports the Next.js site first. On Linux, build
`web/` with `npm ci && npm run build`, then run `./build-cross.sh` with
`SDK_DIR` set if the SDK is elsewhere. The cross build downloads pinned
PC/SC-Lite and CCID source archives into the ignored
`build/vendor/` cache, verifies their SHA-256 hashes, compiles them with the SDK,
and produces `dist/battery-tag-interface_1.12.0_aarch64.ipk` locally. The build
also stages RobotPy NTCore's Python 3.13 ARM64 wheels under the package's
private directory. It bundles `service/driver-example` as a ZIP served from
Help, omitting local Gradle build output.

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
