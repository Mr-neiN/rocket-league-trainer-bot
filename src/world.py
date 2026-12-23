"""Game state from the bot's point of view.

Everything is rotated so the bot always defends -y and attacks +y, whichever
team it is on. A 180 degree turn leaves steering untouched, so controls need no
conversion back.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from rlbot import flat

GOAL_Y = 5120.0
GOAL_HALF_WIDTH = 893.0
BALL_RADIUS = 92.75
SUPERSONIC = 2200.0
MAX_SPEED = 2300.0
COAST_SPEED = 1410.0  # fastest a car goes on throttle alone


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


@dataclass(slots=True)  # treat as read-only; frozen would triple the cost of making one
class Vec:
    x: float
    y: float
    z: float = 0.0

    def __add__(self, o: Vec) -> Vec:
        return Vec(self.x + o.x, self.y + o.y, self.z + o.z)

    def __sub__(self, o: Vec) -> Vec:
        return Vec(self.x - o.x, self.y - o.y, self.z - o.z)

    def __mul__(self, k: float) -> Vec:
        return Vec(self.x * k, self.y * k, self.z * k)

    def dot(self, o: Vec) -> float:
        return self.x * o.x + self.y * o.y + self.z * o.z

    def length(self) -> float:
        return math.sqrt(self.dot(self))

    def flat(self) -> Vec:
        return Vec(self.x, self.y)

    def unit(self) -> Vec:
        n = self.length()
        return self * (1 / n) if n > 1e-6 else Vec(0, 1)

    def dist(self, o: Vec) -> float:
        return math.hypot(self.x - o.x, self.y - o.y)  # ground distance


@dataclass(slots=True)
class Car:
    pos: Vec
    vel: Vec
    ang: Vec
    forward: Vec
    right: Vec
    up: Vec
    boost: float
    grounded: bool
    alive: bool
    touch: float  # time of latest ball touch, -1 if none
    top: float = MAX_SPEED  # speed it allows itself

    def local(self, target: Vec) -> Vec:
        d = target - self.pos
        return Vec(d.dot(self.forward), d.dot(self.right), d.dot(self.up))

    def angle_to(self, target: Vec) -> float:
        p = self.local(target)
        return math.atan2(p.y, p.x)

    @property
    def speed(self) -> float:
        return self.vel.dot(self.forward)


@dataclass(slots=True)
class Ball:
    pos: Vec
    vel: Vec
    time: float = 0.0


@dataclass(slots=True)
class Pad:
    pos: Vec
    big: bool
    active: bool


@dataclass(slots=True)
class World:
    now: float
    kickoff: bool
    playing: bool
    ended: bool
    me: Car
    mates: list[Car]
    foes: list[Car]
    ball: Ball
    path: list[Ball]
    pads: list[Pad]
    my_score: int
    foe_score: int


def _vec(v, s: float) -> Vec:
    return Vec(v.x * s, v.y * s, v.z)


def read_car(p: flat.PlayerInfo, s: float) -> Car:
    r = p.physics.rotation
    cp, sp = math.cos(r.pitch), math.sin(r.pitch)
    cy, sy = math.cos(r.yaw), math.sin(r.yaw)
    cr, sr = math.cos(r.roll), math.sin(r.roll)
    return Car(
        pos=_vec(p.physics.location, s),
        vel=_vec(p.physics.velocity, s),
        ang=_vec(p.physics.angular_velocity, s),
        forward=Vec(cp * cy * s, cp * sy * s, sp),
        right=Vec((cy * sp * sr - cr * sy) * s, (sy * sp * sr + cr * cy) * s, -cp * sr),
        up=Vec((-cr * cy * sp - sr * sy) * s, (-cr * sy * sp + sr * cy) * s, cp * cr),
        boost=p.boost,
        grounded=p.air_state == flat.AirState.OnGround,
        alive=p.demolished_timeout <= 0,
        touch=p.latest_touch.game_seconds if p.latest_touch else -1.0,
    )


def read_world(packet, prediction, field_info, index: int, foe_index: int | None) -> World:
    """Build a World. `foe_index` (the scouted player) is put first in foes."""
    me = packet.players[index]
    s = 1.0 if me.team == 0 else -1.0
    phase = packet.match_info.match_phase
    now = packet.match_info.seconds_elapsed
    order = sorted(range(len(packet.players)), key=lambda i: i != foe_index)
    others = [packet.players[i] for i in order if i != index]
    b = packet.balls[0].physics
    ball = Ball(_vec(b.location, s), _vec(b.velocity, s), now)
    # 120 slices a second is more than planning needs; use 20.
    path = [
        Ball(_vec(q.physics.location, s), _vec(q.physics.velocity, s), q.game_seconds)
        for q in prediction.slices[::6]
        if q.game_seconds > now
    ]
    scores = {t.team_index: t.score for t in packet.teams}
    return World(
        now=now,
        kickoff=phase == flat.MatchPhase.Kickoff,
        playing=phase in (flat.MatchPhase.Kickoff, flat.MatchPhase.Active),
        ended=phase == flat.MatchPhase.Ended,
        me=read_car(me, s),
        mates=[read_car(p, s) for p in others if p.team == me.team],
        foes=[read_car(p, s) for p in others if p.team != me.team],
        ball=ball,
        path=path or [ball],
        pads=[
            Pad(_vec(i.location, s), i.is_full_boost, st.is_active)
            for i, st in zip(field_info.boost_pads, packet.boost_pads)
        ],
        my_score=scores.get(me.team, 0),
        foe_score=scores.get(1 - me.team, 0),
    )
