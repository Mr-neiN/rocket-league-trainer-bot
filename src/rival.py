"""Rival: a trained driver, held just above the level of the person playing.

GalactusV2 by SoldierDoge drives (see driver.py).
"""
from __future__ import annotations

import os
from math import inf, log
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("RLBOT_AGENT_ID", "local/rival")

from rlbot.flat import BallPrediction, ControllerState, GamePacket, MatchPhase  # noqa: E402
from rlbot.managers import Bot  # noqa: E402

import difficulty  # noqa: E402
from coach import RECORD_DIR, Coach  # noqa: E402
from difficulty import Difficulty  # noqa: E402
from driver import Galactus  # noqa: E402
from match_clock import MatchClock  # noqa: E402
from scouting import PROFILE_DIR, Profile, Scout  # noqa: E402
from world import clamp, read_world  # noqa: E402

RIVAL_DIR = PROFILE_DIR / "rival"
START_LEVEL = 0.6
FULL_SKIP, SLOW_SKIP = 8, 24  # game ticks between decisions, at level 1 and 0


def handicap(level: float) -> tuple[int, float]:
    """(ticks between decisions, how surely it picks its best move: see Driver.act)."""
    s = clamp(level, 0, 1)
    return round(SLOW_SKIP + (FULL_SKIP - SLOW_SKIP) * s), inf if s == 1 else log((3 + s) / (1 - s), 3)


class Level:
    """One profile's level for one team size, in the shape Difficulty expects."""

    def __init__(self, profile: Profile, mode: str):
        self.profile, self.mode = profile, mode
        self.entry = profile.levels.get(mode, [START_LEVEL, 0])

    def _set(self, i: int, value: float) -> None:
        self.entry[i] = value
        self.profile.levels[self.mode] = self.entry  # only once there is something to say

    skill = property(lambda self: self.entry[0], lambda self, v: self._set(0, v))
    goals_seen = property(lambda self: self.entry[1], lambda self, v: self._set(1, v))


class Rival(Bot):
    folder, coach_folder = RIVAL_DIR, RECORD_DIR
    needs_prediction = True  # for the simulator; the game always sends it
    driver: Galactus | None = None

    def __init__(self):
        super().__init__()
        self.tick_skip, self.sure = handicap(1)
        self.ticks, self.frame, self.decide = 0, None, True
        self.doing = self.planned = np.zeros(8)  # moves, as in driver.MOVES
        self.setup: tuple | None = None
        self.scout: Scout | None = None
        self.coach: Coach | None = None
        self.difficulty: Difficulty | None = None
        self.clock = MatchClock.for_bot()
        self.drill = float(os.environ.get("RIVAL_DRILL") or 0)  # the level to play a drill at
        self.online = bool(os.environ.get("RIVAL_ONLINE"))  # a friend joins from another PC, maybe later
        self.calls = 0
        self.with_person = False  # on their team
        self.reported = False

    def _set_up(self, packet: GamePacket, human: int | None) -> None:
        """Runs when the line-up is first seen, and again if it changes."""
        self.retire()  # keep what was learned so far
        self.scout = self.coach = self.difficulty = None
        if human is None:
            return
        players = packet.players
        person = players[human]
        profile = Profile(person.name, self.folder)
        size = max(sum(p.team == t for p in players) for t in (0, 1))
        self.duel = size == 1
        self.with_person = players[self.index].team == person.team
        self.difficulty = Difficulty(Level(profile, f"{size}v{size}"))
        # Every copy of the bot works out the same level from the same goals,
        # but only one of them may write it down.
        opponents = [i for i, p in enumerate(players) if p.team != person.team and p.is_bot]
        if opponents and opponents[0] == self.index:
            self.scout = Scout(profile)
            self.coach = Coach(person.name, f"{size}v{size}", self.coach_folder)
            self.logger.info("Scouting report:\n%s", profile.report())

    def _watch(self, packet: GamePacket) -> None:
        players = packet.players
        if self.online and sum(not p.is_bot for p in players) < 2:
            return  # one against two says nothing about how good they are
        human = next((i for i, p in enumerate(players) if not p.is_bot), None)
        setup = (human, players[human].name if human is not None else "", tuple(p.team for p in players))
        if setup != self.setup:
            self.setup = setup
            self._set_up(packet, human)
        if self.difficulty is None:
            return
        ended = packet.match_info.match_phase == MatchPhase.Ended
        team = players[human].team
        scores = {t.team_index: t.score for t in packet.teams}
        # Judged from the side playing against the person, even as a teammate.
        self.difficulty.update(SimpleNamespace(
            my_score=scores.get(1 - team, 0), foe_score=scores.get(team, 0), ended=ended
        ))
        if self.scout is None:
            return
        self.scout.update(read_world(packet, BallPrediction(), self.field_info, self.index, human))
        self.coach.update(packet, self.field_info, human)
        if not self.duel:
            self.scout.plan.kickoff = "fast"
        if ended and not self.reported:
            self.scout.p.save()
            self.logger.info("Updated report:\n%s", self.scout.p.report())
        self.reported = ended

    def get_output(self, packet: GamePacket) -> ControllerState:
        packet = self.clock(packet)
        if self.scout:  # only one of the copies
            self.clock.draw(self.renderer)
        self.calls += 1
        if self.drill:
            pass  # a drill is no fair match: learn nothing from it
        elif packet.balls and (self.calls % 4 == 1 or self._is_news(packet)):
            self._watch(packet)
        if self.difficulty is None:
            level = difficulty.FIXED_SKILL or (START_LEVEL if self.online else 1.0)
        else:
            level = self.difficulty.mate if self.with_person else self.difficulty.play
        level = self.drill or level
        self.tick_skip, self.sure = handicap(level)
        return self._drive(packet)

    def _drive(self, packet: GamePacket) -> ControllerState:
        """Decides every `tick_skip` ticks what to do in the next ones, as in training."""
        if packet.balls and self.index < len(packet.players):
            if self.driver is None:
                self.driver = Galactus(self.field_info)
            frame = packet.match_info.frame_num
            if self.frame is None or frame < self.frame:
                self.frame, self.decide = frame, True
            self.ticks += frame - self.frame
            self.frame = frame
            self.driver.watch(packet)
            phase, skip, sure = packet.match_info.match_phase, self.tick_skip, self.sure
            if phase == MatchPhase.Kickoff and (self.scout is None or self.scout.plan.kickoff == "fast"):
                skip, sure = handicap(1)  # the kickoff as trained, rather than one at its level
            elif phase == MatchPhase.Ended:
                sure = 0  # celebrate with anything
            if self.decide:
                self.decide = False
                self.planned = self.driver.act(packet, self.index, self.doing, self.ball_prediction, sure)
            if self.ticks >= skip - 1:
                self.doing = self.planned
            if self.ticks >= skip:
                self.ticks, self.decide = 0, True
        throttle, steer, pitch, yaw, roll, jump, boost, handbrake = map(float, self.doing)
        return ControllerState(throttle, steer, pitch, yaw, roll, jump > 0, boost > 0, handbrake > 0)

    phase = None

    def _is_news(self, packet: GamePacket) -> bool:
        changed = packet.match_info.match_phase != self.phase
        self.phase = packet.match_info.match_phase
        return changed

    def retire(self):
        if self.scout:
            self.scout.p.save()
        if self.coach:
            self.coach.save()


if __name__ == "__main__":
    Rival().run(wants_match_communications=False, wants_ball_predictions=True)
