"""The coach: does it count correctly, and does it name the right weakness?"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import coach as c
import pytest
from coach import CAUSES, METRICS, SURE, Coach, gaps, load_matches, record_path, report
from rlbot.flat import ControllerState, MatchPhase
from world import Ball, Car, Vec, World


def car(**k):
    d = dict(pos=Vec(0, -2000, 17), vel=Vec(0, 1000), ang=Vec(0, 0), forward=Vec(0, 1), right=Vec(-1, 0),
             up=Vec(0, 0, 1), boost=50, grounded=True, alive=True, touch=-1.0)
    return Car(**{**d, **k})


def world(t, ball=None, me=None, foe=None, mates=(), score=(0, 0), ended=False):
    ball = ball or Ball(Vec(0, 0, 93), Vec(0, 0))
    return World(t, False, not ended, ended, me or car(), list(mates), [foe or car(pos=Vec(0, 3000, 17))],
                 ball, [ball], [], *score)


@pytest.fixture
def coach(tmp_path):
    c = Coach("Me", "1v1", tmp_path)
    c.see(world(1.0))
    return c


def test_touch_followed_by_opponent_is_not_kept(coach):
    coach.see(world(5.0))
    coach.see(world(5.1, me=car(touch=5.1)))
    coach.see(world(5.5, me=car(touch=5.1)))
    coach.see(world(5.9, me=car(touch=5.1), foe=car(pos=Vec(0, 3000), touch=5.9)))
    assert coach.counts["kept"] == [0, 1]


def test_touch_followed_by_own_touch_is_kept(coach):
    for t, touch in ((5.0, -1), (5.1, 5.1), (5.5, 5.1), (5.9, 5.9)):
        coach.see(world(t, me=car(touch=touch)))
    assert coach.counts["kept"] == [1, 1]


@pytest.mark.parametrize("scored", [True, False])
def test_shot_and_finishing(coach, scored):
    ball = Ball(Vec(0, 3000, 93), Vec(0, 2000))
    coach.see(world(5.0, ball))
    for t in (5.1, 5.15, 5.25):
        coach.see(world(t, ball, me=car(touch=5.1)))
    coach.see(world(5.5 if scored else 5.4, ball, me=car(touch=5.1), score=(int(scored), 0),
                    foe=car(pos=Vec(0, 4900), touch=-1 if scored else 5.4)))
    assert coach.counts["on_target"][0] == 1
    assert coach.counts["finishing"] == [int(scored), 1]


@pytest.mark.parametrize("me,mine,expected", [
    (dict(pos=Vec(0, 3000)), -1, "upfield"),
    (dict(boost=80), 19.0, "giveaway"),
    (dict(boost=2), -1, "no_boost"),
    (dict(boost=80), -1, "beaten"),
])
def test_cause_of_a_conceded_goal(coach, me, mine, expected):
    for k in range(1, 5):  # a while after the kickoff
        coach.see(world(1 + k * 0.4))
    coach.last_touch["me"] = mine
    coach.see(world(20.0, me=car(**me)))
    coach.see(world(20.1, me=car(**me), foe=car(touch=20.1)))
    coach.see(world(21.0, me=car(**me), foe=car(touch=20.1), score=(0, 1)))
    assert coach.causes == {**dict.fromkeys(CAUSES, 0), expected: 1}


@pytest.mark.parametrize("mate_y,judged", [(-3000, 1), (-300, 0)])
def test_only_judged_on_own_kickoffs(coach, mate_y, judged):
    mate = car(pos=Vec(0, mate_y, 17))
    for k in range(12):
        coach.see(world(5 + k * 0.4, Ball(Vec(0, 900, 93), Vec(0, 0)), mates=[mate]))
    assert coach.counts["kickoffs"] == [judged, judged]


@pytest.mark.parametrize("grounded", [True, False])
def test_driving_up_a_wall_is_not_an_aerial(coach, grounded):
    ball = Ball(Vec(4000, 0, 900), Vec(0, 0))
    coach.see(world(5.0, ball))
    coach.see(world(5.1, ball, me=car(pos=Vec(3900, 0, 850), grounded=grounded, touch=5.1)))
    assert coach.counts["high_touches"][0] == (not grounded)


def test_boost_counts(coach):
    fast = dict(vel=Vec(0, 2250))
    coach.see(world(5.0, me=car(boost=50, **fast)))
    coach.see(world(5.1, me=car(boost=47, **fast)))
    coach.see(world(5.2, me=car(boost=5)))
    # The second drop also started from top speed.
    assert coach.counts["boost_wasted"] == [45, 45]
    assert coach.counts["boost_empty"][0] > 0


def test_saved_once_per_match(tmp_path):
    c = Coach("Me", "1v1", tmp_path)
    for k in range(700):
        c.see(world(1 + k * 0.1))
    c.see(world(72, ended=True))
    c.save()
    assert len(load_matches(record_path("Me", tmp_path))) == 1


REF = {"kept": {"value": 0.6, "spread": 0.1}, "fifty": {"value": 0.5, "spread": 0.15},
       "on_target": {"value": 1.7, "spread": 0.5}}


def match(minutes=5, causes=None, **counts):
    full = {k: [0, 0] for k in METRICS}
    full.update(counts)
    return {"mode": "1v1", "minutes": minutes, "goals": [2, 3], "counts": full,
            "causes": {**dict.fromkeys(CAUSES, 0), **(causes or {})}}


def test_names_the_real_weakness_first():
    ms = [match(kept=[24, 40], fifty=[3, 15], on_target=[8, 5])] * 4
    text = report(ms, REF, "1v1")
    assert "1. 50/50s" in text and "First touch" not in text and "Shooting" not in text


def test_says_nothing_from_too_little():
    assert "more minutes" in report([match(3, fifty=[0, 9])], REF, "1v1")
    # Two lost 50/50s are not a pattern.
    assert gaps([match(10, fifty=[0, 2])], REF)[0][1] < SURE


def test_does_not_judge_what_the_benchmark_leaves_out():
    ms = [match(boost_empty=[4, 5], kept=[25, 40])] * 4
    assert "Boost management" not in report(ms, REF, "1v1")


def test_weakness_that_costs_goals_moves_up():
    kept, shots = [18, 40], [4.2, 5]
    plain = report([match(kept=kept, on_target=shots)] * 4, REF, "1v1")
    costly = gaps([match(kept=kept, on_target=shots)] * 4, REF)
    assert costly[0][2] in ("kept", "on_target")
    text = report([match(causes={"giveaway": 3}, kept=kept, on_target=shots)] * 4, REF, "1v1")
    assert "1. First touch" in text and "12 just after your own touch" in text and plain


def test_broken_file_is_kept_and_replaced(tmp_path):
    path = record_path("Me", tmp_path)
    path.write_text("{oops", "utf-8")
    assert load_matches(path) == []
    assert path.with_suffix(".broken").read_text("utf-8") == "{oops"


def test_scouting_report_leaves_the_coach_file_alone(tmp_path):
    shutil.copytree(Path(c.__file__).parent, tmp_path / "src")
    record = record_path("Me", tmp_path / "profiles" / "coach")
    record.parent.mkdir(parents=True)
    record.write_text('{"name": "Me", "matches": []}', "utf-8")
    subprocess.run([sys.executable, str(tmp_path / "src" / "scouting.py")], check=True)
    assert record.read_text("utf-8") == '{"name": "Me", "matches": []}'


# --- whole matches: a strong player given one known weakness ----------------


def no_jumping(o, p):
    o.jump = False


def boost_always_on(o, p):
    o.boost = True


def sleeps_at_kickoff(o, p):
    if p.match_info.match_phase == MatchPhase.Kickoff:
        o.throttle, o.boost, o.jump = 0, False, False


@pytest.mark.parametrize("weakness,key,size", [
    (None, None, 2), (no_jumping, "high_touches", 2), (boost_always_on, "boost_empty", 2),
    (sleeps_at_kickoff, "kickoffs", 1),  # alone, so nobody takes them for the player
], ids=["none", "aerials", "boost", "kickoffs"])
def test_sim_finds_a_planted_weakness(tmp_path, monkeypatch, weakness, key, size):
    import arena
    import coach as c
    from rival import Rival
    from scouting import Profile
    from strength import nexto, seat

    monkeypatch.setattr(Rival, "folder", tmp_path)
    monkeypatch.setattr(Rival, "coach_folder", tmp_path / "coach")
    p = Profile("player0", tmp_path)
    p.levels[f"{size}v{size}"] = [0.7, 30]  # about even for a full-strength Nexto
    p.save()
    m = arena.Match([0] * size + [1] * size, 11, humans=(0,))
    bots = {0: nexto(m, 0), **{i: seat(Rival(), m, i) for i in range(1, 2 * size)}}
    play = bots[0].get_output

    def flawed(packet):
        o = play(packet)
        o = ControllerState(o.throttle, o.steer, o.pitch, o.yaw, o.roll, o.jump, o.boost, o.handbrake)
        if weakness:
            weakness(o, packet)
        return o

    bots[0].get_output = flawed
    m.run(bots, 900 if weakness in (no_jumping, sleeps_at_kickoff) else 600, every=2)  # these chances are rare
    bots[size].retire()
    text = c.full_report(tmp_path / "coach", everything=True)
    print("SCORE", m.score)
    print(text)
    advice = text.split("ALREADY GOOD")[0].split("HOW YOU")[0]
    if key:
        assert METRICS[key][3] in advice
    else:
        assert "1. " not in advice
