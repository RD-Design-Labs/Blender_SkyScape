"""Tests for skyscape.sky.shadow_plane: the invisible plane that casts moving cloud shadows. Runs only under Blender."""

import math
import os
import tempfile

import numpy as np
import pytest

from skyscape.constants import OWNED_PROP
from skyscape.sky.cloudmodel import CloudLayer
from skyscape.sky.lighting import sun_light

bpy = pytest.importorskip("bpy")

from mathutils import Vector  # isort: skip
from skyscape.sky.scene_setup import create_sky, remove_sky  # isort: skip
from skyscape.sky.shadow_plane import set_shadow_layers, update_shadow_plane  # isort: skip
from skyscape.sky import shadow_plane  # isort: skip
from skyscape.sky.sun_light import SunOverrides, apply_sun_light  # isort: skip

pytestmark = pytest.mark.blender


_layers: dict[str, tuple] = {}  # user scene name -> (layers, quality) of its plane, for ``_advance``


def build_shadow_plane(handle, layers, quality):
    shadow_plane.build_shadow_plane(handle, layers, quality)
    _layers[handle.user_scene.name] = (layers, quality)


class FakeContext:
    def __init__(self, scene):
        self.scene = scene
        self.window = None


def _dir(az, el):
    a, e = math.radians(az), math.radians(el)
    return (math.cos(e) * math.sin(a), math.cos(e) * math.cos(a), math.sin(e))


def _layer(kind="cumulus", coverage=0.55, wind=15.0, from_deg=270.0, altitude=1500.0, seed=4):
    return CloudLayer(kind, altitude, 600.0, coverage, wind, from_deg, seed)


@pytest.fixture
def rig():
    """A user scene with a ground plane, a camera 60 m up looking down, and the sky in current-scene mode."""
    scene = bpy.data.scenes.new("shadow user")
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 24
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    scene.cycles.use_adaptive_sampling = False
    scene.render.resolution_x = scene.render.resolution_y = 32
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    mesh = bpy.data.meshes.new("ground")
    mesh.from_pydata([(-6000, -6000, 0), (6000, -6000, 0), (6000, 6000, 0), (-6000, 6000, 0)], [], [(0, 1, 2, 3)])
    ground_mat = bpy.data.materials.new("ground diffuse")  # plain diffuse: the default surface has view-dependent specular
    ground_mat.use_nodes = True
    nodes = ground_mat.node_tree.nodes
    nodes.clear()
    diffuse = nodes.new("ShaderNodeBsdfDiffuse")
    out = nodes.new("ShaderNodeOutputMaterial")
    ground_mat.node_tree.links.new(diffuse.outputs[0], out.inputs["Surface"])
    mesh.materials.append(ground_mat)
    ground = bpy.data.objects.new("ground", mesh)
    scene.collection.objects.link(ground)
    cam_data = bpy.data.cameras.new("cam")
    cam_data.angle = math.radians(50.0)
    cam_data.clip_end = 1.0e5  # the default 1 km would clip the plane at cloud height
    cam = bpy.data.objects.new("cam", cam_data)
    cam.location = (0.0, 0.0, 60.0)  # looks straight down by default: right = +X, up = +Y
    scene.collection.objects.link(cam)
    scene.camera = cam
    handle = create_sky(FakeContext(scene), "current_scene")
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0  # light the ground by the sun alone
    yield scene, handle, cam
    remove_sky(FakeContext(scene))
    bpy.data.objects.remove(ground)
    bpy.data.objects.remove(cam)
    bpy.data.meshes.remove(mesh)
    bpy.data.materials.remove(ground_mat)
    bpy.data.cameras.remove(cam_data)
    bpy.data.scenes.remove(scene)
    for mat in [m for m in bpy.data.materials if m.get(OWNED_PROP)]:
        bpy.data.materials.remove(mat)
    for group in [g for g in bpy.data.node_groups if g.get(OWNED_PROP)]:
        bpy.data.node_groups.remove(group)


def _advance(handle, seconds, sun_direction):
    """The per-frame path for the shadow: the plane's location and the pattern on its corners."""
    update_shadow_plane(handle, *_layers[handle.user_scene.name], seconds, sun_direction)


def _render(scene):
    path = os.path.join(tempfile.mkdtemp(prefix="skyscape_shadow_"), "r.exr")
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=scene.name)
    img = bpy.data.images.load(path)
    px = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    os.remove(path)
    n = scene.render.resolution_x
    return px.reshape(n, n, 4)[:, :, :3].sum(axis=2)[::-1]  # row 0 is the top (+Y)


def _light(handle, el=60.0, cover=0.0, az=180.0):
    d = _dir(az, el)
    apply_sun_light(handle.sun, sun_light(el, cover), d, SunOverrides())
    return d


def _contrast(img):
    return float(img.std() / max(img.mean(), 1e-9))


def test_plane_is_invisible_to_camera_but_casts_shadow(rig):
    scene, handle, cam = rig
    cam.data.angle = math.radians(120.0)  # from high up several 1.1 km cloud features fit in the view
    cam.location = (0.0, 0.0, 1000.0)
    d = _light(handle)
    layers = (_layer(),)
    build_shadow_plane(handle, layers, "draft")
    _advance(handle, 0.0, d)
    ground = _render(scene)
    assert _contrast(ground) > 0.15  # sun-lit ground with shadow patches
    # The same ground without the shadow rays seeing the plane is uniformly lit.
    handle.shadow_plane.visible_shadow = False
    assert _contrast(_render(scene)) < 0.02
    handle.shadow_plane.visible_shadow = True

    # Look up at the plane from below with its blocker swapped for a white emitter: only camera visibility decides whether it shows.
    tree = handle.shadow_plane.data.materials[0].node_tree
    emitter = tree.nodes.new("ShaderNodeEmission")
    emitter.inputs["Strength"].default_value = 10.0
    tree.links.new(emitter.outputs[0], tree.nodes["SkyScape Shadow Mix"].inputs[2])
    for link in list(tree.nodes["SkyScape Shadow Mix"].inputs["Fac"].links):
        tree.links.remove(link)
    tree.nodes["SkyScape Shadow Mix"].inputs["Fac"].default_value = 1.0  # solid, so the probe cannot miss a gap
    cam.rotation_euler = (math.pi, 0.0, 0.0)
    assert _render(scene).max() < 1e-6  # invisible: just the black world
    handle.shadow_plane.visible_camera = True
    assert _render(scene).max() > 1.0  # the probe itself works
    handle.shadow_plane.visible_camera = False
    tree.nodes.remove(emitter)
    cam.rotation_euler = (0.0, 0.0, 0.0)


def _shift(a, b):
    a = a - a.mean()
    b = b - b.mean()
    corr = np.fft.ifft2(np.fft.fft2(b) * np.conj(np.fft.fft2(a))).real
    dy, dx = np.unravel_index(corr.argmax(), corr.shape)
    n = a.shape[0]
    return (dx - n if dx > n // 2 else dx), (dy - n if dy > n // 2 else dy)


def test_shadow_moves_with_the_wind_clock(rig):
    scene, handle, cam = rig
    cam.data.angle = math.radians(120.0)  # cloud features are 1.1 km: from high up several fit in the view
    cam.location = (0.0, 0.0, 1000.0)
    d = _light(handle, el=89.0)  # nearly overhead: the shadow lies straight below its cloud
    build_shadow_plane(handle, (_layer(wind=20.0, from_deg=270.0, coverage=0.5),), "draft")
    _advance(handle, 0.0, d)
    a = _render(scene)
    _advance(handle, 10.0, d)  # 200 m east of where it was
    again = _render(scene)
    _advance(handle, 0.0, d)
    back = _render(scene)
    assert np.abs(a - back).max() < 1e-4
    assert np.abs(a - again).mean() > 0.01 * a.mean()


def test_shadow_drifts_the_way_the_wind_blows(rig):
    scene, handle, cam = rig
    cam.data.angle = math.radians(120.0)  # cloud features are 1.1 km: look from high up so several fit in the view
    cam.location = (0.0, 0.0, 1000.0)
    d = _light(handle, el=89.0)
    build_shadow_plane(handle, (_layer(wind=20.0, from_deg=270.0, coverage=0.5, altitude=1500.0),), "draft")
    _advance(handle, 0.0, d)
    a = _render(scene)
    _advance(handle, 15.0, d)  # 300 m east
    b = _render(scene)
    dx, dy = _shift(a, b)
    assert dx > 0 and abs(dy) <= 1


def test_overcast_shadow_is_broad_and_dim(rig):
    scene, handle, cam = rig
    cam.location = (0.0, 0.0, 600.0)
    cam.data.angle = math.radians(120.0)
    d = _light(handle, el=70.0, cover=0.0)
    build_shadow_plane(handle, (_layer(kind="stratocumulus", coverage=0.5, altitude=1500.0),), "draft")
    _advance(handle, 0.0, d)
    broken_img = _render(scene)
    broken = _contrast(broken_img)
    d = _light(handle, el=70.0, cover=1.0)  # overcast: dim beam and a 60 degree wide sun
    build_shadow_plane(handle, (_layer(kind="stratus", coverage=1.0, altitude=800.0),), "draft")
    _advance(handle, 0.0, d)
    overcast_img = _render(scene)
    assert overcast_img.mean() < 0.4 * broken_img.mean()  # dim
    assert _contrast(overcast_img) < 0.5 * broken  # broad: no hard patches


def test_plane_follows_camera_within_tolerance(rig):
    _scene, handle, cam = rig
    build_shadow_plane(handle, (_layer(altitude=1500.0),), "draft")
    up = (0.0, 0.0, 1.0)
    for pos in ((0.0, 0.0, 60.0), (1234.5, -987.0, 60.0), (-5000.0, 20000.0, 100.0)):
        cam.location = pos
        _scene.view_layers[0].update()
        _advance(handle, 0.0, up)
        plane = handle.shadow_plane
        assert (plane.location.x, plane.location.y) == pytest.approx(pos[:2], abs=1e-3)
        assert plane.location.z == pytest.approx(1500.0)
    # Sun at 45 degrees from the south: the plane centre sits where the ray from the ground point meets cloud height.
    cam.location = (100.0, 200.0, 60.0)
    _scene.view_layers[0].update()
    d = _dir(180.0, 45.0)
    _advance(handle, 0.0, d)
    expected = Vector((100.0, 200.0)) + Vector((d[0], d[1])) / d[2] * (1500.0 - 60.0)
    assert (handle.shadow_plane.location.x, handle.shadow_plane.location.y) == pytest.approx(tuple(expected), abs=1e-3)


def test_no_shadow_layers_makes_a_clear_plane(rig):
    scene, handle, _cam = rig
    d = _light(handle)
    build_shadow_plane(handle, (_layer("cirrus", altitude=9000.0),), "draft")  # cirrus casts no shadow
    _advance(handle, 0.0, d)
    assert _contrast(_render(scene)) < 0.02


def test_two_scenes_keep_their_own_shadow_materials():
    """Review finding: building scene B's shadow plane removed scene A's material, so A's per-frame update raised."""
    import types

    from skyscape.sky.cloudmodel import CloudLayer
    from skyscape.sky.scene_setup import create_sky, remove_sky
    from skyscape.sky.shadow_plane import update_shadow_plane

    layers = (CloudLayer("cumulus", 1500.0, 600.0, 0.5, 10.0, 270.0, 3),)
    scene_a = bpy.data.scenes.new("Shadow A")
    scene_b = bpy.data.scenes.new("Shadow B")
    ctx_a, ctx_b = types.SimpleNamespace(scene=scene_a, window=None), types.SimpleNamespace(scene=scene_b, window=None)
    try:
        handle_a, handle_b = create_sky(ctx_a), create_sky(ctx_b)
        build_shadow_plane(handle_a, layers, "draft")
        build_shadow_plane(handle_b, layers, "draft")
        update_shadow_plane(handle_a, layers, "draft", 10.0, (0.0, 0.6, 0.8))  # raised AttributeError before the fix
        assert handle_a.shadow_plane.data.materials[0] != handle_b.shadow_plane.data.materials[0]
    finally:
        remove_sky(ctx_a)
        remove_sky(ctx_b)
        bpy.data.scenes.remove(scene_a)
        bpy.data.scenes.remove(scene_b)


def test_plane_is_64_km_and_keeps_the_camera_10_km_inside_at_low_sun(rig):
    """64 km across (a power of two, reaches the ~30 km a low sun throws shadows); its slide toward a low sun under high cloud is
    capped so the camera stays at least 10 km from the edge."""
    scene, handle, cam = rig
    build_shadow_plane(handle, (_layer(altitude=4000.0),), "draft")
    cam.location = (0.0, 0.0, 0.0)
    scene.view_layers[0].update()
    _advance(handle, 0.0, _dir(90.0, 3.0))
    plane = handle.shadow_plane
    scene.view_layers[0].update()
    assert tuple(plane.dimensions[:2]) == pytest.approx((64000.0, 64000.0), rel=1e-6)
    offset = math.hypot(plane.location.x, plane.location.y)
    assert 32000.0 - offset >= 10000.0 - 1e-3


def test_shadow_still_lines_up_with_clouds_at_low_sun(rig):
    """Sun 15 degrees up: an upper layer reached through the plane of a lower one (the shift (sx, sy, 0) * rise / sz, computed
    in nodes from the runtime sun) throws the same ground shadow as that layer on a plane of its own at its altitude."""
    scene, handle, cam = rig
    cam.location = (0.0, 0.0, 500.0)
    cam.data.angle = math.radians(120.0)
    scene.view_layers[0].update()
    d = _light(handle, el=15.0, az=200.0)
    # A point sun: a penumbra widens with the occluder's distance, and a plane at 1500 m standing in for cloud at 3000 m
    # throws a sharper one by design; the pattern's position is what this checks.
    handle.sun.data.angle = 0.0
    upper = _layer(coverage=0.5, altitude=3000.0, seed=9)
    build_shadow_plane(handle, (upper,), "draft")  # the reference: the plane at the layer's own altitude
    _advance(handle, 30.0, d)
    alone = _render(scene)
    assert _contrast(alone) > 0.1  # a patchy shadow, so a misplaced pattern would show
    lower = _layer(coverage=0.0, altitude=1500.0, seed=2)  # casts nothing, but puts the plane at 1500 m
    build_shadow_plane(handle, (lower, upper), "draft")
    _advance(handle, 30.0, d)
    assert handle.shadow_plane.location.z == pytest.approx(1500.0)
    shifted = _render(scene)
    diff, spread = float(np.abs(shifted - alone).mean()), float(np.abs(alone - alone.mean()).mean())
    print(f"ALIGN diff {diff:.5f} spread {spread:.5f}")
    assert diff < 0.1 * spread


def test_the_shadow_material_reads_only_the_layers_that_cast(rig):
    """Every layer in the material costs shadow-pass time whether it casts or not, so there is one material per number of
    layers, kept for when the weather comes back to it. They read the plane's own corners: a View Layer attribute costs a table search
    per shadow-map texel (turning the lamp: 203 ms a redraw with them, 135 without)."""
    _scene, handle, _cam = rig
    low, high, cirrus = _layer(altitude=1500.0), _layer(altitude=2700.0), _layer("cirrus", altitude=9000.0)

    def attributes():
        tree = handle.shadow_plane.data.materials[0].node_tree
        return {(n.attribute_type, n.attribute_name) for n in tree.nodes if n.bl_idname == "ShaderNodeAttribute"}

    fields = ("coordinate", "base", "opacity")
    one, two = ({("GEOMETRY", shadow_plane.corner_attribute(i, f)) for i in range(n) for f in fields} for n in (1, 2))
    build_shadow_plane(handle, (low, cirrus), "draft")
    first = handle.shadow_plane.data.materials[0]
    assert attributes() == one
    set_shadow_layers(handle, (low, high, cirrus), "draft")
    assert attributes() == two and handle.shadow_plane.data.materials[0] != first
    set_shadow_layers(handle, (low, cirrus), "draft")
    assert handle.shadow_plane.data.materials[0] == first


def test_a_sky_without_shadow_layers_draws_no_shadow_plane(rig):
    """The shadow pass shades every shadow-map texel the plane covers: nothing to cast, nothing to draw."""
    _scene, handle, _cam = rig
    build_shadow_plane(handle, (_layer(altitude=1500.0),), "draft")
    assert handle.shadow_plane.visible_shadow
    set_shadow_layers(handle, (_layer("cirrus", altitude=9000.0),), "draft")
    assert not handle.shadow_plane.visible_shadow
    set_shadow_layers(handle, (_layer(altitude=1500.0),), "draft")
    assert handle.shadow_plane.visible_shadow
