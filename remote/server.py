#!/usr/bin/env python3
"""Phone remote for the PiCrawler.

On the Pi:      sudo python3 remote/server.py
Then on a phone on the same Wi-Fi, open  http://picrawler.local:8080
Without a robot: python3 remote/server.py --dry-run

Standard library only, plus SunFounder's picrawler / vilib (and the opencv
that vilib already brings) on the real robot.
"""

import argparse
import json
import os
import signal
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from controller import ACTIONS, Controller, FakeCrawler  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "static", "index.html")
CLIENT_TTL = 5.0   # s since a phone's last poll before it stops counting as connected


class Remote:
    """Everything the HTTP handlers need."""

    def __init__(self, controller, camera=None, battery=None, camera_note=None):
        self.ctl = controller
        self.camera = camera
        self.battery = battery
        self.camera_note = camera_note
        self.clients = {}           # client id -> (name, last seen)
        self.lock = threading.Lock()

    def seen(self, cid, name):
        if not cid:
            return
        with self.lock:
            self.clients[str(cid)[:40]] = (str(name or "Phone")[:24], time.monotonic())

    def state(self):
        now = time.monotonic()
        with self.lock:
            self.clients = {k: v for k, v in self.clients.items() if now - v[1] < CLIENT_TTL}
            names = sorted(v[0] for v in self.clients.values())
        s = self.ctl.state()
        s["phones"] = names
        s["camera"] = self.camera is not None
        s["camera_note"] = self.camera_note
        s["viewers"] = self.camera.viewers if self.camera else 0
        s["swap_rb"] = bool(self.camera and self.camera.swap_rb)
        try:
            s["battery"] = round(self.battery(), 2) if self.battery else None
        except Exception:
            s["battery"] = None
        s["actions"] = [[k, v[0]] for k, v in ACTIONS.items()]
        return s


class Handler(BaseHTTPRequestHandler):
    remote: Remote = None
    server_version = "SpideyRemote/1"

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            with open(INDEX, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/state":
            self._json(self.remote.state())
        elif path == "/stream.mjpg":
            self._stream()
        else:
            self._json({"error": "not found"}, 404)

    def _stream(self):
        cam = self.remote.camera
        if not cam:
            return self._json({"error": "no camera"}, 503)
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            for jpeg in cam.frames():
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                 + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass

    def do_POST(self):
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 4096)
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return self._json({"error": "bad json"}, 400)
        r, ctl = self.remote, self.remote.ctl
        name = str(data.get("name") or "Phone")[:24]
        r.seen(data.get("id"), name)
        path = self.path.split("?")[0]
        try:
            if path == "/api/stop":
                ctl.stop(by=name)
            elif path == "/api/drive":
                ctl.set_drive(data.get("x", 0), data.get("y", 0), data.get("r", 0),
                              by=name, press=bool(data.get("press")))
            elif path == "/api/mode":
                ctl.set_mode(str(data.get("mode")), by=name)
            elif path == "/api/action":
                ctl.action(str(data.get("action")), by=name)
            elif path == "/api/speed":
                ctl.set_speed(data.get("speed", 70), by=name)
            elif path == "/api/camera":
                if r.camera and "swap_rb" in data:
                    r.camera.swap_rb = bool(data["swap_rb"])
            elif path == "/api/hello":
                pass
            else:
                return self._json({"error": "not found"}, 404)
        except (KeyError, TypeError, ValueError) as e:
            return self._json({"error": f"bad request: {e}"}, 400)
        self._json(r.state())


def make_robot(dry_run, log):
    if dry_run:
        return FakeCrawler(), True
    try:
        from picrawler import Picrawler
    except ImportError as e:
        log(f"picrawler library not found ({e}), running in dry-run mode")
        return FakeCrawler(), True
    return Picrawler(), False


def make_battery(dry_run):
    if dry_run:
        return lambda: 7.6
    try:
        from robot_hat.utils import get_battery_voltage
        return get_battery_voltage
    except Exception:
        return None


def make_camera(dry_run, enabled, log, swap_rb=True, ev=0.5):
    if not enabled:
        return None, "camera off (--no-camera)"
    from camera import Camera, test_pattern_source, vilib_source
    try:
        src = test_pattern_source() if dry_run else vilib_source(ev=ev, log=log)
        return Camera(src, swap_rb=swap_rb and not dry_run, log=log), None
    except Exception as e:
        log(f"camera unavailable: {e}")
        return None, f"camera unavailable: {e}"


def lan_addresses():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return [ip]
    except OSError:
        return []


def main(argv=None):
    ap = argparse.ArgumentParser(description="Phone remote for the PiCrawler")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--dry-run", action="store_true", help="no servos, fake camera")
    ap.add_argument("--no-camera", action="store_true")
    ap.add_argument("--no-sit", action="store_true", help="don't sit down when the server stops")
    ap.add_argument("--no-swap-rb", action="store_true",
                    help="don't swap red and blue in the camera feed (use if faces look blue)")
    ap.add_argument("--ev", type=float, default=0.5, help="camera brightness in stops (-2..2)")
    a = ap.parse_args(argv)
    log = lambda m: print(m, flush=True)  # noqa: E731

    crawler, dry = make_robot(a.dry_run, log)
    ctl = Controller(crawler, dry_run=dry, log=log).start()
    cam, note = make_camera(dry, not a.no_camera, log, swap_rb=not a.no_swap_rb, ev=a.ev)
    Handler.remote = Remote(ctl, cam, make_battery(dry), note)

    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    host = socket.gethostname()
    log(f"Spidey remote{' (DRY RUN, no servos)' if dry else ''} is up. On your phone open:")
    log(f"  http://{host}.local:{a.port}")
    for ip in lan_addresses():
        log(f"  http://{ip}:{a.port}")
    log("Ctrl+C to quit (the robot sits down first).")

    def bye(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, bye)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        log("stopping...")
        srv.server_close()
        if cam:
            cam.running = False
        ctl.shutdown(sit=not a.no_sit)


if __name__ == "__main__":
    main()
