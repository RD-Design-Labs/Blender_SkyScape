"""Tests for skyscape.milkyway_download: the background download and its operators, with a fake network. Runs only under Blender."""

import os
import types

import pytest

bpy = pytest.importorskip("bpy")

import skyscape  # isort: skip
from skyscape import milkyway_download as dl  # isort: skip
from skyscape.geo.online import OnlineError  # isort: skip
from skyscape.sky import milkyway_map as mw  # isort: skip

pytestmark = pytest.mark.blender


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "data_dir", lambda create=False: str(tmp_path))
    monkeypatch.setattr(mw, "is_map", lambda path: os.path.getsize(path) > 3)
    shown = []
    monkeypatch.setattr(dl, "show_everywhere", lambda: shown.append(True))
    yield types.SimpleNamespace(path=tmp_path, shown=shown)
    dl.stop()


def _run(monkeypatch, download):
    monkeypatch.setattr(dl, "download_file", download)
    dl.start()
    dl._job.thread.join(5)
    assert dl.poll() is None  # the timer stops


def test_a_finished_download_is_kept_and_shown(ui_scene, folder, monkeypatch):
    def download(url, path, progress, cancelled):
        assert url == mw.SOURCE_URL and url.startswith("https://")
        progress(2, 4)
        with open(path, "wb") as fh:
            fh.write(b"map!")
        return True

    _run(monkeypatch, download)
    assert os.listdir(folder.path) == [mw.SOURCE_FILE] and folder.shown == [True]
    assert not dl.running() and dl.error() == ""


@pytest.mark.parametrize("problem", ["offline", "cancelled", "not a map"])
def test_a_failed_download_leaves_nothing(ui_scene, folder, monkeypatch, problem):
    def download(url, path, progress, cancelled):
        if problem == "offline":
            raise OnlineError("No connection.")
        if problem == "cancelled":
            return False
        with open(path, "wb") as fh:
            fh.write(b"x")
        return True

    _run(monkeypatch, download)
    assert os.listdir(folder.path) == [] and not folder.shown
    assert bool(dl.error()) == (problem != "cancelled")


def test_disabling_the_add_on_stops_a_running_download(ui_scene, folder, monkeypatch):
    seen = []

    def download(url, path, progress, cancelled):
        while not cancelled():
            pass
        seen.append("stopped")
        return False

    monkeypatch.setattr(dl, "download_file", download)
    dl.start()
    thread = dl._job.thread
    skyscape.unregister()
    skyscape.register()
    thread.join(5)
    assert seen == ["stopped"] and not dl.running()


def test_the_button_needs_online_access(ui_scene, folder, monkeypatch):
    monkeypatch.setattr(dl, "online_access", lambda: False)
    assert not bpy.ops.skyscape.download_milky_way.poll()
    monkeypatch.setattr(dl, "online_access", lambda: True)
    assert bpy.ops.skyscape.download_milky_way.poll()


def test_remove_deletes_only_our_files(ui_scene, folder):
    for name in (mw.SOURCE_FILE, os.path.basename(mw.variant_path("4K", "STRONG")), "someone_elses.txt"):
        (folder.path / name).write_bytes(b"data")
    assert bpy.ops.skyscape.remove_milky_way() == {"FINISHED"}
    assert os.listdir(folder.path) == ["someone_elses.txt"]
