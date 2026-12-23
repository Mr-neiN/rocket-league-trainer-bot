"""Bot against bot in the simulator, to see whether a change wins games.

    python tests/duel.py aerials=0 150 0-4   full bot against one that cannot fly
    python tests/duel.py skill=0.5 150 0-4   full bot against a half-strength one

The numbers are match length in seconds and the range of random seeds. Results
are noisy: expect to need 25 or more matches to see a small difference.
"""
import logging
import random
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import sim as S
import bot as B
import tactics
from difficulty import limits
from scouting import Profile, Scout


def make(team, name, allowed, seed, folder):
    b = B.AdaptiveBot(name)
    b.index = b.team = team
    foe = "Human" if team else "Nemesis"
    b.foe_name = foe
    b.scout = Scout(Profile(foe, folder / name), random.Random(seed))
    b.brain = tactics.Tactician(b.scout)
    b.brain.rng = random.Random(seed + 1)
    b.difficulty, b.reaction = B.Difficulty(b.scout.p), B.Reaction()
    act = b.brain.act
    b.brain.act = lambda w, _: act(w, allowed)
    b.reaction.view = lambda w, _, view=b.reaction.view: view(w, allowed.reaction)
    return b


def duel(rival, seconds, seed):
    """Goals (full bot, rival), swapping sides by seed so neither is favoured."""
    folder = Path(tempfile.mkdtemp())
    full = seed % 2  # which team the full bot plays on
    sides = [rival, rival]
    sides[full] = limits(1)
    bots = [make(t, f"b{t}", sides[t], seed * 10 + t, folder) for t in (0, 1)]

    def policy(sim):
        bots[0].ball_prediction = bots[1].ball_prediction
        return bots[0].get_output(sim.packet())

    s = S.Sim(policy, random.Random(seed))
    for b in bots:
        b.field_info = s.field
    s.play(bots[1], seconds)
    return s.score[full], s.score[1 - full]


if __name__ == "__main__":
    logging.disable(50)
    key, value = sys.argv[1].split("=")
    rival = limits(float(value)) if key == "skill" else replace(limits(1), **{key: bool(int(value))})
    seconds, seeds = float(sys.argv[2]), range(*map(int, sys.argv[3].split("-")))
    for seed in seeds:
        print(sys.argv[1], seed, *duel(rival, seconds, seed), flush=True)
