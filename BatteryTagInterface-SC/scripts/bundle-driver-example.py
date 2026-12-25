#!/usr/bin/env python3
"""Create the downloadable WPILib example ZIP from the service source copy."""
from __future__ import annotations

import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

source, destination = map(Path, sys.argv[1:3])
excluded = {".gradle", ".idea", ".vscode", "bin", "build", "out", "__pycache__"}
files = sorted(path for path in source.rglob("*") if path.is_file()
               and not any(part in excluded for part in path.relative_to(source).parts))
if not files:
    raise SystemExit(f"WPILib example is missing: {source}")
destination.parent.mkdir(parents=True, exist_ok=True)
with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
    for path in files:
        name = "battery-tracker-wpilib-example/" + path.relative_to(source).as_posix()
        info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = ZIP_DEFLATED
        info.create_system = 3
        info.external_attr = ((0o100755 if path.name == "gradlew" else 0o100644) << 16)
        archive.writestr(info, path.read_bytes())
print(f"Bundled {len(files)} example files in {destination}")
