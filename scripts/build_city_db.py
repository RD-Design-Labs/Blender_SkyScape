"""Build skyscape/data/cities.csv.gz from GeoNames. DEV-ONLY: the add-on never downloads anything.

    # download once from https://download.geonames.org/export/dump/ :
    #   cities15000.zip (unzip it), admin1CodesASCII.txt, countryInfo.txt
    python scripts/build_city_db.py path/to/folder

Keeps cities of at least 100,000 people plus every national capital (feature code PPLC). GeoNames data is
licensed CC BY 4.0 (credited in README.md). Columns written: name, ascii_name, admin1, country (ISO 3166 code),
lat_deg, lon_deg, elevation_m, tz_name, population. Elevation is GeoNames' elevation, else its digital
elevation model value, else 0 (its -9999 no-data marker becomes 0).
"""

import csv
import gzip
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "skyscape", "data", "cities.csv.gz")
MIN_POPULATION = 100_000


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    src = sys.argv[1]
    admin1 = {}
    with open(os.path.join(src, "admin1CodesASCII.txt"), encoding="utf-8") as f:
        for line in f:
            code, name, _ascii, _id = line.rstrip("\n").split("\t")
            admin1[code] = name
    rows = []
    with open(os.path.join(src, "cities15000.txt"), encoding="utf-8") as f:
        for line in f:
            c = line.rstrip("\n").split("\t")
            population = int(c[14] or 0)
            if population < MIN_POPULATION and c[7] != "PPLC":
                continue
            elevation = int(c[15] or c[16] or 0)
            if elevation <= -500:  # GeoNames' DEM uses -9999 for "no data"
                elevation = 0
            region = admin1.get(f"{c[8]}.{c[10]}", "")
            rows.append([c[1], c[2], region, c[8], c[4], c[5], elevation, c[17], population])
    rows.sort(key=lambda r: -r[8])
    # mtime 0 makes rebuilds byte-identical
    with gzip.GzipFile(OUT, "wb", mtime=0) as raw, io.TextIOWrapper(raw, encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["name", "ascii_name", "admin1", "country", "lat_deg", "lon_deg", "elevation_m", "tz_name", "population"])
        writer.writerows(rows)
    print(f"wrote {len(rows)} cities, {os.path.getsize(OUT) / 1024:.0f} KiB, to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
