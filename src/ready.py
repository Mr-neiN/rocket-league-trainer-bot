"""What would keep a match from starting, or Rival from playing at its best, on this PC.

Each check is ok, bad (with what to do about it) or ask: something only the player can
look at. The page shows those that are not ok. Nothing is changed here.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

GOOD_RATES = (120, 240)  # the bots were trained at 120; 240 gives them the same moments


def documents() -> Path:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            return Path(os.path.expandvars(winreg.QueryValueEx(key, "Personal")[0]))  # may be in OneDrive
    except (ImportError, OSError):
        return Path.home() / "Documents"


def video(folder: Path) -> dict[str, str]:
    """Rocket League's own video settings, or nothing if it never ran here."""
    path = folder / "My Games" / "Rocket League" / "TAGame" / "Config" / "TASystemSettings.ini"
    try:
        data = path.read_bytes()
    except OSError:
        return {}
    text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace")
    mine = re.split(r"(?m)^\[(?!SystemSettings\])", text)[0]  # other sections are for other devices
    return dict(re.findall(r"(?m)^(\w+)=([^\r\n]*)", mine))


def checks(root: Path, folder: Path | None = None) -> list[dict]:
    server = [root / "RLBotServer.exe", Path(os.environ.get("LOCALAPPDATA", "")) / "RLBot5" / "bin" / "RLBotServer.exe"]
    found = [{
        "id": "rlbot", "name": "Get RLBot back", "state": "ok" if any(f.exists() for f in server) else "bad",
        "fix": "RLBotServer.exe is missing. An antivirus sometimes removes it. Run the Rival setup again.",
    }]
    game = video(folder or documents())
    found.append({
        "id": "game", "name": "Open Rocket League once", "state": "ok" if game else "bad",
        "fix": "Install Rocket League and open it once, so that it saves its settings.",
    })
    if game:
        found.append({
            "id": "vsync", "name": "Turn vertical sync off",
            "state": {"false": "ok", "true": "bad"}.get(game.get("UseVsync", "").lower(), "ask"),
            "fix": "In Rocket League, open Settings, Video and switch Vertical Sync off.",
        })
        try:
            rate = round(float(game.get("CustomFPS", "0")))
        except ValueError:
            rate = 0
        free = game.get("UncappedFramerate", "").lower() == "true"
        state, now = "ask", ""  # 0 is one of the game's own steps, and it does not say which
        if free:
            state, now = "bad", "It has no limit now. "
        elif rate:
            state, now = "ok" if rate in GOOD_RATES else "bad", f"It is {rate} now. "
        found.append({
            "id": "rate", "name": "Limit frames per second to 120 or 240", "state": state,
            "fix": now + "In Rocket League, open Settings, Video and set Frames Per Second to 120 or 240. "
                         "Rival plays worse at other rates.",
        })
    found.append({
        "id": "eac", "name": "Turn Easy Anti-Cheat off", "state": "ask",
        "fix": "Matches against bots only start without it. Turn it off for Rocket League in Epic or Steam, "
               "and on again before you play online.",
    })
    return found
