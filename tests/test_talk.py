"""Talk button tests (phone mic -> speaker). No hardware: python3 -m unittest"""

import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "remote"))
import controller as C  # noqa: E402
import server as S      # noqa: E402
import talk as T        # noqa: E402


class TalkTest(unittest.TestCase):
    def setUp(self):
        self.out = T.FakeOut()
        self.t = T.Talk(self.out, log=lambda m: None)

    def test_one_talker_at_a_time(self):
        self.t.start("a", "JJ")
        self.t.feed("a", b"\x00\x01" * 100)
        self.assertEqual(self.t.talking(), "JJ")
        with self.assertRaises(T.Busy) as e:
            self.t.start("b", "Michael")
        self.assertEqual(str(e.exception), "JJ")
        with self.assertRaises(T.Busy):
            self.t.feed("b", b"\x00\x00")
        self.t.stop("b")                  # someone else can't hang JJ up
        self.assertEqual(self.t.talking(), "JJ")
        self.t.stop("a")
        self.assertIsNone(self.t.talking())
        self.t.start("b", "Michael")
        self.assertEqual(self.out.bytes, 200)
        self.assertEqual(self.out.opened, 2)

    def test_hangs_up_when_audio_stops_coming(self):
        self.t.start("a", "JJ")
        time.sleep(T.IDLE_STOP + 0.5)
        self.assertIsNone(self.t.talking())

    def test_odd_byte_dropped(self):
        self.t.start("a", "JJ")
        self.t.feed("a", b"\x01\x02\x03")
        self.assertEqual(self.out.bytes, 2)


class FindSpeakerTest(unittest.TestCase):
    HDMI = """**** List of PLAYBACK Hardware Devices ****
card 0: vc4hdmi0 [vc4-hdmi-0], device 0: MAI PCM i2s-hifi-0 [MAI PCM i2s-hifi-0]
  Subdevices: 1/1
  Subdevice #0: subdevice #0
card 1: vc4hdmi1 [vc4-hdmi-1], device 0: MAI PCM i2s-hifi-0 [MAI PCM i2s-hifi-0]
  Subdevices: 1/1
"""

    def test_only_hdmi_is_no_speaker(self):
        self.assertIsNone(T.find_speaker(self.HDMI))
        self.assertIsNone(T.find_speaker(""))

    def test_finds_the_hat(self):
        hat = self.HDMI + ("card 2: sndrpihifiberry [snd_rpi_hifiberry_dac], device 0: "
                           "HifiBerry DAC HiFi pcm5102a-hifi-0 [HifiBerry DAC HiFi pcm5102a-hifi-0]\n")
        self.assertEqual(T.find_speaker(hat), "plughw:CARD=sndrpihifiberry,DEV=0")
        usb = self.HDMI + "card 3: Device [USB Audio Device], device 0: USB Audio [USB Audio]\n"
        self.assertEqual(T.find_speaker(usb), "plughw:CARD=Device,DEV=0")
        self.assertEqual(T.find_speaker(usb + hat), "plughw:CARD=sndrpihifiberry,DEV=0")


class TalkHttpTest(unittest.TestCase):
    def setUp(self):
        self.ctl = C.Controller(C.FakeCrawler(), dry_run=True, log=lambda m: None).start()
        self.out = T.FakeOut()
        S.Handler.remote = S.Remote(self.ctl, talk=T.Talk(self.out, log=lambda m: None), https_port=8443)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.ctl.shutdown(sit=False)

    def post(self, path, body, cid, name):
        req = urllib.request.Request(self.base + path, body, {"X-Id": cid, "X-Name": name})
        with urllib.request.urlopen(req, timeout=3) as r:
            return json.load(r)

    def test_talk_flow(self):
        self.post("/api/talk/start", b"", "a", "JJ")
        self.post("/api/talk", b"\x00\x10" * 800, "a", "JJ")
        s = json.load(urllib.request.urlopen(self.base + "/api/state", timeout=3))
        self.assertEqual(s["talking"], "JJ")
        self.assertTrue(s["can_talk"])
        self.assertEqual(s["https_port"], 8443)
        self.assertIsNone(s["talk_note"])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("/api/talk/start", b"", "b", "Michael")
        self.assertEqual(e.exception.code, 409)
        self.post("/api/talk/stop", b"", "a", "JJ")
        self.assertEqual(self.out.bytes, 1600)
        s = json.load(urllib.request.urlopen(self.base + "/api/state", timeout=3))
        self.assertIsNone(s["talking"])

    def test_chunk_size_cap(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("/api/talk", b"\x00" * 70000, "a", "JJ")
        self.assertEqual(e.exception.code, 413)


if __name__ == "__main__":
    unittest.main()
