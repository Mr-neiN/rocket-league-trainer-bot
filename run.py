"""Start a match: `python run.py 1v1`, `2v2`, `friend` or `nemesis`. Ctrl+C stops it."""
import _thread
import json
import os
import sys
import threading
from pathlib import Path
from time import sleep

from rlbot import flat
from rlbot.managers import MatchManager

ROOT = Path(__file__).resolve().parent
MATCHES = ROOT / "matches"
sys.path.append(str(ROOT / "src"))
FROM_WEB = "RIVAL_HELPER" in os.environ  # started by web/helper.py


def stop_when_told():
    """The helper closes our input to stop the match, also if it dies itself."""
    sys.stdin.read()
    _thread.interrupt_main()


def tell_score(packet):
    scores = {t.team_index: t.score for t in packet.teams}
    now = {"you": scores.get(0, 0), "bot": scores.get(1, 0), "left": round(packet.match_info.game_time_remaining)}
    print("STATUS " + json.dumps(now), flush=True)


if __name__ == "__main__":
    choice = sys.argv[1] if len(sys.argv) > 1 else "1v1"
    match = MATCHES / f"{choice}.toml"
    if not match.exists():
        sys.exit("Choose one of: " + ", ".join(sorted(f.stem for f in MATCHES.glob("*.toml"))))
    if FROM_WEB:
        threading.Thread(target=stop_when_told, daemon=True).start()
    finished = False
    manager = MatchManager()
    try:
        manager.ensure_server_started()
    except FileNotFoundError:
        sys.exit("RLBot is not installed. Get it from https://rlbot.org, then try again.")
    try:
        manager.start_match(match)
        sleep(5)
        ticks = 0
        while manager.packet is None or manager.packet.match_info.match_phase != flat.MatchPhase.Ended:
            if FROM_WEB and manager.packet and ticks % 10 == 0:
                tell_score(manager.packet)
            ticks += 1
            sleep(0.1)
        if FROM_WEB:
            tell_score(manager.packet)
        finished = True
        sleep(2)  # let the bot save what it learned
    except KeyboardInterrupt:
        pass
    finally:
        manager.shut_down()
    if finished and choice != "nemesis" and not FROM_WEB:  # only Rival keeps the games even enough to judge
        from coach import full_report

        sys.stdout.reconfigure(encoding="utf-8")
        print("\n" + full_report())
