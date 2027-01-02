"""The page's checks before a match, with made-up settings files."""
import pytest

import ready


def states(tmp_path, ini=None, server=True, coding="utf-8"):
    if server:
        (tmp_path / "RLBotServer.exe").touch()
    if ini is not None:
        folder = tmp_path / "My Games" / "Rocket League" / "TAGame" / "Config"
        folder.mkdir(parents=True)
        (folder / "TASystemSettings.ini").write_bytes(ini.encode(coding))
    return {c["id"]: c["state"] for c in ready.checks(tmp_path, tmp_path)}


@pytest.fixture(autouse=True)
def no_other_rlbot(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "nothing"))


def test_nothing_installed(tmp_path):
    assert states(tmp_path, server=False) == {"rlbot": "bad", "game": "bad", "eac": "ask"}


@pytest.mark.parametrize("coding", ["utf-8", "utf-16"])
def test_all_well(tmp_path, coding):
    ini = "[SystemSettings]\r\nUseVsync=False\r\nCustomFPS=120.000000\r\nUncappedFramerate=False\r\n"
    assert states(tmp_path, ini, coding=coding) == {"rlbot": "ok", "game": "ok", "vsync": "ok", "rate": "ok", "eac": "ask"}


@pytest.mark.parametrize("lines, vsync, rate", [
    ("UseVsync=True\nCustomFPS=240\n", "bad", "ok"),
    ("UseVsync=False\nCustomFPS=60\n", "ok", "bad"),
    ("UseVsync=False\nCustomFPS=120\nUncappedFramerate=True\n", "ok", "bad"),
    ("UseVsync=False\nCustomFPS=0\nUncappedFramerate=False\n", "ok", "ask"),  # as found on a real PC
    ("SomethingElse=1\nCustomFPS=?\n", "ask", "ask"),
])
def test_video_settings(tmp_path, lines, vsync, rate):
    s = states(tmp_path, "[SystemSettings]\n" + lines + "[SystemSettingsMobile]\nUseVsync=True\nCustomFPS=30\n")
    assert (s["vsync"], s["rate"]) == (vsync, rate)
