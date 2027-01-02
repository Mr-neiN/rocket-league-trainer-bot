"""Runs on the Windows PC with Rocket League: starts matches and shows the web page.

    pythonw web/helper.py --open      show the page at http://localhost:8080
    pythonw web/helper.py --no-page   only the helper: the page runs in a container

The page's server (server.py) asks this helper to start matches. The helper only
accepts requests that carry the token from ../.env, which it makes on first use.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import os
import secrets
import subprocess
import sys
import threading
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "src"))
PORT, PAGE_PORT = 8765, 8080


class Matches:
    """At most one match at a time."""

    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()
        self.process: subprocess.Popen | None = None
        self.mode, self.score, self.stopping = "", None, False
        self.updating = False
        self.lines: deque[str] = deque(maxlen=200)

    def modes(self) -> list[str]:
        return sorted(f.stem for f in (self.root / "matches").glob("*.toml"))

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, mode: str, minutes: int = 5, address: str = "") -> str | None:
        """Returns what is wrong, if anything."""
        with self.lock:
            more = [str(minutes)]
            if mode == "host":
                more = []
            elif mode == "join":
                try:
                    more = [str(ipaddress.IPv4Address(address.strip().removesuffix(":7777")))]
                except ValueError:
                    return "That is not an address. It looks like 100.101.102.103."
            elif mode not in self.modes():
                return "There is no such match."
            if type(minutes) is not int or not 0 <= minutes <= 60:
                return "The match length must be a whole number of minutes from 1 to 60, or 0 for no limit."
            if self.running():
                return "A match is already running. Stop it first."
            if self.updating:
                return "Rival is updating itself. Try again in a minute."
            self.mode, self.score, self.stopping = mode, None, False
            self.lines.clear()
            # python.exe rather than pythonw.exe, so its output can be read; no window either way.
            python = Path(sys.executable).with_name("python.exe" if os.name == "nt" else Path(sys.executable).name)
            self.process = subprocess.Popen(
                [str(python), "run.py", mode, *more], cwd=self.root,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                env={**os.environ, "RIVAL_HELPER": "1", "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            threading.Thread(target=self._read, args=(self.process,), daemon=True).start()

    def claim(self):
        """For an update: no match can start until what this returns is called. None if one is running."""
        with self.lock:
            if self.running():
                return None
            self.updating = True
        return lambda: setattr(self, "updating", False)

    def _read(self, process: subprocess.Popen) -> None:
        # Everything RLBot and the bots say, for when something goes wrong.
        log = open(self.root / "last-match.log", "w", encoding="utf-8")
        for line in process.stdout:
            log.write(line)
            log.flush()
            if line.startswith("STATUS "):
                self.score = json.loads(line[7:])
            elif line.strip():
                self.lines.append(line.rstrip())
        log.close()

    def stop(self) -> None:
        with self.lock:
            if self.running():
                self.stopping = True
                self.process.stdin.close()  # run.py takes this as "stop"
                threading.Thread(target=self._insist, args=(self.process,), daemon=True).start()

    @staticmethod
    def _insist(process: subprocess.Popen) -> None:
        try:
            process.wait(20)
        except subprocess.TimeoutExpired:
            process.kill()

    def status(self) -> dict:
        state, problem = "idle", None
        if self.running():
            state = "stopping" if self.stopping else "playing" if self.score else "starting"
        elif self.updating:
            state = "updating"
        elif self.process is not None:
            state = "stopped" if self.stopping else "finished"
            if self.process.returncode and not self.stopping:
                state, problem = "failed", (list(self.lines) or ["The match did not start."])[-1]
        return {"state": state, "mode": self.mode, "score": self.score, "problem": problem, "modes": self.modes()}

    def report(self) -> dict:
        from coach import full_report
        from drill import load
        from update import installed

        folder = self.root / "profiles"
        return {
            "levels": [
                {"name": p.get("name", "?"), "mode": mode, "level": level[0]}
                for p in map(_load, sorted((folder / "rival").glob("*.json")))
                for mode, level in p.get("levels", {}).items() if level[1]  # goals seen
            ],
            "matches": [
                {"when": m["when"], "mode": m["mode"], "you": m["goals"][0], "bot": m["goals"][1]}
                for p in map(_load, sorted((folder / "coach").glob("*.json"))) for m in p.get("matches", [])
            ][-20:],
            "drills": [r for f in sorted((folder / "drills").glob("*.json")) for r in load(f)][-10:],
            "coach": full_report(folder / "coach", everything=True),
            "version": installed(self.root),
        }


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}  # being written right now, or damaged: the bots deal with that


def handler(matches: Matches, token: str):
    class Handler(BaseHTTPRequestHandler):
        def answer(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def allowed(self) -> bool:
            if hmac.compare_digest(self.headers.get("X-Token", "").encode(), token.encode()):
                return True
            self.answer(403, {"error": "Wrong token. Is .env the same here and on the gaming PC?"})
            return False

        def do_GET(self):
            if not self.allowed():
                return
            if self.path == "/status":
                self.answer(200, matches.status())
            elif self.path == "/report":
                self.answer(200, matches.report())
            elif self.path == "/checks":
                from ready import checks

                self.answer(200, {"checks": checks(matches.root)})
            else:
                self.answer(404, {"error": "Not found."})

        def do_POST(self):
            sent = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10_000))
            if not self.allowed():
                return
            try:
                body = json.loads(sent or b"{}")
            except ValueError:
                body = {}
            body = body if isinstance(body, dict) else {}
            if self.path == "/start":
                problem = matches.start(str(body.get("mode")), body.get("minutes", 5), str(body.get("address", "")))
                self.answer(409 if problem else 200, {"error": problem} if problem else matches.status())
            elif self.path == "/stop":
                matches.stop()
                self.answer(200, matches.status())
            else:
                self.answer(404, {"error": "Not found."})

        def log_message(self, *_):
            pass

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows, reuse would let two helpers share the port


def settings(root: Path) -> dict:
    path = root / ".env"
    text = path.read_text("utf-8-sig") if path.exists() else ""
    env = dict(line.strip().split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("#"))
    if not env.get("HELPER_TOKEN"):
        env["HELPER_TOKEN"] = secrets.token_hex(24)
        path.write_text(f"{text}HELPER_TOKEN={env['HELPER_TOKEN']}\n", "utf-8")
    return env


def serve_page(env: dict) -> None:
    import server

    host = env.get("HELPER_BIND") or "127.0.0.1"
    host = "127.0.0.1" if host == "0.0.0.0" else host

    server.HELPER, server.TOKEN = f"http://{host}:{PORT}", env["HELPER_TOKEN"]
    try:
        page = Server(("127.0.0.1", PAGE_PORT), server.Handler)
    except OSError:
        return  # the container is showing it already
    threading.Thread(target=page.serve_forever, daemon=True).start()


if __name__ == "__main__":
    env = settings(ROOT)
    try:
        # Only this PC (Docker Desktop included) unless HELPER_BIND says otherwise.
        matches = Matches(ROOT)
        helper = Server((env.get("HELPER_BIND") or "127.0.0.1", PORT), handler(matches, env["HELPER_TOKEN"]))
    except OSError:
        helper = None  # already running
    if helper and "--no-page" not in sys.argv:
        serve_page(env)
    if "--open" in sys.argv:
        webbrowser.open(f"http://localhost:{PAGE_PORT}")
    if helper:
        if env.get("AUTO_UPDATE") != "0":
            from update import keep_up_to_date

            threading.Thread(target=keep_up_to_date, args=(ROOT, matches.claim), daemon=True).start()
        helper.serve_forever()
