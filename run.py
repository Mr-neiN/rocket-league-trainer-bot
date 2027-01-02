"""Start a match: `python run.py 1v1`, `2v2`, `friend` or `nemesis`. Ctrl+C stops it.

Add a number for a match of that many minutes: `python run.py 1v1 7`.
0 is no time limit: it goes on until you stop it or close Rocket League.
`python run.py drill` practises getting back in time.
`python run.py host` opens a match to a friend at another PC, who starts
`python run.py join ADDRESS` there.
"""
import _thread
import json
import os
import sys
import threading
from pathlib import Path
from time import sleep

import psutil
from rlbot import flat
from rlbot.config import load_match_config
from rlbot.managers import MatchManager, Renderer
from rlbot.utils import gateway

ROOT = Path(__file__).resolve().parent
MATCHES = ROOT / "matches"
sys.path.append(str(ROOT / "src"))
import drill as drills  # noqa: E402
import online  # noqa: E402
from match_clock import MOST, MatchClock, set_length  # noqa: E402

Phase = flat.MatchPhase
FROM_WEB = "RIVAL_HELPER" in os.environ  # started by web/helper.py


def listen_for_stop():
    """The helper closes our input to stop the match, also if it dies itself."""
    # Keep it to ourselves: on Windows, a bot that inherits an input somebody is
    # already waiting on hangs as it starts, until that wait ends.
    mine = os.dup(0)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)

    def wait():
        while os.read(mine, 1024):
            pass
        _thread.interrupt_main()

    threading.Thread(target=wait, daemon=True).start()


def tell_score(packet):
    scores = {t.team_index: t.score for t in packet.teams}
    now = {"you": scores.get(0, 0), "bot": scores.get(1, 0), "left": None if packet.match_info.is_unlimited_time else round(packet.match_info.game_time_remaining),
           "overtime": packet.match_info.is_overtime, "bots": sum(p.is_bot for p in packet.players)}
    print("STATUS " + json.dumps(now), flush=True)


def run_drill(manager, drill):
    """The drill sees every packet and arranges the pitch. False if the game went away."""
    renderer = Renderer(manager.rlbot_interface)

    def step(packet):
        change = drill(packet)
        if change:
            manager.set_game_state(change)
        drill.draw(renderer)
        manager.packet = packet

    manager.rlbot_interface.packet_handlers[:] = [step]
    told = None
    while drill.state != "done":
        if not manager.rlbot_interface._running:
            return False
        if FROM_WEB and manager.packet:
            told = tell_drill(manager.packet, drill, told)
        sleep(0.1)
    drill.save()
    if FROM_WEB:
        tell_drill(manager.packet, drill, told)
    sleep(5)  # time to read the result
    return True


def tell_drill(packet, drill, told):
    now = {"you": drill.saved, "bot": len(drill.tries) - drill.saved, "left": 0, "overtime": False,
           "bots": sum(p.is_bot for p in packet.players), "drill": drill.status()}
    if now != told:
        print("STATUS " + json.dumps(now), flush=True)
    return now


def wait_for(manager, reached, tell=False):
    """True once the match gets there, False if Rocket League or RLBot goes away first."""
    ticks = 0
    while manager.packet is None or not reached(manager.packet.match_info.match_phase):
        # Its is_connected stays true when the other side hangs up.
        if not manager.rlbot_interface._running:
            return False
        if tell and manager.packet and ticks % 10 == 0:
            tell_score(manager.packet)
        ticks += 1
        sleep(0.1)
    return True


def shut_down(manager):
    try:
        manager.shut_down()
    except (OSError, AssertionError):  # it cannot be asked any more
        server, _ = gateway.find_server_process("RLBotServer.exe")
        if server:
            server.terminate()


def close_leftover_bots():
    """A bot that lost its server keeps trying, and would get in the next match's way."""
    for p in psutil.process_iter(["exe", "cmdline"]):
        exe, args = p.info["exe"] or "", p.info["cmdline"] or []
        if args[-1:] in (["rival.py"], ["bot.py"]) and Path(exe).is_relative_to(ROOT):
            for q in [*p.children(recursive=True), p]:
                try:
                    q.kill()
                except psutil.Error:
                    pass


def play_online(choice, ip):
    if FROM_WEB:
        listen_for_stop()
    close_leftover_bots()
    manager, problem = MatchManager(), None
    try:
        manager.ensure_server_started()
    except FileNotFoundError:
        sys.exit("RLBot is not installed. Get it from https://rlbot.org, then try again.")
    try:
        if choice == "host":
            online.host(manager, MATCHES / "friend.toml")
        else:
            online.join(manager, MATCHES / "friend.toml", ip)
    except online.Failed as e:
        problem = str(e)
    except KeyboardInterrupt:
        pass
    finally:
        shut_down(manager)
        close_leftover_bots()
    if problem:
        sys.exit(problem)


if __name__ == "__main__":
    choice = sys.argv[1] if len(sys.argv) > 1 else "1v1"
    if choice in ("host", "join"):
        ip = online.address(sys.argv[2]) if len(sys.argv) > 2 else None
        if choice == "join" and not ip:
            sys.exit("Add your friend's address, such as: python run.py join 100.101.102.103")
        play_online(choice, ip)
        sys.exit()
    match = MATCHES / f"{choice}.toml"
    if not match.exists():
        sys.exit("Choose one of: " + ", ".join(sorted(f.stem for f in MATCHES.glob("*.toml"))))
    length = sys.argv[2] if len(sys.argv) > 2 else "5"
    if not length.isdecimal() or int(length) > MOST:
        sys.exit(f"The match length must be a whole number of minutes from 1 to {MOST}, or 0 for no limit.")
    if FROM_WEB:
        listen_for_stop()
    finished = lost = False
    close_leftover_bots()
    manager = MatchManager()
    config = load_match_config(match)
    drill = drills.Drill() if choice == "drill" else None
    if drill:
        drills.prepare(config)
    endless = not drill and int(length) == 0
    clock = MatchClock(None if drill else set_length(config, int(length)))
    manager.rlbot_interface.packet_handlers[:] = [lambda packet: setattr(manager, "packet", clock(packet))]
    try:
        manager.ensure_server_started()
    except FileNotFoundError:
        sys.exit("RLBot is not installed. Get it from https://rlbot.org, then try again.")
    try:
        # It would start a second server: the first is not visible to it yet, and the two clash.
        manager.start_match(config, wait_for_start=False, ensure_server_started=False)
        sleep(1)
        # The packets may still be about the match before this one.
        lost = not wait_for(manager, lambda phase: phase not in (Phase.Inactive, Phase.Ended))
        if drill and not lost:
            lost = not run_drill(manager, drill)
        elif not lost:
            sleep(5)
            lost = not wait_for(manager, lambda phase: phase == Phase.Ended, tell=FROM_WEB)
        if FROM_WEB and not lost and not drill:
            tell_score(manager.packet)
        finished = not lost
        sleep(2)  # let the bot save what it learned
    except KeyboardInterrupt:
        pass
    finally:
        shut_down(manager)
        close_leftover_bots()
    if lost and not endless:  # closing the game is one way to end a match without a limit
        sys.exit("Rocket League was closed, or the connection to it was lost.")
    if finished and drill and not FROM_WEB:
        print("\n" + drills.report())
    elif finished and choice != "nemesis" and not FROM_WEB:  # only Rival keeps the games even enough to judge
        from coach import full_report

        sys.stdout.reconfigure(encoding="utf-8")
        print("\n" + full_report())
