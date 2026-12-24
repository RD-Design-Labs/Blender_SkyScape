"""Build skyscape/data/milkyway.exr from NASA's 8K Milky Way map. DEV-ONLY, needs Blender:

    blender --background --factory-startup --python scripts/build_milkyway.py -- path/to/milkyway_2020_8k.exr

Source: NASA SVS "Deep Star Maps 2020", the address in ``skyscape.sky.milkyway_map.SOURCE_URL``. Output: 2048x1024 half float, DWAA,
Linear Rec.709, celestial coordinates. Quality 15 is 437 KB with 10.6% RMS error; 60 is 840 KB with 7.6% and looks the same.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from skyscape.sky.milkyway_map import write_copy

OUT = os.path.join(ROOT, "skyscape", "data", "milkyway.exr")
if not write_copy(sys.argv[sys.argv.index("--") + 1], OUT, width=2048, quality=15):
    sys.exit("Could not convert the map.")
print(f"{OUT}: {os.path.getsize(OUT)} bytes")
