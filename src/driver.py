"""The trained driver: GalactusV2 by SoldierDoge (CC BY-NC 4.0, see brains/LICENSE).

It is a plain network that looks at the match and rates 90 moves. This is what its own
program does around it, written in Python so that Rival can hold it back:
    https://github.com/SoldierDoge/GalactusV2
"""
from __future__ import annotations

from math import cos, sin
from pathlib import Path

import numpy as np
from rlbot.flat import AirState, BallPrediction, FieldInfo, GamePacket

BRAINS = Path(__file__).resolve().parent.parent / "brains"
POS, VEL, SPIN = 1 / 5000, 1 / 2300, 1 / 3  # brings everything to about -1 to 1
SLOTS = 3  # players per team the network has room for
PLAYER = 29
TURN = np.array([-1, -1, 1], np.float32)  # orange sees the pitch as if it were blue
PADS = np.array([
    (0, -4240), (-1792, -4184), (1792, -4184), (-3072, -4096), (3072, -4096), (-940, -3308), (940, -3308),
    (0, -2816), (-3584, -2484), (3584, -2484), (-1788, -2300), (1788, -2300), (-2048, -1036), (0, -1024),
    (2048, -1036), (-3584, 0), (-1024, 0), (1024, 0), (3584, 0), (-2048, 1036), (0, 1024), (2048, 1036),
    (-1788, 2300), (1788, 2300), (-3584, 2484), (3584, 2484), (0, 2816), (-940, 3308), (940, 3308),
    (-3072, 4096), (3072, 4096), (-1792, 4184), (1792, 4184), (0, 4240)], np.float32)
BIG = [3, 4, 15, 18, 29, 30]
FLIP_WINDOW = 1.25  # seconds after a jump


def _moves() -> np.ndarray:
    """throttle, steer, pitch, yaw, roll, jump, boost, handbrake"""
    ground = [(t, s, 0, s, 0, 0, b, h) for t in (-1, 0, 1) for s in (-1, 0, 1) for b in (0, 1) for h in (0, 1)
              if not (b and t != 1)]
    air = [(b, y, p, y, r, j, b, j and (p or r) != 0) for p in (-1, 0, 1) for y in (-1, 0, 1) for r in (-1, 0, 1)
           for j in (0, 1) for b in (0, 1) if not (j and y) and (p or r or j)]
    return np.array(ground + air, np.float32)


MOVES = _moves()
GROUND = np.arange(len(MOVES)) < 24
JUMP, BOOST = MOVES[:, 5] > 0, MOVES[:, 6] > 0
# The first move in the air is left out, as where the bot was trained.
AIR = ~GROUND & ~JUMP & (np.arange(len(MOVES)) > 24) | GROUND & (MOVES[:, 0] == BOOST) & ((MOVES[:, 3] != 0) == MOVES[:, 7])


class Network:
    """Layers of weights, then (except at the very end) scaled to an even spread and cut off below zero."""

    def __init__(self, path: Path, leak: float):
        with np.load(path) as f:
            self.layers = [tuple(f[f"{n}{i}"].astype(np.float32) for n in ("w", "b", "s", "o") if f"{n}{i}" in f)
                           for i in range(sum(k[0] == "w" for k in f))]
        self.leak = leak

    def __call__(self, x: np.ndarray) -> np.ndarray:
        for w, b, *norm in self.layers:
            x = w @ x + b
            if norm:
                x -= x.mean()
                x *= norm[0] / np.sqrt(np.mean(x * x) + 1e-5)
                x += norm[1]
                x = np.maximum(x, x * self.leak)
        return x


class Body:
    """Where something is and how it moves, as arrays."""

    __slots__ = ("pos", "vel", "spin", "rot")

    def __init__(self, physics, turned: bool, rot: bool = True):
        p, v, w = physics.location, physics.velocity, physics.angular_velocity
        self.pos = np.array((p.x, p.y, p.z), np.float32)
        self.vel = np.array((v.x, v.y, v.z), np.float32)
        self.spin = np.array((w.x, w.y, w.z), np.float32)
        self.rot = _axes(physics.rotation) if rot else None
        if turned:
            self.pos, self.vel, self.spin = self.pos * TURN, self.vel * TURN, self.spin * TURN
            if rot:
                self.rot = self.rot * TURN


def _axes(r) -> np.ndarray:
    """forward, right, up"""
    cp, sp, cy, sy, cr, sr = cos(r.pitch), sin(r.pitch), cos(r.yaw), sin(r.yaw), cos(r.roll), sin(r.roll)
    return np.array([
        (cp * cy, cp * sy, sp),
        (cy * sp * sr - cr * sy, sy * sp * sr + cr * cy, -cp * sr),
        (-cr * cy * sp - sr * sy, -cr * sy * sp + sr * cy, cp * cr)], np.float32)


class Galactus:
    AHEAD = (0.25, 0.5, 1.0, 1.5, 2.0)  # seconds at which it sees where the ball will be

    def __init__(self, field: FieldInfo, seed: int | None = None):
        self.net = Network(BRAINS / "galactus.npz", leak=0.01)
        self.rng = np.random.default_rng(seed)
        self.air: dict[int, float] = {}  # seconds each car has been off the ground
        self.last = 0.0
        where = np.array([(p.location.x, p.location.y) for p in field.boost_pads], np.float32)
        self.order = None
        if len(where) == len(PADS):
            order = [int(np.abs(where - p).sum(1).argmin()) for p in PADS]
            if np.abs(where[order] - PADS).max() < 10:
                self.order = order
        self.full = np.array([10.0 if i in BIG else 4.0 for i in range(len(PADS))], np.float32)

    def watch(self, packet: GamePacket) -> None:
        """Every packet, because some things only show over time."""
        now = packet.match_info.seconds_elapsed
        step = min(max(now - self.last, 0.0), 1 / 15)
        self.last = now
        for p in packet.players:
            self.air[p.player_id] = 0.0 if p.air_state == AirState.OnGround else self.air.get(p.player_id, 0.0) + step

    def can_flip(self, p) -> bool:
        if p.air_state == AirState.OnGround:
            return True
        if p.has_dodged or p.has_double_jumped:
            return False
        return not p.has_jumped or self.air.get(p.player_id, 0) < FLIP_WINDOW

    def _path(self, packet: GamePacket, path: BallPrediction | None, turned: bool) -> list[np.ndarray]:
        now, slices = packet.match_info.seconds_elapsed, path.slices if path else []
        out = []
        for ahead in self.AHEAD:
            ball = packet.balls[0].physics
            if len(slices) > 1:
                first, last = slices[0].game_seconds, slices[-1].game_seconds
                i = round((now + ahead - first) / max(last - first, 1e-3) * (len(slices) - 1))
                ball = slices[min(max(i, 0), len(slices) - 1)].physics
            b = Body(ball, turned, rot=False)
            out += [b.pos * POS, b.vel * VEL]
        return out

    def see(self, packet: GamePacket, index: int, previous: np.ndarray, path: BallPrediction | None) -> np.ndarray:
        me = packet.players[index]
        turned = me.team == 1
        ball, body = Body(packet.balls[0].physics, turned, rot=False), Body(me.physics, turned)
        soon, there = self._pads(packet, turned)
        boost, nearest = np.zeros(3), 1500.0 ** 2
        for i in BIG:
            gap = np.array([*PADS[i], 73]) - body.pos
            far = gap[0] ** 2 + gap[1] ** 2
            if there[i] and far <= nearest:
                nearest, boost = far, gap
        return np.concatenate([
            ball.pos * POS, ball.vel * VEL, ball.spin * SPIN, previous, soon, boost * POS,
            self._player(me, body, ball), *self._others(packet, index, ball, turned), *self._path(packet, path, turned)])

    def _pads(self, packet: GamePacket, turned: bool) -> tuple[np.ndarray, np.ndarray]:
        """(1 if there, else nearer to 1 the sooner it is back; whether it is there)"""
        if self.order is None or len(packet.boost_pads) != len(PADS):
            there = np.ones(len(PADS), bool)
            return there.astype(np.float32), there
        states = [packet.boost_pads[i] for i in self.order]
        there = np.array([s.is_active for s in states])
        # RLBot counts up from when a pad was taken; the bot was trained on the time left.
        left = np.maximum(self.full - np.array([s.timer for s in states], np.float32), 0)
        soon = np.where(there, 1, 1 / (1 + left)).astype(np.float32)
        if turned:
            soon, there = soon[::-1], there[::-1]
        return soon, there

    def _player(self, p, body: Body, ball: Body) -> np.ndarray:
        r = body.rot
        return np.concatenate([
            body.pos * POS, r[0], r[2], body.vel * VEL, body.spin * SPIN, r @ body.spin * SPIN,
            r @ (ball.pos - body.pos) * POS, r @ (ball.vel - body.vel) * VEL,
            (p.boost / 100, p.air_state == AirState.OnGround, self.can_flip(p), p.demolished_timeout >= 0, p.has_jumped)])

    def _others(self, packet: GamePacket, index: int, ball: Body, turned: bool) -> list[np.ndarray]:
        team = packet.players[index].team
        out = []
        for mine, room in ((True, SLOTS - 1), (False, SLOTS)):
            seats = [np.zeros(PLAYER)] * room
            these = [p for i, p in enumerate(packet.players) if i != index and (p.team == team) == mine][:room]
            # Trained with everybody in random seats.
            for seat, p in zip(self.rng.permutation(room), these):
                seats[seat] = self._player(p, Body(p.physics, turned), ball)
            out += seats
        return out

    def rate(self, packet: GamePacket, index: int, previous: np.ndarray, path: BallPrediction | None = None) -> np.ndarray:
        """How much it likes each of MOVES; minus infinity for what is not possible."""
        me = packet.players[index]
        likes = self.net(self.see(packet, index, previous, path).astype(np.float32))
        can = GROUND.copy() if me.air_state == AirState.OnGround else AIR.copy()
        if me.boost == 0:
            can &= ~BOOST
        if self.can_flip(me):
            can |= JUMP
        likes[~can] = -np.inf
        return likes

    def act(self, packet: GamePacket, index: int, previous: np.ndarray, path=None, sure: float = np.inf) -> np.ndarray:
        """`sure`: 1 picks as often as it likes a move, more sticks to its favourite, 0 is any."""
        likes = self.rate(packet, index, previous, path)
        if sure == np.inf:
            choice = int(likes.argmax())
        else:
            p = likes - likes.max()
            p = np.where(np.isfinite(p), np.exp(np.where(np.isfinite(p), p, 0) * sure), 0)
            choice = int(self.rng.choice(len(p), p=p / p.sum()))
        return MOVES[choice].copy()
