"""Start a match: `python run.py 1v1`, `2v2`, `friend` or `nemesis`. Ctrl+C stops it."""
import _thread
import json
import os
import sys
import threading
from pathlib import Path
from time import sleep

import psutil
from rlbot import flat
from rlbot.managers import MatchManager

ROOT = Path(__file__).resolve().parent
MATCHES = ROOT / "matches"
sys.path.append(str(ROOT / "src"))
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
    now = {"you": scores.get(0, 0), "bot": scores.get(1, 0), "left": round(packet.match_info.game_time_remaining),
           "bots": sum(p.is_bot for p in packet.players)}
    print("STATUS " + json.dumps(now), flush=True)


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


if __name__ == "__main__":
    choice = sys.argv[1] if len(sys.argv) > 1 else "1v1"
    match = MATCHES / f"{choice}.toml"
    if not match.exists():
        sys.exit("Choose one of: " + ", ".join(sorted(f.stem for f in MATCHES.glob("*.toml"))))
    if FROM_WEB:
        listen_for_stop()
    finished = lost = False
    close_leftover_bots()
    manager = MatchManager()
    try:
        manager.ensure_server_started()
    except FileNotFoundError:
        sys.exit("RLBot is not installed. Get it from https://rlbot.org, then try again.")
    try:
        # It would start a second server: the first is not visible to it yet, and the two clash.
        manager.start_match(match, ensure_server_started=False)
        sleep(5)
        ticks = 0
        while manager.packet is None or manager.packet.match_info.match_phase != flat.MatchPhase.Ended:
            if FROM_WEB and manager.packet and ticks % 10 == 0:
                tell_score(manager.packet)
            ticks += 1
            if not manager.rlbot_interface.is_connected:
                lost = True
                break
            sleep(0.1)
        if FROM_WEB and not lost:
            tell_score(manager.packet)
        finished = not lost
        sleep(2)  # let the bot save what it learned
    except KeyboardInterrupt:
        pass
    finally:
        manager.shut_down()
        close_leftover_bots()
    if lost:
        sys.exit("The connection to Rocket League was lost. Start the match again.")
    if finished and choice != "nemesis" and not FROM_WEB:  # only Rival keeps the games even enough to judge
        from coach import full_report

        sys.stdout.reconfigure(encoding="utf-8")
        print("\n" + full_report())
