"""Decides what to do each tick and produces the controls for it."""
from __future__ import annotations

import math
import random

from rlbot.flat import ControllerState

import aerial
from aerial import Aerial, face
from difficulty import Limits, limits
from scouting import HABITS, Scout
from world import (
    BALL_RADIUS, COAST_SPEED, GOAL_HALF_WIDTH, GOAL_Y, MAX_SPEED,
    Ball, Car, Vec, World, clamp,
)

OWN_GOAL = Vec(0, -GOAL_Y)
AIM_X = {"left": 620.0, "middle": 0.0, "right": -620.0}
KICKOFF_FLIP_SPEED = 1300.0  # quickest overall in the simulator
REACH_Z = 300.0  # highest ball it plays from the ground


def travel_time(car: Car, target: Vec) -> float:
    """Rough seconds for a car to drive to a point."""
    # Written out rather than using Vec: this runs up to hundreds of times a tick.
    dx, dy, dz = target.x - car.pos.x, target.y - car.pos.y, target.z - car.pos.z
    f, r = car.forward, car.right
    dist = max(0.0, math.hypot(dx, dy) - 120)
    turn = 0.45 * abs(math.atan2(dx * r.x + dy * r.y + dz * r.z, dx * f.x + dy * f.y + dz * f.z))
    top = MAX_SPEED if car.boost > 30 else 1700 if car.boost > 10 else COAST_SPEED
    top = min(top, car.top)
    speed = min(max(car.speed, 0), top)
    # Speed climbs toward top over about a second.
    average = speed + (top - speed) * clamp(dist / 2500, 0.35, 0.85)
    return turn + dist / max(average, 500)


def intercept(car: Car, path: list[Ball], now: float) -> Ball | None:
    """Earliest point on the ball's path this car can get to."""
    for b in path:
        if b.pos.z < REACH_Z and abs(b.pos.y) < GOAL_Y + 100:
            if travel_time(car, b.pos) <= b.time - now:
                return b
    return None


class Flip:
    """Jump, then dodge toward `direction` (local angle, 0 = forward)."""

    def __init__(self, now: float, direction: float, hold: float = 0.08):
        self.start, self.direction, self.hold = now, direction, hold

    def controls(self, w: World) -> ControllerState | None:
        t = w.now - self.start
        if t < self.hold:
            return ControllerState(jump=True, throttle=1)
        if t < self.hold + 0.05:
            return ControllerState(throttle=1)
        if t < self.hold + 0.15:
            return ControllerState(
                jump=True, throttle=1,
                pitch=-math.cos(self.direction), yaw=math.sin(self.direction),
            )
        if t < self.hold + 0.7:
            return ControllerState(throttle=1)  # the dodge itself
        if w.me.grounded or t > 2.0:
            return None
        if w.me.up.z < 0.3:
            # Upside down: carry on round. Straightening up now would undo the flip.
            return ControllerState(throttle=1, pitch=-math.cos(self.direction))
        return recover(w.me)


class HalfFlip:
    """Flip backwards, stop halfway and roll upright: a quick about-turn."""

    def __init__(self, now: float, direction: Vec):
        self.start, self.direction = now, direction

    def controls(self, w: World) -> ControllerState | None:
        t = w.now - self.start
        if t < 0.08:
            return ControllerState(jump=True, throttle=-1)
        if t < 0.13:
            return ControllerState(throttle=-1)
        if t < 0.3:
            return ControllerState(jump=t < 0.2, pitch=1)
        if t > 2.0 or w.me.grounded and t > 0.5:
            return None
        # Pulling the nose toward the target also cancels the flip at the
        # right moment, then rolls the wheels back under the car.
        out = face(w.me, self.direction)
        out.throttle = 1
        return out


def recover(car: Car) -> ControllerState:
    """Land on the wheels, facing the way the car is moving."""
    heading = car.vel.flat()
    ahead = heading if heading.length() > 200 else car.forward.flat()
    out = face(car, ahead.unit())
    out.throttle = 1
    return out


def drive(car: Car, target: Vec, speed: float, may_boost: bool = True) -> ControllerState:
    if abs(car.pos.y) > GOAL_Y - 50 and abs(target.y) < GOAL_Y:
        # Inside a net: come out through the mouth, not into the post.
        target = Vec(clamp(target.x, -700, 700), math.copysign(GOAL_Y - 300, car.pos.y))
    angle = car.angle_to(target)
    if abs(angle) > 1.4 and car.pos.dist(target) > 300:
        speed = min(speed, 1200)  # slow down enough to turn
    gap = min(speed, car.top) - car.speed
    return ControllerState(
        steer=clamp(3.2 * angle, -1, 1),
        throttle=clamp(gap / 150, -1, 1) if gap < 0 else 1.0 if gap > 40 else 0.3,
        boost=may_boost and gap > 150 and speed > COAST_SPEED and abs(angle) < 0.3 and car.grounded,
        handbrake=abs(angle) > 1.7 and car.speed > 400 and car.grounded,
    )


class Tactician:
    def __init__(self, scout: Scout):
        self.scout = scout
        self.flip: Flip | HalfFlip | Aerial | None = None  # a move in progress
        self.last_flip = -10.0
        self.mode = ""
        self.kick_start: float | None = None
        self.allowed: Limits = limits(1)
        self.rng = random.Random()
        self.miss, self.miss_until = 0.0, -1.0  # current aiming error

    def act(self, w: World, allowed: Limits | None = None) -> ControllerState:
        self.allowed = allowed or self.allowed
        w.me.top = self.allowed.top_speed
        if not self.miss_until - 2 <= w.now < self.miss_until:
            self.miss, self.miss_until = self.rng.gauss(0, self.allowed.aim_error), w.now + 2
        if not w.me.alive or not w.playing:
            self.flip = None
            return ControllerState()
        if self.flip:
            out = self.flip.controls(w)
            if out:
                return out
            self.flip = None
        if not w.me.grounded:
            self.mode = "recover"
            return recover(w.me)
        if w.kickoff or (w.ball.pos.flat().length() < 5 and w.ball.vel.length() < 5):
            if self.kick_start is None:
                self.kick_start = w.now
            return self.kickoff(w)
        self.kick_start = None
        return self.play(w)

    def _start_flip(self, w: World, direction: float, hold: float = 0.08) -> ControllerState:
        self.flip, self.last_flip = Flip(w.now, direction, hold), w.now
        return self.flip.controls(w) or ControllerState()

    # --- kickoff -----------------------------------------------------------

    def kickoff(self, w: World) -> ControllerState:
        me, ball = w.me, w.ball
        dist = me.pos.dist(ball.pos)
        if any(m.alive and m.pos.dist(ball.pos) < dist - 50 for m in w.mates):
            self.mode = "kickoff-cover"
            return drive(me, Vec(0, -3000), 1400, False)
        if self.scout.plan.kickoff == "wait" and w.now < self.kick_start + 4:
            # Let them hit it first, then play the rebound. Go anyway if they stall.
            self.mode = "kickoff-wait"
            spot = Vec(me.pos.x * 0.3, -1500)
            return drive(me, spot, clamp(me.pos.dist(spot) * 1.5, 0, 1300), False)
        self.mode = "kickoff-fast"
        angle = me.angle_to(ball.pos)
        if dist < 750 and me.speed > 900:
            return self._start_flip(w, angle)
        if (
            self.allowed.speed_flips and dist > 2700 and me.speed > KICKOFF_FLIP_SPEED
            and abs(angle) < 0.1 and w.now > self.last_flip + 2
        ):
            return self._start_flip(w, angle)  # long run-up: flip for speed on the way
        return drive(me, ball.pos + Vec(0, -100), MAX_SPEED)

    # --- open play ---------------------------------------------------------

    def play(self, w: World) -> ControllerState:
        me, prof = w.me, self.scout.p
        mine = intercept(me, w.path, w.now)
        my_t = mine.time - w.now if mine else 9.0
        foes = [(f, intercept(f, w.path, w.now)) for f in w.foes if f.alive]
        foe_t = min((i.time - w.now for _, i in foes if i), default=9.0)
        mate_t = min(
            (i.time - w.now for m in w.mates if m.alive and (i := intercept(m, w.path, w.now))),
            default=9.0,
        )
        goal_side = mine is not None and me.pos.y < mine.pos.y - 60
        danger = any(b.pos.y < -GOAL_Y - 30 for b in w.path)

        if self.allowed.aerials and mate_t > 1:
            # Fly only if that beats waiting for the ball to come down.
            fly = self.fly(w, min(my_t - 0.3, foe_t + 0.2), danger)
            if fly:
                return fly
        if danger and mine:
            self.mode = "save"
            return self.clear(w, mine)
        if mate_t < my_t - 0.15:
            return self.support(w)
        if mine and not goal_side:
            return self.rotate(w)
        if mine and my_t < foe_t + 0.1:
            return self.shoot(w, mine, foe_t)

        # They get there first. A foe with no boost cannot do much with it.
        foe_dry = bool(foes) and all(f.boost < 12 for f, _ in foes)
        near = w.ball.pos.y < -3300
        # If they leave the net open, a won 50/50 is a goal: contest more of them.
        margin = 0.7 + clamp(prof.rate("open_net") - HABITS["open_net"], 0, 0.4)
        if mine and my_t < foe_t + margin and (
            near or foe_dry or self.scout.plan.defence == "challenge"
        ):
            self.mode = "challenge"
            return self.shoot(w, mine, 0, keep_mode=True)
        pad = self.boost_run(w, foe_t)
        if pad:
            self.mode = "boost"
            return drive(me, pad, MAX_SPEED, me.boost > 20)
        self.mode = "shadow"
        # Sit deeper against someone who overcommits: the counter is on.
        extra = clamp((prof.rate("overcommits") - HABITS["overcommits"]) * 2500, 0, 900)
        return self.guard(w, 1500 + extra)

    def fly(self, w: World, latest: float, danger: bool) -> ControllerState | None:
        if danger:
            side = 1 if w.ball.pos.x >= w.me.pos.x else -1
            aim = w.ball.pos + Vec(4000 * side, 5000, 500)
        else:
            aim = self.aim_point(w, w.ball.pos) + Vec(0, 0, 300)
        move = aerial.plan(w, latest, aim)
        if move is None:
            return None
        self.mode, self.flip = "aerial", move
        return move.controls(w)

    def aim_point(self, w: World, at: Vec) -> Vec:
        """Spot in their net to shoot for, given what has worked."""
        guarded = any(f.alive and f.pos.y > at.y for f in w.foes)
        x = AIM_X[self.scout.plan.aim] if guarded else 0.0  # open net: just hit it
        # From a tight angle only the near part of the goal is really open.
        openness = clamp((GOAL_Y - at.y) / max(abs(at.x), 1) * 1.2, 0, 1)
        return Vec(x * openness + self.miss, GOAL_Y + 150)

    def shoot(self, w: World, first: Ball, foe_t: float, keep_mode: bool = False) -> ControllerState:
        """Meet the ball lined up with the target if there is time, else just meet it."""
        if not keep_mode:
            self.mode = "shoot"
        latest = min(first.time + 1.5, w.now + max(foe_t - 0.1, 0))
        for b in w.path:
            if b.time < first.time or b.pos.z > REACH_Z:
                continue
            if b.time > latest:
                break
            direction = self.shot_direction(w, b)
            back = self.run_up(w.me, b, direction)
            start = b.pos.flat() - direction * (BALL_RADIUS + back)
            if travel_time(w.me, start) + back / 1500 <= b.time - w.now:
                return self.hit(w, b, direction, back)
        return self.hit(w, first, self.shot_direction(w, first), 0)

    def shot_direction(self, w: World, b: Ball) -> Vec:
        # The hit adds to the ball's own motion, so lean against its drift.
        aim = self.aim_point(w, b.pos)
        return ((aim - b.pos).flat().unit() * 2000 - b.vel.flat() * 0.6).unit()

    @staticmethod
    def run_up(car: Car, b: Ball, direction: Vec) -> float:
        """How far behind the ball to line up; none if already lined up."""
        off_line = 1 - (b.pos - car.pos).flat().unit().dot(direction)
        return clamp(car.pos.dist(b.pos) * 0.45 * min(off_line * 2, 1), 0, 900)

    def clear(self, w: World, b: Ball) -> ControllerState:
        """Get it away from our net, toward the nearer side wall."""
        side = 1 if b.pos.x >= w.me.pos.x else -1
        return self.hit(w, b, Vec(0.8 * side, 1.0).unit(), 0, urgent=True)

    def hit(self, w: World, b: Ball, direction: Vec, back: float, urgent: bool = False) -> ControllerState:
        me = w.me
        target = b.pos.flat() - direction * (BALL_RADIUS + back)
        target = Vec(clamp(target.x, -3950, 3950), clamp(target.y, -GOAL_Y, GOAL_Y))
        time_left = max(b.time - w.now - back / 1500, 0.05)

        reach = me.local(w.ball.pos)
        gap = math.hypot(reach.x, reach.y) - BALL_RADIUS - 60
        closing = (me.vel - w.ball.vel).flat().dot((w.ball.pos - me.pos).flat().unit())
        contact = gap / closing if closing > 100 else 9.0
        angle = math.atan2(reach.y, reach.x)
        if (
            0.12 < contact < 0.28 and abs(angle) < 0.6 and w.ball.pos.z < REACH_Z
            and w.now > self.last_flip + 1.2
        ):
            # Hold the jump longer to meet a higher ball.
            return self._start_flip(w, angle, 0.18 if w.ball.pos.z > 170 else 0.06)
        # Arrive with the ball, not before it; go flat out if it is sitting low.
        speed = clamp(me.pos.dist(target) / time_left + 100, 600, MAX_SPEED)
        if urgent or (b.pos.z < 130 and b.vel.flat().length() < 300):
            speed = MAX_SPEED
        return drive(me, target, speed)

    def rotate(self, w: World) -> ControllerState:
        """Beaten: get back between ball and net, around the ball's far side."""
        self.mode = "rotate"
        side = -1 if w.ball.pos.x > 0 else 1
        goal = Vec(side * 700, max(w.ball.pos.y - 2500, -GOAL_Y + 500))
        if w.me.boost < 40:
            pads = [
                p for p in w.pads
                if p.active and p.pos.y < w.me.pos.y and abs(w.me.angle_to(p.pos)) < 0.5
                and w.me.pos.dist(p.pos) < 1800
            ]
            if pads:
                goal = min(pads, key=lambda p: w.me.pos.dist(p.pos)).pos
        return self.travel(w, goal)

    def guard(self, w: World, depth: float) -> ControllerState:
        """Hold between ball and net, leaning to the side they shoot at."""
        ball = w.ball.pos
        to_goal = (OWN_GOAL - ball).flat()
        dist = to_goal.length()
        spot = ball.flat() + to_goal.unit() * min(depth, max(dist - 350, 0))
        spot = spot + Vec(self.scout.p.shot_lean() * 450, 0)
        if spot.y < -GOAL_Y + 900:
            spot = Vec(clamp(spot.x, -GOAL_HALF_WIDTH + 100, GOAL_HALF_WIDTH - 100), spot.y)
        gap = w.me.pos.dist(spot)
        if gap > 900:
            return self.travel(w, spot)
        if gap < 250:
            # In position: stay slow but keep the nose on the ball.
            return drive(w.me, ball, 350 if ball.y > -3500 else 150, False)
        return drive(w.me, spot, clamp(gap * 1.6, 300, 1400), False)

    def support(self, w: World) -> ControllerState:
        self.mode = "support"
        pad = self.boost_run(w, 9.0)
        return drive(w.me, pad, MAX_SPEED) if pad else self.guard(w, 2600)

    def travel(self, w: World, spot: Vec) -> ControllerState:
        """Cover ground quickly, flipping for speed when boost is short."""
        me = w.me
        angle = me.angle_to(spot)
        if (
            self.allowed.half_flips and abs(angle) > 2.5 and me.speed < 300
            and me.pos.dist(spot) > 1000 and w.now > self.last_flip + 1.8 and me.up.z > 0.95
        ):
            if me.speed > -700:
                # Reverse first: from a standstill, just turning is as quick.
                off = math.remainder(angle - math.pi, math.tau)
                return ControllerState(throttle=-1, steer=clamp(-3 * off, -1, 1))
            self.flip = HalfFlip(w.now, (spot - me.pos).flat().unit())
            self.last_flip = w.now
            return self.flip.controls(w)
        if (
            self.allowed.speed_flips and me.pos.dist(spot) > 2000 and abs(angle) < 0.15 and 1000 < me.speed < 1900
            and me.boost < 30 and w.now > self.last_flip + 1.8 and me.up.z > 0.95
        ):
            return self._start_flip(w, angle)
        return drive(me, spot, MAX_SPEED, me.boost > 25)

    def boost_run(self, w: World, foe_t: float) -> Vec | None:
        """A big pad worth going for now, or None."""
        me = w.me
        # Someone always short of boost suffers most when their pads vanish.
        starve = self.scout.p.rate("low_boost") > HABITS["low_boost"] + 0.1
        if me.boost > (70 if starve else 40) or w.ball.pos.y < -2500 or foe_t < 0.6:
            return None
        limit = 2600 if starve else 1200
        options = [
            p for p in w.pads
            if p.big and p.active and p.pos.y < min(w.ball.pos.y, 0) + limit
        ]
        if not options:
            return None
        best = min(options, key=lambda p: travel_time(me, p.pos))
        return best.pos if travel_time(me, best.pos) < 2.2 else None
