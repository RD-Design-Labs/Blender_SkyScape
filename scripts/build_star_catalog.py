"""Build skyscape/data/stars.bin from the Yale Bright Star Catalogue (5th revised ed.). DEV-ONLY.

    python scripts/build_star_catalog.py path/to/bsc5.dat

Source: Hoffleit and Warren, CDS catalogue V/50 (Yale University Observatory, 1991), public domain; the fixed-width
``bsc5.dat`` was fetched from http://tdc-www.harvard.edu/catalogs/bsc5.dat.gz (same data as CDS V/50).
Output: 12-byte header (``b"SKYSTAR1"`` + uint32 star count) then ``count`` records of four little-endian
float32: J2000 RA (degrees), Dec (degrees), V magnitude, B-V colour index. A missing B-V becomes 0.65 (sun-like).
"""

import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "skyscape", "data", "stars.bin")
MAGIC = b"SKYSTAR1"
DEFAULT_BV = 0.65


def parse(path: str) -> list[tuple[float, float, float, float]]:
    stars = []
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            if len(line) < 107 or not line[75:77].strip() or not line[102:107].strip():
                continue  # novae and non-stars carry no position or magnitude
            ra = (int(line[75:77]) + int(line[77:79]) / 60.0 + float(line[79:83]) / 3600.0) * 15.0
            dec = int(line[84:86]) + int(line[86:88]) / 60.0 + int(line[88:90]) / 3600.0
            if line[83] == "-":
                dec = -dec
            mag = float(line[102:107])
            bv_text = line[109:114].strip()
            stars.append((ra, dec, mag, float(bv_text) if bv_text else DEFAULT_BV))
    return stars


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    stars = parse(sys.argv[1])
    stars.sort(key=lambda s: s[2])  # brightest first
    with open(OUT, "wb") as f:
        f.write(MAGIC + struct.pack("<I", len(stars)))
        for record in stars:
            f.write(struct.pack("<4f", *record))
    print(f"wrote {len(stars)} stars, {os.path.getsize(OUT) / 1024:.0f} KiB, to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
