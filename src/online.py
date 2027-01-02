"""Play with a friend who sits at their own PC: `run.py host`, and `run.py join ADDRESS` over there.

The host's Rocket League opens a LAN match and runs both Rivals. It is reached at the host's
address in the home network, or in Tailscale. Both need Rival, because RLBot is what tells
Rocket League to open or join such a match.
"""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import subprocess
import threading
from time import monotonic, sleep

import psutil
from rlbot import flat
from rlbot.config import load_match_config

PORT = 7777
VARIABLE = "RIVAL_ONLINE"  # tells Rival to learn only while both people are there
# The game fills an open match with its own bots unless told not to, and only the last GameTags
# count. RLBot always puts its own last, so the match is opened from here and RLBot only adds
# the cars to it.
OPEN = ("open Stadium_P?game=TAGame.GameInfo_Soccar_TA?Playtest"
        "?GameTags=BotsNone,PlayerCount4,UnlimitedTime"
        "?NumPublicConnections=3?NumOpenPublicConnections=3?Lan?Listen")
LOAD = 8  # seconds: RLBot gives no sign when it has loaded; it took 4 to 6 on a slow laptop
AGAIN = 30  # seconds between tries to join: Rocket League gives up on one after 25
GONE = 15  # seconds without news from the host


class Failed(Exception):
    """With what to tell the player."""


def address(text: str) -> str | None:
    """The address if it is one, without what people copy along with it."""
    try:
        return str(ipaddress.IPv4Address(text.strip().removesuffix(f":{PORT}")))
    except ValueError:
        return None


def addresses() -> dict[str, list[str]]:
    """Where others reach this PC."""
    home, tail = [], []
    up = {name for name, s in psutil.net_if_stats().items() if s.isup}
    for name, entries in psutil.net_if_addrs().items():
        for a in entries:
            if name not in up or name.startswith("vEthernet") or a.family != socket.AF_INET:
                continue
            ip = ipaddress.ip_address(a.address)
            if ip in ipaddress.ip_network("100.64.0.0/10"):
                tail.append(str(ip))
            elif ip.is_private and not ip.is_loopback and not ip.is_link_local:
                home.append(str(ip))
    return {"home": home, "tailscale": tail}


def is_open() -> bool:
    """Whether Rocket League waits for others."""
    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").lower() == "rocketleague.exe":
            try:
                if any(c.laddr and c.laddr.port == PORT for c in p.net_connections(kind="udp")):
                    return True
            except psutil.Error:
                pass
    return False


def command(manager, text: str) -> None:
    manager.send_console_command(text)
    manager.set_game_state(flat.DesiredGameState())  # makes RLBot pass the command on right away


def people(packet) -> list[str]:
    """Who joins sees the Rivals as people too, so go by the name."""
    return [p.name for p in packet.players if not p.is_bot and p.name not in ("Rival", "Rival (2)")]


def tell(manager, **online) -> None:
    packet = manager.packet
    scores = {t.team_index: t.score for t in packet.teams} if packet else {}
    print("STATUS " + json.dumps({
        "you": scores.get(0, 0), "bot": scores.get(1, 0), "left": None, "overtime": False, "bots": 2,
        "online": {"people": people(packet) if packet else [], **online}}), flush=True)


def host(manager, friend_match) -> None:
    """Returns when Rocket League was closed."""
    config = load_match_config(friend_match)
    config.mutators.match_length = flat.MatchLengthMutator.Unlimited
    # RLBot adds nobody before both Rivals have reported to it. They are started from here, so
    # that this happens in the open match and not in the one RLBot opens first.
    config.auto_start_agents, config.wait_for_agents = False, True
    link = manager.rlbot_interface
    pitch = threading.Event()  # with nobody in the match yet, the pitch is all that RLBot tells
    link.field_info_handlers.append(lambda _: pitch.set())
    manager.start_match(config, wait_for_start=False, ensure_server_started=False)
    for _ in range(2400):  # not one long wait, which could not be interrupted
        if pitch.is_set() or not link._running:
            break
        sleep(0.1)
    if not pitch.is_set():
        raise Failed("Rocket League did not start.")
    sleep(5)
    command(manager, OPEN)
    sleep(LOAD)
    for player in config.player_configurations:
        if isinstance(player.variety, flat.CustomBot):
            bot = player.variety
            subprocess.Popen(bot.run_command, shell=True, cwd=bot.root_dir, env={
                **os.environ, "RLBOT_AGENT_ID": bot.agent_id,
                "RLBOT_SERVER_PORT": str(manager.rlbot_server_port), VARIABLE: "1"})
    for _ in range(90):
        if manager.packet and sum(p.is_bot for p in manager.packet.players) == 2:
            break
        if not link._running:
            raise Failed("Rocket League was closed, or the connection to it was lost.")
        sleep(1)
    else:
        raise Failed("The Rivals did not get into the match. Stop it and try again.")
    if not is_open():
        raise Failed("Rocket League did not open the match to others. Close it and try again.")
    while link._running:
        tell(manager, role="host", state="in" if len(people(manager.packet)) > 1 else "waiting", addresses=addresses())
        sleep(1)


def join(manager, friend_match, ip: str) -> None:
    """Returns when Rocket League was closed. Keeps trying until the host has opened the match."""
    config = load_match_config(friend_match)  # an empty pitch, for a Rocket League that listens to RLBot
    config.player_configurations = [p for p in config.player_configurations if isinstance(p.variety, flat.Human)]
    config.freeplay = True
    link = manager.rlbot_interface
    heard = [monotonic()]
    link.packet_handlers.append(lambda _: heard.__setitem__(0, monotonic()))
    manager.start_match(config, wait_for_start=False, ensure_server_started=False)
    while manager.packet is None:
        if not link._running:
            raise Failed("Rocket League did not start.")
        sleep(0.1)
    sleep(6)
    asked = chosen = -1e9
    connected = False
    while link._running:
        now = monotonic()
        there = any(p.name == "Rival" for p in manager.packet.players)
        if connected and (now - heard[0] > GONE or not there):
            raise Failed("The match on your friend's PC has ended, or the connection to it was lost.")
        connected = connected or there
        inside = connected and len(people(manager.packet)) > 1
        if not connected and now - asked > AGAIN:
            command(manager, f"start {ip}:{PORT}/?Lan?Password=")
            asked = now
        elif connected and not inside and now - chosen > 3:
            command(manager, "ChangeTeam 0")  # who joins only watches until they choose a team: Blue
            chosen = now
        tell(manager, role="join", state="in" if inside else "team" if connected else "trying", address=ip)
        sleep(1)
