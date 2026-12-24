"""Tests for skyscape.sky.world_nodes and night_nodes: the World shader. Runs only under Blender."""

import json
import math
import os
import tempfile
from dataclasses import replace

import numpy as np
import pytest

from skyscape.constants import OWNED_PROP, owned_name
from skyscape.sky.cloudmodel import build_sky_state

bpy = pytest.importorskip("bpy")

from mathutils import Vector  # isort: skip
from skyscape.sky import night_nodes, world_nodes  # isort: skip
from skyscape.sky.runtime import write_runtime  # isort: skip
from skyscape.sky.skymodel import SUN_SIZE_RAD  # isort: skip
from skyscape.sky.world_nodes import atmosphere_params, build_world, sky_tree, world_runtime  # isort: skip
from skyscape.sky import table_image as tables  # isort: skip
from skyscape.sky.table_image import forget_tables  # isort: skip

pytestmark = pytest.mark.blender

STATE = build_sky_state(0.2, 7)
GC_RA_DEG, GC_DEC_DEG = 266.417, -28.936  # galactic centre, J2000 (Reid and Brunthaler 2004)
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
REFERENCE = os.path.join(os.path.dirname(__file__), "data", "nishita_reference.json")
NO_DISC = {"sun_disc_bottom_rgb": (0.0, 0.0, 0.0), "sun_disc_top_rgb": (0.0, 0.0, 0.0)}


def _dir(az_deg: float, el_deg: float):
    az, el = math.radians(az_deg), math.radians(el_deg)
    return (math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), math.sin(el))


@pytest.fixture
def world():
    w = bpy.data.worlds.new("test world")
    yield w
    bpy.data.worlds.remove(w)


def _values(sun, moon=(0.0, 0.0, -1.0), planets=None, rotation=IDENTITY, quality="draft", state=STATE):
    """Runtime values of a moment; tests write them to the scene they render."""
    return world_runtime(sun, moon, rotation, planets or {}, atmosphere_params(state, quality, 0.0))


def _time(sun_el=40.0, moon=None, planets=None, rotation=IDENTITY):
    return _values(_dir(160.0, sun_el), moon or _dir(200.0, -30.0), planets, rotation)


def _node(world, name):
    return sky_tree(world).nodes[owned_name(name)]


def _snapshot(tree, seen=None):
    """Every node property and input default of ``tree`` and of the node groups it uses, as plain values."""
    seen = set() if seen is None else seen
    out = {}
    for node in tree.nodes:
        for prop in node.bl_rna.properties:
            if prop.type in {"BOOLEAN", "INT", "FLOAT", "STRING", "ENUM"} and prop.identifier not in {"select", "dimensions"}:
                value = getattr(node, prop.identifier)
                out[(tree.name, node.name, prop.identifier)] = tuple(value) if hasattr(value, "__len__") and not isinstance(value, str) else value
            elif prop.type == "POINTER" and prop.identifier in {"image", "node_tree"}:
                ref = getattr(node, prop.identifier)
                out[(tree.name, node.name, prop.identifier)] = None if ref is None else ref.name
        for i, sock in enumerate(node.inputs):
            if hasattr(sock, "default_value"):
                value = sock.default_value
                out[(tree.name, node.name, "in", i)] = tuple(value) if hasattr(value, "__len__") else value
        if node.bl_idname == "ShaderNodeGroup" and node.node_tree is not None and node.node_tree.name not in seen:
            seen.add(node.node_tree.name)
            out.update(_snapshot(node.node_tree, seen))
    out[(tree.name, "links")] = sorted((link.from_node.name, link.from_socket.identifier, link.to_node.name, link.to_socket.identifier) for link in tree.links)
    return out


def test_world_has_expected_tagged_nodes(world):
    world[OWNED_PROP] = True  # a world SkyScape made: Blender's default nodes go too
    build_world(world, STATE, "standard")
    # node pickers (the Sun Position add-on's "Sky Texture" field) list every node of the World: keep it to these three
    assert sorted(n.name for n in world.node_tree.nodes) == [owned_name(n) for n in ("Background", "Output", "Sky")]
    assert world.node_tree.nodes[owned_name("Output")].is_active_output
    nodes = sky_tree(world).nodes
    for name in ("Sky Colour", "Night Mix", "Stars", "Milky Way", "RT moon_direction", "RT sun_direction", "RT night_factor", "Outputs"):
        assert owned_name(name) in nodes, name
    assert all(n.get(OWNED_PROP) for t in (world.node_tree, sky_tree(world)) for n in t.nodes)
    assert "Colour" in _node(world, "Sky Colour").outputs


def test_build_leaves_user_nodes_alone(world):
    build_world(world, STATE, "standard")
    mine = world.node_tree.nodes.new("ShaderNodeValue")
    mine.name = "user value"
    build_world(world, STATE, "high")
    assert "user value" in world.node_tree.nodes
    untagged = sorted(n.name for n in world.node_tree.nodes if not n.get(OWNED_PROP))
    assert untagged == ["Background", "World Output", "user value"]  # a world that is not SkyScape's keeps all of these


def test_time_change_edits_no_node(world):
    """Moving through time writes scene values only: the world tree (and its groups) is identical before and after."""
    build_world(world, STATE, "standard")
    scene = bpy.data.scenes.new("time test")
    scene.world = world
    try:
        write_runtime(scene, _time(sun_el=40.0))
        before = _snapshot(world.node_tree)
        assert write_runtime(scene, _time(sun_el=-5.0, moon=_dir(10.0, 50.0), planets={"venus": (_dir(80.0, 20.0), -4.0)}))
        assert _snapshot(world.node_tree) == before
    finally:
        bpy.data.scenes.remove(scene)


def test_world_runtime_is_pure_values():
    values = _time(sun_el=-5.0, planets={"venus": (_dir(80.0, 20.0), -4.0)}, rotation=((0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))
    assert values["celestial_x"] == (0.0, 1.0, 0.0)  # the first column: celestial X in world axes
    assert values["celestial_pole"] == values["celestial_z"] == (0.0, 0.0, 1.0)
    assert values["planet_venus_strength"] > 0.0
    assert values["planet_mars_strength"] == 0.0 and values["planet_mars_direction"] == (0.0, 0.0, -1.0)
    assert values["sun_disc_bottom_rgb"] == values["sun_disc_top_rgb"] == (0.0, 0.0, 0.0)  # a sun 5 degrees down draws no disc
    assert all(c > 0.0 for field in ("sun_disc_bottom_rgb", "sun_disc_top_rgb") for c in _time(sun_el=30.0)[field])


def test_sun_sits_in_the_requested_direction(world):
    """The sun is where the runtime values say: bright toward the direction, dim 90 degrees away."""
    build_world(world, STATE, "draft")
    for az, el in ((160.0, 40.0), (20.0, 15.0), (300.0, 8.0), (75.0, 25.0)):
        values = _values(_dir(az, el), _dir(0, -60))
        toward, _ = _render_scene(world, _dir(az, el), "CYCLES", values, lens=60.0)
        away, _ = _render_scene(world, _dir(az + 90.0, el), "CYCLES", values, lens=60.0)
        assert _luminance(toward) > 5.0 * _luminance(away), (az, el)


def test_world_has_no_sky_texture_node_and_one_table_image(world):
    """The atmosphere is a precomputed table read by image lookups: no Nishita node recomputing on every world update."""
    build_world(world, STATE, "standard")
    trees = [sky_tree(world), _node(world, "Sky Colour").node_tree]
    assert not [n for t in trees for n in t.nodes if n.bl_idname == "ShaderNodeTexSky"]
    images = {n.image for n in trees[1].nodes if n.bl_idname == "ShaderNodeTexImage"}
    assert len(images) == 1
    image = images.pop()
    assert image.get(OWNED_PROP) and image.name.startswith(owned_name("Sky Table "))
    assert image.colorspace_settings.name == "Non-Color" and image.is_float
    assert tuple(image.size) == (2048, 1024)
    assert trees[1].name.startswith(owned_name("Sky Table Lookup")) and trees[1].get(OWNED_PROP)


def test_unused_table_images_are_removed_on_rebuild_and_others_kept():
    """Owned table images no world uses go on rebuild; a user's image and tables still in use stay."""
    clear = replace(STATE, visibility_km=60.0)
    a, b = bpy.data.worlds.new("table a"), bpy.data.worlds.new("table b")
    mine = bpy.data.images.new("SkyScape Sky Table mine", 4, 4)  # not owned, even with our prefix
    try:
        build_world(a, STATE, "draft")
        build_world(b, clear, "draft")
        image_a = _node(a, "Sky Colour").node_tree.nodes[owned_name("Tile A Texture")].image.name
        image_b = _node(b, "Sky Colour").node_tree.nodes[owned_name("Tile A Texture")].image.name
        assert image_a != image_b
        bpy.data.worlds.remove(a)
        build_world(b, clear, "draft")
        assert image_a not in bpy.data.images
        assert image_b in bpy.data.images
        assert "SkyScape Sky Table mine" in bpy.data.images
    finally:
        for name in ("table a", "table b"):
            if name in bpy.data.worlds:
                bpy.data.worlds.remove(bpy.data.worlds[name])
        bpy.data.images.remove(mine)


@pytest.fixture
def fresh_tables():
    """No table image before or after, whatever other tests left."""

    def drop():
        for image in [i for i in bpy.data.images if i.get(tables.TABLE_KEY_PROP) and not i.users]:
            tables.forget_table(image)
            bpy.data.images.remove(image)

    drop()
    yield
    drop()


def _filled_with(monkeypatch):
    """Records the tiles each fill computes."""
    fills = []
    real = tables.fill_tiles
    monkeypatch.setattr(tables, "fill_tiles", lambda p, t, todo: fills.append(list(todo)) or real(p, t, todo))
    return fills


def test_table_image_is_refilled_when_its_pixels_are_lost(monkeypatch, fresh_tables):
    """Review finding: the fill record keyed on ``as_pointer()`` alone returned a blank image that reused the address
    of the filled one. Blank the pixels in place (same pointer, as after a reload into the freed slot): the next call
    refills; an intact image is not rebuilt."""
    params = atmosphere_params(STATE, "draft", 0.0)
    image = tables.table_image(params)
    stored = image["skyscape_table_probe"]
    assert stored != 0.0 and image.pixels[image[tables.PROBE_INDEX_PROP]] == pytest.approx(stored)
    fills = _filled_with(monkeypatch)
    assert tables.table_image(params) == image and fills == []  # intact: reused
    image.pixels.foreach_set(np.zeros(len(image.pixels), dtype=np.float32))
    pointer = image.as_pointer()
    again = tables.table_image(params)
    assert again.as_pointer() == pointer and len(fills) == 1
    assert again.pixels[again[tables.PROBE_INDEX_PROP]] == pytest.approx(stored)


def test_table_tiles_are_computed_on_demand_and_match_the_whole_table(monkeypatch, fresh_tables):
    """A new atmosphere computes the two tiles the sun needs, a sun that moves on the ones it needs then,
    and ``complete_tables`` the rest. However it was filled, the image ends up with ``build_table``'s values."""
    from skyscape.sky.skytable import build_table, tiles_for

    params = atmosphere_params(STATE, "draft", 0.0)
    fills = _filled_with(monkeypatch)
    noon, evening = math.radians(50.0), math.radians(2.0)
    image = tables.table_image(params, noon)
    assert fills == [sorted(tiles_for(noon))]
    assert not tables.ensure_tiles(image, noon) and len(fills) == 1
    assert tables.ensure_tiles(image, evening)
    assert fills[1] == sorted(tiles_for(evening))
    assert not np.array_equal(_pixels(image), build_table(params))
    tables.complete_tables()
    assert sorted(i for f in fills for i in f) == list(range(64))  # every tile once
    assert np.array_equal(_pixels(image), build_table(params))


def test_background_fill_completes_the_table_and_drops_a_stale_one(monkeypatch, fresh_tables):
    """The timer's work, driven by hand (timers do not run in background Blender): a rested table is filled in a thread; an
    atmosphere that changes meanwhile throws the old tiles away."""
    from skyscape.sky.skytable import build_table

    monkeypatch.setattr(tables, "REST_S", 0.0)
    first, second = (atmosphere_params(replace(STATE, visibility_km=v), "draft", 0.0) for v in (15.0, 45.0))
    image = tables.table_image(first, 0.5)
    assert tables._background_fill() is not None  # starts the worker
    stale = tables._fills[image.session_uid]
    assert tables.table_image(second, 0.5, reuse=image) == image
    assert stale.cancelled
    for _ in range(600):
        if tables._background_fill() is None:
            break
        worker = tables._fills[image.session_uid].worker
        if worker is not None:
            worker.join()
    assert np.array_equal(_pixels(image), build_table(second))
    assert tables._fills[image.session_uid].table is None  # the 32 MB copy is freed


def test_changing_the_atmosphere_of_a_world_that_shares_its_table_leaves_the_other_alone():
    a, b = bpy.data.worlds.new("share a"), bpy.data.worlds.new("share b")
    try:
        build_world(a, STATE, "draft")
        build_world(b, STATE, "draft")
        shared = world_nodes.world_table(a)
        assert world_nodes.world_table(b) == shared
        assert world_nodes.set_atmosphere(a, atmosphere_params(replace(STATE, visibility_km=60.0), "draft", 0.0))
        assert world_nodes.world_table(b) == shared and world_nodes.world_table(a) != shared
        assert world_nodes.set_atmosphere(a, atmosphere_params(STATE, "draft", 0.0))  # back: they share again
        assert world_nodes.world_table(a) == shared
    finally:
        bpy.data.worlds.remove(a)
        bpy.data.worlds.remove(b)


def test_eevee_zenith_has_no_dark_spot(world):
    """EEVEE's Linear image filter mipmaps; at the zenith the azimuth (the in-tile u) jumps between neighbouring pixels,
    so a Linear table read fell to a coarse mip mixing other tiles: a dark spot straight up. The group reads texels with
    Closest and does the bilinear itself. Checked pixel by pixel against Cycles (which never mipmaps), sky only."""
    build_world(world, STATE, "draft")
    values = {**_values(_dir(0.0, 20.0)), "night_factor": 0.0, **NO_DISC}
    scene = bpy.data.scenes.new("zenith test")
    scene.world = world
    write_runtime(scene, values)
    scene.eevee.taa_render_samples = 1
    scene.render.filter_size = 0.0
    scene.cycles.samples = 1
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    scene.cycles.filter_width = 0.01
    cam_data = bpy.data.cameras.new("zenith cam")
    cam_data.angle = math.radians(20.0)
    cam = bpy.data.objects.new("zenith cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.rotation_euler = (math.pi, 0.0, 0.0)  # a camera looks down its -Z: turned over, it looks straight up
    lum = {}
    try:
        for engine in ("CYCLES", "BLENDER_EEVEE"):
            scene.render.engine = engine
            px, size = _render_mean(scene, size=32)
            lum[engine] = px.reshape(size, size, 4)[:, :, :3].sum(axis=2)
    finally:
        _remove_scene(scene)
    ratio = lum["BLENDER_EEVEE"] / lum["CYCLES"]
    assert np.abs(ratio - 1.0).max() < 0.02, (float(ratio.min()), float(ratio.max()))


def test_night_layer_fades_with_sun_elevation(world):
    build_world(world, STATE, "standard")
    link = _node(world, "Night Mix").inputs["Factor"].links[0]
    assert link.from_node.name == owned_name("RT night_factor")
    assert _time(sun_el=10.0)["night_factor"] == pytest.approx(0.0)
    assert _time(sun_el=-18.0)["night_factor"] == pytest.approx(1.0)
    assert 0.0 < _time(sun_el=-5.0)["night_factor"] < 1.0


def _reference_case(sky_type: str, sun_el_deg: float):
    with open(REFERENCE, encoding="utf-8") as fh:
        doc = json.load(fh)
    for case in doc["cases"]:
        if (case["sky_type"], case["sun_elevation_deg"], case["altitude_m"], case["aerosol_density"]) == (sky_type, sun_el_deg, 0.0, 1.0):
            return doc, case
    raise LookupError(sky_type)


@pytest.mark.parametrize("sun_el_deg", [20.0, 0.5])
@pytest.mark.parametrize(("quality", "sky_type"), [("draft", "SINGLE_SCATTERING"), ("standard", "MULTIPLE_SCATTERING")])
def test_table_world_matches_blender_nishita(world, quality, sky_type, sun_el_deg):
    """A Cycles panorama of the table world (sun on +Y) against Blender's own Nishita node at the reference's 400
    directions (``tests/data/nishita_reference.json``): mean relative error at most 3%.

    The panorama has the reference's size, so each direction is an exact pixel centre; only the region holding the
    directions is rendered (border, not cropped). Directions where the reference is black (single scattering's ground)
    are skipped. Sun 0.5 degrees is here too because at 20 degrees the two tiles are so alike that a lookup blending
    them the wrong way round (tile indices swapped) still lands under 3% (about 1%); at 0.5 degrees it is 7 to 10%."""
    doc, case = _reference_case(sky_type, sun_el_deg)
    state = replace(STATE, visibility_km=23.0)  # aerosol density 1, the reference's
    assert atmosphere_params(state, quality, 0.0).aerosol_density == pytest.approx(1.0)
    build_world(world, state, quality)
    width, height = 2048, 1024
    elev = np.asarray(doc["view_elevation_deg"])
    az = np.asarray(doc["azimuth_from_sun_deg"])
    rows = np.round((elev + 90.0) / 180.0 * height - 0.5).astype(int)
    cols = width // 2 + np.round(az / 360.0 * width - 0.5).astype(int)
    scene = _pano_scene(world, _values(_dir(0.0, sun_el_deg), state=state, quality=quality), width, height)
    scene.render.use_border = True
    scene.render.use_crop_to_border = False
    scene.render.border_min_x, scene.render.border_max_x = 0.5, 1.0
    scene.render.border_min_y, scene.render.border_max_y = (rows.min() - 2) / height, 1.0
    try:
        pano = _render_pixels(scene, width, height)
    finally:
        _remove_scene(scene)
    got = pano[rows, cols, :3].sum(axis=1)
    want = np.asarray(case["rgb"]).sum(axis=1)
    lit = want > 1e-4
    assert lit.sum() >= 300
    rel = np.abs(got[lit] - want[lit]) / want[lit]
    print(f"TABLE-VS-NISHITA {sky_type} sun {sun_el_deg}: mean {rel.mean():.4f} p99 {np.percentile(rel, 99):.4f} max {rel.max():.4f} n {lit.sum()}")
    assert float(rel.mean()) <= 0.03, (float(rel.mean()), float(rel.max()))


def _pano_scene(world, values, width, height):
    scene = bpy.data.scenes.new("pano test")
    scene.world = world
    write_runtime(scene, values)
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    scene.cycles.filter_width = 0.01
    scene.cycles.use_adaptive_sampling = False
    scene.view_settings.view_transform = "Standard"
    scene.render.resolution_x, scene.render.resolution_y = width, height
    cam_data = bpy.data.cameras.new("pano cam")
    cam_data.type = "PANO"
    cam_data.panorama_type = "EQUIRECTANGULAR"
    cam = bpy.data.objects.new("pano cam", cam_data)
    cam.rotation_euler = (math.radians(90.0), 0.0, 0.0)  # centre column = +Y
    scene.collection.objects.link(cam)
    scene.camera = cam
    return scene


def _remove_scene(scene):
    cam = scene.camera
    data = cam.data if cam is not None else None
    bpy.data.scenes.remove(scene)
    if cam is not None:
        bpy.data.objects.remove(cam)
        bpy.data.cameras.remove(data)


def _render_pixels(scene, width, height):
    """Render ``scene`` to a float EXR; (height, width, 4), row 0 at the bottom."""
    scene.world.cycles.sampling_method, scene.world.cycles.sample_map_resolution = "MANUAL", 256  # automatic: 20 s a render
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "32"
    path = os.path.join(tempfile.mkdtemp(prefix="skyscape_pano_"), "r.exr")
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=scene.name)
    img = bpy.data.images.load(path)
    try:
        assert tuple(img.size) == (width, height)
        px = np.empty(width * height * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
        os.remove(path)
    return px.reshape(height, width, 4).astype(np.float64)


def test_star_maps_bake_once_and_are_cached(world):
    night_nodes.forget_star_image()
    start = night_nodes.BAKE_COUNT
    first = night_nodes.star_images()
    second = night_nodes.star_images()
    build_world(world, STATE, "draft")
    assert first == second
    assert night_nodes.BAKE_COUNT - start == 1
    for image in first:
        assert image.get(OWNED_PROP) and image.colorspace_settings.name == "Non-Color"
    assert not first[0].use_half_precision  # half floats would move a star by up to its own width


def _pixels(image):
    a = np.empty(image.size[0] * image.size[1] * 4, dtype=np.float32)
    image.pixels.foreach_get(a)
    return a.reshape(image.size[1], image.size[0], 4)


def _equirect_pixel(image, ra_deg, dec_deg):
    """Value at a celestial position; the map has RA 0 in the middle and RA increasing to the left."""
    w, h = image.size
    x = int(((0.5 - ra_deg / 360.0) % 1.0) * w) % w
    y = min(h - 1, max(0, int((0.5 + dec_deg / 180.0) * h)))
    return float(_pixels(image)[y, x, :3].sum())


def test_star_map_puts_sirius_where_sirius_is(world):
    night_nodes.forget_star_image()
    directions, colours = night_nodes.star_images()
    sirius = _equirect_pixel(colours, 101.287, -16.716)
    empty = _equirect_pixel(colours, 101.287 + 8.0, -16.716 + 8.0)
    assert sirius > 5.0 * max(empty, 1e-4)
    assert _equirect_pixel(directions, 101.287, -16.716) == pytest.approx(sum(_celestial(101.287, -16.716)), abs=1e-4)


def _celestial(ra_deg, dec_deg):
    ra, dec = math.radians(ra_deg), math.radians(dec_deg)
    return math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec)


@pytest.mark.parametrize(("ra_deg", "dec_deg"), [(279.235, 38.784), (37.955, 89.264), (222.676, 74.156)], ids=["Vega", "Polaris", "Kochab"])
def test_a_star_is_a_round_dot_smaller_than_the_moon(world, ra_deg, dec_deg):
    """Owner report: stars were stretched toward the celestial pole, and the brightest looked larger than the moon (0.53 degrees)."""
    build_world(world, STATE, "standard")
    size, field = 81, 1.2
    seen = _render_view(world, _celestial(ra_deg, dec_deg), field, size, _values((0.0, 0.0, -1.0)), samples=4).sum(axis=2)
    light = np.where(seen > 0.05 * seen.max(), seen, 0.0)
    y, x = np.mgrid[0:size, 0:size]
    cx, cy = (light * x).sum() / light.sum(), (light * y).sum() / light.sum()
    assert abs(cx - size // 2) < 2.0 and abs(cy - size // 2) < 2.0  # where the catalogue puts it
    cov = np.array([[(light * (x - cx) ** 2).sum(), (light * (x - cx) * (y - cy)).sum()], [(light * (x - cx) * (y - cy)).sum(), (light * (y - cy) ** 2).sum()]])
    small, large = np.sqrt(np.linalg.eigvalsh(cov))
    assert large / small < 1.15, (small, large)
    visible = 2.0 * math.sqrt((seen > 0.03).sum() / math.pi) * field / size  # degrees across
    assert 0.05 < visible < 0.3, visible


def test_milky_way_map_has_its_core_where_the_galactic_centre_is(world):
    """The orientation check for data/milkyway.exr: RA 0 in the middle, RA increasing to the left."""
    build_world(world, STATE, "standard")
    image = _node(world, "Milky Way").image
    assert tuple(image.size) == (2048, 1024) and image.is_float and image.packed_file is not None
    core = _equirect_pixel(image, GC_RA_DEG, GC_DEC_DEG)
    pole = _equirect_pixel(image, 192.859, 27.128)  # north galactic pole: far from the plane
    assert core > 2.0 * pole


def _render_mean(scene, size=32):
    scene.world.cycles.sampling_method, scene.world.cycles.sample_map_resolution = "MANUAL", 256  # automatic: 20 s a render
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    path = os.path.join(tempfile.mkdtemp(prefix="skyscape_test_"), "r.exr")
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=scene.name)
    img = bpy.data.images.load(path)
    try:
        px = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
        img.pixels.foreach_get(px)  # (list(img.pixels) comes back empty here)
    finally:
        bpy.data.images.remove(img)
        os.remove(path)
    return px, size


def _luminance(px):
    rgba = px.reshape(-1, 4)
    return float((0.2126 * rgba[:, 0] + 0.7152 * rgba[:, 1] + 0.0722 * rgba[:, 2]).mean())


def _render_scene(world, look, engine, values, lens=18.0, samples=8):
    scene = bpy.data.scenes.new("test render")
    scene.world = world
    write_runtime(scene, values)
    scene.render.engine = engine
    if engine == "CYCLES":
        scene.cycles.samples = samples
        scene.cycles.device = "CPU"
        scene.cycles.use_denoising = False
    cam_data = bpy.data.cameras.new("test cam")
    cam_data.lens = lens
    cam = bpy.data.objects.new("test cam", cam_data)
    scene.collection.objects.link(cam)
    cam.location = (0.0, 0.0, 0.0)
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = Vector(look).to_track_quat("-Z", "Y")
    scene.camera = cam
    try:
        return _render_mean(scene)
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(cam)
        bpy.data.cameras.remove(cam_data)


@pytest.mark.parametrize("engine", ["CYCLES", "BLENDER_EEVEE"])
def test_world_renders_without_error_in_eevee_and_cycles(world, engine):
    build_world(world, STATE, "draft")
    px, _ = _render_scene(world, _dir(160.0, 30.0), engine, _time(sun_el=40.0), lens=24.0)
    lum = _luminance(px)
    assert math.isfinite(lum) and lum > 0.01


def _moon_light(world, sun, moon):
    """Luminance the moon adds when the camera looks at it: the render with the moon there minus the same view without it."""
    with_moon, _ = _render_scene(world, moon, "CYCLES", _values(sun, moon), lens=2000.0)  # a 1 degree field
    without, _ = _render_scene(world, moon, "CYCLES", _values(sun, (0.0, 0.0, -1.0)), lens=2000.0)
    return _luminance(with_moon) - _luminance(without)


def test_moon_disc_shows_its_phase(world):
    """Full moon (sun on the far side of the sky) is lit; a new moon (sun almost behind it) adds next to nothing."""
    build_world(world, STATE, "draft")
    full = _moon_light(world, _dir(20.0, -30.0), _dir(200.0, 30.0))
    new = _moon_light(world, _dir(20.0, -3.0), _dir(20.0, 3.5))
    assert full > 0.02
    assert full > 20.0 * max(new, 1e-5)


def test_moon_texture_shows_the_near_side_with_north_up(world):
    """Full moon, camera up = lunar north: the render matches the map seen orthographically (north up, Crisium on the right).

    The expected disc is computed from the map pixels directly (lon = atan2(x, z), lat = asin(y)), independent of the nodes;
    a mirrored or flipped map correlates poorly.
    """
    build_world(world, STATE, "standard")
    sun = _dir(180.0, -45.0)
    moon = _dir(0.0, 45.0)
    values = _values(sun, moon, quality="standard")  # identity rotation: celestial north is world +Z (up)
    px, size = _render_scene(world, moon, "CYCLES", values, lens=3200.0, samples=16)
    render = px.reshape(size, size, 4)[:, :, :3].sum(axis=2)[::-1]  # row 0 at the top now
    mp = _pixels(_node(world, "Moon Texture").image)[:, :, :3].sum(axis=2)
    mh, mw = mp.shape
    half_fov = math.atan(18.0 / 3200.0)
    sin_r = math.sin(math.radians(0.2666))
    got, want = [], []
    for row in range(size):
        for col in range(size):
            x = (col + 0.5) / size * 2.0 - 1.0
            y = 1.0 - (row + 0.5) / size * 2.0
            dx, dy = x * math.tan(half_fov) / sin_r, y * math.tan(half_fov) / sin_r  # disc radii
            r2 = dx * dx + dy * dy
            if r2 > 0.7**2:
                continue
            lon = math.atan2(dx, math.sqrt(1.0 - r2))
            lat = math.asin(dy)
            mx = min(mw - 1, int((0.5 + lon / (2 * math.pi)) * mw))
            my = min(mh - 1, int((0.5 + lat / math.pi) * mh))
            got.append(render[row, col])
            want.append(mp[my, mx])
    assert len(got) > 150
    assert np.corrcoef(got, want)[0, 1] > 0.8


def test_the_moon_covers_the_star_behind_it(world):
    """The moon in front of Menkalinan (magnitude 1.9) shows its own face there, without a dot shining through."""
    build_world(world, STATE, "standard")
    look, sun = _celestial(89.882, 44.947), (0.0, 0.0, -1.0)
    clear = _render_view(world, look, 0.2, 21, _values(sun), samples=4).sum(axis=2)
    covered = _render_view(world, look, 0.2, 21, _values(sun, look), samples=4).sum(axis=2)
    assert clear[10, 10] > 5.0 and covered[10, 10] < 0.3 * clear[10, 10], (clear[10, 10], covered[10, 10])


def test_moon_texture_is_the_bundled_map(world):
    build_world(world, STATE, "standard")
    image = _node(world, "Moon Texture").image
    assert image.size[0] == 1024
    assert image.get(OWNED_PROP)


def test_sun_disc_is_seen_by_the_camera_but_does_not_light_the_scene(world):
    """A white ground plane lit by the world alone gets sky light only: the Sun lamp is what lights it (no double lighting).
    A camera aimed at the sun does see the disc."""
    build_world(world, STATE, "draft")
    sun = _dir(0.0, 45.0)
    values = _values(sun, _dir(0, -60))
    no_disc = {**values, **NO_DISC}
    on_sun, _ = _render_scene(world, sun, "CYCLES", values, lens=3000.0)  # a 0.7 degree field around the disc
    sky_only, _ = _render_scene(world, sun, "CYCLES", no_disc, lens=3000.0)
    assert _luminance(on_sun) > 10.0 * _luminance(sky_only)
    scene = bpy.data.scenes.new("ground test")
    scene.world = world
    write_runtime(scene, values)
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    mesh = bpy.data.meshes.new("ground")
    mesh.from_pydata([(-100, -100, 0), (100, -100, 0), (100, 100, 0), (-100, 100, 0)], [], [(0, 1, 2, 3)])
    plane = bpy.data.objects.new("ground", mesh)
    scene.collection.objects.link(plane)
    cam_data = bpy.data.cameras.new("cam")
    cam = bpy.data.objects.new("cam", cam_data)
    cam.location = (0.0, 0.0, 50.0)
    scene.collection.objects.link(cam)
    scene.camera = cam
    try:
        lit = _luminance(_render_mean(scene)[0])
        write_runtime(scene, no_disc)
        dark = _luminance(_render_mean(scene)[0])
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(plane)
        bpy.data.objects.remove(cam)
        bpy.data.meshes.remove(mesh)
        bpy.data.cameras.remove(cam_data)
    assert lit == pytest.approx(dark, rel=0.05)


@pytest.mark.parametrize(("quality", "resolution"), [("draft", "128"), ("standard", "256"), ("high", "512")])
def test_quality_sets_the_world_light_probe_resolution(quality, resolution):
    w = bpy.data.worlds.new("SkyScape Probe Test")
    w[OWNED_PROP] = True
    try:
        build_world(w, build_sky_state(0.5, 5), quality)
        assert w.probe_resolution == resolution
    finally:
        bpy.data.worlds.remove(w)


def test_cycles_light_sampling_map_is_fixed_and_small():
    """Automatic takes the star map's 4096 px and costs Cycles 24 s before every frame (measured; 0.9 s at 512)."""
    w = bpy.data.worlds.new("SkyScape Sampling Test")
    w[OWNED_PROP] = True
    try:
        build_world(w, STATE, "draft")
        assert (w.cycles.sampling_method, w.cycles.sample_map_resolution) == ("MANUAL", world_nodes.LIGHT_SAMPLE_MAP_PX)
    finally:
        bpy.data.worlds.remove(w)


def test_a_world_we_do_not_own_keeps_its_render_settings(world):
    world.probe_resolution = "2048"
    world.cycles.sampling_method = "AUTOMATIC"
    build_world(world, build_sky_state(0.5, 5), "draft")
    assert world.probe_resolution == "2048"
    assert world.cycles.sampling_method == "AUTOMATIC"


# ---------------------------------------------------------------- against Blender's own Sky Texture node, in this file

def _render_view(world, look, angle_deg, size, values=None, samples=16):
    """Cycles render of ``world`` looking along ``look`` (unit, world axes) with a ``angle_deg`` field: (size, size, 3)
    linear radiance in the file's working space, row 0 at the bottom. ``values`` are runtime values (None: none)."""
    scene = bpy.data.scenes.new("node compare")
    scene.world = world
    if values is not None:
        write_runtime(scene, values)
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.filter_width = 0.01
    cam_data = bpy.data.cameras.new("node compare cam")
    cam_data.angle = math.radians(angle_deg)
    cam = bpy.data.objects.new("node compare cam", cam_data)
    scene.collection.objects.link(cam)
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = Vector(look).to_track_quat("-Z", "Y")
    scene.camera = cam
    try:
        px, _ = _render_mean(scene, size=size)
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(cam)
        bpy.data.cameras.remove(cam_data)
    return px.reshape(size, size, 4)[:, :, :3].astype(np.float64)


def _node_world(quality, sun_el_deg, altitude_m=0.0, disc=False):
    """A world holding only Blender's Nishita node (the type ``quality`` uses), sun toward +Y, aerosol density 1."""
    w = bpy.data.worlds.new("live nishita")
    w.use_nodes = True
    sky = w.node_tree.nodes.new("ShaderNodeTexSky")
    sky.sky_type = "SINGLE_SCATTERING" if quality == "draft" else "MULTIPLE_SCATTERING"
    sky.sun_disc = disc
    sky.sun_size = float(SUN_SIZE_RAD)
    sky.sun_elevation = math.radians(sun_el_deg)
    sky.sun_rotation = 0.0
    sky.altitude, sky.air_density, sky.aerosol_density, sky.ozone_density = altitude_m, 1.0, 1.0, 1.0
    w.node_tree.links.new(sky.outputs[0], w.node_tree.nodes["Background"].inputs["Color"])
    return w


CLEAR = replace(STATE, visibility_km=23.0)  # aerosol density 1, like _node_world
NODE_DIRECTIONS = ((5.0, 0.0), (20.0, 60.0), (45.0, 150.0), (10.0, 180.0))  # (view elevation, azimuth from the sun), deg


def _sky_only(sun_el_deg, quality):
    """Runtime values with the sun at ``sun_el_deg`` toward +Y and only the sky: no night layer, disc, moon or planets."""
    return {**_values(_dir(0.0, sun_el_deg), _dir(0.0, -90.0), state=CLEAR, quality=quality), "night_factor": 0.0, **NO_DISC}


def _compare_with_node(quality, sun_el_deg, directions=NODE_DIRECTIONS, altitude_m=0.0):
    """(table world, live node) centre-pixel radiance at each direction, shape (n, 3) each."""
    ours = bpy.data.worlds.new("table world")
    node = _node_world(quality, sun_el_deg, altitude_m)
    try:
        build_world(ours, CLEAR, quality, altitude_m=altitude_m)
        values = _sky_only(sun_el_deg, quality)
        got, want = [], []
        for el, az in directions:
            got.append(_render_view(ours, _dir(az, el), 0.3, 5, values, samples=4)[2, 2])
            want.append(_render_view(node, _dir(az, el), 0.3, 5, samples=4)[2, 2])
    finally:
        bpy.data.worlds.remove(ours)
        bpy.data.worlds.remove(node)
    return np.array(got), np.array(want)


@pytest.fixture
def working_space(request):
    """The file's working colour space for one test (Blender 5: per file, set by an operator), restored afterwards.

    Blender refuses the change while any image has unsaved pixels ("Can't change working space with modified images"),
    and the generated table and star images are such images: they are dropped (and forgotten) first."""

    def switch(space):
        for image in [i for i in bpy.data.images if i.is_dirty]:
            bpy.data.images.remove(image)
        forget_tables()
        night_nodes.forget_star_image()
        if bpy.data.colorspace.working_space != space:
            result = bpy.ops.wm.set_working_color_space(working_space=space, convert_colors=False)
            assert bpy.data.colorspace.working_space == space, result

    switch(request.param)
    yield request.param
    switch("Linear Rec.709")


# Day, golden hour, blue hour. Per channel and direction: relative error at most 5%, mean at most 2.5%. A table left in
# Rec.709 in an ACEScg file misses by 10-50% in red (Task 7: blue hour red 0.47x, golden 1.26x).
@pytest.mark.parametrize("sun_el_deg", [30.0, 3.0, -6.0])
@pytest.mark.parametrize("working_space", ["Linear Rec.709", "ACEScg"], indirect=True)
def test_table_world_matches_the_live_node_in_the_files_working_space(working_space, sun_el_deg):
    got, want = _compare_with_node("standard", sun_el_deg)
    rel = np.abs(got - want) / want
    print(f"WORKING-SPACE {working_space} sun {sun_el_deg}: ratio {np.round(got / want, 4).tolist()}")
    assert float(rel.mean()) <= 0.025 and float(rel.max()) <= 0.05, np.round(got / want, 4).tolist()


# Night below the table's lowest tile (-12 degrees), Rec.709 file: per channel and direction |ours - node| at most
# 6% of the node plus an absolute floor of 2e-5 node units (a millionth-scale radiance, far under the night layer).
NIGHT_REL, NIGHT_FLOOR = 0.06, 2e-5


@pytest.mark.parametrize("sun_el_deg", [-14.0, -16.0, -19.0])
def test_night_sky_follows_the_live_node_below_the_table(sun_el_deg):
    got, want = _compare_with_node("standard", sun_el_deg)
    print(f"NIGHT sun {sun_el_deg}: ours {np.round(got, 7).tolist()} node {np.round(want, 7).tolist()}")
    assert np.all(np.abs(got - want) <= NIGHT_REL * want + NIGHT_FLOOR), np.round(got / want, 3).tolist()


DISC_SITE_M = 56.0  # the add-on's default elevation: the Earth's limb is 0.24 degrees below the horizon there


def _disc_light(world, sun_el_deg, values=None, no_disc=None):
    """Radiance the sun disc adds in a 0.8 degree view centred on it: the render minus the same view without the disc."""
    look = _dir(0.0, sun_el_deg)
    with_disc = _render_view(world, look, 0.8, 48, values)
    if no_disc is None:  # the live node: switch its disc off
        sky = next(n for n in world.node_tree.nodes if n.bl_idname == "ShaderNodeTexSky")
        sky.sun_disc = False
        without = _render_view(world, look, 0.8, 48)
        sky.sun_disc = True
    else:
        without = _render_view(world, look, 0.8, 48, no_disc)
    return with_disc - without


# Peak and summed disc radiance per channel within 3% of the node (measured within 0.3%). The disc drawn with one
# colour and no cut at the Earth's limb was 21% (multiple) / 40% (single scattering) too bright in sum at -0.17 degrees.
@pytest.mark.parametrize("sun_el_deg", [-0.17, 0.5, 4.0])
@pytest.mark.parametrize("quality", ["standard", "draft"])
def test_sun_disc_matches_the_live_node(quality, sun_el_deg):
    ours = bpy.data.worlds.new("table world")
    node = _node_world(quality, sun_el_deg, DISC_SITE_M, disc=True)
    try:
        build_world(ours, CLEAR, quality, altitude_m=DISC_SITE_M)
        params = atmosphere_params(CLEAR, quality, DISC_SITE_M)
        values = {**world_runtime(_dir(0.0, sun_el_deg), _dir(0.0, -90.0), IDENTITY, {}, params), "night_factor": 0.0}
        got = _disc_light(ours, sun_el_deg, values, {**values, **NO_DISC})
        want = _disc_light(node, sun_el_deg)
    finally:
        bpy.data.worlds.remove(ours)
        bpy.data.worlds.remove(node)
    lit = want.sum(axis=(0, 1)) > 1.0  # channels the disc lights at all (a reddened low sun has no blue)
    sums = got.sum(axis=(0, 1))[lit] / want.sum(axis=(0, 1))[lit]
    peaks = got.max(axis=(0, 1))[lit] / want.max(axis=(0, 1))[lit]
    print(f"DISC {quality} sun {sun_el_deg}: sum ratio {np.round(sums, 4).tolist()} peak ratio {np.round(peaks, 4).tolist()}")
    assert np.all(np.abs(sums - 1.0) <= 0.03) and np.all(np.abs(peaks - 1.0) <= 0.03), (sums.tolist(), peaks.tolist())


@pytest.mark.parametrize("space", ["Linear Rec.709", "Linear Rec.2020", "ACEScg"])
def test_opencolorio_supplies_the_working_space_matrix(space):
    """Final review M1: the OCIO route itself (not the hard-coded fallback) gives each working space's D65 XYZ to RGB
    matrix. The known matrices were read from Blender 5.1's config.ocio, an independent source of the same numbers."""
    got = world_nodes._ocio_xyz_to_rgb(space)
    assert got is not None, "OpenColorIO gave no matrix: the sky would rely on the fallback"
    assert np.allclose(np.array(got), np.array(world_nodes._KNOWN_XYZ_TO_RGB[space]), atol=2e-4), np.round(got, 6).tolist()


@pytest.mark.parametrize("known", [True, False], ids=["known_space", "unknown_space"])
def test_colour_matrix_fallback_is_logged(monkeypatch, capsys, known):
    """Final review M1: a fallback (no OCIO matrix) prints a ``SkyScape:`` line, once per working space."""
    space = str(bpy.data.colorspace.working_space)
    monkeypatch.setattr(world_nodes, "_ocio_xyz_to_rgb", lambda _space: None)
    monkeypatch.setattr(world_nodes, "_xyz_to_rgb_cache", {})
    if not known:
        monkeypatch.setattr(world_nodes, "_KNOWN_XYZ_TO_RGB", {})
    world_nodes.working_space_xyz_to_rgb()
    world_nodes.working_space_xyz_to_rgb()
    out = capsys.readouterr().out
    assert out.count("SkyScape:") == 1 and space in out, out
    assert ("unknown working space" in out) is not known
