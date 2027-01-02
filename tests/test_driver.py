"""What the drivers see and choose, against what their own programs do."""
import arena
import numpy as np
import pytest
from rlbot import flat

import driver
from driver import MOVES, Galactus, _axes

ZERO = np.zeros(8)


def put(car, pos, vel=(0, 0, 0), rot=(0, 0, 0), spin=(0, 0, 0), boost=50.0):
    s = car.get_state()
    s.pos, s.vel, s.ang_vel = arena.rs.Vec(*pos), arena.rs.Vec(*vel), arena.rs.Vec(*spin)
    if hasattr(s, "boost"):
        s.rot_mat, s.boost = arena.rs.Angle(*rot).as_rot_mat(), boost
    car.set_state(s)


@pytest.mark.parametrize("yaw,pitch,roll", [(0.3, 0.5, -1.2), (2.8, -1.1, 2.5), (-1.5, 0.1, 0.4)])
def test_axes_are_those_of_the_physics(yaw, pitch, roll):
    m = arena.rs.Angle(yaw, pitch, roll).as_rot_mat()
    want = [(v.x, v.y, v.z) for v in (m.forward, m.right, m.up)]
    assert np.allclose(_axes(flat.Rotator(pitch, yaw, roll)), want, atol=1e-5)


def scene(teams, blue, orange, ball, vel=(200, 900, 300)):
    m = arena.Match(teams)
    m.phase = flat.MatchPhase.Active
    for car, p in zip(m.cars, (blue, orange)):
        put(car, *p)
    s = m.arena.ball.get_state()
    s.pos, s.vel = arena.rs.Vec(*ball), arena.rs.Vec(*vel)
    m.arena.ball.set_state(s)
    return m


def test_both_colours_see_the_same():
    """A match turned around by half a turn looks the same from the other side."""
    from math import pi
    me, foe = ((-900, -2000, 17), (300, 800, 0), (0.7, 0, 0)), ((700, 2500, 17), (-100, -500, 0), (-2, 0, 0))
    turn = lambda c: ((-c[0][0], -c[0][1], c[0][2]), (-c[1][0], -c[1][1], c[1][2]), (c[2][0] + pi, 0, 0))
    a = scene([0, 1], me, foe, (150, 400, 500))
    b = scene([0, 1], turn(foe), turn(me), (-150, -400, 500), (-200, -900, 300))
    seen = []
    for m, i in ((a, 0), (b, 1)):
        d = Galactus(m.field, seed=1)
        p = m.packet()
        d.watch(p)
        seen.append(d.see(p, i, ZERO, m.prediction()))
    assert seen[0].shape == (258,) and np.allclose(*seen, atol=1e-3)


def test_galactus_sees_where_the_ball_will_be():
    m = scene([0, 0, 1, 1], ((-900, -2000, 17),), ((700, 2500, 17),), (0, 0, 1000), (600, 0, 0))
    p = m.packet()
    path = Galactus(m.field)._path(p, m.prediction(), False)
    even = [b for b in m.arena.get_ball_prediction(240, 1)]
    for ahead, pos in zip(Galactus.AHEAD, path[::2]):
        b = even[round(ahead * 120) - 1].pos
        assert np.allclose(pos * 5000, (b.x, b.y, b.z), atol=60)
    assert np.allclose(Galactus(m.field)._path(p, None, False)[0] * 5000, (0, 0, 1000), atol=1)


def test_only_moves_that_are_possible():
    m = scene([0, 1], ((-900, -2000, 17), (0, 0, 0), (0, 0, 0), (0, 0, 0), 0.0), ((700, 2500, 900),), (0, 0, 500))
    m.arena.step(10)
    d = Galactus(m.field, seed=3)
    p = m.packet()
    d.watch(p)
    ground, air = d.rate(p, 0, ZERO), d.rate(p, 1, ZERO)
    # As in training, boosting stays possible on an empty tank while jumping.
    assert not (np.isfinite(ground) & driver.BOOST & ~driver.JUMP).any()
    assert np.isfinite(ground)[driver.JUMP].all() and not np.isfinite(ground)[~driver.GROUND & ~driver.JUMP].any()
    assert not np.isfinite(air)[24]
    picks = {tuple(d.act(p, 0, ZERO, sure=0)) for _ in range(60)}
    assert len(picks) > 10 and all(p[5] or not p[6] for p in picks)


def test_taken_boost_counts_the_time_left():
    m = arena.Match([0, 1])
    big = next(i for i, p in enumerate(m.field.boost_pads) if p.is_full_boost and p.location.x > 0 and p.location.y < -1000)
    full = m.packet()
    pads = [flat.BoostPadState(i != big, 7.0 if i == big else 0.0) for i in range(34)]
    p = flat.GamePacket(full.players, pads, full.balls, full.match_info, full.teams)
    soon, there = Galactus(m.field)._pads(p, False)
    assert np.isclose(soon[4], 1 / (1 + 3)) and not there[4] and there.sum() == 33
    assert np.isclose(Galactus(m.field)._pads(p, True)[0][29], 0.25)


def test_plays_on_a_pitch_with_other_pads():
    m = arena.Match([0, 1])
    f = m.packet()
    d = Galactus(flat.FieldInfo(boost_pads=[], goals=m.field.goals))
    assert d.act(flat.GamePacket(f.players, [], f.balls, f.match_info, f.teams), 0, ZERO).shape == (8,)
