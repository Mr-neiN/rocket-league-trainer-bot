"""Basic aerials: double jump, point the nose, boost to where the ball will be."""
from __future__ import annotations

import math

from rlbot.flat import ControllerState

from world import MAX_SPEED, Ball, Car, Vec, World, clamp

GRAVITY = 650.0
BOOST_ACCEL = 991.0
BOOST_PER_SECOND = 33.3
JUMP_SPEED = 292.0
JUMP_HOLD_ACCEL = 1458.0
HOLD = 0.2  # first jump held this long
SECOND_JUMP = 0.25
LIFTOFF = 0.32  # jumps done, free to turn
REACH = 150.0  # car centre to ball centre at contact
MIN_HEIGHT, MAX_HEIGHT = 300.0, 1500.0


def face(car: Car, direction: Vec, up: Vec = Vec(0, 0, 1)) -> ControllerState:
    """Air controls that turn the nose toward `direction`, roof toward `up`."""
    fwd, side, top = (direction.dot(a) for a in (car.forward, car.right, car.up))
    pitch = math.atan2(top, math.hypot(fwd, side) if fwd < 0 else fwd)
    yaw = math.atan2(side, fwd)
    roll = math.atan2(-up.dot(car.right), up.dot(car.up))
    if abs(car.forward.dot(up)) > 0.95:
        roll = 0.0  # pointing straight up: "level" has no meaning
    # Damp against the current spin so it settles instead of swinging past.
    return ControllerState(
        pitch=clamp(3.5 * pitch + 0.8 * car.ang.dot(car.right), -1, 1),
        yaw=clamp(3.5 * yaw - 0.9 * car.ang.dot(car.up), -1, 1),
        roll=clamp(-3.0 * roll + 0.45 * car.ang.dot(car.forward), -1, 1),
    )


def coast(pos: Vec, vel: Vec, t: float) -> Vec:
    return pos + vel * t + Vec(0, 0, -0.5 * GRAVITY * t * t)


def can_reach(car: Car, target: Vec, t: float) -> bool:
    """Can this car, on the ground now, fly to `target` in `t` seconds?"""
    lift = (
        JUMP_SPEED * t + JUMP_HOLD_ACCEL * HOLD * (t - HOLD / 2)
        + JUMP_SPEED * (t - SECOND_JUMP)
    )
    gap = target - (coast(car.pos, car.vel, t) + Vec(0, 0, lift))
    far = gap.length()
    turn = math.acos(clamp(gap.unit().dot(car.forward), -1, 1)) if far > 60 else 0
    burn_window = 0.9 * (t - LIFTOFF - 0.3 * turn)
    if burn_window <= 0 or 2 * far / BOOST_ACCEL > burn_window**2:
        return False
    burn = burn_window - math.sqrt(burn_window**2 - 2 * far / BOOST_ACCEL)
    end_speed = (car.vel + gap.unit() * (BOOST_ACCEL * burn)).length()
    return burn * BOOST_PER_SECOND * 1.15 < car.boost and end_speed < MAX_SPEED - 50


def at_time(path: list[Ball], t: float) -> Ball:
    return min(path, key=lambda b: abs(b.time - t))


class Aerial:
    def __init__(self, now: float, ball: Ball, direction: Vec):
        self.start, self.ball, self.direction = now, ball, direction

    def controls(self, w: World) -> ControllerState | None:
        t, left = w.now - self.start, self.ball.time - w.now
        ball = at_time(w.path, self.ball.time)
        moved = (ball.pos - self.ball.pos).length()
        # Give up once it is over, or if someone has knocked the ball elsewhere.
        if left < -0.1 or (t > 0.5 and w.me.grounded) or (left > 0.1 and moved > 250):
            return None
        if t < HOLD:
            return ControllerState(jump=True)
        if t < SECOND_JUMP:
            return ControllerState()
        if t < LIFTOFF:
            return ControllerState(jump=True)  # sticks centred, or it would dodge
        target = ball.pos - self.direction * REACH
        gap = target - coast(w.me.pos, w.me.vel, max(left, 0.02))
        heading = gap if gap.length() > 60 and left > 0.15 else ball.pos - w.me.pos
        out = face(w.me, heading.unit())
        short_by = gap.dot(w.me.forward) / max(left, 0.05)  # speed still missing
        out.boost = left > 0.05 and short_by > 40 and heading.unit().dot(w.me.forward) > 0.85
        out.throttle = 1.0 if short_by > 0 else 0.0
        return out


def plan(w: World, latest: float, aim: Vec) -> Aerial | None:
    """The earliest ball in the air this car can fly to and send toward `aim`."""
    me = w.me
    if not me.grounded or me.up.z < 0.95 or me.boost < 20:
        return None
    for b in w.path:
        t = b.time - w.now
        if t < 0.6 or not MIN_HEIGHT < b.pos.z < MAX_HEIGHT:
            continue
        if t > min(latest, 2.4):
            break
        if b.pos.y < me.pos.y + 100 or abs(me.angle_to(b.pos)) > 0.6:
            continue
        direction = (aim - b.pos).unit()
        if can_reach(me, b.pos - direction * REACH, t):
            return Aerial(w.now, b, direction)
    return None
