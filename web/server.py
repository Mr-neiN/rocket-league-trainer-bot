"""Serves the web page and passes its requests on to the helper on the gaming PC."""
import base64
import hmac
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = Path(__file__).with_name("index.html").read_bytes()
HELPER = os.environ.get("HELPER_URL") or "http://host.docker.internal:8765"
TOKEN = os.environ.get("HELPER_TOKEN", "")
PASSWORD = os.environ.get("WEB_PASSWORD", "")
LOCAL = ("localhost", "127.0.0.1")
API = {"GET": ("/api/status", "/api/report", "/api/checks"), "POST": ("/api/start", "/api/stop")}


class Handler(BaseHTTPRequestHandler):
    def answer(self, code, body, kind="application/json", **headers):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        if not PASSWORD:
            # Without a password it is for this PC only, whatever name a website may use for it.
            if (self.headers.get("Host") or "").rsplit(":", 1)[0] in LOCAL:
                return True
            self.answer(403, b'{"error": "Set WEB_PASSWORD to use this from another device."}')
            return False
        sent = self.headers.get("Authorization", "").removeprefix("Basic ")
        try:
            password = base64.b64decode(sent).split(b":", 1)[1]
        except (ValueError, IndexError):
            password = b""
        if hmac.compare_digest(password, PASSWORD.encode()):
            return True
        self.answer(401, b"Password needed", "text/plain", WWW_Authenticate='Basic realm="Rival"')
        return False

    def pass_on(self, body=None):
        request = urllib.request.Request(HELPER + self.path.removeprefix("/api"), body, {"X-Token": TOKEN})
        try:
            with urllib.request.urlopen(request, timeout=10) as r:
                self.answer(r.status, r.read())
        except urllib.error.HTTPError as e:
            self.answer(e.code, e.read())
        except OSError:
            self.answer(502, b'{"error": "The gaming PC is not answering. Is it on, and was Rival started there?"}')

    def do_GET(self):
        if self.path == "/health":
            self.answer(200, b"{}")
        elif not self.allowed():
            pass
        elif self.path == "/":
            self.answer(200, PAGE, "text/html; charset=utf-8")
        elif self.path in API["GET"]:
            self.pass_on()
        else:
            self.answer(404, b"{}")

    def do_POST(self):
        # Read it before refusing, or the browser sees a broken connection.
        body = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10_000))
        if not self.allowed():
            return
        # Other websites cannot send this header, so they cannot start matches.
        if self.path not in API["POST"] or self.headers.get("X-Rival") != "1":
            return self.answer(403, b'{"error": "Not allowed."}')
        self.pass_on(body)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    if not TOKEN:
        sys.exit("HELPER_TOKEN is missing. Copy it from .env on the gaming PC.")
    if not PASSWORD and os.environ.get("WEB_BIND", "127.0.0.1") not in LOCAL:
        sys.exit("Set WEB_PASSWORD in .env before opening this page to other devices.")
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
