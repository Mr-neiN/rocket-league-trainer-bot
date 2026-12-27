"""The "get back in time" drill: its judging, and whole sessions in accurate physics."""
import json
import random
from pathlib import Path

import arena
import drill
import pytest
from drill import Drill, load
from rival import Rival
from rlbot import flat
from strength import nexto, seat

Phase = flat.MatchPhase


def packet(now, me=(0, 0), ball=(0, 0, 93), phase=Phase.Active, score=(0, 0), touch=None, team=0):
    def car(x, y, t, bot):
        return flat.PlayerInfo(physics=flat.Physics(flat.Vector3(x, y, 17)), team=t, is_bot=bot, name="Rival" if bot else "Ann",
                               demolished_timeout=-1, latest_touch=flat.Touch(touch) if touch and not bot else None)

    return flat.GamePacket(
        players=[car(*me, team, False), car(0, 0, 1 - team, True)],
        balls=[flat.BallInfo(physics=flat.Physics(flat.Vector3(*ball)))],
        match_info=flat.MatchInfo(seconds_elapsed=now, match_phase=phase),
        teams=[flat.TeamInfo(0, score[0]), flat.TeamInfo(1, score[1])])


def started(**kw):
    """A drill in which the first try has just begun, and the time."""
    d, now = Drill(random.Random(1)), 0.0
    while d.state != "play":
        change, now = d(packet(now, **kw)), now + 0.05
    assert change.ball_states[0].physics.velocity.y != 0  # let go
    return d, now


def play(d, now, seconds, **kw):
    end = now + seconds
    while now < end and d.state == "play":
        d(packet(now, **kw))
        now += 0.05
    return now


def test_waits_for_play_and_holds_everything_still():
    d = Drill()
    assert d(packet(1, phase=Phase.Countdown)) is None and d(packet(2, phase=Phase.Kickoff)) is None
    assert d.state == "waiting"
    held = d(packet(3))
    assert d.state == "ready" and held.ball_states[0].physics.velocity.y == 0
    left = d.clock
    d(packet(4, phase=Phase.Paused))
    assert d.clock == left  # a pause does not use up the countdown


@pytest.mark.parametrize("team", [0, 1])
def test_goal_side_without_a_goal_is_a_save(team):
    way = 1 - 2 * team
    d, now = started(team=team)
    play(d, now, 20, me=(0, -4000 * way), ball=(0, -1000 * way, 93), team=team)
    assert d.tries == [{"saved": True, "back": 0.05}] and d.last.startswith("Saved.")


@pytest.mark.parametrize("team", [0, 1])
def test_starts_upfield_with_the_ball_between_you_and_your_goal(team):
    d = Drill()
    for d.setups[0] in list(d.setups):
        s = d.scene(0, 1, team, moving=True)
        me, foe, ball = (x.physics for x in (*s.car_states, s.ball_states[0]))
        way = 1 - 2 * team
        assert me.location.y * way > foe.location.y * way > ball.location.y * way
        assert me.velocity.y * way > 0 > ball.velocity.y * way
        assert max(abs(me.location.x), abs(ball.location.x)) < 3500 and abs(me.location.y) < 4500


def test_never_getting_back_is_no_save_even_without_a_goal():
    d, now = started()
    play(d, now, 20, me=(0, 3000), ball=(0, -1000, 93))
    assert d.tries == [{"saved": False, "back": None}]


def test_goal_seen_at_the_line_is_not_counted_twice():
    d, now = started()
    now = play(d, now, 1, me=(0, 3000), ball=(300, -5150, 200))
    assert d.tries == [{"saved": False, "back": None}] and d.state == "ready"
    for phase in (Phase.GoalScored, Phase.Countdown, Phase.Kickoff, *[Phase.Active] * 100):
        d(packet(now, me=(0, 3000), phase=phase, score=(0, 1)))
        now += 0.05
        if d.state == "play":
            break
    d(packet(now, me=(0, 3000), score=(0, 1)))
    assert d.state == "play" and len(d.tries) == 1


def test_goal_only_the_game_saw():
    d, now = started()
    d(packet(now, score=(0, 1), phase=Phase.GoalScored))
    assert [t["saved"] for t in d.tries] == [False]


def test_ball_over_the_crossbar_is_no_goal():
    d, now = started()
    d(packet(now, me=(0, 3000), ball=(300, -5150, 900)))
    assert d.state == "play"


def test_winning_the_ball_and_clearing_it_ends_the_try():
    d, now = started()
    d(packet(now, me=(0, 0), ball=(0, 1500, 93)))
    assert d.state == "play"  # the ball starts there: nothing has been cleared yet
    d(packet(now + 0.05, me=(0, 0), ball=(0, 1500, 93), touch=now + 0.04))
    assert d.last.startswith("Saved and cleared")


def test_only_whole_sessions_are_saved(tmp_path):
    d, now = started()
    d.save(tmp_path)
    assert not list(tmp_path.iterdir())
    while d.state != "done":
        now = play(d, now, 20, me=(0, -4000), ball=(0, -1000, 93))
        while d.state == "ready":
            d(packet(now))
            now += 0.05
    d.save(tmp_path)
    d.save(tmp_path)
    file = next(tmp_path.glob("*.json"))
    assert json.loads(file.read_text("utf-8"))["name"] == "Ann"
    assert [(r["saved"], r["of"], r["got_back"]) for r in load(file)] == [(10, 10, 10)] * 2
    assert "10 of 10 saved" in drill.report(tmp_path)


def test_every_bot_is_told():
    from rlbot.config import load_match_config

    match = load_match_config(Path(__file__).resolve().parent.parent / "matches" / "drill.toml")
    drill.prepare(match)
    bot = match.player_configurations[1].variety
    assert [(e.name, e.value) for e in bot.environment] == [("RIVAL_DRILL", str(drill.LEVEL))]
    assert match.enable_state_setting and match.enable_rendering == flat.DebugRendering.OnByDefault


def test_sim_a_whole_session(tmp_path, monkeypatch):
    """The real Rival attacks, a held-back Nexto defends. Nothing else may be learned from it."""
    monkeypatch.setenv(drill.VARIABLE, str(drill.LEVEL))
    monkeypatch.setattr(Rival, "folder", tmp_path / "rival")
    monkeypatch.setattr(Rival, "coach_folder", tmp_path / "coach")
    m = arena.Match([0, 1], 5, humans=(0,))
    r = seat(Rival(), m, 1)
    bots, d = {0: nexto(m, 0, 0.5), 1: r}, Drill(random.Random(1))
    for _ in range(60 * 250):
        change = d(m.packet())
        if change:
            m.change(change)
        m.run(bots, 2 / 120, every=2)
        if d.state == "done":
            break
    d.save(tmp_path / "drills")
    r.retire()
    print("DRILL", d.saved, d.tries, "in", round(m.now), "s")
    assert len(d.tries) == 10 and any(t["back"] for t in d.tries)
    assert all(t["back"] is None or t["back"] > 0.5 for t in d.tries)  # nobody starts goal side
    assert r.tick_skip == round(24 - 16 * drill.LEVEL)
    assert [f.name for f in tmp_path.iterdir()] == ["drills"]


@pytest.mark.parametrize("closed", [False, True])
def test_run_py_runs_the_drill(monkeypatch, capsys, closed):
    """With a stand-in for RLBot's side: it moves things, says how it goes, and ends."""
    import threading
    import time
    from types import SimpleNamespace

    import run

    monkeypatch.setattr(run, "FROM_WEB", True)
    monkeypatch.setattr(run, "sleep", lambda s: time.sleep(min(s, 0.002)))
    saves, changes, sent = [], [], []
    monkeypatch.setattr(Drill, "save", lambda self: saves.append(self.saved))
    link = SimpleNamespace(packet_handlers=[], _running=True, can_render=True, send_msg=sent.append)
    manager = SimpleNamespace(rlbot_interface=link, packet=None, set_game_state=changes.append)
    d = Drill()

    def game():
        now = 0.0
        while not link.packet_handlers:
            time.sleep(0.001)
        while d.state != "done" and not (closed and len(d.tries) == 3):
            now += 0.05
            link.packet_handlers[0](packet(now, me=(0, -4000), ball=(0, -1000, 93)))
        link._running = not closed

    t = threading.Thread(target=game)
    t.start()
    assert run.run_drill(manager, d) is not closed
    t.join()
    told = [json.loads(line[7:]) for line in capsys.readouterr().out.splitlines() if line.startswith("STATUS ")]
    assert changes and sent and saves == ([] if closed else [10])
    if not closed:
        assert told[-1]["you"] == 10 and told[-1]["drill"]["of"] == 10 and told[-1]["bots"] == 1
