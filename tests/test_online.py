"""Online play, with stand-ins for RLBot and Rocket League."""
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import online

MATCH = Path(__file__).resolve().parent.parent / "matches" / "friend.toml"


class Manager:
    """The game: `on` maps the start of a console command to who is there after it."""

    def __init__(self, first, on):
        self.on, self.first, self.sent, self.states = on, first, [], 0
        self.rlbot_interface = SimpleNamespace(_running=True, packet_handlers=[], field_info_handlers=[])
        self.packet, self.rlbot_server_port = None, 1

    def see(self, names):
        self.packet = SimpleNamespace(teams=[], players=[SimpleNamespace(name=n, is_bot=b) for n, b in names])
        for h in self.rlbot_interface.packet_handlers:
            h(self.packet)

    def start_match(self, config, **_):
        self.config = config
        for h in self.rlbot_interface.field_info_handlers:
            h(None)
        if self.first is not None:
            self.see(self.first)

    def send_console_command(self, text):
        self.sent.append(text)

    def set_game_state(self, _):
        todo = self.on.get(self.sent[-1].split()[0])
        if callable(todo):
            todo(self)
        elif todo:
            self.see(todo)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(online, "sleep", lambda s: time.sleep(0.002))


def told(capsys):
    seen = []
    for line in capsys.readouterr().out.splitlines():
        state = json.loads(line[7:])["online"]
        if not seen or seen[-1] != state:
            seen.append(state)
    return seen


@pytest.mark.parametrize("text, ip", [(" 100.1.2.3 ", "100.1.2.3"), ("192.168.1.50:7777", "192.168.1.50"),
                                      ("", None), ("my-pc", None), ("1.2.3.4?x", None), ("1.2.3", None)])
def test_address(text, ip):
    assert online.address(text) == ip


def test_join_keeps_trying_then_takes_a_seat(monkeypatch, capsys):
    monkeypatch.setattr(online, "AGAIN", 0.02)
    tries = []

    def start(m):
        tries.append(1)
        if len(tries) == 3:  # the host was not ready before
            m.see([("Rival (2)", False), ("Rival", False), ("Host", False)])

    def sit(m):
        m.see([("Rival (2)", False), ("Rival", False), ("Host", False), ("Me", False)])
        real = online.tell
        monkeypatch.setattr(online, "tell", lambda *a, **k: (real(*a, **k), setattr(m.rlbot_interface, "_running", k["state"] != "in")))

    m = Manager([("Me", False)], {"start": start, "ChangeTeam": sit})
    online.join(m, MATCH, "100.1.2.3")
    assert m.sent == ["start 100.1.2.3:7777/?Lan?Password="] * 3 + ["ChangeTeam 0"]
    assert m.config.freeplay and len(m.config.player_configurations) == 1
    states = told(capsys)
    assert list(dict.fromkeys(s["state"] for s in states)) == ["trying", "team", "in"] and states[-1]["people"] == ["Host", "Me"]


@pytest.mark.parametrize("after", [None, [("Me", False)]])  # silence, or the menu
def test_join_notices_that_the_host_left(monkeypatch, after):
    monkeypatch.setattr(online, "GONE", 0.05)
    m = Manager([("Me", False)], {"start": [("Rival", False), ("Host", False), ("Me", False)]})
    if after:
        real = online.tell
        monkeypatch.setattr(online, "tell", lambda *a, **k: (real(*a, **k), k["state"] != "trying" and m.see(after)))
    with pytest.raises(online.Failed, match="ended"):
        online.join(m, MATCH, "100.1.2.3")


def test_host(monkeypatch, capsys):
    started = []
    monkeypatch.setattr(online.subprocess, "Popen", lambda *a, **k: (
        started.append(k["env"]), len(started) == 2 and m.see([("Rival", True), ("Rival (2)", True), ("Host", False)])))
    monkeypatch.setattr(online, "is_open", lambda: True)
    monkeypatch.setattr(online, "addresses", lambda: {"home": ["192.168.1.2"], "tailscale": []})
    m = Manager(None, {})
    real, count = online.tell, []

    def tell(*a, **k):
        real(*a, **k)
        count.append(1)
        m.see([("Rival", True), ("Rival (2)", True), ("Host", False), ("Friend", False)])
        m.rlbot_interface._running = len(count) < 3

    monkeypatch.setattr(online, "tell", tell)
    online.host(m, MATCH)
    assert m.sent == [online.OPEN] and not m.config.auto_start_agents
    assert [e["RIVAL_ONLINE"] for e in started] == ["1", "1"]
    states = told(capsys)
    assert [(s["state"], s["people"]) for s in states] == [("waiting", ["Host"]), ("in", ["Host", "Friend"])]


def test_host_says_when_the_game_is_not_open_to_others(monkeypatch):
    m = Manager([("Rival", True), ("Rival (2)", True), ("Host", False)], {})
    monkeypatch.setattr(online.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(online, "is_open", lambda: False)
    with pytest.raises(online.Failed, match="did not open"):
        online.host(m, MATCH)
