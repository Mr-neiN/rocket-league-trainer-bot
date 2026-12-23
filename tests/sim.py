"""A crude Rocket League stand-in: flat field, simple cars, bouncing ball.

It produces real RLBot packets, so it exercises the whole bot, but it is not
accurate enough to say how strong the bot is in the actual game.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from rlbot import flat  # noqa: E402

DT = 1 / 60
PADS = [(-3584, 0), (3584, 0), (-3072, 4096), (3072, 4096), (-3072, -4096), (3072, -4096)]
MP = flat.MatchPhase


def step_ball(p, v, dt):
    v[2] -= 650 * dt
    for i in range(3):
        p[i] += v[i] * dt
    if p[2] < 93:
        p[2] = 93
        v[2] = -v[2] * 0.6 if v[2] < -60 else 0
        v[0] *= 1 - 0.3 * dt
        v[1] *= 1 - 0.3 * dt
    if p[2] > 1950:
        p[2], v[2] = 1950, -abs(v[2]) * 0.6
    if abs(p[0]) > 4003:
        p[0], v[0] = math.copysign(4003, p[0]), -v[0] * 0.6
    if abs(p[1]) > 5027 and not (abs(p[0]) < 800 and p[2] < 550):
        p[1], v[1] = math.copysign(5027, p[1]), -v[1] * 0.6


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def unit(a):
    n = math.sqrt(dot(a, a))
    return [x / n for x in a]


class SimCar:
    def __init__(self, team, name, is_bot):
        self.info = dict(name=name, team=team, is_bot=is_bot)
        self.team = team

    def spawn(self, x):
        s = -1 if self.team == 0 else 1
        self.p, self.v, self.yaw = [x * -s, 4608 * s, 17.0], [0.0, 0.0, 0.0], -s * math.pi / 2
        self.boost, self.jumped, self.was_jump, self.hit_at = 33.0, None, False, -1.0
        self.holding, self.dodge_end = False, -1.0
        self.level()

    def level(self):
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        self.F, self.R, self.U, self.w = [c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0], [0.0] * 3

    def rotation(self):
        return flat.Rotator(
            math.asin(max(-1, min(1, self.F[2]))), math.atan2(self.F[1], self.F[0]),
            math.atan2(-self.R[2], self.U[2]),
        )

    def spin(self, c):
        """Air control, with the torque and drag figures measured by Sam Mish."""
        for axis, torque, drag, u in (
            (self.F, -36.08, -4.47, c.roll), (self.R, -12.15, -2.80, c.pitch), (self.U, 8.92, -1.89, c.yaw)
        ):
            rate = dot(self.w, axis)
            damp = drag * rate * (1 if axis is self.F else 1 - abs(u))
            self.w = [w + a * (torque * u + damp) * DT for w, a in zip(self.w, axis)]
        n = math.sqrt(dot(self.w, self.w))
        if n > 5.5:
            self.w = [x * 5.5 / n for x in self.w]
        turn = lambda v: [a + b * DT for a, b in zip(v, cross(self.w, v))]
        self.F = unit(turn(self.F))
        r = turn(self.R)
        self.R = unit([a - dot(r, self.F) * b for a, b in zip(r, self.F)])
        self.U = cross(self.F, self.R)

    def step(self, c, now):
        f = (math.cos(self.yaw), math.sin(self.yaw))
        speed = self.v[0] * f[0] + self.v[1] * f[1]
        if self.p[2] <= 17:
            curve = max(0.0009, 0.0069 - abs(speed) * 0.0000030 * 1.0)
            if c.handbrake:
                curve *= 1.6
            self.yaw += c.steer * curve * speed * DT
            acc = 1600 * (1 - min(abs(speed), 1410) / 1410) * c.throttle
            if c.throttle * speed < 0:
                acc = 3500 * c.throttle
            if c.boost and self.boost > 0:
                acc += 991
                self.boost = max(0, self.boost - 33 * DT)
            speed = max(-2300, min(2300, speed + acc * DT))
            self.v[0], self.v[1] = math.cos(self.yaw) * speed, math.sin(self.yaw) * speed
            self.v[2], self.jumped = 0.0, None
            if c.jump and not self.was_jump:
                self.v[2], self.jumped, self.holding = 292.0, now, True
            self.level()
        else:
            self.v[2] -= 650 * DT
            self.holding = self.holding and c.jump and now - self.jumped < 0.2
            since = now - (self.dodge_end - 0.65)
            if 0.15 <= since < 0.65 and (self.v[2] < 0 or since < 0.21):
                self.v[2] *= 0.65 ** (DT * 120)  # a dodge flattens the jump
            if self.holding:
                self.v[2] += 1458 * DT
            if now > self.dodge_end:
                self.spin(c)
            else:
                # A dodge spins the car hard; pulling the other way cancels the pitch.
                dp, dy = self.dodge
                hold = 1 - abs(c.pitch) if c.pitch * dp < 0 else 1
                self.w = [
                    w + (r * -224 * dp * hold - f * 260 * dy) * DT
                    for w, r, f in zip(self.w, self.R, self.F)
                ]
                self.spin(flat.ControllerState(roll=c.roll, yaw=c.yaw))
            if c.boost and self.boost > 0:
                self.boost = max(0, self.boost - 33.3 * DT)
                self.v = [v + 991 * DT * a for v, a in zip(self.v, self.F)]
            n = math.sqrt(dot(self.v, self.v))
            if n > 2300:
                self.v = [x * 2300 / n for x in self.v]
            if c.jump and not self.was_jump and self.jumped is not None and now - self.jumped < 1.25:
                if abs(c.yaw) + abs(c.pitch) > 0.5:
                    a = math.atan2(self.F[1], self.F[0]) + math.atan2(c.yaw, -c.pitch)
                    self.v[0] += 500 * math.cos(a)
                    self.v[1] += 500 * math.sin(a)
                    n = math.hypot(c.pitch, c.yaw)
                    self.dodge, self.dodge_end = (c.pitch / n, c.yaw / n), now + 0.65
                else:
                    self.v = [v + 292 * a for v, a in zip(self.v, self.U)]
                self.jumped = None
        self.was_jump = c.jump
        for i in range(3):
            self.p[i] += self.v[i] * DT
        if self.p[2] <= 17 and self.v[2] <= 0:
            self.p[2] = 17.0
            self.yaw = math.atan2(self.F[1], self.F[0])
        self.p[0] = max(-4050, min(4050, self.p[0]))
        lim = 5900 if abs(self.p[0]) < 850 else 5070
        self.p[1] = max(-lim, min(lim, self.p[1]))
        self.p[2] = min(self.p[2], 1900)


class Sim:
    def __init__(self, humans_policy, rng, drill=False):
        self.cars = [SimCar(0, "Human", False), SimCar(1, "Nemesis", True)]
        self.policy, self.rng, self.now, self.score = humans_policy, rng, 0.0, [0, 0]
        self.pads = [0.0] * len(PADS)
        self.drill = drill  # skip kickoffs: ball starts loose in front of the bot
        self.field = flat.FieldInfo(
            boost_pads=[flat.BoostPad(flat.Vector3(x, y, 73), True) for x, y in PADS]
        )
        self.reset()

    def reset(self):
        x = self.rng.choice([-2048, -256, 0, 256, 2048])
        for c in self.cars:
            c.spawn(x)
        self.bp, self.bv, self.phase = [0.0, 0.0, 93.0], [0.0, 0.0, 0.0], MP.Kickoff
        if self.drill:
            self.phase = MP.Active
            self.bp[0], self.bp[1] = self.rng.uniform(-1500, 1500), self.rng.uniform(-1500, 500)
            self.cars[1].p[0], self.cars[1].p[1] = self.rng.uniform(-1500, 1500), 3000.0
        self.rep_end = self.now + 10

    def packet(self):
        players = []
        for c in self.cars:
            players.append(flat.PlayerInfo(
                **c.info,
                physics=flat.Physics(
                    flat.Vector3(*c.p), c.rotation(), flat.Vector3(*c.v), flat.Vector3(*c.w)
                ),
                boost=c.boost,
                air_state=flat.AirState.OnGround if c.p[2] <= 17 else flat.AirState.InAir,
                latest_touch=flat.Touch(game_seconds=c.hit_at) if c.hit_at >= 0 else None,
            ))
        ball = flat.BallInfo(
            physics=flat.Physics(flat.Vector3(*self.bp), flat.Rotator(), flat.Vector3(*self.bv), flat.Vector3())
        )
        return flat.GamePacket(
            players=players, balls=[ball],
            boost_pads=[flat.BoostPadState(t <= self.now, 0) for t in self.pads],
            match_info=flat.MatchInfo(seconds_elapsed=self.now, match_phase=self.phase),
            teams=[flat.TeamInfo(i, s) for i, s in enumerate(self.score)],
        )

    def prediction(self):
        p, v, out = self.bp[:], self.bv[:], []
        for k in range(100):
            step_ball(p, v, 0.05)
            s = flat.PredictionSlice(
                self.now + 0.05 * (k + 1),
                flat.Physics(flat.Vector3(*p), flat.Rotator(), flat.Vector3(*v), flat.Vector3()),
            )
            out += [s] * 6  # the bot reads every sixth slice
        return flat.BallPrediction(out)

    def play(self, bot, seconds, stats=None):
        end, k = self.now + seconds, 0
        while self.now < end:
            if k % 3 == 0:
                bot.ball_prediction = self.prediction()
            k += 1
            out = bot.get_output(self.packet())
            if stats is not None:
                stats[bot.brain.mode] = stats.get(bot.brain.mode, 0) + 1
            for v in (out.throttle, out.steer, out.pitch, out.yaw, out.roll):
                assert -1 <= v <= 1 and math.isfinite(v)
            self.cars[0].step(self.policy(self), self.now)
            self.cars[1].step(out, self.now)
            self.now += DT
            if self.phase == MP.Active:
                step_ball(self.bp, self.bv, DT)
            # Whoever is resolved last wins a tie, so take turns.
            for c in self.cars if k % 2 else self.cars[::-1]:
                self.collide(c)
                for i, (x, y) in enumerate(PADS):
                    if self.pads[i] <= self.now and math.hypot(c.p[0] - x, c.p[1] - y) < 210:
                        self.pads[i], c.boost = self.now + 10, 100.0
            if self.drill and self.now > self.rep_end:
                self.reset()
            if abs(self.bp[1]) > 5215:
                self.score[0 if self.bp[1] > 0 else 1] += 1
                self.phase = MP.GoalScored
                bot.get_output(self.packet())
                self.now += 3
                self.reset()

    def collide(self, c):
        d = [self.bp[i] - c.p[i] for i in range(3)]
        n = math.sqrt(sum(a * a for a in d))
        if n > 165:
            return
        u = [a / n for a in d]
        u[2] *= 0.35
        m = math.sqrt(sum(a * a for a in u))
        u = [a / m for a in u]
        rel = sum((c.v[i] - self.bv[i]) * u[i] for i in range(3))
        if rel > 0:
            for i in range(3):
                self.bv[i] += u[i] * rel * 1.35
            self.phase = MP.Active
            c.hit_at = self.now
        self.bp = [c.p[i] + d[i] / n * 166 for i in range(3)]


def go(car, x, y, speed=1400, boost=False):
    a = math.atan2(y - car.p[1], x - car.p[0]) - car.yaw
    a = math.atan2(math.sin(a), math.cos(a))
    v = math.hypot(car.v[0], car.v[1])
    return flat.ControllerState(
        steer=max(-1, min(1, 3 * a)), throttle=1 if v < speed else -0.2,
        boost=boost and abs(a) < 0.3, handbrake=abs(a) > 1.8,
    )


def ball_chaser(sim):
    """Always at the ball, always boosting: overcommits and runs dry."""
    c = sim.cars[0]
    return go(c, sim.bp[0], sim.bp[1] - 60, 2300, True)


def keeper(cover_x):
    """Parked on one side of the net for good, so the other side is always open."""
    def policy(sim):
        c = sim.cars[0]
        c.p, c.v = [float(cover_x), -4950.0, 17.0], [0.0, 0.0, 0.0]
        return flat.ControllerState()
    return policy


def one_sided_keeper(side):
    """Slides along the line to meet the ball, but never covers the far side.

    side=1 guards x from -150 to 800, side=-1 the mirror image.
    """
    def policy(sim):
        c = sim.cars[0]
        x = sim.bp[0]
        if sim.bv[1] < -300:
            x += sim.bv[0] * (sim.bp[1] + 4950) / -sim.bv[1]
        x = max(-150, min(800, x * side)) * side
        step = 1400 * DT
        c.p = [c.p[0] + max(-step, min(step, x - c.p[0])), -4950.0, 17.0]
        c.v = [0.0, 0.0, 0.0]
        return flat.ControllerState()
    return policy
