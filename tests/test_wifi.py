"""Wi-Fi fallback tests with a fake radio and clock. No hardware: python3 -m unittest"""

import os
import socket
import subprocess
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "setup"))
import spidey_wifi as W  # noqa: E402

HOME = ("uuid-home", "mcelroyt")


class FakeRadio:
    """What the air looks like, and what the radio was told to do."""

    def __init__(self, mode=None, seen=(), joinable=True):
        self._mode, self.seen, self.joinable = mode, set(seen), joinable
        self.on = 0             # phones on the hotspot
        self.ap_works = True
        self.calls = []

    def mode(self):
        return self._mode

    def phones(self):
        return self.on

    def known(self):
        return [HOME]

    def visible(self):
        return self.seen

    def join(self, uuid):
        self.calls.append("join")
        if self.joinable:
            self._mode = "home"
        return self.joinable, "wrong password"

    def hotspot_up(self):
        self.calls.append("up")
        if self.ap_works:
            self._mode = "hotspot"
        return self.ap_works, ""

    def hotspot_down(self):
        self.calls.append("down")
        self._mode = None


class KeeperTest(unittest.TestCase):
    def keeper(self, **kw):
        self.t, self.test_until = 1000.0, 0.0
        self.r = FakeRadio(**kw)
        self.k = W.Keeper(self.r, log=lambda m: None, now=lambda: self.t,
                          sleep=lambda s: None, test_ends=lambda: self.test_until)

    def run_for(self, seconds):
        for _ in range(int(seconds / W.POLL)):
            self.k.tick()
            self.t += W.POLL

    def test_away_starts_hotspot_after_grace(self):
        self.keeper(seen=["neighbour"])
        self.run_for(W.GRACE)
        self.assertEqual(self.r.calls, [])
        self.run_for(10)
        self.assertEqual((self.r.calls, self.r.mode()), (["up"], "hotspot"))

    def test_home_wifi_is_left_alone(self):
        self.keeper(mode="home")
        self.run_for(3600)
        self.assertEqual(self.r.calls, [])

    def test_short_dropout_is_ignored(self):
        self.keeper(mode="home")
        self.run_for(30)
        self.r._mode = None
        self.run_for(W.GRACE - 10)
        self.r._mode = "home"
        self.run_for(W.GRACE * 2)
        self.assertEqual(self.r.calls, [])

    def test_known_wifi_in_range_beats_hotspot(self):
        self.keeper(seen=["mcelroyt"])
        self.run_for(W.GRACE + 10)
        self.assertEqual((self.r.calls, self.r.mode()), (["join"], "home"))

    def test_wrong_password_still_gets_a_hotspot(self):
        self.keeper(seen=["mcelroyt"], joinable=False)
        self.run_for(W.GRACE + 10)
        self.assertEqual((self.r.calls, self.r.mode()), (["join", "up"], "hotspot"))

    def test_hotspot_with_a_phone_on_it_never_drops(self):
        self.keeper(mode="hotspot", seen=["mcelroyt"])
        self.r.on = 1
        self.run_for(W.LOOK_EVERY * 5)
        self.assertEqual(self.r.calls, [])

    def test_unknown_phone_count_never_drops(self):
        self.keeper(mode="hotspot", seen=["mcelroyt"])
        self.r.on = None
        self.run_for(W.LOOK_EVERY * 5)
        self.assertEqual(self.r.calls, [])

    def test_unused_hotspot_goes_home(self):
        self.keeper(mode="hotspot", seen=["mcelroyt"])
        self.run_for(W.LOOK_EVERY + 10)
        self.assertEqual((self.r.calls, self.r.mode()), (["down", "join"], "home"))

    def test_unused_hotspot_comes_back_when_not_home(self):
        self.keeper(mode="hotspot")
        self.run_for(W.LOOK_EVERY + 10)
        self.assertEqual((self.r.calls, self.r.mode()), (["down", "up"], "hotspot"))

    def test_failed_hotspot_is_retried(self):
        self.keeper()
        self.r.ap_works = False
        self.run_for(W.GRACE * 3 + 30)
        self.assertGreaterEqual(self.r.calls.count("up"), 2)

    def test_test_mode_goes_out_and_back(self):
        self.keeper(mode="home", seen=["mcelroyt"])
        self.test_until = self.t + 600
        self.r.on = 1
        self.run_for(590)
        self.assertEqual((self.r.calls, self.r.mode()), (["up"], "hotspot"))
        self.run_for(30)
        self.assertEqual((self.r.calls, self.r.mode()), (["up", "down", "join"], "home"))


class RadioTest(unittest.TestCase):
    def radio(self, out, ok=True):
        return W.Radio("wlan0", run=lambda *a, **k: (ok, out))

    def test_mode(self):
        show = "GENERAL.STATE:{}\nGENERAL.CON-UUID:{}"
        self.assertEqual(self.radio(show.format("100 (connected)", "x")).mode(), "home")
        self.assertEqual(self.radio(show.format("100 (connected)", W.AP_UUID)).mode(), "hotspot")
        self.assertIsNone(self.radio(show.format("50 (connecting)", "x")).mode())
        self.assertIsNone(self.radio("NetworkManager is not running", ok=False).mode())

    def test_phones(self):
        dump = "Station aa:bb (on wlan0)\n\tinactive time: 1 ms\nStation cc:dd (on wlan0)"
        self.assertEqual(self.radio(dump).phones(), 2)
        self.assertEqual(self.radio("").phones(), 0)
        self.assertIsNone(self.radio("iw not found", ok=False).phones())


class Files(unittest.TestCase):
    def test_same_hotspot_id_in_both_files(self):
        with open(os.path.join(ROOT, "setup", "spidey-wifi.sh")) as f:
            self.assertIn("AP_UUID=" + W.AP_UUID, f.read())

    def test_second_server_refuses_before_touching_the_robot(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            r = subprocess.run(
                [sys.executable, os.path.join(ROOT, "remote", "server.py"), "--dry-run",
                 "--host", "127.0.0.1", "--port", str(s.getsockname()[1])],
                capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 3)
        self.assertIn("already running", r.stdout)


if __name__ == "__main__":
    unittest.main()
