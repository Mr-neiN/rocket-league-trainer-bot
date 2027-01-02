"""Learns how one opponent plays, remembers it, and turns it into tactics.

Two kinds of knowledge:
  habits - how often the opponent does something (overcommits, runs dry, ...)
  arms   - options the bot tries, and how often each worked. Picked by Thompson
           sampling, so it favours what works but keeps testing the rest.

Run `python scouting.py` to print a report on every saved opponent.
"""
from __future__ import annotations

import json
import os
import random
import re
import zlib
from dataclasses import dataclass
from pathlib import Path

from world import GOAL_HALF_WIDTH, GOAL_Y, Ball, World

PROFILE_DIR = Path(__file__).resolve().parent.parent / "profiles"
SIDES = ("left", "middle", "right")
ARMS = {
    "aim": SIDES,  # part of their net to shoot at, from the bot's side
    "kickoff": ("fast", "wait"),
    "defence": ("challenge", "shadow"),
}
# habit -> assumed rate before there is evidence
HABITS = {
    "overcommits": 0.35,  # is stranded upfield a second after the bot wins the ball
    "low_boost": 0.30,  # share of time under 20 boost
    "open_net": 0.30,  # nobody home when the ball is in their half
}
FLIP = {"left": "right", "middle": "middle", "right": "left"}
PRIOR = 6.0  # evidence needed before habits outweigh the assumption
MATCH_DECAY = 0.85  # older matches fade, so the bot follows you as you improve


def side_of(x: float) -> str:
    """Third of the goal, seen by someone attacking +y (-x is their right)."""
    third = GOAL_HALF_WIDTH / 3
    return "right" if x < -third else "left" if x > third else "middle"


class Profile:
    def __init__(self, name: str, folder: Path = PROFILE_DIR, decay: float = MATCH_DECAY):
        self.name = name
        slug = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "player"
        self.path = folder / f"{slug[:40]}_{zlib.crc32(name.encode()):08x}.json"
        self.matches = 0
        self.skill = 0.5  # see difficulty.py
        self.goals_seen = 0
        self.levels: dict[str, list[float]] = {}  # Rival: "1v1" -> [level, goals seen]
        self.habits = {k: [0.0, 0.0] for k in HABITS}
        self.arms = {g: {a: [0.0, 0.0] for a in opts} for g, opts in ARMS.items()}
        self.shots = {s: 0.0 for s in SIDES}  # where they shoot at the bot's net
        self._load(decay)

    def _load(self, decay: float) -> None:
        try:
            data = json.loads(self.path.read_text("utf-8"))
            pair = lambda v: [float(v[0]) * decay, float(v[1]) * decay]
            habits = {k: pair(data["habits"][k]) for k in self.habits}
            arms = {g: {a: pair(data["arms"][g][a]) for a in o} for g, o in self.arms.items()}
            shots = {s: float(data["shots"][s]) * decay for s in SIDES}
            matches = int(data["matches"])
            # Absent from profiles saved before difficulty was added.
            skill = min(1.0, max(0.0, float(data.get("skill", 0.5))))
            goals_seen = int(data.get("goals_seen", 0))
            levels = {
                str(k): [min(1.0, max(0.0, float(v[0]))), int(v[1])]
                for k, v in data.get("levels", {}).items()
            }
        except FileNotFoundError:
            return
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError):
            # Unreadable: keep a copy and start over rather than crash mid-match.
            try:
                os.replace(self.path, self.path.with_suffix(".broken"))
            except OSError:
                pass
            return
        self.habits, self.arms, self.shots, self.matches = habits, arms, shots, matches
        self.skill, self.goals_seen, self.levels = skill, goals_seen, levels

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        body = {k: getattr(self, k) for k in ("name", "matches", "skill", "goals_seen", "levels", "habits", "arms", "shots")}
        tmp.write_text(json.dumps(body, indent=2), "utf-8")
        os.replace(tmp, self.path)

    def note(self, habit: str, hit: bool, weight: float = 1.0) -> None:
        h = self.habits[habit]
        h[0] += weight * hit
        h[1] += weight

    def result(self, group: str, arm: str, worked: bool) -> None:
        a = self.arms[group][arm]
        a[0] += worked
        a[1] += 1

    def rate(self, habit: str) -> float:
        hits, n = self.habits[habit]
        return (hits + HABITS[habit] * PRIOR) / (n + PRIOR)

    def success(self, group: str, arm: str) -> float:
        wins, n = self.arms[group][arm]
        return (wins + 1) / (n + 2)

    def pick(self, group: str, rng: random.Random) -> str:
        def draw(arm: str) -> float:
            wins, n = self.arms[group][arm]
            return rng.betavariate(wins + 1, n - wins + 1)

        return max(ARMS[group], key=draw)

    def shot_lean(self) -> float:
        """-1..1: which side of the bot's net they favour (sign matches x)."""
        total = sum(self.shots.values())
        # On the bot's own net, "right" and "left" use the same x convention.
        return (self.shots["left"] - self.shots["right"]) / (total + 4)

    def report(self) -> str:
        lines = [f"{self.name} - {self.matches} match(es) scouted"]
        for mode, (level, _) in sorted(self.levels.items()):
            lines.append(f"  {mode} level   {level:.0%} of full strength")
        if not self.levels:
            lines.append(f"  bot plays at{self.skill:5.0%} of its full strength")
        for k in HABITS:
            lines.append(f"  {k:<12}{self.rate(k):5.0%}   (first guess {HABITS[k]:.0%})")
        for g, opts in ARMS.items():
            # The bot's right is the opponent's left, so name sides their way.
            label = FLIP if g == "aim" else {}
            if self.levels:  # Rival: its driver decides how to defend, so nothing to report
                if g == "defence":
                    continue
                if g == "kickoff":
                    label = {"fast": "full strength", "wait": "at its level"}
            parts = (f"{label.get(a, a)} {self.success(g, a):.0%} of {self.arms[g][a][1]:.0f}" for a in opts)
            lines.append(f"  {g:<12}" + ", ".join(parts))
        lines.append(
            "  they shoot  " + ", ".join(f"{FLIP[s]} {n:.0f}" for s, n in self.shots.items())
        )
        return "\n".join(lines)


@dataclass
class Plan:
    """The tactical choices currently in force."""

    aim: str = "middle"
    kickoff: str = "fast"
    defence: str = "shadow"


def goal_crossing(ball: Ball, direction: int) -> float | None:
    """x where the ball crosses that goal line, if it is heading on target."""
    vy = ball.vel.y * direction
    if vy < 500:
        return None
    t = (GOAL_Y - ball.pos.y * direction) / vy
    x = ball.pos.x + ball.vel.x * t
    return x if 0 < t < 4 and abs(x) < GOAL_HALF_WIDTH else None


class Scout:
    """Watches the match and keeps the profile and plan up to date."""

    def __init__(self, profile: Profile, rng: random.Random | None = None):
        self.p = profile
        self.rng = rng or random.Random()
        self.plan = Plan(**{g: profile.pick(g, self.rng) for g in ARMS})
        self.prev: World | None = None
        self.counted = False
        self.next_sample = 0.0
        self.my_touch: float | None = None  # touch waiting to be read as a shot
        self.foe_touch: float | None = None
        self.won_ball: float | None = None  # when the bot last took the ball off them
        self.shot: tuple[str, float] | None = None  # (side, time) of a live shot
        self.attack: float | None = None  # start time of their possession
        self.kick: float | None = None  # when to judge the kickoff

    def _choose(self, group: str) -> None:
        setattr(self.plan, group, self.p.pick(group, self.rng))

    def update(self, w: World) -> None:
        prev, self.prev = self.prev, w
        if prev is None or not w.foes or not prev.foes:
            return
        if (w.my_score, w.foe_score) != (prev.my_score, prev.foe_score):
            # Below: a lower score means a restarted match, not a goal.
            if w.my_score > prev.my_score:
                self._goal_for()
            elif w.foe_score > prev.foe_score:
                self._goal_against()
            self._reset()
            self.p.save()
        if w.kickoff and not prev.kickoff:
            self._reset()
            self._choose("kickoff")
            self.kick = float("inf")
        if not w.playing or w.kickoff:
            return
        if not self.counted:
            self.counted = True
            self.p.matches += 1
        if self.kick == float("inf"):
            self.kick = w.now + 3
        elif self.kick is not None and w.now >= self.kick:
            self._judge_kickoff(w.ball.pos.y > 0)
        self._touches(w, prev)
        self._timeouts(w)
        if w.now >= self.next_sample:
            self.next_sample = w.now + 0.5
            self._sample(w)

    def _reset(self) -> None:
        self.my_touch = self.foe_touch = self.won_ball = self.shot = self.attack = self.kick = None
        self.next_sample = 0.0

    def _judge_kickoff(self, won: bool) -> None:
        self.p.result("kickoff", self.plan.kickoff, won)
        self.kick = None

    def _goal_for(self) -> None:
        self._end_shot(True)
        if self.kick is not None:
            self._judge_kickoff(True)

    def _goal_against(self) -> None:
        if self.attack is not None:
            self.p.result("defence", self.plan.defence, False)
            self._choose("defence")
        if self.kick is not None:
            self._judge_kickoff(False)

    def _touches(self, w: World, prev: World) -> None:
        # Both teams' cars, so a teammate's touch or a second foe's counts too.
        mine = max(c.touch for c in [w.me, *w.mates])
        theirs = max(c.touch for c in w.foes)
        if mine > max(c.touch for c in [prev.me, *prev.mates]):
            self.my_touch = w.now
            # Everyone is upfield just after a kickoff, so that does not count.
            if self.won_ball is None and self.kick is None:
                self.won_ball = w.now
            self._end_attack(True)
        if theirs > max(c.touch for c in prev.foes):
            self.foe_touch = w.now
            self.won_ball = None  # contested, so it says nothing about position
            self._end_shot(False)
            if self.attack is None and w.ball.pos.y < 1500:
                self.attack = w.now
        if self.won_ball is not None and w.now >= self.won_ball + 1:
            self.won_ball = None
            if w.foes[0].alive:
                self.p.note("overcommits", w.foes[0].pos.y < w.ball.pos.y - 200)
        # Read the ball a moment after contact, once its new path has settled.
        if self.my_touch is not None and w.now >= self.my_touch + 0.1:
            self.my_touch = None
            x = goal_crossing(w.ball, 1)
            # Shots at an open net say nothing about which side they guard badly.
            guarded = any(c.alive and c.pos.y > w.ball.pos.y for c in w.foes)
            if x is not None and guarded:
                self._end_shot(False)
                self.shot = (side_of(x), w.now)
        if self.foe_touch is not None and w.now >= self.foe_touch + 0.1:
            self.foe_touch = None
            x = goal_crossing(w.ball, -1)
            if x is not None:
                self.p.shots[side_of(x)] += 1

    def _timeouts(self, w: World) -> None:
        if self.shot and w.now > self.shot[1] + 5:
            self._end_shot(False)
        if self.attack is not None and w.now > self.attack + 6:
            self._end_attack(w.ball.pos.y > -2000)

    def _end_shot(self, scored: bool) -> None:
        if self.shot:
            self.p.result("aim", self.shot[0], scored)
            self.shot = None
            self._choose("aim")

    def _end_attack(self, stopped: bool) -> None:
        if self.attack is not None:
            self.p.result("defence", self.plan.defence, stopped)
            self.attack = None
            self._choose("defence")

    def _sample(self, w: World) -> None:
        foe = w.foes[0]
        if not foe.alive:
            return
        # Samples half a second apart are not independent, hence the low weight.
        self.p.note("low_boost", foe.boost < 20, 0.1)
        if w.ball.pos.y > 500:
            home = any(c.alive and c.pos.y > w.ball.pos.y for c in w.foes)
            self.p.note("open_net", not home, 0.2)


if __name__ == "__main__":
    # The coach keeps its own kind of file next to these: leave it alone.
    files = sorted([*PROFILE_DIR.glob("*.json"), *(PROFILE_DIR / "rival").glob("*.json")])
    if not files:
        print("No opponents scouted yet. Play a match first.")
    for f in files:
        print("Against Rival:" if f.parent.name == "rival" else "Against Nemesis:")
        print(Profile(json.loads(f.read_text("utf-8"))["name"], f.parent, decay=1.0).report(), end="\n\n")
