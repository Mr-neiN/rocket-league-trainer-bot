"""Rival against a stand-in player in simulated physics, then the coach's report.

    python tests/demo.py [MODE] [MINUTES] [PLAYER LEVEL, 0 to 1]

No Rocket League needed. The stand-in is Nexto, held back to the given level.
"""
import logging
import sys
import tempfile
import warnings
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "src"), str(Path(__file__).resolve().parent)]
import arena
from coach import full_report
from rival import Rival
from strength import nexto, seat

if __name__ == "__main__":
    logging.disable(50)
    warnings.filterwarnings("ignore")
    mode, minutes, level = (sys.argv[1:] + ["1v1", "10", "0.5"][len(sys.argv) - 1:])[:3]
    if mode not in ("1v1", "2v2"):
        sys.exit("The mode is 1v1 or 2v2.")
    size = int(mode[0])
    # Kept apart from real profiles: this is not you playing.
    Rival.folder = Path(tempfile.mkdtemp())
    Rival.coach_folder = Rival.folder / "coach"
    match = arena.Match([0] * size + [1] * size, 1, humans=(0,))
    bots = {0: nexto(match, 0, float(level))}
    bots.update({i: seat(Rival(), match, i) for i in range(1, 2 * size)})
    rival = bots[size]
    print(f"Simulating {minutes} minutes of {mode} ...", flush=True)
    match.run(bots, float(minutes) * 60, every=2,
              on_goal=lambda m: print(f"  player {m.score[0]} - {m.score[1]} Rival, level {rival.difficulty.skill:.0%}", flush=True))
    rival.retire()
    print("\n" + full_report(Rival.coach_folder))
