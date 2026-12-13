"""Generate the Nishita sky reference for ``tests/test_skymodel.py``. DEV-ONLY: never imported by the add-on.

    blender --background --factory-startup --python-use-system-env --python scripts/make_sky_reference.py

Renders Cycles equirect panoramas of a bare ``ShaderNodeTexSky`` (sun disc off) for both Nishita types, every sun
elevation in ``SUN_ELEVATIONS_DEG`` and both parameter sets in ``PARAM_SETS``, and reads 400 fixed directions per
panorama. Each direction is the exact centre of a panorama pixel (1 sample, a 0.01 px pixel filter), so no image
interpolation enters the reference. The sun sits on +Y (the centre column) at mapping rotation 0, so the azimuth from
the sun is the column's angle from the centre. The sky is mirror-symmetric about the sun's vertical plane, so both
sides are read and their spread is reported as a sanity check.

The disc centre comes from a narrow perspective camera aimed at the sun (5 x 5 px, Blender's minimum is 4; its centre pixel's centre is the optical axis),
rendered with the disc on and off: ``disc_on`` is what the node draws there (disc plus sky), ``disc_off`` the sky alone.

Output: ``tests/data/nishita_reference.json``. Radiance is linear Rec.709 at the node's scale, as Cycles renders it.
"""

import json
import math
import os
import tempfile
import time
from datetime import date

import bpy
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests", "data", "nishita_reference.json")

SUN_ELEVATIONS_DEG = (-8.0, -3.0, 0.5, 4.0, 12.0, 20.0, 30.0, 60.0, 85.0)
PARAM_SETS = (
    {"altitude_m": 0.0, "air_density": 1.0, "aerosol_density": 1.0, "ozone_density": 1.0},
    {"altitude_m": 2000.0, "air_density": 1.0, "aerosol_density": 4.0, "ozone_density": 1.0},
)
SKY_TYPES = ("SINGLE_SCATTERING", "MULTIPLE_SCATTERING")
SUN_SIZE_RAD = math.radians(0.545)
PANO_W, PANO_H = 2048, 1024
N_ELEV, N_AZ = 20, 20  # 400 directions
SEED = 20261212


def _directions() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The fixed sample directions as pixel indices and exact angles (degrees).

    View elevation: 20 rows uniform in s = sign(e) * sqrt(|e|) over -10..90 degrees, plus seeded jitter, so rows crowd
    the horizon. Azimuth from the sun: 20 columns uniform over 0..180 degrees plus seeded jitter. Each is then snapped
    to the nearest pixel centre and the pixel centre's exact angle is recorded."""
    rng = np.random.default_rng(SEED)
    s_lo, s_hi = -math.sqrt(10.0), math.sqrt(90.0)
    s = s_lo + (np.arange(N_ELEV) + rng.uniform(0.15, 0.85, N_ELEV)) / N_ELEV * (s_hi - s_lo)
    elev = np.sign(s) * s * s
    az = (np.arange(N_AZ) + rng.uniform(0.0, 1.0, N_AZ)) / N_AZ * 180.0
    rows = np.clip(np.round((elev + 90.0) / 180.0 * PANO_H - 0.5).astype(int), 0, PANO_H - 1)
    # column offset from the centre column W/2 (whose centre is +0.5 px from straight ahead)
    dcol = np.clip(np.round(az / 360.0 * PANO_W - 0.5).astype(int), 0, PANO_W // 2 - 1)
    elev_exact = (rows + 0.5) / PANO_H * 180.0 - 90.0
    az_exact = (dcol + 0.5) / PANO_W * 360.0
    return rows, dcol, elev_exact, az_exact


def _world(sky_type: str, params: dict):
    w = bpy.data.worlds.new("SkyRef Nishita")
    w.use_nodes = True
    t = w.node_tree
    sky = t.nodes.new("ShaderNodeTexSky")
    sky.sky_type = sky_type
    sky.sun_disc = False
    sky.sun_size = SUN_SIZE_RAD
    sky.sun_intensity = 1.0
    sky.sun_rotation = 0.0
    sky.altitude = params["altitude_m"]
    sky.air_density = params["air_density"]
    sky.aerosol_density = params["aerosol_density"]
    sky.ozone_density = params["ozone_density"]
    t.links.new(sky.outputs[0], t.nodes["Background"].inputs[0])
    t.nodes["Background"].inputs["Strength"].default_value = 1.0
    return w, sky


def _scene(world):
    sc = bpy.data.scenes.new("SkyRef")
    sc.world = world
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 1
    sc.cycles.device = "CPU"
    sc.cycles.use_denoising = False
    sc.cycles.filter_width = 0.01
    sc.cycles.use_adaptive_sampling = False
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "OPEN_EXR"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.image_settings.color_depth = "32"
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.exposure = 0.0
    sc.view_settings.gamma = 1.0

    pano = bpy.data.cameras.new("SkyRef Pano")
    pano.type = "PANO"
    pano.panorama_type = "EQUIRECTANGULAR"
    pano_obj = bpy.data.objects.new("SkyRef Pano", pano)
    pano_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)  # centre column = +Y = the sun's azimuth
    sc.collection.objects.link(pano_obj)

    disc = bpy.data.cameras.new("SkyRef Disc")
    disc.type = "PERSP"
    disc.sensor_fit = "HORIZONTAL"
    disc.sensor_width = 36.0
    disc.lens = 36.0 / (2.0 * math.tan(math.radians(0.05) / 2.0))  # 0.05 degree field
    disc_obj = bpy.data.objects.new("SkyRef Disc", disc)
    sc.collection.objects.link(disc_obj)
    return sc, pano_obj, disc_obj


def _render(sc, w: int, h: int) -> np.ndarray:
    """Render ``sc`` with its active camera; returns (h, w, 3) linear radiance, row 0 = bottom."""
    sc.render.resolution_x, sc.render.resolution_y = w, h
    path = os.path.join(tempfile.mkdtemp(prefix="skyref_"), "r.exr")
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=sc.name)
    img = bpy.data.images.load(path)
    assert tuple(img.size) == (w, h), f"rendered {tuple(img.size)}, expected {(w, h)}"
    px = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(px)
    channels = img.channels
    bpy.data.images.remove(img)
    os.remove(path)
    return px.reshape(h, w, channels)[:, :, :3].astype(np.float64)


def dump_compact(doc: dict) -> str:
    """JSON with one line per top-level key and one line per case (about 450 kB instead of 950 kB indented)."""
    lines = []
    for key, value in doc.items():
        if key == "cases":
            body = ",\n".join("  " + json.dumps(c, separators=(",", ":")) for c in value)
            lines.append(f' "cases": [\n{body}\n ]')
        else:
            lines.append(f" {json.dumps(key)}: {json.dumps(value, separators=(',', ':'))}")
    return "{\n" + ",\n".join(lines) + "\n}\n"


def main() -> None:
    rows, dcol, elev_exact, az_exact = _directions()
    ee, aa = np.meshgrid(elev_exact, az_exact, indexing="ij")
    rr, dd = np.meshgrid(rows, dcol, indexing="ij")
    col_plus = PANO_W // 2 + dd
    col_minus = PANO_W // 2 - 1 - dd  # the mirror pixel: same angle on the other side of the centre line
    cases = []
    t0 = time.perf_counter()
    worst_asym = 0.0
    for sky_type in SKY_TYPES:
        for params in PARAM_SETS:
            world, sky = _world(sky_type, params)
            sc, pano_obj, disc_obj = _scene(world)
            for el_deg in SUN_ELEVATIONS_DEG:
                sky.sun_elevation = math.radians(el_deg)
                sc.camera = pano_obj
                pano = _render(sc, PANO_W, PANO_H)
                plus, minus = pano[rr, col_plus], pano[rr, col_minus]
                lum_p, lum_m = plus.sum(axis=-1), minus.sum(axis=-1)
                up = ee >= 0.0
                asym = float(np.max(np.abs(lum_p - lum_m)[up] / np.maximum(lum_m[up], 1e-6)))
                worst_asym = max(worst_asym, asym)
                # the sun must be in the centre column, not behind the camera
                centre_col = pano[:, PANO_W // 2].sum(axis=-1)
                back_col = pano[:, 0].sum(axis=-1)
                sky_rows = slice(PANO_H // 2, None)
                assert centre_col[sky_rows].max() > back_col[sky_rows].max(), "sun is not at the centre column"

                sky.sun_disc = False
                disc_obj.rotation_euler = (math.radians(90.0 + el_deg), 0.0, 0.0)  # optical axis on the sun centre
                sc.camera = disc_obj
                off = _render(sc, 5, 5)[2, 2]
                sky.sun_disc = True
                on = _render(sc, 5, 5)[2, 2]
                sky.sun_disc = False

                cases.append(
                    {
                        "sky_type": sky_type,
                        **params,
                        "sun_elevation_deg": el_deg,
                        "rgb": [[round(float(c), 7) for c in px] for px in plus.reshape(-1, 3)],
                        "disc_on": [float(c) for c in on],
                        "disc_off": [float(c) for c in off],
                    }
                )
                print(
                    f"SKYREF {sky_type[:6]} alt {params['altitude_m']:6.0f} aer {params['aerosol_density']:.0f} "
                    f"el {el_deg:5.1f}: zenith {pano[-1, PANO_W // 2]} mirror spread {asym * 100:.3f}% "
                    f"disc on {on} off {off} ({time.perf_counter() - t0:.0f} s)",
                    flush=True,
                )
            bpy.data.scenes.remove(sc)
            bpy.data.worlds.remove(world)

    doc = {
        "source": f"Blender {bpy.app.version_string} ShaderNodeTexSky via Cycles",
        "generated": date.today().isoformat(),
        "generator": "scripts/make_sky_reference.py",
        "notes": (
            "Sun disc off for 'rgb'. Directions are exact equirect pixel centres; 'view_elevation_deg' and "
            "'azimuth_from_sun_deg' list them in row-major order (elevation outer). Disc centre with a 0.05 degree "
            "perspective camera on the sun's centre: disc_on = disc plus sky, disc_off = sky. Sun size 0.545 deg, "
            f"intensity 1. Worst mirror spread over the upper hemisphere: {worst_asym * 100:.3f}%."
        ),
        "sun_size_deg": 0.545,
        "view_elevation_deg": [round(float(v), 6) for v in ee.ravel()],
        "azimuth_from_sun_deg": [round(float(v), 6) for v in aa.ravel()],
        "cases": cases,
    }
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(dump_compact(doc))
    print(f"SKYREF wrote {OUT}: {len(cases)} cases in {time.perf_counter() - t0:.0f} s; mirror spread {worst_asym * 100:.3f}%")


main()
