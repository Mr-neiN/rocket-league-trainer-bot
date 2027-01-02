"""Records what the coach would see, to make src/coach_reference.json.

First, Nexto against itself, to find what goes with playing better:

    python tests/measure_reference.py run MODE LEVEL OTHERS SEED MATCHES OUT.jsonl
    python tests/measure_reference.py build OUT.jsonl

Then Nexto in place of the person against Rival, which finds an even level as it
does with people. That says what is normal against Rival, whose style is different:

    python tests/measure_reference.py rival MODE SEED OUT.jsonl
    python tests/measure_reference.py update OUT.jsonl
"""
import json
import logging
import statistics
import sys
import tempfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "src"), str(Path(__file__).resolve().parent)]
import coach
from coach import Coach, METRICS, value


def play(mode, level, others, seed, seconds):
    """One match of `level` against `others`; returns each player's summary."""
    import arena
    from strength import nexto
    size = int(mode[0])
    m = arena.Match([0] * size + [1] * size, seed * 1000)
    watchers = [Coach(str(i), mode) for i in range(2 * size)]
    bots = {i: nexto(m, i, level if i < size else others) for i in range(2 * size)}
    first = bots[0].get_output

    def watching(p):  # rides along with the first bot, 30 times a second
        for i, c in enumerate(watchers):
            c.update(p, m.field, i)
        return first(p)

    bots[0].get_output = watching
    m.run(bots, seconds, every=2)
    kind = "even" if level == others else "mixed"
    return [{"level": level if i < size else others, "kind": kind, **c.summary()} for i, c in enumerate(watchers)]


EVEN = {"1v1": 0.7, "2v2": 0.7}  # about where Rival ends up against a full-strength Nexto


def against_rival(mode, seed, seconds=300):
    import arena
    from rival import Rival
    from scouting import Profile
    from strength import nexto, seat
    size, folder = int(mode[0]), Path(tempfile.mkdtemp())
    Rival.folder, Rival.coach_folder = folder, folder / "coach"
    p = Profile("player0", folder)
    p.levels[mode] = [EVEN[mode], 30]
    p.save()
    m = arena.Match([0] * size + [1] * size, seed * 1000, humans=(0,))
    c = Coach("0", mode)
    bots = {0: nexto(m, 0), **{i: seat(Rival(), m, i) for i in range(1, 2 * size)}}
    first = bots[0].get_output

    def watching(p):
        c.update(p, m.field, 0)
        return first(p)

    bots[0].get_output = watching
    m.run(bots, seconds, every=2)
    return {**c.summary(), "score": m.score, "rival": bots[size].difficulty.skill}


if __name__ == "__main__":
    logging.disable(50)
    if sys.argv[1] == "rival":
        _, _, mode, seed, out = sys.argv
        row = json.dumps(against_rival(mode, int(seed)))
        with open(out, "a") as f:
            f.write(row + "\n")
    elif sys.argv[1] == "update":
        rows = [json.loads(line) for line in open(sys.argv[2])]
        ref = json.loads(coach.REFERENCE.read_text("utf-8"))
        for mode in ref:
            these = [r for r in rows if r["mode"] == mode]
            print(mode, len(these), "matches, goals", [sum(r["score"][i] for r in these) for i in (0, 1)],
                  "Rival at", round(statistics.mean(r["rival"] for r in these), 2))
            for key, old in ref[mode].items():
                each = [v for r in these if (v := value(r["counts"][key])) is not None]
                new = {"value": round(value(coach.total(these)[key]), 4), "spread": round(statistics.stdev(each), 4)}
                print(f"  {key:14}", old, "->", new)
                ref[mode][key] = new
        coach.REFERENCE.write_text(json.dumps(ref, indent=1), "utf-8")
    elif sys.argv[1] == "run":
        _, _, mode, level, others, seed, n, out = sys.argv
        for k in range(int(n)):
            rows = play(mode, float(level), float(others), int(seed) + k, 300)
            with open(out, "a") as f:
                for r in rows:
                    f.write(json.dumps(r) + "\n")
    else:
        rows = [json.loads(line) for line in open(sys.argv[2])]
        ref = {}
        for mode in sorted({r["mode"] for r in rows}):
            ref[mode] = {}
            pick = lambda kind, strong: [
                r for r in rows if r["mode"] == mode and r["kind"] == kind and (r["level"] == 1.0) == strong
            ]
            print(mode, {(k, s): len(pick(k, s)) for k in ("even", "mixed") for s in (True, False)})
            for key, (*_, sign, _) in METRICS.items():
                each = lambda rs: [v for r in rs if (v := value(r["counts"][key])) is not None]
                # How clearly the stronger side does better, in standard deviations.
                effect = {}
                for kind in ("even", "mixed"):
                    a, b = each(pick(kind, True)), each(pick(kind, False))
                    if min(len(a), len(b)) > 3:
                        sd = ((statistics.variance(a) + statistics.variance(b)) / 2) ** 0.5
                        if sd:
                            effect[kind] = sign * (statistics.mean(a) - statistics.mean(b)) / sd
                # Only judge people on what really goes with playing better.
                ok = bool(effect) and max(effect.values()) >= 0.8 and min(effect.values()) > -0.4
                best = pick("even", True)
                each_best = each(best)
                print(f"  {key:14}", {k: round(v, 2) for k, v in effect.items()}, "USED" if ok else "ignored")
                if ok and len(each_best) > 3 and statistics.stdev(each_best) > 0:
                    ref[mode][key] = {
                        "value": round(value(coach.total(best)[key]), 4),
                        "spread": round(statistics.stdev(each_best), 4),
                    }
        coach.REFERENCE.write_text(json.dumps(ref, indent=1), "utf-8")
