"""Updating from GitHub's releases, without the internet."""
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import update  # noqa: E402


def github(tag, version=None):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("repo-abc/VERSION", version or tag[1:])
        z.writestr("repo-abc/install.ps1", "")
    return lambda url: data.getvalue() if url == "zip" else json.dumps({"tag_name": tag, "zipball_url": "zip"}).encode()


@pytest.fixture
def root(tmp_path, monkeypatch):
    (tmp_path / "VERSION").write_text("1.9.0\n")
    monkeypatch.setattr(update, "in_use", lambda root: False)
    monkeypatch.setattr(update.tempfile, "tempdir", str(tmp_path))
    return tmp_path


@pytest.fixture
def installs(monkeypatch):
    done = []

    class Finished:
        def wait(self):
            pass

    monkeypatch.setattr(update, "install", lambda folder, root: done.append(folder) or Finished())
    return done


@pytest.mark.parametrize("tag,expected", [("v1.9.0", False), ("v1.8.9", False), ("release", False), ("v1.10.0", True), ("2.0.0", True)])
def test_only_newer_versions(root, tag, expected):
    assert bool(update.newer(root, github(tag))) == expected


def test_installs_once_a_day(root, installs):
    let_go = []
    begin = lambda: lambda: let_go.append(1)  # noqa: E731
    assert update.step(root, begin, github("v2.0.0")) == update.EVERY
    update.step(root, begin, github("v2.0.0"))
    assert len(installs) == 1 and len(let_go) == 2
    update.step(root, begin, github("v2.0.1"))
    assert len(installs) == 2


def test_waits_for_the_match(root, installs, monkeypatch):
    assert update.step(root, lambda: None, github("v2.0.0")) == update.BUSY
    monkeypatch.setattr(update, "in_use", lambda root: True)
    assert update.step(root, lambda: print, github("v2.0.0")) == update.BUSY
    assert not installs


def test_refuses_a_download_that_is_not_what_it_says(root, installs):
    with pytest.raises(ValueError):
        update.step(root, lambda: lambda: None, github("v2.0.0", version="1.0.0"))
    assert not installs


def test_this_version_can_update():
    assert update.number(update.installed(Path(update.__file__).parent.parent))
