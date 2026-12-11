"""Copy compiled IANA zone files into skyscape/data/zoneinfo/. DEV-ONLY: never imported by the add-on.

    python -m pip install tzdata
    python scripts/bundle_zoneinfo.py

Source is the ``tzdata`` pip package (IANA release named in its ``tzdata.zi`` header). Windows ships no
system tz database and Blender's Python has no ``tzdata``, so the add-on carries its own copy.
Only compiled zone files are copied; source tables and index files are left out to stay small.
"""

import os
import shutil
import sys

import tzdata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST = os.path.join(ROOT, "skyscape", "data", "zoneinfo")
SKIP_NAMES = {"tzdata.zi", "zone.tab", "zone1970.tab", "iso3166.tab", "leapseconds", "leap-seconds.list", "SECURITY"}
SKIP_DIRS = {"posix", "right"}


def main() -> int:
    src = os.path.join(os.path.dirname(tzdata.__file__), "zoneinfo")
    if os.path.isdir(DEST):
        shutil.rmtree(DEST)
    total = 0
    for folder, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and d != "__pycache__"]
        rel = os.path.relpath(folder, src)
        for name in files:
            if name in SKIP_NAMES or name.endswith((".py", ".pyc")):
                continue
            target = os.path.normpath(os.path.join(DEST, rel, name))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(folder, name), target)
            total += os.path.getsize(target)
    with open(os.path.join(src, "tzdata.zi"), encoding="ascii") as f:
        version = f.readline().strip()
    with open(os.path.join(DEST, "VERSION"), "w", encoding="ascii") as f:
        f.write(f"{version}\nsource: tzdata pip package {getattr(tzdata, 'IANA_VERSION', '?')}\n")
    print(f"bundled {total / 1024:.0f} KiB to {DEST} ({version})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
