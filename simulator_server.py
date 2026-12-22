"""Local HTTP preview for the independent library simulator."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from urllib.parse import urlsplit

from daily_simulator import END, DailySeatSimulator
from seat_simulator import SimulatorError

WEB = Path(__file__).resolve().parent / "simulator_web"
STATIC = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}
DEFAULT_PORT = 8877
SPEEDS = (1, 4, 12)


class Playback:
    def __init__(self, seed, scenario="random", library=DailySeatSimulator):
        self.world = library(seed, scenario)
        self.playing = False
        self.speed = 1
        self.next_tick = 0
        self.lock = Lock()
        self.stop = Event()
        self.thread = Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while not self.stop.wait(.05):
            with self.lock:
                now = monotonic()
                if self.playing and now >= self.next_tick:
                    self.playing = self.world.advance()
                    self.next_tick = now + 1 / self.speed

    def _state(self, snapshot=None):
        return {
            "playing": self.playing,
            "speed": self.speed,
            "snapshot": self.world.snapshot() if snapshot is None else snapshot,
        }

    def state(self):
        with self.lock:
            return self._state()

    def act(self, action, body):
        with self.lock:
            if action == "playback":
                speed, playing = body.get("speed"), body.get("playing")
                if type(speed) is not int or speed not in SPEEDS or type(playing) is not bool:
                    raise SimulatorError("invalid_playback", "播放参数无效。")
                self.speed = speed
                self.playing = playing and self.world.minute < END
                self.next_tick = monotonic() + 1 / speed
            elif action == "seek":
                snapshot = self.world.seek(body.get("minute"))
                self.playing = False
                return self._state(snapshot)
            elif action == "step":
                self.playing = False
                self.world.advance()
            elif action == "reset":
                self.playing = False
                return self._state(self.world.reset())
            elif action == "gate" and hasattr(self.world, "gate"):
                result = self.world.gate(body.get("student"), body.get("scanned"), body.get("direction"),
                                       body.get("method"), body.get("token"), body.get("companions"))
                if body.get("direction") == "exit" and hasattr(self, "learning"):
                    profile = self.learning.profile(body["student"])
                    with profile.lock:
                        if profile.active():
                            result["summary"] = profile.finish()
                        profile.offer = None
                return result
            elif action == "assign" and hasattr(self.world, "map_assign"):
                result = self.world.map_assign(body)
                return {**self._state(), "assignment": result["assignment"]}
            elif action == "assign":
                result = self.world.assign(
                    count=body.get("count", 1), floor=body.get("floor"),
                    zone=body.get("zone"), seat_id=body.get("seat_id"),
                )
                return {**self._state(result["snapshot"]), "assignment": result["assignment"]}
            elif action in ("check_in", "release"):
                return self._state(self.world.update_assignment(body.get("assignment_id"), action))
            else:
                raise SimulatorError("unknown_action", "此操作不存在。", 404)
            return self._state()

    def close(self):
        self.stop.set()
        self.thread.join()


class SimulatorHandler(BaseHTTPRequestHandler):
    @property
    def playback(self):
        return self.server.playback

    def _is_local(self):
        return self.headers.get("Host") in {
            f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"
        }

    def _reply(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload, status=200):
        self._reply(json.dumps(payload, ensure_ascii=False).encode(), "application/json", status)

    def do_GET(self):
        if not self._is_local():
            self.send_error(403)
            return
        path = urlsplit(self.path).path
        if path == "/api/state":
            self._json(self.playback.state())
        elif path in STATIC:
            filename, content_type = STATIC[path]
            self._reply((WEB / filename).read_bytes(), content_type)
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._is_local():
            self.send_error(403)
            return
        if not self.path.startswith("/api/"):
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            self._json({"error": "invalid_request", "message": "请求格式无效。"}, 400)
            return
        try:
            self._json(self.playback.act(urlsplit(self.path).path.removeprefix("/api/"), body))
        except SimulatorError as error:
            self._json({"error": error.code, "message": str(error)}, error.status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--seed", type=int, default=20261101)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), SimulatorHandler) as server:
        server.playback = Playback(args.seed)
        print(f"图书馆人流模拟器  http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.playback.close()


if __name__ == "__main__":
    main()
