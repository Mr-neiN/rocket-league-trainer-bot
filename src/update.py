"""Keeps an installed Rival up to date with the releases on GitHub.

The page's helper runs this in the background. It installs a newer release with
that release's own installer, and only while Rocket League is closed. AUTO_UPDATE=0
in .env turns it off. What happened last is in last-update.log.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

import psutil

LATEST = "https://api.github.com/repos/Mr-neiN/rocket-league-trainer-bot/releases/latest"
EVERY, BUSY, AGAIN = 6 * 3600, 300, 24 * 3600  # seconds
MOST = 200_000_000  # bytes


def number(text: str) -> tuple[int, ...] | None:
    """v1.2.3 as (1, 2, 3)."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return tuple(map(int, found.groups())) if found else None


def installed(root: Path) -> str:
    try:
        return (root / "VERSION").read_text("utf-8").strip()
    except OSError:
        return ""


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "rival-updater"})
    with urllib.request.urlopen(request, timeout=30) as r:
        data = r.read(MOST + 1)
    if len(data) > MOST:
        raise ValueError("The download is far larger than expected.")
    return data


def newer(root: Path, get=_get) -> dict | None:
    """The latest release, if it is newer than what is installed."""
    mine = number(installed(root))
    release = json.loads(get(LATEST))
    theirs = number(release["tag_name"])
    return release if mine and theirs and theirs > mine else None


def in_use(root: Path) -> bool:
    """Rocket League is open, or something other than the page is using the bots."""
    for p in psutil.process_iter(["name", "exe"]):
        name = (p.info["name"] or "").lower()
        if name in ("rocketleague.exe", "rlbotserver.exe"):
            return True
        if name == "python.exe" and p.info["exe"] and Path(p.info["exe"]).is_relative_to(root):
            return True
    return False


def download(release: dict, get=_get) -> Path:
    """Unpacks the release and returns its folder, which is in a temporary one of its own."""
    place = Path(tempfile.mkdtemp(prefix="rival-update-"))
    try:
        with zipfile.ZipFile(io.BytesIO(get(release["zipball_url"]))) as z:
            z.extractall(place)
        (folder,) = place.iterdir()
        if number(installed(folder)) != number(release["tag_name"]) or not (folder / "install.ps1").exists():
            raise ValueError(f"{release['tag_name']} does not hold the version it says.")
        return folder
    except BaseException:
        shutil.rmtree(place, ignore_errors=True)
        raise


def install(folder: Path, root: Path) -> subprocess.Popen:
    """The installer stops the helper, which is us, so it runs on its own and starts it again."""
    def q(path) -> str:
        return "'" + str(path).replace("'", "''") + "'"

    command = (f"& {q(folder / 'install.ps1')} -Folder {q(root)} -Update; "
               f"Start-Process {q(root / 'venv' / 'Scripts' / 'pythonw.exe')} "
               f"-ArgumentList ('\"' + {q(root / 'web' / 'helper.py')} + '\"') -WorkingDirectory {q(root)}; "
               f"Remove-Item -Recurse -Force {q(folder.parent)}")
    with open(root / "last-update.log", "w", encoding="utf-8") as log:
        return subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command], cwd=folder.parent.parent,
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def tried(root: Path, tag: str, now: float) -> bool:
    """Not over and over if it goes wrong: once a day for each release."""
    path = root / "profiles" / "update.json"
    try:
        last = json.loads(path.read_text("utf-8"))
        if last["tag"] == tag and 0 <= now - last["when"] < AGAIN:
            return True
    except (OSError, ValueError, KeyError, TypeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"tag": tag, "when": now}), "utf-8")
    return False


def step(root: Path, begin, get=_get) -> int:
    """Looks once, and returns how many seconds to wait before looking again.
    begin() claims the helper, so that no match starts; it returns how to let go, or None."""
    release = newer(root, get)
    if not release:
        return EVERY
    if in_use(root):
        return BUSY
    let_go = begin()
    if not let_go:
        return BUSY
    try:
        if not tried(root, release["tag_name"], time.time()):
            install(download(release, get), root).wait()  # normally it stops us before this returns
    finally:
        let_go()
    return EVERY


def keep_up_to_date(root: Path, begin) -> None:
    if (root / ".git").exists() or os.name != "nt" or not number(installed(root)):
        return  # somebody is working on it here
    while True:
        try:
            wait = step(root, begin)
        except Exception as problem:  # no internet, for example: the page must keep working
            wait = EVERY
            try:
                (root / "last-update.log").write_text(f"{time.ctime()}: {problem!r}\n", "utf-8")
            except OSError:
                pass
        time.sleep(wait)
