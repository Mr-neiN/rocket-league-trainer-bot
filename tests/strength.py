"""Nexto against a held-back Nexto, in accurate physics.

    python tests/strength.py SEED SECONDS LEVEL [LEVEL ...]

Prints level, goals for full strength, goals for the held-back one.
"""
import logging
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "src"), str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent / "nexto")]
import arena
import numpy as np
from nexto_bot import Nexto
from rlbot import flat


def seat(bot, match, index):
    """Give a bot what the game would have told it before kickoff."""
    bot.index, bot.team, bot.field_info = index, match.teams[index], match.field
    bot.match_config = flat.MatchConfiguration()
    bot.initialize()
    return bot


def nexto(match, index, level=1.0):
    b = Nexto()
    b.controls, b.action = flat.ControllerState(), np.zeros(8)  # shared between copies otherwise
    b.tick_skip, b.beta = round(24 - 16 * level), 0.5 + 0.5 * level
    return seat(b, match, index)


if __name__ == "__main__":
    logging.disable(50)
    seed, seconds = int(sys.argv[1]), float(sys.argv[2])
    for level in map(float, sys.argv[3:]):
        full = seed % 2
        m = arena.Match([0, 1], seed * 1000)
        m.run({full: nexto(m, full), 1 - full: nexto(m, 1 - full, level)}, seconds, every=2)
        print(level, m.score[full], m.score[1 - full], flush=True)
