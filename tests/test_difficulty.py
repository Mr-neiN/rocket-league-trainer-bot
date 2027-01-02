"""How the level moves within a match, and what it plays at."""
from types import SimpleNamespace

import pytest
from difficulty import EASE, MOST_EASE, RISE, Difficulty


class Match:
    def __init__(self, level=0.5, goals_seen=60):
        self.p = SimpleNamespace(skill=level, goals_seen=goals_seen)
        self.d, self.bot, self.you = Difficulty(self.p), 0, 0
        self.tell()

    def tell(self, ended=False):
        self.d.update(SimpleNamespace(my_score=self.bot, foe_score=self.you, ended=ended))

    def goals(self, who):
        for c in who:
            self.bot, self.you = self.bot + (c == "b"), self.you + (c == "y")
            self.tell()
        return self.d


def test_an_early_lead_hardly_turns_it_up():
    d = Match().goals("yyyy")
    assert d.skill > 0.54 and d.play == pytest.approx(0.5 + RISE)


def test_eases_off_for_whoever_falls_behind():
    level = Match().goals("b").play
    assert level < 0.5
    d = Match().goals("bbb")
    assert d.play == pytest.approx(d.skill - 2 * EASE)
    d = Match().goals("bbbbbbbbb")
    assert d.play == pytest.approx(d.skill - MOST_EASE)  # but not without end
    assert Match().goals("bbbyyy").play > 0.48


def test_goals_against_an_eased_bot_say_less():
    ahead, behind = Match().goals("bbb"), Match()
    before = ahead.skill
    m = Match()
    m.goals("bbb")
    m.goals("y")
    behind.goals("y")
    assert m.d.skill - before < behind.d.skill - 0.5


def test_a_new_match_and_a_long_one_start_from_the_level_by_then():
    m = Match()
    m.goals("yyyy")
    m.bot = m.you = 0
    m.tell()
    assert m.d.play == m.d.skill > 0.54
    assert Match().goals("y" * 12).play == pytest.approx(Match().goals("y" * 12).skill)
