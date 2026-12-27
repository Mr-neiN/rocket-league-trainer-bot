"""Watches how a person plays and says what they should work on.

It records counts for each match, then compares them with the same counts for
Nexto (about Grand Champion level) playing even games, from coach_reference.json.

    python coach.py            what to learn next, from recent matches
    python coach.py --all      every measurement as well
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import zlib
from pathlib import Path

from rlbot.flat import BallPrediction

from world import SUPERSONIC, World, read_world

HERE = Path(__file__).resolve().parent
RECORD_DIR = HERE.parent / "profiles" / "coach"
REFERENCE = HERE / "coach_reference.json"
RECENT = 10  # matches the advice is based on
MIN_MINUTES = 8  # of play before giving advice
MATCH_MINUTES = 4.7  # of play in each match the benchmark was measured on
BIG, SURE = 0.8, 2.5  # what counts as a weakness; see gaps()

# key: (label, unit, +1 if more is better, lesson)
METRICS = {
    "boost_empty": ("Time with almost no boost", "%", -1,
        "Boost management: you run dry too often. Pick up small pads on every rotation instead of driving "
        "past them for a corner boost, and stop boosting once you're supersonic."),
    "small_pads": ("Small pads per minute", "/min", 1,
        "Small pads: learn the pad lines back to your goal and through midfield, and steer over them "
        "without slowing down. Practise the routes in freeplay."),
    "boost_wasted": ("Boost burned while already supersonic", "%", -1,
        "Boost waste: let go of boost at top speed. A flip keeps you there for free."),
    "speed": ("Average speed", "uu/s", 1,
        "Pace: you spend too long slow. Work on powerslide turns, wavedashes and landing on your wheels "
        "facing the way you want to go."),
    "slow": ("Time nearly stopped", "%", -1,
        "Keep moving: arrive late at speed rather than waiting still. Turn in an arc instead of stopping."),
    "goal_side": ("Time between the ball and your net", "%", 1,
        "Rotation: get back behind the ball sooner after an attack. Leave through the far post side, not "
        "by chasing the ball. The drill 'Get back in time' practises this."),
    "kept": ("Touches your team follows up", "%", 1,
        "First touch: too many touches go straight to the opponent. Practise soft catches and dribbling in "
        "freeplay, and choose control over a big hit when you have time."),
    "fifty": ("50/50s won", "%", 1,
        "50/50s: get your car's nose low and square to the ball, flip into it late, and stay between the "
        "ball and your goal."),
    "on_target": ("Shots on target per minute", "/min", 1,
        "Shooting: create and take more shots. Practise power shots from passes across the box and from "
        "both sides with custom training packs."),
    "finishing": ("Shots on target that score", "%", 1,
        "Finishing: place shots into corners and shoot before the defender is set, rather than hitting "
        "the middle of the net."),
    "high_touches": ("Aerial touches above goal height per minute", "/min", 1,
        "Aerials: you leave high balls to the opponent. Practise fast aerials until take-off is automatic, "
        "then aerial training packs."),
    "wall_touches": ("Touches near a side wall, off the ground, per minute", "/min", 1,
        "Wall play: practise driving up the wall with the ball and clearing it towards midfield."),
    "kickoffs": ("Kickoffs that go your way", "%", 1,
        "Kickoffs: learn a speedflip, or a consistent front-flip kickoff first, and hit the ball dead centre."),
    "crowding": ("Time you and your teammate are both on the ball", "%", -1,
        "Spacing: you and your teammate go for the same ball. If they're closer, hold back about a third "
        "of the pitch and be ready for the pass or the clear."),
}
EVENTS = ("kept", "fifty", "finishing", "kickoffs")  # so many won out of so many
CAUSES = {
    "kickoff": ("straight from a kickoff", "kickoffs"),
    "upfield": ("while you were caught upfield of the ball", "goal_side"),
    "giveaway": ("just after your own touch gave it away", "kept"),
    "no_boost": ("while you were back, but out of boost", "boost_empty"),
    "beaten": ("while you were back with boost, but beaten", None),
}


def record_path(name: str, folder: Path = RECORD_DIR) -> Path:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "player"
    return folder / f"{slug[:40]}_{zlib.crc32(name.encode()):08x}.json"


def load_matches(path: Path) -> list[dict]:
    try:
        return json.loads(path.read_text("utf-8"))["matches"]
    except FileNotFoundError:
        return []
    except (ValueError, KeyError, TypeError):
        os.replace(path, path.with_suffix(".broken"))  # keep it, but start afresh
        return []


class Coach:
    """Counts what one player does in one match."""

    def __init__(self, name: str, mode: str, folder: Path = RECORD_DIR):
        self.name, self.mode, self.folder = name, mode, folder
        self.fresh()

    def fresh(self) -> None:
        self.counts = {k: [0.0, 0.0] for k in METRICS}  # [amount, out of]
        self.causes = dict.fromkeys(CAUSES, 0)
        self.minutes, self.goals = 0.0, [0, 0]
        self.started = time.time()
        self.prev: World | None = None
        self.new_play()

    def new_play(self) -> None:
        self.live_since: float | None = None
        self.last_touch = {"me": -9.0, "mate": -9.0, "foe": -9.0}
        self.waiting: float | None = None  # my touch, until we see who is next
        self.contest: float | None = None
        self.contested_at = -9.0
        self.shot_check: float | None = None
        self.shot: float | None = None
        self.danger: str | None = None
        self.kick_judged = False
        self.my_kickoff = False

    def add(self, key: str, amount: float, out_of: float) -> None:
        self.counts[key][0] += amount
        self.counts[key][1] += out_of

    def update(self, packet, field_info, human: int) -> None:
        if not packet.balls:
            return
        if self.prev and packet.match_info.seconds_elapsed - self.prev.now < 0.024:
            same = (packet.match_info.match_phase == self.phase)
            if same:
                return
        self.phase = packet.match_info.match_phase
        self.see(read_world(packet, BallPrediction(), field_info, human, None))

    def see(self, w: World) -> None:
        prev, self.prev = self.prev, w
        if prev is None or w.now < prev.now:
            self.new_play()
            return
        if w.my_score + w.foe_score < prev.my_score + prev.foe_score:
            self.fresh()  # match restarted
            self.prev = w
            return
        if w.my_score > prev.my_score:
            self.goals[0] += 1
            if self.shot is not None:
                self.add("finishing", 1, 1)
            self.end_kickoff(True)
            self.new_play()
        elif w.foe_score > prev.foe_score:
            self.goals[1] += 1
            self.causes[self.danger or "beaten"] += 1
            self.end_kickoff(False)
            self.new_play()
        if w.ended and not prev.ended:
            self.save()
        dt = w.now - prev.now
        if not w.playing or w.kickoff or not prev.playing or prev.kickoff or dt > 0.5:
            return
        if self.live_since is None:
            self.live_since = w.now
            # Only the player who went for it is judged on the kickoff.
            away = [c.pos.dist(w.ball.pos) for c in (w.me, *w.mates)]
            self.my_kickoff = away[0] == min(away)
        self.minutes += dt / 60
        if w.now > self.live_since + 3:
            self.end_kickoff(w.ball.pos.y > 0)
        if w.me.alive and prev.me.alive:
            self.driving(w, prev, dt / 60)
        self.touches(w, prev)

    def end_kickoff(self, won: bool) -> None:
        if not self.kick_judged and self.live_since is not None:
            self.kick_judged = True
            if self.my_kickoff:
                self.add("kickoffs", won, 1)

    def driving(self, w: World, prev: World, dt: float) -> None:
        me, speed = w.me, w.me.vel.length()
        self.add("boost_empty", dt * (me.boost < 8), dt)
        self.add("speed", dt * speed, dt)
        self.add("slow", dt * (speed < 400), dt)
        self.add("goal_side", dt * (me.pos.y < w.ball.pos.y), dt)
        self.add("small_pads", 0, dt)
        change = me.boost - prev.me.boost
        if change < 0:
            self.add("boost_wasted", -change * (prev.me.vel.length() >= SUPERSONIC), -change)
        elif change > 0 and w.pads:
            pad = min(w.pads, key=lambda p: me.pos.dist(p.pos))
            self.add("small_pads", not pad.big, 0)
        if w.mates:
            near = [c.alive and (c.pos - w.ball.pos).length() < 900 for c in (me, *w.mates)]
            self.add("crowding", dt * (near[0] and any(near[1:])), dt)

    def touches(self, w: World, prev: World) -> None:
        new = lambda now, old: any(a.touch > b.touch for a, b in zip(now, old))
        me = w.me.touch > prev.me.touch
        mate, foe = new(w.mates, prev.mates), new(w.foes, prev.foes)
        ball = w.ball
        dt = (w.now - prev.now) / 60
        for key in ("on_target", "high_touches", "wall_touches"):
            self.add(key, 0, dt)
        if self.waiting is not None and w.now > self.waiting + 0.3 and (me or mate or foe):
            # Who gets to it next says whether the touch was any good.
            self.add("kept", me or mate, 1)
            self.waiting = None
        if self.waiting is not None and w.now > self.waiting + 4:
            self.waiting = None
        if me:
            if w.now > self.last_touch["me"] + 0.3:
                self.waiting = w.now
                self.add("high_touches", ball.pos.z > 650 and not w.me.grounded, 0)  # not driving up a wall
                self.add("wall_touches", abs(ball.pos.x) > 3500 and w.me.pos.z > 250, 0)
                self.shot_check = w.now + 0.1
            self.last_touch["me"] = w.now
        if mate:
            self.last_touch["mate"] = w.now
        if foe:
            if self.shot is not None and w.now > self.shot + 0.05:
                self.add("finishing", 0, 1)
                self.shot = None
            self.last_touch["foe"] = w.now
            self.danger = self.why(w)
        if (me or foe) and w.now > self.contested_at + 1.5:
            if abs(self.last_touch["me"] - self.last_touch["foe"]) < 0.25:
                self.contested_at, self.contest = w.now, w.ball.pos.y
        if self.contest is not None and w.now > self.contested_at + 1:
            self.add("fifty", ball.pos.y > self.contest, 1)
            self.contest = None
        if self.shot_check is not None and w.now >= self.shot_check:
            self.shot_check = None
            if on_target(w):
                self.add("on_target", 1, 0)
                self.shot = w.now
        if self.shot is not None and w.now > self.shot + 5:
            self.add("finishing", 0, 1)
            self.shot = None

    def why(self, w: World) -> str:
        """If this foe touch ends up as a goal, what let it happen?"""
        if w.now < (self.live_since or w.now) + 4:
            return "kickoff"
        if w.me.pos.y > w.ball.pos.y or not w.me.alive:
            return "upfield"
        if w.now - self.last_touch["me"] < 2.5:
            return "giveaway"
        return "no_boost" if w.me.boost < 12 else "beaten"

    def summary(self) -> dict:
        return {
            "when": time.strftime("%Y-%m-%d %H:%M", time.localtime(self.started)),
            "mode": self.mode, "minutes": round(self.minutes, 2), "goals": self.goals,
            "counts": {k: [round(a, 3), round(b, 3)] for k, (a, b) in self.counts.items()},
            "causes": self.causes,
        }

    def save(self) -> None:
        """Add this match to the player's file. Safe to call twice."""
        if self.minutes < 0.9:  # a one-minute match counts
            return
        path = record_path(self.name, self.folder)
        matches = [m for m in load_matches(path) if m.get("id") != self.started]
        matches.append({"id": self.started, **self.summary()})
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"name": self.name, "matches": matches[-200:]}), "utf-8")
        os.replace(tmp, path)


def on_target(w: World) -> bool:
    """Would the ball reach their goal mouth in flight, or rolling?"""
    p, v = w.ball.pos, w.ball.vel
    if v.y < 500:
        return False
    t = (5120 - p.y) / v.y
    z = p.z + v.z * t - 325 * t * t
    return 0 < t < 3 and abs(p.x + v.x * t) < 893 and z < 643 + 93


# --- advice ----------------------------------------------------------------


def value(pair: list[float]) -> float | None:
    return pair[0] / pair[1] if pair[1] > 0 else None


def total(matches: list[dict]) -> dict:
    out = {k: [0.0, 0.0] for k in METRICS}
    for m in matches:
        for k, (a, b) in m["counts"].items():
            if k in out:
                out[k][0] += a
                out[k][1] += b
    return out


def luck(key: str, pair: list[float], minutes: float, ref: dict) -> float:
    """How far off a player just like Nexto would typically be, by chance."""
    v = ref["value"]
    drift = ref["spread"] / (minutes / MATCH_MINUTES) ** 0.5
    if key in EVENTS:
        return max(drift, (v * (1 - v) / pair[1]) ** 0.5)
    if METRICS[key][1] == "/min":
        return max(drift, (v / pair[1]) ** 0.5)
    return drift


def gaps(matches: list[dict], reference: dict) -> list[tuple[float, float, str, float, float]]:
    """(how far short, how sure, metric, theirs, Nexto's), worst first.

    "Short" is in units of how much Nexto varies from match to match, "sure" in
    units of luck. Both are negative where the player does better.
    """
    counts, found = total(matches), []
    minutes = sum(m["minutes"] for m in matches)
    for key, ref in reference.items():
        mine = value(counts[key]) if key in METRICS else None
        if mine is None or not minutes:
            continue
        behind = METRICS[key][2] * (ref["value"] - mine)
        found.append((behind / ref["spread"], behind / luck(key, counts[key], minutes, ref), key, mine, ref["value"]))
    return sorted(found, reverse=True)


def show(key: str, v: float) -> str:
    unit = METRICS[key][1]
    return f"{v:.0%}" if unit == "%" else f"{v:.0f} {unit}" if unit == "uu/s" else f"{v:.1f}{unit}"


def report(matches: list[dict], reference: dict, mode: str, everything: bool = False) -> str:
    recent = [m for m in matches if m["mode"] == mode][-RECENT:]
    minutes = sum(m["minutes"] for m in recent)
    won = sum(m["goals"][0] > m["goals"][1] for m in recent)
    lines = [f"=== {mode}: last {len(recent)} match(es), {won} won, {minutes:.0f} minutes of play ==="]
    if minutes < MIN_MINUTES:
        lines.append(f"Play about {MIN_MINUTES - minutes:.0f} more minutes for reliable advice.")
        return "\n".join(lines)
    against = {c: sum(m["causes"].get(c, 0) for m in recent) for c in CAUSES}
    conceded = sum(against.values())
    linked = {CAUSES[c][1]: n / conceded for c, n in against.items() if conceded >= 5 and CAUSES[c][1]}
    ranked = gaps(recent, reference)
    # A weakness that is also costing goals matters more.
    ranked = sorted(((s * (1 + linked.get(rest[1], 0)) if s > 0 else s, *rest) for s, *rest in ranked), reverse=True)
    work_on = [g for g in ranked if g[0] > BIG and g[1] > SURE][:3]
    lines.append("")
    if work_on:
        lines.append("WORK ON THESE, IN THIS ORDER")
        for i, (_, _, key, mine, ref) in enumerate(work_on, 1):
            lines.append(f"{i}. {METRICS[key][3]}")
            lines.append(f"   {METRICS[key][0]}: you {show(key, mine)}, Nexto {show(key, ref)}")
    else:
        lines.append("Nothing stands out as clearly behind Nexto in what is measured here.")
    good = [g for g in reversed(ranked) if g[0] < 0.2][:3]
    if good:
        lines += ["", "ALREADY GOOD"]
        lines += [f"- {METRICS[k][0]}: you {show(k, a)}, Nexto {show(k, b)}" for _, _, k, a, b in good]
    if conceded:
        lines += ["", f"HOW YOU CONCEDED {conceded} GOAL(S)"]
        for c, n in sorted(against.items(), key=lambda x: -x[1]):
            if n:
                lines.append(f"- {n} {CAUSES[c][0]}")
    older, newer = recent[: len(recent) // 2], recent[len(recent) // 2 :]
    if len(recent) >= 6 and work_on:
        before, after = total(older), total(newer)
        lines += ["", "TREND (earlier half, then later half)"]
        for _, _, key, *_ in work_on:
            a, b = value(before[key]), value(after[key])
            if a is not None and b is not None:
                lines.append(f"- {METRICS[key][0]}: {show(key, a)} then {show(key, b)}")
    if everything:
        lines += ["", "EVERYTHING (you / Nexto)"]
        lines += [f"  {METRICS[k][0]:<55}{show(k, a):>10} /{show(k, b):>10}" for _, _, k, a, b in ranked]
    return "\n".join(lines)


def full_report(folder: Path = RECORD_DIR, everything: bool = False) -> str:
    reference = json.loads(REFERENCE.read_text("utf-8"))
    out = []
    for f in sorted(folder.glob("*.json")):
        matches = load_matches(f)
        if not matches:
            continue
        out.append(f"COACH'S REPORT FOR {json.loads(f.read_text('utf-8'))['name']}")
        for mode in sorted({m["mode"] for m in matches}):
            out.append(report(matches, reference.get(mode, reference["2v2"]), mode, everything))
        out.append("")
    return "\n\n".join(out) if out else "No matches recorded yet. Play one against Rival first."


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(full_report(everything="--all" in sys.argv))
