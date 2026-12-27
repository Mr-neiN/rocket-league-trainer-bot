"""Puts Rival's matches in your Steam library, so Steam can start them.

    python src/steam.py            add them, or bring them up to date (close Steam first)
    python src/steam.py remove     take them out again

Steam then starts run.py itself rather than asking the web page's helper to: that
way Rocket League runs under Steam, which lets Steam handle your controller.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent.parent
GAMES = {"1v1": "Rival 1v1", "2v2": "Rival 2v2", "friend": "Rival with a friend", "drill": "Rival drill: get back in time"}

# shortcuts.vdf holds nested maps: a type byte, a name ending in a zero byte, a value.
MAP, TEXT, NUMBER, END = 0, 1, 2, 8


def read(data: bytes) -> dict:
    at = 0

    def text() -> str:
        nonlocal at
        end = data.index(0, at)
        value, at = data[at:end].decode("utf-8", "surrogateescape"), end + 1
        return value

    def items() -> dict:
        nonlocal at
        result = {}
        while True:
            kind, at = data[at], at + 1
            if kind == END:
                return result
            name = text()
            if kind == MAP:
                result[name] = items()
            elif kind == TEXT:
                result[name] = text()
            elif kind == NUMBER:
                result[name], at = struct.unpack_from("<i", data, at)[0], at + 4
            else:
                raise ValueError(f"unknown type {kind}")

    return items()


def write(items: dict) -> bytes:
    out = b""
    for name, value in items.items():
        key = name.encode("utf-8", "surrogateescape") + b"\0"
        if isinstance(value, dict):
            out += bytes([MAP]) + key + write(value)
        elif isinstance(value, str):
            out += bytes([TEXT]) + key + value.encode("utf-8", "surrogateescape") + b"\0"
        else:
            out += bytes([NUMBER]) + key + struct.pack("<i", value)
    return out + bytes([END])


def _get(entry: dict, name: str):
    return next((v for k, v in entry.items() if k.lower() == name.lower()), None)  # Steam varies the case


def entry(mode: str, root: Path) -> dict:
    exe, name = f'"{root / "venv" / "Scripts" / "python.exe"}"', GAMES[mode]
    return {
        "appid": struct.unpack("<i", struct.pack("<I", zlib.crc32((exe + name).encode()) | 0x80000000))[0],
        "AppName": name, "Exe": exe, "StartDir": f"{root}\\", "icon": "", "ShortcutPath": "",
        "LaunchOptions": f'"{root / "src" / "steam.py"}" play {mode} 5',
        "IsHidden": 0, "AllowDesktopConfig": 1, "AllowOverlay": 1, "OpenVR": 0, "Devkit": 0,
        "DevkitGameID": "", "DevkitOverrideAppID": 0, "LastPlayTime": 0, "FlatpakAppID": "", "sortas": "", "tags": {},
    }


def change(path: Path, root: Path, remove: bool = False) -> None:
    """Leaves everybody else's entries as they are, and what you changed in ours."""
    old = path.read_bytes() if path.exists() else write({"shortcuts": {}})
    data = read(old)
    if write(data) != old or not isinstance(data.get("shortcuts"), dict):
        raise ValueError("Steam's list of shortcuts looks different from what is expected, so it was left alone.")
    games = list(data["shortcuts"].values())
    ours = {m: entry(m, root) for m in GAMES}
    if remove:
        exe = ours["1v1"]["Exe"]
        games = [g for g in games if not (_get(g, "Exe") == exe and "steam.py" in (_get(g, "LaunchOptions") or ""))]
    else:
        there = {(_get(g, "Exe"), (_get(g, "LaunchOptions") or "").partition(" play ")[2].split(" ")[0]) for g in games}
        games += [e for m, e in ours.items() if (e["Exe"], m) not in there]
    new = write({**data, "shortcuts": {str(i): g for i, g in enumerate(games)}})
    if new == old:
        return
    if path.exists():
        shutil.copy2(path, path.with_name("shortcuts.before-rival.vdf"))
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(new)
    os.replace(tmp, path)


def steam_folder() -> Path | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return None


def play(arguments: list[str]) -> int:
    """What Steam runs. If it goes wrong, the window stays open to say why."""
    code = subprocess.call([sys.executable, str(ROOT / "run.py"), *arguments], cwd=ROOT)
    if code:
        input("\nThe match did not work; the reason is shown above. Press Enter to close this.")
    return code


def main(remove: bool) -> str:
    steam = steam_folder()
    users = [d for d in (steam / "userdata").glob("*/config") if d.parent.name not in ("0", "ac")] if steam else []
    if not users:
        sys.exit("Steam was not found, or nobody has signed in to it on this PC yet.")
    if any((p.info["name"] or "").lower() == "steam.exe" for p in psutil.process_iter(["name"])):
        sys.exit("Close Steam first (Steam menu, Exit): it would undo the change when it closes.")
    try:
        for config in users:
            change(config / "shortcuts.vdf", ROOT, remove)
    except (ValueError, IndexError, struct.error) as problem:
        sys.exit(f"Nothing was changed: {problem}")
    if remove:
        return "Rival's matches are no longer in your Steam library."
    return "Added to your Steam library: " + ", ".join(GAMES.values()) + "."


if __name__ == "__main__":
    if sys.argv[1:2] == ["play"]:
        sys.exit(play(sys.argv[2:]))
    print(main(remove=sys.argv[1:] == ["remove"]))
