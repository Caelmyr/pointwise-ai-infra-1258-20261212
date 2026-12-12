"""Bounded HTTP JSON transport for a local annotation station."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

from tiletrace.wire import Absent, Conflict, canonical

MAX_BODY = 4 * 1024**2


def route(bench, method, path, body):
    if method == "GET" and path == "/healthz":
        return 200, {"service": "tiletrace", "status": "ready"}
    if method == "GET" and path == "/routes":
        return 200, {"post": ["/v1/" + command for command in bench.commands()]}
    if method != "POST" or not path.startswith("/v1/"):
        return 404, {"error": "route not found"}
    try:
        return 200, bench.execute(path[4:], body)
    except Conflict as error:
        return 409, {"error": str(error)}
    except Absent as error:
        return 404, {"error": str(error)}
    except ValueError as error:
        return 400, {"error": str(error)}


def handle(bench):
    class Handler(BaseHTTPRequestHandler):
        def dispatch(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 <= size <= MAX_BODY:
                    self.reply(413, {"error": "request body exceeds the accepted size"})
                    return
                raw = self.rfile.read(size)
                value = json.loads(raw.decode("utf-8")) if raw else {}
                status, answer = route(bench, self.command, self.path, value)
            except (ValueError, UnicodeError) as error:
                status, answer = 400, {"error": str(error)}
            self.reply(status, answer)

        def reply(self, status, answer):
            payload = canonical(answer).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = dispatch
        do_POST = dispatch

    return Handler


def serve(bench, host, port):
    with ThreadingHTTPServer((host, port), handle(bench)) as server:
        server.serve_forever()
