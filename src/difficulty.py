"""Keeps the bot just a little better than the opponent.

`skill` runs from 0 to 1. Every goal and every finished match nudges it so that,
once settled, the bot takes slightly more than half of the goals and matches.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace

from world import MAX_SPEED, Ball, World, clamp

FIXED_SKILL: float | None = None  # set to 1.0 to always face it at full strength
START_SKILL = 0.5
GOAL_SHARE = 0.54  # share of goals the bot aims for
WIN_SHARE = 0.58  # share of matches
GOAL_STEP = 0.05
WIN_STEP = 0.08


@dataclass(frozen=True)
class Limits:
    """What a given skill allows."""

    reaction: float  # seconds before it notices a change
    aim_error: float  # typical miss at the goal line, in units (goal half-width is 893)
    top_speed: float
    speed_flips: bool
    half_flips: bool
    aerials: bool


def limits(skill: float) -> Limits:
    s = clamp(skill, 0, 1)
    return Limits(
        reaction=0.35 * (1 - s),
        aim_error=700 * (1 - s),
        top_speed=1400 + (MAX_SPEED - 1400) * s,
        speed_flips=s > 0.3,
        half_flips=s > 0.6,
        aerials=s > 0.45,
    )


class Difficulty:
    def __init__(self, profile):
        self.p = profile
        self.prev: World | None = None

    @property
    def skill(self) -> float:
        return self.p.skill if FIXED_SKILL is None else FIXED_SKILL

    def _nudge(self, step: float, target: float, bot_won: bool) -> None:
        # Settles where the bot wins `target` of the time. Moves faster at first.
        pace = 1 + 1.5 * max(0.0, 1 - self.p.goals_seen / 12)
        self.p.skill = clamp(self.p.skill + step * pace * (target - bot_won), 0, 1)

    def update(self, w: World) -> None:
        prev, self.prev = self.prev, w
        if prev is None:
            return
        if w.my_score > prev.my_score or w.foe_score > prev.foe_score:
            self._nudge(GOAL_STEP, GOAL_SHARE, w.my_score > prev.my_score)
            self.p.goals_seen += 1
        if w.ended and not prev.ended and w.my_score != w.foe_score:
            self._nudge(WIN_STEP, WIN_SHARE, w.my_score > w.foe_score)


class Reaction:
    """Shows the bot the ball and other cars as they were a moment ago.

    An old prediction stays right until somebody touches the ball, so this only
    delays noticing something new, as with a person.
    """

    def __init__(self):
        self.past: deque[World] = deque()

    def view(self, w: World, delay: float) -> World:
        if self.past and (
            w.kickoff or not w.playing or w.now < self.past[-1].now
            or (w.my_score, w.foe_score) != (self.past[-1].my_score, self.past[-1].foe_score)
        ):
            self.past.clear()
        self.past.append(w)
        while len(self.past) > 1 and self.past[1].now <= w.now - delay:
            self.past.popleft()
        old = self.past[0]
        path = [b for b in old.path if b.time > w.now]
        if old is w or not path or old.kickoff:
            return w
        before = [old.ball, *(b for b in old.path if b.time <= w.now)][-1]
        k = clamp((w.now - before.time) / max(path[0].time - before.time, 1e-3), 0, 1)
        pos = before.pos + (path[0].pos - before.pos) * k
        return replace(w, foes=old.foes, mates=old.mates, path=path, ball=Ball(pos, before.vel, w.now))
