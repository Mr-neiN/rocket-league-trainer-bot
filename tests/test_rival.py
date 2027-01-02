"""Rival in accurate physics, with a held-back Nexto standing in for the person."""
import json
from math import inf

import arena
import pytest
import rival
from rival import Rival, handicap
from rlbot.flat import GamePacket
from scouting import Profile
from strength import nexto, seat


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(Rival, "folder", tmp_path)
    monkeypatch.setattr(Rival, "coach_folder", tmp_path / "coach")
    return lambda match, index: seat(Rival(), match, index)


@pytest.mark.parametrize("sx,sy", [(1, 1), (1, -1), (-1, 1), (-1, -1)])
def test_ball_squeezed_through_a_corner_restarts_play(sx, sy):
    m = arena.Match([0, 1])
    s = m.arena.ball.get_state()
    s.pos = arena.rs.Vec(3950 * sx, 4950 * sy, 300)
    m.arena.ball.set_state(s)
    m.run({}, 0.1)
    ball = m.arena.ball.get_state().pos
    assert (round(ball.x), round(ball.y)) == (0, 0) and m.score == [0, 0]


def test_handicap_scale():
    assert handicap(1) == (8, inf) and handicap(0) == (24, 1)
    assert all(handicap(k / 20)[1] < handicap((k + 1) / 20)[1] for k in range(20))
    skips = [handicap(k / 20)[0] for k in range(21)]
    assert skips == sorted(skips, reverse=True)


@pytest.mark.parametrize("player,low,high", [(0.35, 0.0, 0.55), (0.9, 0.65, 1.0)])
def test_sim_finds_the_players_level(make, player, low, high):
    m = arena.Match([0, 1], 7, humans=(0,))
    r = make(m, 1)
    path = []
    m.run({0: nexto(m, 0, player), 1: r}, 1100, every=2, on_goal=lambda m: path.append(round(r.difficulty.skill, 2)))
    half = path[len(path) // 2:]
    settled = sum(half) / len(half)
    print("LEVEL player", player, "score", m.score, "settled", round(settled, 2), "path", path)
    r.retire()
    print(r.scout.p.report())
    assert low < settled < high
    saved = json.loads(r.scout.p.path.read_text("utf-8"))
    assert saved["levels"]["1v1"] == [r.difficulty.skill, sum(m.score)]


def test_sim_two_against_two(make, tmp_path):
    m = arena.Match([0, 0, 1, 1], 3, humans=(0,))
    mate, a, b = (make(m, i) for i in (1, 2, 3))
    bots = {0: nexto(m, 0, 0.6), 1: mate, 2: a, 3: b}
    for _ in range(10):  # some matches stay without a goal for a while
        m.run(bots, 100, every=2)
        if sum(m.score) > 1:
            break
    assert sum(m.score)
    assert all(len(x.ball_prediction.slices) for x in (mate, a, b))
    print("2v2", m.score, [x.difficulty.skill for x in (mate, a, b)])
    # All three agree on the level, and exactly one of them keeps the file.
    assert mate.difficulty.skill == a.difficulty.skill == b.difficulty.skill
    assert [bool(x.scout) for x in (mate, a, b)] == [False, True, False]
    a.retire()
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1 and len(list((tmp_path / "coach").glob("*.json"))) == 1
    assert json.loads(files[0].read_text("utf-8"))["levels"]["2v2"][1] == sum(m.score)


def test_sim_full_strength_without_a_person(make, monkeypatch):
    m = arena.Match([0, 1], 5)
    r = make(m, 1)
    m.run({0: nexto(m, 0), 1: r}, 5, every=2)
    assert (r.tick_skip, r.sure) == (8, inf) and r.scout is None


def test_sim_picks_up_where_it_left_off(make, tmp_path):
    p = Profile("player0", tmp_path)
    p.levels["1v1"] = [0.42, 30]
    p.save()
    m = arena.Match([0, 1], 5, humans=(0,))
    r = make(m, 1)
    m.run({0: nexto(m, 0), 1: r}, 2, every=2)
    assert (r.tick_skip, r.sure) == handicap(0.42)


def test_only_the_opponents_ease_off(make):
    m = arena.Match([0, 0, 1, 1], 3, humans=(0,))
    bots = {i: make(m, i) for i in (1, 2, 3)}
    m.run(bots, 0.2)
    m.score = [0, 1]
    m.run(bots, 0.2)
    m.score = [0, 4]
    m.run(bots, 0.2)
    mate, a, b = bots.values()
    level = mate.difficulty.skill
    assert (mate.tick_skip, mate.sure) == handicap(level)
    assert (a.tick_skip, a.sure) == (b.tick_skip, b.sure) == handicap(level - 0.12)


def test_sim_a_friend_joins_during_the_match(make, tmp_path):
    m = arena.Match([1, 1, 0, 0], 4, humans=(2, 3))
    a, b = make(m, 0), make(m, 1)
    everyone, joined = m.packet, []

    def packet():
        p = everyone()
        if joined:
            return p
        return GamePacket(p.players[:3], p.boost_pads, p.balls, p.match_info, p.teams)

    m.packet = packet
    m.run({0: a, 1: b, 2: nexto(m, 2, 0.6)}, 39, every=2)
    assert a.coach.name == "player2" and b.coach is None
    joined.append(True)
    m.run({0: a, 1: b, 2: nexto(m, 2, 0.6), 3: nexto(m, 3, 0.6)}, 100, every=2)
    assert a.coach.name == "player2" and a.coach.mode == "2v2" and a.coach.minutes > 1
    assert a.difficulty.skill == b.difficulty.skill
    a.retire()
    assert len(list((tmp_path / "coach").glob("*.json"))) == 1
    # A level is only written down once there was a goal, and this may end 0-0.
    assert list(Profile("player2", tmp_path).levels) == (["2v2"] if any(m.score) else [])


def test_sim_a_match_with_its_own_length(make, tmp_path, monkeypatch):
    monkeypatch.setenv("RIVAL_MINUTES", "1")
    m = arena.Match([0, 1], 7, humans=(0,))
    r, results = make(m, 1), []
    monkeypatch.setattr(rival.Difficulty, "_nudge", lambda self, step, target, won: results.append((step, won)))
    bots = {0: nexto(m, 0, 0.6), 1: r}
    for _ in range(60):
        m.run(bots, 5, every=2)
        if r.clock.final:
            break
    m.run(bots, 2, every=2)
    score = [t.score for t in r.clock.final]
    print("TIMED", score, "at", round(m.now), "s, overtime", r.clock.overtime)
    assert score[0] != score[1] and r.clock.left == 0
    assert results[-1] == (rival.difficulty.WIN_STEP, score[1] > score[0]) and len(results) == sum(score) + 1
    saved = json.loads(next((tmp_path / "coach").glob("*.json")).read_text("utf-8"))["matches"]
    assert len(saved) == 1 and saved[0]["goals"] == score


def test_sim_stopping_a_match_without_a_limit_keeps_what_was_learned(make, tmp_path):
    m = arena.Match([0, 1], 7, humans=(0,))
    r = make(m, 1)
    bots = {0: nexto(m, 0, 0.6), 1: r}
    for _ in range(60):
        m.run(bots, 5, every=2)
        if any(m.score) and r.coach.minutes > 1:
            break
    r.retire()  # what RLBot calls when the match is stopped
    saved = json.loads(next((tmp_path / "coach").glob("*.json")).read_text("utf-8"))["matches"]
    assert len(saved) == 1 and saved[0]["goals"] == list(m.score) and any(m.score)
    assert Profile("player0", tmp_path).levels["1v1"][1] == sum(m.score)


def test_sim_the_person_changes_sides(make):
    """The game puts them on either side at first, and RLBot then on the right one."""
    m = arena.Match([1, 0, 1, 0], 4, humans=(3,))
    bots = {i: make(m, i) for i in range(3)}
    m.teams[3] = 1
    m.run(bots, 0.5, every=2)
    m.teams[3] = 0
    m.run(bots, 0.5, every=2)
    assert [bool(b.scout) for b in bots.values()] == [True, False, False]
    assert bots[0].coach.mode == "2v2" and bots[0].scout.p.levels == {}


def test_online_learns_only_with_both_people(make, monkeypatch):
    monkeypatch.setenv("RIVAL_ONLINE", "1")
    m = arena.Match([0, 1, 1], 3, humans=(0,))
    a, b = make(m, 1), make(m, 2)
    m.run({1: a, 2: b}, 3, every=2)
    assert a.difficulty is None and a.tick_skip == handicap(rival.START_LEVEL)[0]
    m = arena.Match([0, 1, 1, 0], 3, humans=(0, 3))
    a, b = make(m, 1), make(m, 2)
    m.run({1: a, 2: b}, 3, every=2)
    assert a.difficulty and a.scout and not b.scout
