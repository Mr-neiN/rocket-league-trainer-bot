"""A match length of our own: when it ends, and that everybody is told."""
from pathlib import Path

import pytest
from match_clock import MatchClock, set_length
from rlbot import flat
from rlbot.config import load_match_config

Phase = flat.MatchPhase
MATCHES = Path(__file__).resolve().parent.parent / "matches"


class Game:
    def __init__(self, minutes=1):
        self.clock, self.now, self.score, self.teams = MatchClock(minutes), 0.0, [0, 0], (0, 1)

    def play(self, seconds, phase=Phase.Active):
        for _ in range(round(seconds * 10)):
            self.now += 0.1
            p = self.clock(flat.GamePacket(
                players=[flat.PlayerInfo(team=t) for t in self.teams],
                match_info=flat.MatchInfo(seconds_elapsed=self.now, match_phase=phase, is_unlimited_time=True),
                teams=[flat.TeamInfo(i, s) for i, s in enumerate(self.score)]))
        return p


def test_counts_only_play():
    g = Game()
    g.teams = (0,)
    g.play(20)  # before the bot is there
    g.teams = (0, 1)
    p = g.play(10)
    assert p.match_info.game_time_remaining == pytest.approx(50, abs=0.2)
    for phase in (Phase.Paused, Phase.Replay, Phase.Countdown, Phase.Kickoff, Phase.GoalScored):
        g.play(30, phase)
    assert g.play(10).match_info.game_time_remaining == pytest.approx(40, abs=0.7)


def test_ends_with_a_winner_and_keeps_the_score():
    g = Game()
    g.score = [1, 0]
    assert g.play(59).match_info.match_phase == Phase.Active
    assert g.play(2).match_info.match_phase == Phase.Ended
    g.score = [1, 1]
    p = g.play(1)
    assert p.match_info.match_phase == Phase.Ended and [t.score for t in p.teams] == [1, 0]


def test_a_draw_goes_to_overtime():
    g = Game()
    p = g.play(90)
    assert p.match_info.is_overtime and p.match_info.match_phase == Phase.Active and "next goal" in g.clock.text()
    g.score = [0, 1]
    assert g.play(0.1, Phase.GoalScored).match_info.match_phase == Phase.Ended


def test_starts_again_for_another_match():
    g = Game()
    g.score = [0, 2]
    g.play(70)
    g.now, g.score = 0.0, [0, 0]
    p = g.play(1)
    assert p.match_info.match_phase == Phase.Active and p.match_info.game_time_remaining > 58


@pytest.mark.parametrize("name", ["1v1", "2v2", "friend", "nemesis"])
def test_every_bot_is_told(name):
    match = load_match_config(MATCHES / f"{name}.toml")
    assert set_length(match, 10) is None and match.mutators.match_length == flat.MatchLengthMutator.TenMinutes
    assert set_length(match, 7) == 7
    match = flat.MatchConfiguration.unpack(match.pack())  # as the server gets it
    assert match.mutators.match_length == flat.MatchLengthMutator.Unlimited
    bots = [p.variety for p in match.player_configurations if isinstance(p.variety, flat.CustomBot)]
    assert bots and all([(e.name, e.value) for e in b.environment] == [("RIVAL_MINUTES", "7")] for b in bots)


def test_no_time_limit():
    match = load_match_config(MATCHES / "1v1.toml")
    assert set_length(match, 0) is None and match.mutators.match_length == flat.MatchLengthMutator.Unlimited
    assert not any(p.variety.environment for p in match.player_configurations if isinstance(p.variety, flat.CustomBot))
    g = Game(None)
    g.score = [3, 0]
    p = g.play(4000)
    assert p.match_info.match_phase == Phase.Active and p.match_info.is_unlimited_time


def test_without_a_length_nothing_changes(monkeypatch):
    monkeypatch.delenv("RIVAL_MINUTES", raising=False)
    p = flat.GamePacket()
    assert MatchClock.for_bot()(p) is p
