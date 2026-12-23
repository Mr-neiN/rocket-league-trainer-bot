"""Start a match: `python run.py 1v1`, `2v2` or `nemesis`. Ctrl+C stops it."""
import sys
from pathlib import Path
from time import sleep

from rlbot import flat
from rlbot.managers import MatchManager

ROOT = Path(__file__).resolve().parent
MATCHES = ROOT / "matches"
sys.path.append(str(ROOT / "src"))

if __name__ == "__main__":
    choice = sys.argv[1] if len(sys.argv) > 1 else "1v1"
    match = MATCHES / f"{choice}.toml"
    if not match.exists():
        sys.exit("Choose one of: " + ", ".join(sorted(f.stem for f in MATCHES.glob("*.toml"))))
    finished = False
    manager = MatchManager()
    try:
        manager.ensure_server_started()
    except FileNotFoundError:
        sys.exit("RLBot is not installed. Get it from https://rlbot.org, then try again.")
    try:
        manager.start_match(match)
        sleep(5)
        while manager.packet is None or manager.packet.match_info.match_phase != flat.MatchPhase.Ended:
            sleep(0.1)
        finished = True
        sleep(2)  # let the bot save what it learned
    except KeyboardInterrupt:
        pass
    finally:
        manager.shut_down()
    if finished and choice != "nemesis":  # only Rival keeps the games even enough to judge
        from coach import full_report

        sys.stdout.reconfigure(encoding="utf-8")
        print("\n" + full_report())
