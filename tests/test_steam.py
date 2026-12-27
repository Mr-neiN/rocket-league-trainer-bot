"""Adding the matches to Steam's list of shortcuts."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import steam  # noqa: E402

ROOT = Path(r"C:\Users\me\adaptive-bot")
EPIC = {"appid": -1481323948, "AppName": "Epic Games Launcher", "Exe": '"C:\\Epic\\Läuncher.exe"', "LastPlayTime": 7,
        "tags": {"0": "favorite"}}


def games(path):
    return list(steam.read(path.read_bytes())["shortcuts"].values())


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "shortcuts.vdf"
    p.write_bytes(steam.write({"shortcuts": {"0": EPIC}}))
    return p


def test_adds_once_and_keeps_the_rest(path):
    before = path.read_bytes()
    steam.change(path, ROOT)
    assert path.with_name("shortcuts.before-rival.vdf").read_bytes() == before
    after = path.read_bytes()
    assert games(path)[0] == EPIC and [g["AppName"] for g in games(path)[1:]] == list(steam.GAMES.values())
    assert len({g["appid"] for g in games(path)}) == 5
    steam.change(path, ROOT)
    assert path.read_bytes() == after


def test_keeps_a_length_and_name_the_user_chose(path):
    steam.change(path, ROOT)
    data = steam.read(path.read_bytes())
    mine = data["shortcuts"]["1"]
    mine["LaunchOptions"] = mine["LaunchOptions"][:-1] + "9"
    mine["AppName"] = "My warm-up"
    path.write_bytes(steam.write(data))
    steam.change(path, ROOT)
    assert len(games(path)) == 5 and games(path)[1] == mine


def test_remove(path):
    before = path.read_bytes()
    steam.change(path, ROOT)
    steam.change(path, ROOT, remove=True)
    assert path.read_bytes() == before


def test_no_list_yet(tmp_path):
    steam.change(tmp_path / "shortcuts.vdf", ROOT)
    assert len(games(tmp_path / "shortcuts.vdf")) == 4


@pytest.mark.parametrize("data", [b"", b"\x00shortcuts\x00\x07x\x00\x08\x08", b"\x00shortcuts\x00\x08\x08extra"])
def test_leaves_a_strange_list_alone(tmp_path, data):
    p = tmp_path / "shortcuts.vdf"
    p.write_bytes(data)
    with pytest.raises((ValueError, IndexError)):
        steam.change(p, ROOT)
    assert p.read_bytes() == data


def test_every_game_has_a_match():
    assert all((Path(steam.ROOT) / "matches" / f"{m}.toml").exists() for m in steam.GAMES)
