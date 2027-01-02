"""Keeps the bot just a little better than the opponent.

`skill` runs from 0 to 1. Every goal and every finished match nudges it so that,
once settled, the bot takes slightly more than half of the goals and matches.

`play` is what it plays at right now. An early lead does not turn it up by more
than RISE during a match, and it eases off when the opponent falls behind.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, replace

from world import MAX_SPEED, Ball, World, clamp

FIXED_SKILL: float | None = None  # set to 1.0 to always face it at full strength
START_SKILL = 0.5
GOAL_SHARE = 0.54  # share of goals the bot aims for
WIN_SHARE = 0.58  # share of matches
GOAL_STEP = 0.03
WIN_STEP = 0.04
RISE = 0.02  # at most this far above where the match started
EASE, MOST_EASE = 0.04, 0.15  # per goal the opponent is behind, after the first
SPAN = 12  # goals after which a long match counts as a new one
EDGE = 5.0  # how strongly a difference in level shows in who scores (log-odds per 1.0), roughly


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
        self.start, self.goals = self.skill, 0  # the level this match began with, goals since
        self.behind = 0

    @property
    def skill(self) -> float:
        return self.p.skill if FIXED_SKILL is None else FIXED_SKILL

    @property
    def play(self) -> float:
        if FIXED_SKILL is not None:
            return FIXED_SKILL
        return clamp(self.mate - min(MOST_EASE, EASE * max(0, self.behind - 1)), 0, 1)

    @property
    def mate(self) -> float:
        """The same for a bot on the person's own side, which has no reason to ease off."""
        return self.skill if FIXED_SKILL is not None else min(self.skill, self.start + RISE)

    def _goal_share(self) -> float:
        """Goals to expect now: fewer while it holds back, so that easing off does not look like a stronger opponent."""
        even = math.log(GOAL_SHARE / (1 - GOAL_SHARE))
        return 1 / (1 + math.exp(-even - EDGE * (self.play - self.skill)))

    def _nudge(self, step: float, target: float, bot_won: bool) -> None:
        # Settles where the bot wins `target` of the time. Moves faster at first.
        pace = 1 + 1.5 * max(0.0, 1 - self.p.goals_seen / 12)
        self.p.skill = clamp(self.p.skill + step * pace * (target - bot_won), 0, 1)

    def update(self, w: World) -> None:
        prev, self.prev = self.prev, w
        if prev is not None and w.my_score + w.foe_score < prev.my_score + prev.foe_score:
            self.start, self.goals = self.skill, 0  # another match
        if prev is None:
            self.behind = w.my_score - w.foe_score
            return
        if w.my_score > prev.my_score or w.foe_score > prev.foe_score:
            self._nudge(GOAL_STEP, self._goal_share(), w.my_score > prev.my_score)
            self.p.goals_seen += 1
            self.goals += 1
            if self.goals % SPAN == 0:
                self.start = self.skill
        self.behind = w.my_score - w.foe_score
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
