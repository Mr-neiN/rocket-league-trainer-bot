import json
import math
import random
import time
from dataclasses import replace

import pytest
import sim as S
import aerial
import bot as bot_module
import difficulty
from difficulty import Difficulty, Reaction, limits
from scouting import Profile, Scout, side_of
from tactics import Flip, Tactician, drive, recover
from world import Ball, Car, Vec, World, read_world
from rlbot import flat


@pytest.fixture
def make_bot(tmp_path, monkeypatch):
    def make(seed=1, skill=1.0):
        # Fixed at full strength unless a test asks for the self-adjusting kind.
        monkeypatch.setattr(difficulty, "FIXED_SKILL", skill)
        monkeypatch.setattr(bot_module, "Profile", lambda n: Profile(n, tmp_path))
        monkeypatch.setattr(bot_module, "Scout", lambda p: Scout(p, random.Random(seed)))

        def brain(scout):
            t = Tactician(scout)
            t.rng = random.Random(seed)  # its aim is off by a random amount
            return t

        monkeypatch.setattr(bot_module, "Tactician", brain)
        b = bot_module.AdaptiveBot("test/bot")
        b.index, b.team = 1, 1
        return b
    return make


def run(make_bot, policy, seconds, seed=1):
    b = make_bot(seed)
    s = S.Sim(policy, random.Random(seed))
    b.field_info = s.field
    modes = {}
    s.play(b, seconds, modes)
    b.retire()
    print(s.score, modes, "\n" + b.scout.p.report())
    return b, s


def car(**k):
    d = dict(pos=Vec(0, 0, 17), vel=Vec(0, 0), ang=Vec(0, 0), forward=Vec(0, 1), right=Vec(-1, 0),
             up=Vec(0, 0, 1), boost=50, grounded=True, alive=True, touch=-1.0)
    return Car(**{**d, **k})


def world(now, ball, me=None, foe=None, score=(0, 0), kickoff=False):
    return World(now, kickoff, True, False, me or car(pos=Vec(0, -3000)), [], [foe or car(pos=Vec(0, 4000))],
                 ball, [ball], [], *score)


def test_both_teams_see_the_same_world():
    s = S.Sim(S.ball_chaser, random.Random(1))
    p, pred = s.packet(), s.prediction()
    a, b = read_world(p, pred, s.field, 0, 1), read_world(p, pred, s.field, 1, 0)
    for u, v in ((a.me.pos, b.me.pos), (a.me.forward, b.me.forward), (a.me.right, b.me.right)):
        assert u.x == pytest.approx(v.x, abs=1e-3) and u.y == pytest.approx(v.y, abs=1e-3)
    assert a.me.pos.y < 0 and a.me.forward.y > 0.99


def test_steers_toward_target():
    # Facing +y, the car's right is -x.
    assert drive(car(), Vec(-2000, 2000), 1400).steer > 0
    assert drive(car(), Vec(2000, 2000), 1400).steer < 0


def test_recovery_signs():
    assert recover(car(forward=Vec(0, 0.8, 0.6), up=Vec(0, -0.6, 0.8), grounded=False)).pitch < 0
    assert recover(car(right=Vec(-0.8, 0, 0.6), up=Vec(0.6, 0, 0.8), grounded=False)).roll > 0


@pytest.mark.parametrize("scored", [True, False])
def test_shot_is_credited_to_its_side(tmp_path, scored):
    sc = Scout(Profile("x", tmp_path), random.Random(0))
    shot = Ball(Vec(0, 3000, 93), Vec(-600, 2000))
    sc.update(world(1.0, shot))
    sc.update(world(1.1, shot, me=car(touch=1.1)))
    sc.update(world(1.3, shot, me=car(touch=1.1)))
    assert sc.shot[0] == "right"
    end = dict(score=(1, 0)) if scored else {}
    sc.update(world(1.5 if scored else 9.0, shot, me=car(touch=1.1), **end))
    assert sc.p.arms["aim"]["right"] == [float(scored), 1.0]
    assert sc.p.arms["aim"]["left"][1] == 0


def test_overcommit_and_their_shots(tmp_path):
    sc = Scout(Profile("x", tmp_path), random.Random(0))
    b = Ball(Vec(0, -1000, 93), Vec(300, -2000))
    past = car(pos=Vec(0, -2500))
    sc.update(world(1.0, b, foe=past))
    sc.update(world(1.1, b, foe=past, me=car(touch=1.1)))
    assert sc.p.habits["overcommits"] == [0.0, 0.0]  # judged a second later
    sc.update(world(2.2, b, foe=past, me=car(touch=1.1)))
    assert sc.p.habits["overcommits"] == [1.0, 1.0]
    hit = car(touch=2.3)
    sc.update(world(2.3, b, foe=hit, me=car(touch=1.1)))
    sc.update(world(2.5, b, foe=hit, me=car(touch=1.1)))
    assert sum(sc.p.shots.values()) == 1 and sc.p.shot_lean() > 0  # crossing at x > 0
    plan = sc.plan.defence
    sc.update(world(2.6, b, foe=hit, me=car(touch=1.1), score=(0, 1)))
    assert sc.p.arms["defence"][plan] == [0.0, 1.0]


@pytest.mark.parametrize("weak", ["left", "middle", "right"])
def test_learns_the_weak_side(tmp_path, weak):
    """Scores 60% at the weak side, 15% elsewhere: it should find it and use it."""
    share = []
    for seed in range(20):
        rng = random.Random(seed)
        p = Profile(f"{weak}{seed}", tmp_path)
        picks = []
        for _ in range(80):
            a = p.pick("aim", rng)
            picks.append(a)
            p.result("aim", a, rng.random() < (0.6 if a == weak else 0.15))
        share.append(picks[40:].count(weak) / 40)
    assert sum(share) / len(share) > 0.7


def test_profile_survives_restart_and_fades(tmp_path):
    p = Profile("Tést / player", tmp_path)
    for _ in range(10):
        p.result("aim", "left", True)
    p.save()
    assert Profile("Tést / player", tmp_path, decay=1).arms["aim"]["left"] == [10, 10]
    assert Profile("Tést / player", tmp_path).arms["aim"]["left"][0] == pytest.approx(8.5)


def test_broken_profile_is_kept_aside(tmp_path):
    p = Profile("x", tmp_path)
    p.path.write_text('{"habits": 3}')
    assert Profile("x", tmp_path).matches == 0
    assert p.path.with_suffix(".broken").exists()


def test_sim_ball_chaser(make_bot):
    b, s = run(make_bot, S.ball_chaser, 300)
    p = b.scout.p
    assert p.rate("overcommits") > 0.35 and p.rate("low_boost") > 0.4
    assert p.matches == 1 and json.loads(p.path.read_text("utf-8"))["matches"] == 1


@pytest.mark.parametrize("cover", [500, -500])
def test_sim_keeper(make_bot, cover):
    b, s = run(make_bot, S.keeper(cover), 300)
    assert s.score[1] > s.score[0]
    assert b.scout.p.rate("overcommits") < 0.3 and b.scout.p.rate("open_net") < 0.3


def test_sim_idle_opponent_no_deadlock(make_bot):
    b, s = run(make_bot, lambda sim: flat.ControllerState(), 90)
    assert s.score[1] > 0


def test_fast_enough(make_bot):
    b, s = make_bot(), S.Sim(S.ball_chaser, random.Random(1))
    b.field_info = s.field
    s.play(b, 5)
    pkt, b.ball_prediction = s.packet(), s.prediction()
    t = time.perf_counter()
    for _ in range(500):
        b.get_output(pkt)
    ms = (time.perf_counter() - t) * 2
    print("ms per tick", ms)
    assert ms < 4  # a 120 Hz tick is 8.3 ms


@pytest.mark.parametrize("guards,open_side", [(1, "left"), (-1, "right")])
def test_sim_finds_open_side(make_bot, guards, open_side):
    """Over four saved matches it should learn which side the keeper leaves open."""
    # The keeper is on the other team, so the bot sees x mirrored: guarding
    # +x on the field covers the bot's -x, its right, and leaves its left open.
    picks = []
    for seed in range(4):
        b = make_bot(seed)
        s = S.Sim(S.one_sided_keeper(guards), random.Random(seed), drill=True)
        b.field_info = s.field
        s.play(b, 200)
        b.retire()
        picks.append(s.score[1])
    p = b.scout.p
    rng = random.Random(0)
    share = [p.pick("aim", rng) for _ in range(1000)].count(open_side) / 1000
    print("OPEN", open_side, "goals", picks, "share", share, p.arms["aim"])
    other = {"left": "right", "right": "left"}[open_side]
    assert p.matches == 4
    assert p.success("aim", open_side) > p.success("aim", other)
    assert share > 0.5


@pytest.mark.parametrize("human", [0.2, 0.4, 0.6, 0.8])
def test_difficulty_settles_just_above_the_player(tmp_path, human):
    """Goals go to the stronger side more often. Every player should end up
    losing slightly more than they win, whatever their level."""
    wins = played = 0
    for seed in range(30):
        rng = random.Random(seed)
        p = Profile(f"{human}{seed}", tmp_path)
        d = Difficulty(p)
        for match in range(40):
            mine = theirs = 0
            blank = Ball(Vec(0, 0), Vec(0, 0))
            d.update(world(0, blank))
            for g in range(7):
                chance = 1 / (1 + 10 ** (-3 * (p.skill - human)))
                bot = rng.random() < chance
                mine, theirs = mine + bot, theirs + (not bot)
                d.update(world(g + 1, blank, score=(mine, theirs)))
            end = world(9, blank, score=(mine, theirs))
            end.ended = True
            d.update(end)
            if match >= 10:
                wins, played = wins + (mine > theirs), played + 1
    print("human", human, "bot wins", wins / played)
    assert 0.5 < wins / played < 0.66


def test_skill_is_saved_and_old_profiles_load(tmp_path):
    p = Profile("x", tmp_path)
    p.skill, p.goals_seen = 0.7, 9
    p.save()
    assert (Profile("x", tmp_path).skill, Profile("x", tmp_path).goals_seen) == (0.7, 9)
    data = json.loads(p.path.read_text("utf-8"))
    del data["skill"], data["goals_seen"]
    p.path.write_text(json.dumps(data))
    assert Profile("x", tmp_path).skill == 0.5


def test_reaction_delays_only_news():
    r = Reaction()
    def at(now, vx, x):
        w = world(now, Ball(Vec(x, 0, 93), Vec(vx, 0), now))
        w.path = [Ball(Vec(x + vx * k / 20, 0, 93), Vec(vx, 0), now + k / 20) for k in range(1, 60)]
        return w
    for k in range(20):
        seen = r.view(at(k / 20, 1000, 50 * k), 0.2)
        assert seen.ball.pos.x == pytest.approx(50 * k, abs=1)  # nothing new: accurate
    # Someone hits it back at t=0.95: seen carrying on until 0.2 s later.
    assert r.view(at(1.0, -1000, 900), 0.2).ball.pos.x == pytest.approx(1000, abs=1)
    for k in range(21, 26):
        seen = r.view(at(k / 20, -1000, 900 - 50 * (k - 20)), 0.2)
    assert seen.ball.pos.x == pytest.approx(650, abs=1)


def fly(ball_pos, ball_vel, start=(0.0, 0.0), speed=1000.0, boost=80.0):
    """One aerial in the simulator. Returns (closest distance, touched, landed level)."""
    sim = S.Sim(S.ball_chaser, random.Random(0), drill=True)
    c = sim.cars[0]
    c.p, c.yaw, c.boost = [*start, 17.0], math.pi / 2, boost
    c.v = [0.0, speed, 0.0]
    c.level()
    sim.bp, sim.bv, sim.now = list(ball_pos), list(ball_vel), 0.0
    sim.cars[1].p = [3000.0, 4000.0, 17.0]
    move, best = None, 1e9
    for _ in range(240):
        w = read_world(sim.packet(), sim.prediction(), sim.field, 0, 1)
        if move is None:
            move = aerial.plan(w, 9, Vec(0, 5200, 300))
        out = move.controls(w) if move else flat.ControllerState(throttle=0.2)
        if out is None:
            break
        c.step(out, sim.now)
        S.step_ball(sim.bp, sim.bv, S.DT)
        best = min(best, math.dist(c.p, sim.bp))
        sim.now += S.DT
        if best < 165:
            break
    return move is not None, best, sim, c


def test_aerials_reach_the_ball():
    rng, tried, hit, heights = random.Random(5), 0, 0, []
    for _ in range(150):
        pos = (rng.uniform(-500, 500), rng.uniform(1200, 2800), rng.uniform(500, 1300))
        vel = (rng.uniform(-300, 300), rng.uniform(-300, 300), rng.uniform(-100, 600))
        went, best, sim, _ = fly(pos, vel, speed=rng.uniform(300, 1700), boost=rng.uniform(30, 100))
        tried += went
        if went and best < 165:
            hit += 1
            heights.append(sim.bp[2])
    print("AERIAL tried", tried, "hit", hit, "mean height", sum(heights) / max(len(heights), 1))
    assert tried > 40 and hit / tried > 0.85


def test_no_aerial_without_boost_or_skill():
    assert fly((0, 1500, 900), (0, 0, 300), boost=10)[0] is False
    assert not limits(0.2).aerials and limits(0.5).aerials


def test_recovers_onto_wheels():
    ok = 0
    for seed in range(40):
        rng = random.Random(seed)
        c = S.SimCar(0, "x", True)
        c.spawn(0)
        c.p, c.v = [0.0, 0.0, 900.0], [800.0, 300.0, 200.0]
        c.w = [rng.uniform(-3, 3) for _ in range(3)]
        for _ in range(12):  # tumble first
            c.spin(flat.ControllerState())
        sim = S.Sim(S.ball_chaser, rng)
        sim.cars[0] = c
        for k in range(75):
            me = read_world(sim.packet(), sim.prediction(), sim.field, 0, 1).me
            c.step(recover(me), k * S.DT)
        ok += c.U[2] > 0.95 and c.F[0] > 0.8
    print("RECOVER", ok, "of 40")
    assert ok >= 38


def test_sim_skill_matters(make_bot):
    goals = {}
    for skill in (0.0, 0.5, 1.0):
        goals[skill] = 0
        for seed in range(2):
            b = make_bot(seed, skill)
            s = S.Sim(S.one_sided_keeper(1), random.Random(seed), drill=True)
            b.field_info = s.field
            s.play(b, 200)
            goals[skill] += s.score[1]
    print("SKILL", goals)
    assert goals[0.0] < goals[0.5] < goals[1.0]


def test_sim_adjusts_to_a_real_opponent(make_bot):
    b, s = make_bot(1, None), S.Sim(S.ball_chaser, random.Random(1))
    b.field_info = s.field
    s.play(b, 400)
    print("LIVE", s.score, "skill", b.scout.p.skill)
    assert b.scout.p.goals_seen == sum(s.score) > 0
    assert b.scout.p.skill != 0.5


def do_move(move, speed, stop):
    """Run a move on an otherwise empty field; returns the car and time taken."""
    sim = S.Sim(S.ball_chaser, random.Random(0))
    c = sim.cars[0]
    c.p, c.v, c.yaw = [0.0, 0.0, 17.0], [speed, 0.0, 0.0], 0.0
    c.level()
    sim.now = 0.0
    while sim.now < 3:
        w = read_world(sim.packet(), sim.prediction(), sim.field, 0, 1)
        out = move(w)
        if out is None or stop(c, sim.now):
            break
        c.step(out, sim.now)
        sim.now += S.DT
        c.lowest_up = c.U[2]
    return c, sim.now


@pytest.mark.parametrize("angle", [0.0, 0.3, -0.3])
def test_flips_land_on_wheels(angle):
    f = Flip(0.0, angle)
    before = []
    def move(w):
        before.append(w.me.up.z)
        return f.controls(w)
    c, t = do_move(move, 1200, lambda c, t: t > 0.5 and c.p[2] <= 17)
    # The step that touches down snaps level, so look just before it.
    print("FLIP", angle, "took", round(t, 2), "up before landing", [round(u, 2) for u in before[-3:]])
    assert before[-2] > 0.6
    assert math.hypot(c.v[0], c.v[1]) > 1600


@pytest.mark.parametrize("start,offset", [(0, 0), (200, 1500), (-300, -1500)])
def test_half_flip_beats_turning_round(tmp_path, start, offset):
    goal = Vec(-5000, offset)
    there = lambda c, t: c.p[0] < -2000
    last_up = [0.0]  # how level the car was just before touching down
    def with_brain(half_flips):
        brain = Tactician(Scout(Profile("x", tmp_path)))
        brain.allowed = replace(limits(1), half_flips=half_flips, speed_flips=False)
        def move(w):
            if not w.me.grounded:
                last_up[:] = [w.me.up.z]
            if brain.flip and (out := brain.flip.controls(w)):
                return out
            brain.flip = None
            return brain.travel(w, goal) if w.me.grounded else recover(w.me)
        return do_move(move, start, there)
    a, flip_time = with_brain(True)
    up = last_up[0]
    b, turn_time = with_brain(False)
    print("HALFFLIP", round(flip_time, 2), "vs turning", round(turn_time, 2), "up", round(up, 2))
    assert a.F[0] < -0.9 and up > 0.9
    assert flip_time < turn_time - 0.15
