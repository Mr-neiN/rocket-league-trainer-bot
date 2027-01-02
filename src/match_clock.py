"""Match lengths the game does not offer: an unlimited match with a clock of our own.

run.py and every bot keep the same clock from the same packets, so they agree on
when the match is over without having to talk to each other.
"""
from __future__ import annotations

import math
import os

from rlbot import flat

MOST = 60  # minutes
VARIABLE = "RIVAL_MINUTES"
Phase, Length = flat.MatchPhase, flat.MatchLengthMutator
BUILT_IN = {5: Length.FiveMinutes, 10: Length.TenMinutes, 20: Length.TwentyMinutes}


def set_length(match: flat.MatchConfiguration, minutes: int) -> int | None:
    """Prepares the match; 0 minutes is no limit. Returns the minutes to time ourselves, or None if there is no need."""
    if minutes in BUILT_IN:
        match.mutators.match_length = BUILT_IN[minutes]
        return None
    match.mutators.match_length = Length.Unlimited
    if not minutes:
        return None
    match.enable_rendering = flat.DebugRendering.OnByDefault  # to show the time left
    for player in match.player_configurations:
        if isinstance(player.variety, flat.CustomBot):
            bot = player.variety
            bot.environment = [*bot.environment, flat.EnvironmentVariable(VARIABLE, str(minutes))]
            player.variety = bot
    return minutes


class MatchClock:
    """Call it with every packet: it returns the packet with this clock's time in it."""

    def __init__(self, minutes: float | None):
        self.minutes = minutes
        self.reset()

    @classmethod
    def for_bot(cls) -> MatchClock:
        return cls(float(os.environ.get(VARIABLE) or 0) or None)

    def reset(self) -> None:
        self.left = (self.minutes or 0) * 60.0
        self.now: float | None = None
        self.running = self.overtime = False
        self.goals = 0
        self.final = None  # the teams as they were when time ran out
        self.shown = None

    def __call__(self, packet: flat.GamePacket) -> flat.GamePacket:
        if not self.minutes:
            return packet
        info, scores = packet.match_info, [t.score for t in packet.teams]
        if self.now is not None and (info.seconds_elapsed < self.now or sum(scores) < self.goals):
            self.reset()  # another match
        # The game may start before everybody is in it. That time does not count.
        both = len({p.team for p in packet.players}) == 2
        running = both and info.match_phase == Phase.Active
        if running and self.running and not self.final:
            self.left = max(0.0, self.left - min(info.seconds_elapsed - self.now, 0.5))
        self.now, self.running, self.goals = info.seconds_elapsed, running, sum(scores)
        if self.left == 0 and not self.final:
            if len(set(scores)) > 1:
                self.final = list(packet.teams)
            else:
                self.overtime = True  # the next goal decides it
        return flat.GamePacket(
            packet.players, packet.boost_pads, packet.balls,
            flat.MatchInfo(
                seconds_elapsed=info.seconds_elapsed, game_time_remaining=self.left,
                is_overtime=self.overtime, is_unlimited_time=False,
                match_phase=Phase.Ended if self.final else info.match_phase,
                world_gravity_z=info.world_gravity_z, game_speed=info.game_speed,
                last_spectated=info.last_spectated, frame_num=info.frame_num,
            ),
            self.final or packet.teams,
        )

    def text(self) -> str:
        if self.final:
            return "Time's up"
        if self.overtime:
            return "Overtime: next goal wins"
        s = math.ceil(self.left)
        return f"{s // 60}:{s % 60:02} left"

    def draw(self, renderer) -> None:
        """The game's own clock knows nothing of the limit, so write it below."""
        if not self.minutes or not renderer.can_render or self.shown == self.text():
            return
        self.shown = self.text()
        renderer.begin_rendering("match_clock")
        renderer.draw_string_2d(f" {self.shown} ", 0.5, 0.12, 1.5, flat.Color(255, 255, 255, 255),
                                flat.Color(0, 0, 0, 150), flat.TextHAlign.Center)
        renderer.end_rendering()
