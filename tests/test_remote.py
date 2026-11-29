"""Phone remote tests. No hardware, no camera: python3 -m unittest"""

import json
import os
import sys
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "remote"))
import controller as C  # noqa: E402
import server as S      # noqa: E402
import camera as CAM    # noqa: E402


class RecordingCrawler(C.FakeCrawler):
    """Fake robot that remembers which move each step belonged to."""

    def __init__(self):
        super().__init__()
        self.moves = []
        outer = self

        class Moves(C.FakeCrawler._Moves):
            def __getitem__(self, name):
                outer.moves.append(name)
                return super().__getitem__(name)
        self.move_list = Moves()


def wait_for(cond, timeout=3.0):
    t = time.monotonic()
    while time.monotonic() - t < timeout:
        if cond():
            return True
        time.sleep(0.02)
    return False


class GaitPick(unittest.TestCase):
    def test_directions(self):
        self.assertEqual(C.pick_gait(0, 1), "forward")
        self.assertEqual(C.pick_gait(0, -1), "backward")
        self.assertEqual(C.pick_gait(1, 0.2), "turn right")
        self.assertEqual(C.pick_gait(-0.9, 0.5), "turn left")
        self.assertIsNone(C.pick_gait(0.1, 0.1))


class ControllerTest(unittest.TestCase):
    """SunFounder (classic) moves."""

    def setUp(self):
        self.bot = RecordingCrawler()
        self.ctl = C.Controller(self.bot, dry_run=True, log=lambda m: None).start()
        self.ctl.set_mode("classic")
        self.ctl.set_speed(100)

    def tearDown(self):
        self.ctl.shutdown(sit=False)

    def test_walks_while_held_and_stops_when_updates_stop(self):
        for _ in range(6):                      # phone sends every 150 ms
            self.ctl.set_drive(0, 1, by="JJ")
            time.sleep(0.15)
        self.assertIn("forward", self.bot.moves)
        self.assertTrue(wait_for(lambda: self.ctl.state()["doing"] == "idle", 2.0),
                        "dead man timeout did not stop the walk")

    def test_stop_interrupts_a_long_action(self):
        self.ctl.set_speed(20)                  # slow steps, dance is 8 of them
        self.ctl.action("dance", by="JJ")
        self.assertTrue(wait_for(lambda: self.ctl.state()["doing"] == "dance"))
        steps = self.bot.steps
        t = time.monotonic()
        self.ctl.stop(by="Michael")
        self.assertTrue(wait_for(lambda: self.ctl.state()["doing"] == "idle", 1.0))
        self.assertLess(time.monotonic() - t, 0.5)
        self.assertLessEqual(self.bot.steps - steps, 1)
        self.assertEqual(self.ctl.state()["last_by"], "Michael")

    def test_newest_command_wins(self):
        self.ctl.set_drive(0, 1, by="JJ")
        self.ctl.action("wave", by="Michael")   # trick replaces the walk
        self.assertTrue(wait_for(lambda: "wave" in self.bot.moves))
        self.ctl.set_drive(1, 0, by="JJ", press=True)  # a fresh push cancels the trick
        self.assertTrue(wait_for(lambda: "turn right" in self.bot.moves))
        self.assertEqual(self.ctl.state()["last_by"], "JJ")

    def test_stop_holds_against_a_stick_that_is_still_held(self):
        self.ctl.set_drive(0, 1, by="JJ", press=True)
        self.assertTrue(wait_for(lambda: "forward" in self.bot.moves))
        self.ctl.stop(by="Michael")
        n = len(self.bot.moves)
        for _ in range(5):                      # JJ's phone keeps repeating
            self.ctl.set_drive(0, 1, by="JJ")
            time.sleep(0.15)
        self.assertEqual(len(self.bot.moves), n)
        self.assertEqual(self.ctl.state()["doing"], "idle")
        self.ctl.set_drive(0, 1, by="JJ", press=True)   # let go and push again
        self.assertTrue(wait_for(lambda: len(self.bot.moves) > n))

    def test_rotate_stick_turns_in_classic(self):
        self.assertEqual(C.pick_gait(0, 0.2, 0.9), "turn right")
        self.assertEqual(C.pick_gait(0, 0.9, -0.3), "forward")

    def test_bad_action_rejected(self):
        with self.assertRaises(KeyError):
            self.ctl.action("explode")


class SmoothGaitTest(unittest.TestCase):
    """Our strafe/rotate gait writing servos directly."""

    def setUp(self):
        self.bot = C.FakeCrawler()
        self.ctl = C.Controller(self.bot, dry_run=True, log=lambda m: None).start()
        self.ctl.set_speed(100)

    def tearDown(self):
        self.ctl.shutdown(sit=False)

    def hold(self, x, y, r, seconds):
        self.ctl.set_drive(x, y, r, by="JJ", press=True)
        t = time.monotonic()
        while time.monotonic() - t < seconds:
            self.ctl.set_drive(x, y, r, by="JJ")
            time.sleep(0.15)

    def test_defaults(self):
        self.assertEqual(C.Controller(C.FakeCrawler()).state()["mode"], "smooth")
        self.assertEqual(C.Controller(C.FakeCrawler()).speed, C.SPEED_DEFAULT)

    def test_rest_sits_relaxes_and_wakes(self):
        self.ctl.set_rest(True, by="JJ")
        self.assertTrue(wait_for(lambda: self.ctl.relaxed == 12, 5.0))
        st = self.ctl.state()
        self.assertTrue(st["rest"])
        self.assertTrue(wait_for(lambda: self.ctl.state()["doing"] == "resting", 2.0))
        self.assertTrue(all(s.pw == 0 for s in self.bot.servo_list))
        # a held stick from before doesn't wake it; a fresh push does
        self.ctl.set_drive(0, 1, 0, by="Michael")
        self.assertTrue(self.ctl.state()["rest"])
        self.hold(0, 1, 0, 0.5)
        self.assertFalse(self.ctl.state()["rest"])
        self.assertTrue(wait_for(lambda: self.ctl.state()["doing"] == "walking", 3.0))

    def test_rest_off_stands(self):
        self.ctl.set_rest(True)
        self.assertTrue(wait_for(lambda: self.ctl.relaxed == 12, 5.0))
        steps = self.bot.steps
        self.ctl.set_rest(False)
        self.assertTrue(wait_for(lambda: self.bot.steps > steps, 3.0))
        self.assertFalse(self.ctl.state()["rest"])

    def test_fast_mode_trots_then_settles(self):
        self.ctl.set_mode("fast", by="JJ")
        self.assertEqual(self.ctl.state()["mode"], "fast")
        self.hold(0, 0, 1, 3.0)
        self.assertEqual(self.ctl.state()["doing"], "walking")
        self.assertGreater(self.bot.writes, 30)
        self.assertTrue(wait_for(lambda: self.ctl.state()["doing"] == "idle", 5.0))
        self.assertAlmostEqual(C.cycle_for(100, "fast"), C.TROT_FAST)
        self.assertAlmostEqual(C.cycle_for(20, "fast"), C.TROT_SLOW)

    def test_strafe_writes_servos_then_settles(self):
        self.hold(1, 0.3, 0.5, 3.0)
        self.assertEqual(self.ctl.state()["doing"], "walking")
        # stood up from sitting with SunFounder do_step, then streams servo writes
        self.assertGreater(self.bot.steps, 0)
        self.assertGreater(self.bot.writes, 30)
        # released: feet step home within about one cycle, then idle
        self.assertTrue(wait_for(lambda: self.ctl.state()["doing"] == "idle", 5.0))
        for c in self.bot.current_coord:
            self.assertAlmostEqual(c[0], 60, delta=1.5)
            self.assertAlmostEqual(c[1], 45, delta=1.5)
            self.assertAlmostEqual(c[2], -50, delta=0.5)

    def test_servo_rate_limit(self):
        seen = []
        orig = self.bot.servo_write_all

        def rec(a):
            seen.append(list(a))
            orig(a)
        self.bot.servo_write_all = rec
        self.hold(0, 1, 1, 1.5)
        for a, b in zip(seen, seen[1:]):
            self.assertLessEqual(max(abs(p - q) for p, q in zip(a, b)), C.MAX_DPS * C.TICK + 1e-6)

    def test_stop_puts_feet_down(self):
        self.hold(0, 1, 0, 1.2)
        self.ctl.stop(by="Michael")
        self.assertTrue(wait_for(lambda: self.ctl.state()["doing"] == "idle", 1.0))
        for c in self.bot.current_coord:
            self.assertAlmostEqual(c[2], -50, delta=0.5)
        n = self.bot.writes
        self.ctl.set_drive(0, 1, 0, by="JJ")   # held stick after Stop is ignored
        time.sleep(0.3)
        self.assertEqual(self.bot.writes, n)

    def test_mode_switch(self):
        self.ctl.set_mode("classic")
        self.assertEqual(self.ctl.state()["mode"], "classic")
        with self.assertRaises(KeyError):
            self.ctl.set_mode("sideways")


class HttpTest(unittest.TestCase):
    def setUp(self):
        self.ctl = C.Controller(C.FakeCrawler(), dry_run=True, log=lambda m: None).start()
        S.Handler.remote = S.Remote(self.ctl, camera=None, battery=lambda: 7.4, camera_note="off")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.ctl.shutdown(sit=False)

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as r:
            return json.load(r)

    def test_page_and_state(self):
        with urllib.request.urlopen(self.base + "/", timeout=3) as r:
            self.assertIn(b"Spidey", r.read())
        s = json.load(urllib.request.urlopen(self.base + "/api/state", timeout=3))
        self.assertTrue(s["dry_run"])
        self.assertEqual(s["battery"], 7.4)
        self.assertFalse(s["camera"])
        self.assertEqual([k for k, _ in s["actions"]], ["stand"])
        self.assertEqual(s["dances"][0][0], "hula")
        self.assertEqual(len(s["dances"]) + 2, len(C.ACTIONS))   # all but stand and sit
        self.assertFalse(s["rest"])

    def test_rest_and_camera_switch(self):
        s = self.post("/api/rest", {"id": "a", "name": "JJ", "on": True})
        self.assertTrue(s["rest"])
        self.assertEqual(s["last_by"], "JJ")

        class Src:
            paused = []
            def __call__(self):
                return None
            def pause(self, off):
                self.paused.append(off)
        src = Src()
        cam = CAM.Camera(src, log=lambda m: None)
        S.Handler.remote.camera = cam
        try:
            s = self.post("/api/camera", {"on": False})
            self.assertFalse(s["camera_on"])
            s = self.post("/api/camera", {"on": True})
            self.assertTrue(s["camera_on"])
            self.assertEqual(src.paused, [True, False])
        finally:
            cam.running = False

    def test_two_phones(self):
        self.post("/api/hello", {"id": "a", "name": "JJ"})
        s = self.post("/api/action", {"id": "b", "name": "Michael", "action": "wave"})
        self.assertEqual(s["phones"], ["JJ", "Michael"])
        self.assertEqual(s["last_by"], "Michael")
        s = self.post("/api/stop", {"id": "a", "name": "JJ"})
        self.assertEqual(s["last_by"], "JJ")

    def test_bad_requests(self):
        for path, body in [("/api/action", {"action": "nope"}), ("/api/drive", {"x": "fast"})]:
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.post(path, body)
            self.assertEqual(e.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
