"""The web page's helper and container server, with a stand-in for run.py."""
import importlib.util
import json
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
