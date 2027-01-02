"""The web page's helper and container server, with a stand-in for run.py."""
import importlib.util
import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"
RUN = '''
import json, sys, threading, time
print("STATUS " + json.dumps({"you": 1, "bot": 2, "left": 100}), flush=True)
print("STATUS " + json.dumps({"you": 1, "bot": 2, "left": 60 * int(sys.argv[2])}), flush=True) if sys.argv[2] != "5" else None
if sys.argv[1] == "bad": sys.exit("RLBot is not installed.")
if sys.argv[1] == "2v2": sys.exit()
sys.stdin.read()
'''


def module(name):
    spec = importlib.util.spec_from_file_location(name, WEB / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


def call(url, body=None, **headers):
    request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(),
                                     {k.replace("_", "-"): v for k, v in headers.items()})
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def wait_for(url, state, **headers):
    for _ in range(100):
        s = json.loads(call(url, **headers)[1])
        if s["state"] == state:
            return s
        time.sleep(0.1)
    raise AssertionError(s)


@pytest.fixture
def pages(tmp_path):
    (tmp_path / "matches").mkdir()
    for mode in ("1v1", "2v2", "bad"):
        (tmp_path / "matches" / f"{mode}.toml").touch()
    (tmp_path / "run.py").write_text(RUN)
    helper, web = module("helper"), module("server")
    matches = helper.Matches(tmp_path)
    h = helper.Server(("127.0.0.1", 0), helper.handler(matches, "secret"))
    web.HELPER, web.TOKEN = serve(h), "secret"
    w = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    yield web, web.HELPER, serve(w)
    matches.stop()
    for s in (h, w):
        s.shutdown()
        s.server_close()


def test_start_and_stop(pages):
    _, _, url = pages
    assert json.loads(call(url + "/api/status")[1])["state"] == "idle"
    assert call(url + "/api/start", {"mode": "1v1"}, X_Rival="1")[0] == 200
    s = wait_for(url + "/api/status", "playing")
    assert s["score"] == {"you": 1, "bot": 2, "left": 100} and s["mode"] == "1v1"
    code, text = call(url + "/api/start", {"mode": "2v2"}, X_Rival="1")
    assert code == 409 and "already running" in text
    call(url + "/api/stop", {}, X_Rival="1")
    wait_for(url + "/api/status", "stopped")
    call(url + "/api/start", {"mode": "2v2"}, X_Rival="1")
    wait_for(url + "/api/status", "finished")


def test_says_why_a_match_failed(pages):
    _, _, url = pages
    call(url + "/api/start", {"mode": "bad"}, X_Rival="1")
    assert wait_for(url + "/api/status", "failed")["problem"] == "RLBot is not installed."


@pytest.mark.parametrize("mode", ["../run", "", None, "3v3 & calc"])
def test_only_starts_known_matches(pages, mode):
    assert call(pages[2] + "/api/start", {"mode": mode}, X_Rival="1")[0] == 409


@pytest.mark.parametrize("minutes", [-1, 61, 2.5, "7", None, True])
def test_refuses_odd_lengths(pages, minutes):
    code, text = call(pages[2] + "/api/start", {"mode": "1v1", "minutes": minutes}, X_Rival="1")
    assert code == 409 and "1 to 60" in text


def test_passes_the_length_on(pages):
    url = pages[2]
    call(url + "/api/start", {"mode": "2v2", "minutes": 7}, X_Rival="1")
    assert wait_for(url + "/api/status", "finished")["score"]["left"] == 420
    call(url + "/api/start", {"mode": "2v2", "minutes": 0}, X_Rival="1")
    assert wait_for(url + "/api/status", "finished")["score"]["left"] == 0


def test_helper_needs_the_token(pages):
    _, helper, _ = pages
    assert call(helper + "/status")[0] == call(helper + "/start", {"mode": "1v1"}, X_Token="guess")[0] == 403


def test_other_websites_cannot_use_it(pages):
    _, _, url = pages
    assert call(url + "/api/start", {"mode": "1v1"})[0] == 403  # no X-Rival header
    assert call(url + "/api/status", Host="evil.example")[0] == 403


def test_password(pages):
    web, _, url = pages
    web.PASSWORD = "pw"
    assert call(url + "/")[0] == call(url + "/api/status", Authorization="Basic eDp3cm9uZw==")[0] == 401
    assert call(url + "/api/status", Authorization="Basic eDpwdw==")[0] == 200  # x:pw


def test_gaming_pc_off(pages):
    web, _, url = pages
    web.HELPER = "http://127.0.0.1:9"
    code, text = call(url + "/api/status")
    assert code == 502 and "not answering" in text


def test_report(pages, tmp_path):
    from coach import Coach
    c = Coach("Me", "2v2", tmp_path / "profiles" / "coach")
    c.minutes, c.goals = 5, [3, 4]
    c.save()
    r = json.loads(call(pages[2] + "/api/report")[1])
    assert r["matches"][0]["you"] == 3 and r["matches"][0]["bot"] == 4 and "COACH'S REPORT FOR Me" in r["coach"]
    assert r["drills"] == []


def test_report_shows_drills(pages, tmp_path):
    folder = tmp_path / "profiles" / "drills"
    folder.mkdir(parents=True)
    (folder / "me.json").write_text(json.dumps({"name": "Me", "results": [{"when": str(i), "saved": 6, "of": 10, "back": None} for i in range(12)]}))
    r = json.loads(call(pages[2] + "/api/report")[1])
    assert [d["when"] for d in r["drills"]] == [str(i) for i in range(2, 12)]


def test_bots_can_start_while_run_py_listens_for_stop():
    """The bots are started below run.py, and must not get stuck on its input."""
    code = """
import subprocess, sys, time
import run
run.listen_for_stop()
time.sleep(0.5)
try:
    subprocess.run(f'"{sys.executable}" -c "print(42)"', shell=True, timeout=8)
    print("bot started", flush=True)
except subprocess.TimeoutExpired:
    print("bot stuck", flush=True)
try:
    time.sleep(20)
except KeyboardInterrupt:
    print("told to stop", flush=True)
"""
    p = subprocess.Popen([sys.executable, "-c", code], cwd=WEB.parent, text=True, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = [p.stdout.readline().strip()]
    if lines[0] == "42":
        lines.append(p.stdout.readline().strip())
    p.stdin.close()
    assert lines == ["42", "bot started"]
    assert p.stdout.readline().strip() == "told to stop"
    p.kill()


def test_notices_that_the_game_was_closed():
    import socket
    from rlbot.managers import MatchManager
    import run

    with socket.create_server(("127.0.0.1", 0)) as server:
        manager = MatchManager()
        manager.connect_and_run(wants_match_communications=False, wants_ball_predictions=False,
                                rlbot_server_port=server.getsockname()[1], background_thread=True)
        time.sleep(0.3)
        assert manager.rlbot_interface._running
        threading.Timer(0.5, server.accept()[0].close).start()
        began = time.time()
        assert run.wait_for(manager, lambda phase: False) is False
        assert time.time() - began < 5


def test_no_match_starts_during_an_update(pages, tmp_path):
    matches = module("helper").Matches(tmp_path)
    let_go = matches.claim()
    assert "updating" in matches.start("1v1") and matches.status()["state"] == "updating"
    let_go()
    assert matches.start("1v1") is None and matches.claim() is None
    matches.stop()
    matches.process.wait(20)


def test_shows_what_is_not_ready(pages):
    code, text = call(pages[2] + "/api/checks")
    assert code == 200 and {"rlbot", "game", "eac"} <= {c["id"] for c in json.loads(text)["checks"]}


def test_joins_only_an_address(pages, tmp_path):
    url = pages[2]
    (tmp_path / "run.py").write_text("import sys; sys.exit(' '.join(sys.argv[1:]))")
    for wrong in ("", "my-pc", "1.2.3.4 --x", None):
        code, text = call(url + "/api/start", {"mode": "join", "address": wrong}, X_Rival="1")
        assert code == 409 and "not an address" in text
    call(url + "/api/start", {"mode": "join", "address": " 100.1.2.3:7777"}, X_Rival="1")
    assert wait_for(url + "/api/status", "failed")["problem"] == "join 100.1.2.3"
    call(url + "/api/start", {"mode": "host"}, X_Rival="1")
    assert wait_for(url + "/api/status", "failed")["problem"] == "host"
