from __future__ import annotations

from rlbot.flat import ControllerState, GamePacket
from rlbot.managers import Bot

from difficulty import Difficulty, Reaction, limits
from match_clock import MatchClock
from scouting import Profile, Scout
from tactics import Tactician
from world import read_world


class AdaptiveBot(Bot):
    foe_name: str | None = None
    scout: Scout | None = None
    brain: Tactician | None = None
    difficulty: Difficulty | None = None
    reaction: Reaction | None = None
    saved_at_end = False
    clock: MatchClock | None = None

    def pick_foe(self, packet: GamePacket) -> int | None:
        """The opponent to scout: a human if there is one, and stick with them."""
        foes = [i for i, p in enumerate(packet.players) if p.team != self.team]
        if not foes:
            return None
        return min(foes, key=lambda i: (packet.players[i].is_bot, packet.players[i].name != self.foe_name))

    def get_output(self, packet: GamePacket) -> ControllerState:
        if not packet.balls:
            return ControllerState()
        self.clock = self.clock or MatchClock.for_bot()
        packet = self.clock(packet)
        self.clock.draw(self.renderer)
        foe = self.pick_foe(packet)
        name = packet.players[foe].name if foe is not None else "nobody"
        if self.scout is None or name != self.foe_name:
            if self.scout and self.foe_name != "nobody":
                self.scout.p.save()
            self.foe_name = name
            self.scout = Scout(Profile(name))
            self.brain = Tactician(self.scout)
            self.difficulty = Difficulty(self.scout.p)
            self.reaction = Reaction()
            self.logger.info("Scouting report:\n%s", self.scout.p.report())
        w = read_world(packet, self.ball_prediction, self.field_info, self.index, foe)
        self.difficulty.update(w)  # first, so the scout saves the new level
        self.scout.update(w)
        if w.ended and not self.saved_at_end:
            self.scout.p.save()
            self.logger.info("Updated report:\n%s", self.scout.p.report())
        self.saved_at_end = w.ended
        allowed = limits(self.difficulty.skill)
        return self.brain.act(self.reaction.view(w, allowed.reaction), allowed)

    def retire(self):
        if self.scout and self.foe_name != "nobody":
            self.scout.p.save()


if __name__ == "__main__":
    AdaptiveBot("local/adaptive_bot").run()
