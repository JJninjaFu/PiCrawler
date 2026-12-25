#!/usr/bin/env python3
"""Phone remote for the PiCrawler.

On the Pi:      sudo python3 remote/server.py
Then on a phone on the same Wi-Fi, open  http://picrawler.local:8080
Without a robot: python3 remote/server.py --dry-run

Standard library only, plus SunFounder's picrawler / vilib (and the opencv
that vilib already brings) on the real robot.
"""

import argparse
import errno
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from controller import ACTIONS, DANCES, MAIN, Controller, FakeCrawler  # noqa: E402
from talk import SPEAKER_SETUP, AplayOut, Busy, FakeOut, Talk, find_speaker, list_cards  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "static", "index.html")
CLIENT_TTL = 5.0   # s since a phone's last poll before it stops counting as connected


class Remote:
    """Everything the HTTP handlers need."""

    def __init__(self, controller, camera=None, battery=None, camera_note=None,
                 talk=None, https_port=None):
        self.ctl = controller
        self.talk = talk
        self.https_port = https_port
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
        s["camera_on"] = bool(self.camera and self.camera.on)
        s["talking"] = self.talk.talking() if self.talk else None
        s["can_talk"] = self.talk is not None
        s["talk_note"] = getattr(self.talk, "note", None)
        s["https_port"] = self.https_port
        try:
            s["battery"] = round(self.battery(), 2) if self.battery else None
        except Exception:
            s["battery"] = None
        s["actions"] = [[k, ACTIONS[k][0]] for k in MAIN]
        s["dances"] = [[k, ACTIONS[k][0]] for k in DANCES]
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

    def _talk(self, path):
        """Mic audio: raw 16 kHz mono S16LE in the body, phone id/name in headers."""
        t = self.remote.talk
        cid = self.headers.get("X-Id", "")[:40]
        name = self.headers.get("X-Name", "Phone")[:24]
        n = int(self.headers.get("Content-Length") or 0)
        if n > 65536:
            return self._json({"error": "chunk too big"}, 413)
        body = self.rfile.read(n) if n else b""
        if not t:
            return self._json({"error": "no speaker"}, 503)
        if not cid:
            return self._json({"error": "missing id"}, 400)
        try:
            if path == "/api/talk/start":
                t.start(cid, name)
            elif path == "/api/talk/stop":
                t.stop(cid)
            else:
                t.feed(cid, body)
        except Busy as e:
            return self._json({"error": "busy", "talking": str(e)}, 409)
        except IOError as e:
            t.stop()
            return self._json({"error": str(e)}, 500)
        self._json({"ok": True, "talking": t.talking()})

    def do_POST(self):
        if self.path.startswith("/api/talk"):
            return self._talk(self.path.split("?")[0])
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
                if r.camera and "on" in data:
                    r.camera.set_on(data["on"])
            elif path == "/api/rest":
                ctl.set_rest(bool(data.get("on")), by=name)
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
    try:   # robot_hat 2.5+ moved it to device (the utils one warns on every call)
        from robot_hat.device import get_battery_voltage
        return get_battery_voltage
    except Exception:
        pass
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


def make_talk(dry_run, enabled, log):
    if not enabled:
        return None
    if dry_run:
        return Talk(FakeOut(), log=log)
    if subprocess.run(["which", "aplay"], capture_output=True).returncode:
        log("talk: aplay not found, the talk button is off")
        return None
    dev = find_speaker(list_cards())
    if dev:
        log(f"talk: speaker is {dev}")
    else:
        log("")
        log("!" * 72)
        log("WARNING: " + SPEAKER_SETUP + ".")
        log("The talk button will run but nobody will hear it.")
        log("!" * 72)
        log("")
    return Talk(AplayOut(dev, log=log), log=log, note=None if dev else SPEAKER_SETUP)


def https_context(log):
    """Self-signed certificate for the https port (phones only allow the mic on
    https). Made once with openssl and kept in ~/.config/spidey-remote/."""
    d = os.path.expanduser("~/.config/spidey-remote")
    cert, key = os.path.join(d, "cert.pem"), os.path.join(d, "key.pem")
    if not (os.path.exists(cert) and os.path.exists(key)):
        os.makedirs(d, exist_ok=True)
        host = socket.gethostname()
        alt = [f"DNS:{host}.local", f"DNS:{host}", "DNS:localhost", "IP:127.0.0.1"]
        alt += [f"IP:{ip}" for ip in lan_addresses()]
        r = subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650",
             "-keyout", key, "-out", cert, "-subj", f"/CN={host}.local",
             "-addext", "subjectAltName=" + ",".join(alt)],
            capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"openssl failed: {r.stderr.strip()[:200]}")
        os.chmod(key, 0o600)
        log(f"made a self-signed certificate in {d}")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    return ctx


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
    ap.add_argument("--https-port", type=int, default=8443,
                    help="secure port for the talk button (0 = off)")
    ap.add_argument("--no-talk", action="store_true", help="no talk button")
    a = ap.parse_args(argv)
    log = lambda m: print(m, flush=True)  # noqa: E731

    # Take the port before touching the servos: two servers must never both drive
    # the robot, and the one started at power-on may already be running.
    try:
        srv = ThreadingHTTPServer((a.host, a.port), Handler)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        log(f"Port {a.port} is in use, so the remote is probably already running. Just open it on your phone.")
        log("To stop the one that starts by itself:  sudo systemctl stop spidey-remote")
        return 3
    srv.daemon_threads = True
    crawler, dry = make_robot(a.dry_run, log)
    ctl = Controller(crawler, dry_run=dry, log=log).start()
    cam, note = make_camera(dry, not a.no_camera, log, swap_rb=not a.no_swap_rb, ev=a.ev)
    talk = make_talk(dry, not a.no_talk, log)

    secure = None
    if a.https_port:
        try:
            secure = ThreadingHTTPServer((a.host, a.https_port), Handler)
            secure.daemon_threads = True
            secure.socket = https_context(log).wrap_socket(secure.socket, server_side=True)
            threading.Thread(target=secure.serve_forever, name="https", daemon=True).start()
        except Exception as e:
            log(f"https port off ({e}); the talk button needs it")
            secure = None
    Handler.remote = Remote(ctl, cam, make_battery(dry), note, talk=talk,
                            https_port=a.https_port if secure else None)
    host = socket.gethostname()
    log(f"Spidey remote{' (DRY RUN, no servos)' if dry else ''} is up. On your phone open:")
    log(f"  http://{host}.local:{a.port}")
    for ip in lan_addresses():
        log(f"  http://{ip}:{a.port}")
    if secure:
        log(f"For the talk button use the secure address (accept the warning once):")
        log(f"  https://{host}.local:{a.https_port}")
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
        if secure:
            secure.shutdown()
            secure.server_close()
        if talk:
            talk.stop()
        if cam:
            cam.running = False
        ctl.shutdown(sit=not a.no_sit)


if __name__ == "__main__":
    sys.exit(main())
