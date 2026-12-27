"""The "get back in time" drill: you are caught upfield while Rival attacks your goal.

run.py shows Drill every packet. It puts the cars and the ball in place for each
try, judges how the try went and keeps the score. Rival just plays.

    python drill.py            your results so far
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path

from rlbot import flat

from coach import record_path
from world import GOAL_HALF_WIDTH, GOAL_Y

DRILL_DIR = Path(__file__).resolve().parent.parent / "profiles" / "drills"
VARIABLE = "RIVAL_DRILL"  # tells Rival that this is not a match, and how well to play
LEVEL = 0.4  # the same for everybody and every session, so that your scores can be compared
GOAL_HEIGHT = 643
FIRST_READY, READY, PLAY = 5.0, 3.0, 12.0  # seconds
CLEARED = 500  # this far into their half, the danger is over
Phase, Vec = flat.MatchPhase, flat.Vector3Partial

# Seen by somebody defending the goal at -y: (your x, your y, your speed towards
# their goal, your boost, the ball's x and y, how fast Rival brings it).
# Each is played on both sides of the pitch, so every session is the same ten.
SETUPS = [
    (-1200, 2900, 700, 50, 900, 1900, 550),
    (300, 3200, 500, 50, -1500, 2000, 550),
    (-2200, 2900, 800, 50, 1900, 1700, 450),
    (1700, 2700, 800, 45, 500, 1800, 500),
    (-600, 3600, 400, 60, 2400, 2100, 600),
]


def prepare(match: flat.MatchConfiguration) -> None:
    """Tells the bots in this match that it is a drill."""
    match.enable_rendering = flat.DebugRendering.OnByDefault  # to show the tries
    for player in match.player_configurations:
        if isinstance(player.variety, flat.CustomBot):
            bot = player.variety
            bot.environment = [*bot.environment, flat.EnvironmentVariable(VARIABLE, str(LEVEL))]
            player.variety = bot


def _physics(x, y, z, yaw=0.0, speed=0.0) -> flat.DesiredPhysics:
    """Something on the pitch, moving along y."""
    return flat.DesiredPhysics(Vec(x, y, z), flat.RotatorPartial(0, yaw, 0), Vec(0, speed, 0), Vec(0, 0, 0))


class Drill:
    """Call it with every packet: it returns what to change in the game, if anything."""

    def __init__(self, rng: random.Random | None = None):
        self.setups = [(s, side) for s in SETUPS for side in (1, -1)]
        (rng or random).shuffle(self.setups)
        self.tries: list[dict] = []
        self.state = "waiting"  # then "ready" and "play" in turn, and "done"
        self.name = ""
        self.last = ""  # how the last try went
        self.now: float | None = None
        self.clock = 0.0  # seconds left of "ready", or since the try began
        self.sent = -1.0
        self.shown = None

    @property
    def saved(self) -> int:
        return sum(t["saved"] for t in self.tries)

    def __call__(self, packet: flat.GamePacket) -> flat.DesiredGameState | None:
        info, players = packet.match_info, packet.players
        dt = 0.0 if self.now is None else min(max(info.seconds_elapsed - self.now, 0.0), 0.1)
        self.now = info.seconds_elapsed
        me = next((i for i, p in enumerate(players) if not p.is_bot), None)
        foe = next((i for i, p in enumerate(players) if p.is_bot and me is not None and p.team != players[me].team), None)
        if foe is None or not packet.balls:
            return None
        self.name = players[me].name
        score = {t.team_index: t.score for t in packet.teams}
        team = players[me].team
        goals = (score.get(team, 0), score.get(1 - team, 0))
        if self.state == "play":
            self.watch(packet, players[me], team, goals, dt)
        if info.match_phase != Phase.Active:
            return None  # paused, or a kickoff after a goal: the game would undo our changes
        if self.state == "waiting":
            self.state, self.clock = "ready", FIRST_READY
        if self.state == "ready":
            if all(players[i].demolished_timeout < 0 for i in (me, foe)):
                self.clock -= dt
            if self.clock <= 0:
                self.state, self.clock = "play", 0.0
                self.back: float | None = None
                self.began, self.goals = self.now, goals
                return self.scene(me, foe, team, moving=True)
        if self.state in ("ready", "done") and abs(self.now - self.sent) >= 0.03:
            self.sent = self.now
            return self.scene(me, foe, team, moving=False)  # hold everything still
        return None

    def scene(self, me: int, foe: int, team: int, moving: bool) -> flat.DesiredGameState:
        (x, y, speed, boost, bx, by, attack), side = self.setups[min(len(self.tries), len(self.setups) - 1)]
        way = -1 if team else 1  # +1 if my goal is at -y
        x, bx, y, by = x * side, bx * side, y * way, by * way
        up, down = way * 1.5708, way * -1.5708
        go = way if moving else 0
        cars = [flat.DesiredCarState()] * (max(me, foe) + 1)
        cars[me] = flat.DesiredCarState(_physics(x, y, 17, up, speed * go), boost)
        cars[foe] = flat.DesiredCarState(_physics(bx, by + 350 * way, 17, down, -attack * go), 35)
        return flat.DesiredGameState([flat.DesiredBallState(_physics(bx, by, 93, 0, -(attack + 150) * go))], cars)

    def watch(self, packet, me, team: int, goals: tuple[int, int], dt: float) -> None:
        self.clock += dt
        if goals[1] > self.goals[1]:
            return self.finish(False, "Goal against you")
        if goals[0] > self.goals[0]:
            return self.finish(True, "Saved, and you scored")
        way = -1 if team else 1
        ball = packet.balls[0].physics.location
        y, mine = ball.y * way, me.physics.location.y * way  # my goal is at -GOAL_Y
        # Just before the game sees the goal: that saves the wait for a kickoff.
        # It may still count it, so the game's own score means nothing here.
        if abs(y) > GOAL_Y + 20 and abs(ball.x) < GOAL_HALF_WIDTH and ball.z < GOAL_HEIGHT:
            return self.finish(y > 0, "Saved, and you scored" if y > 0 else "Goal against you")
        if self.back is None and mine < y - 100 and me.demolished_timeout < 0:
            self.back = self.clock
        if self.back is None:
            if self.clock >= PLAY:
                self.finish(False, "No goal, but you never got back")
        elif self.clock >= PLAY:
            self.finish(True, "Saved")
        elif y > CLEARED and me.latest_touch and me.latest_touch.game_seconds > self.began:
            self.finish(True, "Saved and cleared")

    def finish(self, saved: bool, text: str) -> None:
        self.tries.append({"saved": saved, "back": None if self.back is None else round(self.back, 2)})
        self.last = text
        if self.back is not None:
            self.last += f". Back after {self.back:.1f} s"
        self.state, self.clock = "ready", READY
        if len(self.tries) == len(self.setups):
            self.state = "done"

    def text(self) -> list[str]:
        """What the player reads on the screen."""
        n, of = len(self.tries), len(self.setups)
        if self.state == "waiting":
            return ["Get back in time: starts after this kickoff"]
        if self.state == "play":
            return [f"Try {n + 1} of {of}"]
        lines = [self.last] if self.last else ["Rival is attacking: get between the ball and your goal"]
        if self.state == "done":
            return [*lines, f"Drill finished: {self.saved} of {of} saved"]
        return [*lines, f"Try {n + 1} of {of} in {max(1, int(self.clock + 0.99))}"]

    def draw(self, renderer) -> None:
        if not renderer.can_render or self.shown == self.text():
            return
        self.shown = self.text()
        renderer.begin_rendering("drill")
        for i, line in enumerate(self.shown):
            renderer.draw_string_2d(f" {line} ", 0.5, 0.2 + 0.05 * i, 1.5, flat.Color(255, 255, 255, 255),
                                    flat.Color(0, 0, 0, 150), flat.TextHAlign.Center)
        renderer.end_rendering()

    def status(self) -> dict:
        return {"try": min(len(self.tries) + 1, len(self.setups)), "of": len(self.setups), "last": self.last}

    def save(self, folder: Path = DRILL_DIR) -> None:
        """Only whole sessions: half of one cannot be compared with the others."""
        if self.state != "done":
            return
        backs = [t["back"] for t in self.tries if t["back"] is not None]
        path = record_path(self.name, folder)
        results = load(path)
        results.append({
            "when": time.strftime("%Y-%m-%d %H:%M"), "drill": "get back", "saved": self.saved, "of": len(self.tries),
            "back": round(sum(backs) / len(backs), 2) if backs else None, "got_back": len(backs),
        })
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"name": self.name, "results": results[-200:]}), "utf-8")
        os.replace(tmp, path)


def load(path: Path) -> list[dict]:
    try:
        return json.loads(path.read_text("utf-8"))["results"]
    except FileNotFoundError:
        return []
    except (ValueError, KeyError, TypeError):
        os.replace(path, path.with_suffix(".broken"))  # keep it, but start afresh
        return []


def report(folder: Path = DRILL_DIR) -> str:
    lines = ["GET BACK IN TIME"]
    for f in sorted(folder.glob("*.json")):
        for r in load(f)[-10:]:
            back = "never got back" if r["back"] is None else f"back after {r['back']:.1f} s on average"
            lines.append(f"  {r['when']}  {r['saved']:>2} of {r['of']} saved, {back}")
    return "\n".join(lines) if len(lines) > 1 else "No drills finished yet."


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(report())
