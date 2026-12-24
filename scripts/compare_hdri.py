"""Dev-only: SkyScape panoramas beside 360-degree sky photographs (HDRIs), with the same measurements taken of both.

Needs Blender 5.3 or later: older versions accept the panoramic camera in EEVEE and silently render a perspective view.
Run: blender --background --factory-startup --python scripts/compare_hdri.py -- HDRI_FOLDER TAG [case ...]
The photographs are not part of the repository: Poly Haven's "puresky" 4K EXRs, named as in ``CASES``. Their lowest few
degrees are painted in, so nothing is measured below 6 degrees; the sun height is the photograph's, the Sky Condition a
match by eye. Small copies are kept in scratch/hdri. Writes scratch/hdri/compare_<TAG>_<first case>.png: the photograph,
then SkyScape with two seeds, each with the sun in the middle and exposed for its own median sky.

Measured 12 to 60 degrees up and more than 50 degrees of azimuth from the sun: ``blue`` = blue / red of the bluest sky;
``share`` = part of the sky that is cloud (greyer than half way from that blue to neutral); ``cloud/sky`` = luminance of
cloud over blue sky at the 10th, 50th and 90th percentile; ``cloud B/R`` = blue / red of the median cloud; ``low/high`` =
median luminance 6-10 degrees up over 40-60 degrees up.
"""

import math
import os
import sys

sys.path.insert(0, ".")
import bpy
import numpy as np

from skyscape.astro.coords import horizontal_to_direction as hd
from skyscape.constants import OWNED_PROP
from skyscape.sky.cloud_nodes import build_clouds, clouds_runtime, layers_runtime
from skyscape.sky.cloudmodel import build_sky_state, effective_cloud_cover
from skyscape.sky.runtime import write_runtime
from skyscape.sky.world_nodes import atmosphere_params, build_world, sky_tree, world_runtime

CASES = {  # photograph: (sun elevation in degrees, Sky Condition)
    "autumn_field": (29.0, 0.05),
    "kloofendal_48d_partly_cloudy": (48.0, 0.4),
    "sunflowers": (43.0, 0.45),
    "kloppenheim_06": (4.7, 0.4),
    "citrus_orchard": (7.6, 0.8),
    "farm_field": (50.0, 0.6),
}
SEEDS = (5, 8)
WIDTH, HEIGHT = 1024, 512
LUMINANCE = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
OUT = os.path.abspath("scratch/hdri")


def photograph(folder: str, name: str) -> np.ndarray:
    """The photograph at WIDTH x HEIGHT, row 0 at the bottom, turned so that its brightest point is in the middle."""
    small = os.path.join(OUT, f"{name}.npy")
    if not os.path.exists(small):
        image = bpy.data.images.load(os.path.join(folder, f"{name}_puresky_4k.exr"))
        image.colorspace_settings.name = "Linear Rec.709"
        w, h = image.size
        pixels = np.empty(w * h * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        bpy.data.images.remove(image)
        f = w // WIDTH
        reduced = pixels.reshape(h, w, 4)[..., :3].reshape(HEIGHT, f, WIDTH, f, 3).mean((1, 3))
        x = int((reduced[HEIGHT // 2 :] @ LUMINANCE).max(axis=0).argmax())
        np.save(small, np.roll(reduced, WIDTH // 2 - x, axis=1))
    return np.load(small)


def measure(label: str, sky: np.ndarray) -> None:
    elevation = (np.arange(HEIGHT) + 0.5) / HEIGHT * 180.0 - 90.0
    azimuth = np.abs((np.arange(WIDTH) + 0.5) / WIDTH * 360.0 - 180.0)
    part = sky[(elevation > 12) & (elevation < 60)][:, azimuth > 50].reshape(-1, 3)
    lum, ratio = part @ LUMINANCE, part[:, 2] / np.maximum(part[:, 0], 1e-6)
    bluest = float(np.percentile(ratio, 97))
    cloud = ratio < 0.5 * bluest + 0.5
    blue = float(np.median(lum[ratio > 0.75 * bluest]))
    p10, p50, p90 = np.percentile(lum[cloud], (10, 50, 90)) / blue if cloud.sum() > 200 else (math.nan,) * 3
    tint = np.median(ratio[cloud]) if cloud.any() else math.nan
    rows = sky @ LUMINANCE
    low, high = (np.median(rows[(elevation > a) & (elevation < b)]) for a, b in ((6, 10), (40, 60)))
    print(f"MEASURE {label:48s} blue {bluest:5.2f}  share {cloud.mean():.2f}  cloud/sky {p10:.2f} {p50:.2f} {p90:.2f}  cloud B/R {tint:.2f}  low/high {low / high:.2f}")


def tonemapped(sky: np.ndarray) -> np.ndarray:
    v = sky[HEIGHT // 2 - 20 :] / (4.0 * np.median(sky[HEIGHT // 2 :] @ LUMINANCE))
    return np.clip(1.25 * v / (1.0 + v), 0.0, 1.0) ** (1.0 / 2.2)


def panorama(scene, elevation_deg: float, condition: float, seed: int, name: str) -> tuple[np.ndarray, str]:
    sun, quality = hd(0.0, elevation_deg), "standard"
    world = bpy.data.worlds.new("SkyScape World")
    world[OWNED_PROP] = True
    scene.world = world
    state = build_sky_state(condition, seed)
    params = atmosphere_params(state, quality, 0.0)
    build_world(world, state, quality, 0.0, math.radians(elevation_deg))
    build_clouds(sky_tree(world), quality)
    values = world_runtime(sun, (0.0, 0.0, -1.0), IDENTITY, {}, params) | layers_runtime(state.layers, quality, 1800.0, sun)
    write_runtime(scene, values | clouds_runtime(1800.0, sun, params, effective_cloud_cover(state)))
    path = os.path.join(OUT, f"{name}_{seed}.exr")
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(path)
    pixels = np.empty(WIDTH * HEIGHT * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    bpy.data.worlds.remove(world)
    return pixels.reshape(HEIGHT, WIDTH, 4)[..., :3], "+".join(layer.kind for layer in state.layers)


def main() -> None:
    if bpy.app.version < (5, 3, 0):
        raise SystemExit("compare_hdri.py needs Blender 5.3 or later: no panoramas in EEVEE before it")
    folder, tag, *names = sys.argv[sys.argv.index("--") + 1 :]
    names = names or list(CASES)
    os.makedirs(OUT, exist_ok=True)
    scene = bpy.context.scene
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    data = bpy.data.cameras.new("panorama")
    data.type, data.panorama_type = "PANO", "EQUIRECTANGULAR"
    camera = bpy.data.objects.new("panorama", data)
    camera.rotation_euler = (math.pi / 2.0, 0.0, 0.0)  # north, where the sun is put, in the middle
    scene.collection.objects.link(camera)
    scene.camera = camera
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = 16
    scene.render.resolution_x, scene.render.resolution_y = WIDTH, HEIGHT
    scene.render.image_settings.file_format = "OPEN_EXR"
    rows = []
    for name in names:
        elevation, condition = CASES[name]
        photo = photograph(folder, name)
        measure(f"PHOTO {name}", photo)
        row = [tonemapped(photo)]
        for seed in SEEDS:
            sky, kinds = panorama(scene, elevation, condition, seed, f"{tag}_{name}")
            measure(f"  {condition} {kinds}"[:48], sky)
            row.append(tonemapped(sky))
        rows.append(np.concatenate(row, axis=1)[::2, ::2])
    sheet = np.concatenate(rows[::-1], axis=0)
    pixels = np.ones((*sheet.shape[:2], 4), dtype=np.float32)
    pixels[..., :3] = sheet
    image = bpy.data.images.new("sheet", sheet.shape[1], sheet.shape[0])
    image.pixels.foreach_set(pixels.ravel())
    image.filepath_raw, image.file_format = os.path.join(OUT, f"compare_{tag}_{names[0]}.png"), "PNG"
    image.save()


main()
