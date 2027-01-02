"""Matches in RocketSim, an accurate copy of Rocket League's physics.

RocketSim normally loads its walls and goals from files extracted from the game.
Here they are generated from the pitch's known dimensions instead, so the corners
and goal frames are close to the real thing but not exact.
"""
import math
import struct
import tempfile
from pathlib import Path

import numpy as np
import RocketSim as rs
from rlbot import flat

X, Y, H, CORNER = 4096.0, 5120.0, 2048.0, 8064.0
GOAL_X, GOAL_Z, GOAL_DEPTH, RAMP = 893.0, 643.0, 880.0, 256.0


def _build() -> tuple[list, list]:
    verts, tris = [], []

    def quad(a, b, c, d, inward):
        """Two triangles wound so they face `inward`."""
        a, b, c, d = map(np.array, (a, b, c, d))
        n = np.cross(b - a, c - a)
        if not n.any():
            n = np.cross(c - a, d - a)
        order = (0, 1, 2, 3) if np.dot(n, inward) >= 0 else (3, 2, 1, 0)
        k = len(verts)
        verts.extend([a, b, c, d])
        tris.append((k + order[0], k + order[1], k + order[2]))
        tris.append((k + order[0], k + order[2], k + order[3]))

    # Wall cross-section as (distance in from the wall, height).
    arc = [(RAMP * (1 - math.sin(a)), RAMP * (1 - math.cos(a))) for a in np.linspace(0, math.pi / 2, 13)]
    top = [(d, H - z) for d, z in reversed(arc)]
    low = [*arc, (0, GOAL_Z)]

    def corner(d):  # where the inset walls meet, in the +x +y quarter
        r = CORNER - d * math.sqrt(2)
        return (X - d, r - (X - d)), (r - (Y - d), Y - d)

    for sx in (1, -1):
        for sy in (1, -1):
            for section, over_goal in ((low, False), ([(0, GOAL_Z), *top], True)):
                for (d0, z0), (d1, z1) in zip(section, section[1:]):
                    (s0, c0), (s1, c1) = corner(d0), corner(d1)
                    p = lambda q, z: (q[0] * sx, q[1] * sy, z)
                    mid = lambda d, z: (0 if over_goal else GOAL_X * sx, (Y - d) * sy, z)
                    side = lambda d, z: ((X - d) * sx, 0, z)
                    up = 0.3 if z0 < H / 2 else -0.3
                    quad(side(d0, z0), p(s0, z0), p(s1, z1), side(d1, z1), (-sx, 0, up))
                    quad(p(s0, z0), p(c0, z0), p(c1, z1), p(s1, z1), (-sx, -sy, up))
                    quad(p(c0, z0), mid(d0, z0), mid(d1, z1), p(c1, z1), (0, -sy, up))
    for sy in (1, -1):
        y0, y1 = Y * sy, (Y + GOAL_DEPTH) * sy
        for sx in (1, -1):
            x = GOAL_X * sx
            quad((x, y0, 0), (x, y1, 0), (x, y1, GOAL_Z), (x, y0, GOAL_Z), (-sx, 0, 0))
        g = GOAL_X
        quad((-g, y0, GOAL_Z), (g, y0, GOAL_Z), (g, y1, GOAL_Z), (-g, y1, GOAL_Z), (0, 0, -1))
        quad((-g, y1, 0), (g, y1, 0), (g, y1, GOAL_Z), (-g, y1, GOAL_Z), (0, -sy, 0))
    # Share vertices, so the physics engine can smooth over the seams.
    index, unique = {}, []
    remap = []
    for v in verts:
        key = tuple(np.round(v, 2))
        if key not in index:
            index[key] = len(unique)
            unique.append(v / 50)  # the engine's own unit is 50 game units
        remap.append(index[key])
    out = [tuple(remap[i] for i in t) for t in tris]
    return unique, [t for t in out if len(set(t)) == 3]


def load() -> None:
    verts, tris = _build()
    folder = Path(tempfile.mkdtemp())
    (folder / "soccar").mkdir()
    data = struct.pack("<ii", len(tris), len(verts))
    data += b"".join(struct.pack("<iii", *t) for t in tris)
    data += b"".join(struct.pack("<fff", *v) for v in verts)
    (folder / "soccar" / "mesh_0.cmf").write_bytes(data)
    rs.init(str(folder))


_loaded = False


def _v(v) -> flat.Vector3:
    return flat.Vector3(v.x, v.y, v.z)


class Match:
    """Runs bots against each other. `bots` maps player index to bot."""

    def __init__(self, teams: list[int], seed: int = 0, humans: tuple[int, ...] = ()):
        global _loaded
        if not _loaded:
            load()
            _loaded = True
        self.arena = rs.Arena(rs.GameMode.SOCCAR)
        self.teams, self.humans, self.seed = teams, humans, seed
        self.cars = [self.arena.add_car(rs.Team.ORANGE if t else rs.Team.BLUE, rs.CarConfig.OCTANE) for t in teams]
        self.inputs = [flat.ControllerState() for _ in teams]
        self.touch, self.dodged_at, self.dodge = [-1.0] * len(teams), [0.0] * len(teams), [(0.0, 0.0)] * len(teams)
        self.score, self.tick, self.ids = [0, 0], 0, {c.id: i for i, c in enumerate(self.cars)}
        self.pads = self.arena.get_boost_pads()
        self.field = flat.FieldInfo(
            boost_pads=[flat.BoostPad(_v(p.get_pos()), p.is_big) for p in self.pads],
            goals=[flat.GoalInfo(t, flat.Vector3(0, Y * (1 if t else -1), 321)) for t in (0, 1)],
        )
        self.arena.set_ball_touch_callback(self._touched)
        self.kickoff()

    def _touched(self, arena, car, data=None, **_):
        i = self.ids[car.id]
        self.touch[i] = self.now
        self.phase = flat.MatchPhase.Active

    @property
    def now(self) -> float:
        return self.tick / 120 + 1

    def kickoff(self):
        self.seed += 1
        self.arena.reset_kickoff(self.seed)
        self.phase, self.touch = flat.MatchPhase.Kickoff, [-1.0] * len(self.cars)
        self.waited = 0

    def change(self, wanted: flat.DesiredGameState) -> None:
        """What the game does when it is told to put things somewhere."""
        things = [(self.arena.ball, b.physics) for b in wanted.ball_states]
        for i, c in enumerate(wanted.car_states):
            if c.physics:
                things.append((self.cars[i], c.physics))
        for thing, p in things:
            s = thing.get_state()
            for name, v in (("pos", p.location), ("vel", p.velocity), ("ang_vel", p.angular_velocity)):
                setattr(s, name, rs.Vec(v.x, v.y, v.z))
            if thing is not self.arena.ball:
                s.rot_mat = rs.Angle(p.rotation.yaw, p.rotation.pitch, p.rotation.roll).as_rot_mat()
                s.boost = wanted.car_states[self.cars.index(thing)].boost_amount
            thing.set_state(s)

    def packet(self) -> flat.GamePacket:
        players = []
        for i, c in enumerate(self.cars):
            s = c.get_state()
            a = s.rot_mat.as_angle()
            if s.is_on_ground:
                air = flat.AirState.OnGround
            elif s.is_jumping:
                air = flat.AirState.Jumping
            elif s.is_flipping:
                air = flat.AirState.Dodging
            else:
                air = flat.AirState.InAir
            timed = s.has_jumped and not s.is_jumping and not (s.has_flipped or s.has_double_jumped)
            players.append(flat.PlayerInfo(
                physics=flat.Physics(_v(s.pos), flat.Rotator(a.pitch, a.yaw, a.roll), _v(s.vel), _v(s.ang_vel)),
                hitbox=flat.BoxShape(118.01, 84.2, 36.16), hitbox_offset=flat.Vector3(13.88, 0, 20.75),
                latest_touch=flat.Touch(self.touch[i]) if self.touch[i] >= 0 else None,
                air_state=air, boost=s.boost, team=self.teams[i], is_bot=i not in self.humans,
                name=f"player{i}", player_id=i + 1, is_supersonic=s.is_supersonic,
                demolished_timeout=s.demo_respawn_timer if s.is_demoed else -1,
                dodge_timeout=max(0, 1.25 - s.air_time_since_jump) if timed else -1,
                has_jumped=s.has_jumped, has_double_jumped=s.has_double_jumped, has_dodged=s.has_flipped,
                dodge_elapsed=s.flip_time, last_input=self.inputs[i],
            ))
        b = self.arena.ball.get_state()
        pads = [p.get_state() for p in self.pads]
        return flat.GamePacket(
            players=players,
            balls=[flat.BallInfo(physics=flat.Physics(_v(b.pos), flat.Rotator(), _v(b.vel), _v(b.ang_vel)))],
            boost_pads=[flat.BoostPadState(p.is_active, 0 if p.is_active else (10 if b.is_big else 4) - p.cooldown)
                         for b, p in zip(self.pads, pads)],
            match_info=flat.MatchInfo(seconds_elapsed=self.now, frame_num=self.tick, match_phase=self.phase, world_gravity_z=-650),
            teams=[flat.TeamInfo(i, s) for i, s in enumerate(self.score)],
        )

    def prediction(self) -> flat.BallPrediction:
        slices = []
        for k, b in enumerate(self.arena.get_ball_prediction(720, 6)[:120]):
            phys = flat.Physics(_v(b.pos), flat.Rotator(), _v(b.vel), _v(b.ang_vel))
            slices += [flat.PredictionSlice(self.now + (k + 1) * 0.05, phys)] * 6
        return flat.BallPrediction(slices)

    def run(self, bots: dict, seconds: float, every: int = 1, on_goal=None):
        """`every` = ticks between packets (1 is what the game gives at 120 fps)."""
        for _ in range(int(seconds * 120 / every)):
            p = self.packet()
            wants = [b for b in bots.values() if getattr(b, "needs_prediction", False)]
            if wants and self.tick % 6 < every:
                pred = self.prediction()
                for b in wants:
                    b.ball_prediction = pred
            for i, bot in bots.items():
                o = bot.get_output(p)
                self.inputs[i] = o = flat.ControllerState(
                    o.throttle, o.steer, o.pitch, o.yaw, o.roll, o.jump, o.boost, o.handbrake)
                self.cars[i].set_controls(rs.CarControls(
                    throttle=o.throttle, steer=o.steer, pitch=o.pitch, yaw=o.yaw, roll=o.roll,
                    jump=o.jump, boost=o.boost, handbrake=o.handbrake))
            self.arena.step(every)
            self.tick += every
            ball = self.arena.ball.get_state().pos
            y = ball.y
            self.waited += every
            in_goal = abs(ball.x) <= GOAL_X + 20
            if not in_goal and (abs(y) > Y + 95 or abs(ball.x) + abs(y) > CORNER):
                self.kickoff()  # squeezed out through the walls, where nobody can reach it
            elif abs(y) > Y + 95:
                self.score[0 if y > 0 else 1] += 1
                self.phase = flat.MatchPhase.GoalScored
                p = self.packet()
                for bot in bots.values():
                    bot.get_output(p)
                if on_goal:
                    on_goal(self)
                self.tick += 360
                self.kickoff()
