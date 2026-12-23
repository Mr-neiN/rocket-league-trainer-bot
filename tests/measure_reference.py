"""Plays Nexto against itself and records what the coach would see.

    python tests/measure_reference.py run MODE LEVEL OTHERS SEED MATCHES OUT.jsonl
    python tests/measure_reference.py build OUT.jsonl      writes src/coach_reference.json
"""
import json
import logging
import statistics
import sys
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


if __name__ == "__main__":
    logging.disable(50)
    if sys.argv[1] == "run":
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
