"""Talk through the robot: phone mic -> Robot HAT speaker.

The phone sends 16 kHz mono 16-bit PCM in small chunks while the talk button
is held. One phone talks at a time; the others see who is talking. Audio is
played by piping it into ``aplay`` (the HAT's I2S amp is the default ALSA
device after SunFounder's i2samp.sh), with the speaker amp switched on by
robot_hat while someone talks.
"""

import subprocess
import threading
import time

RATE = 16000
IDLE_STOP = 1.5     # s without audio from the talker -> hang up (phone locked, Wi-Fi gone)


class Busy(Exception):
    """Someone else is talking."""


def _amp(on, log):
    try:
        from robot_hat import device
        (device.enable_speaker if on else device.disable_speaker)()
        return
    except Exception:
        pass
    try:
        from robot_hat import utils
        (utils.enable_speaker if on else utils.disable_speaker)()
    except Exception as e:
        log(f"talk: could not switch the speaker amp {'on' if on else 'off'} ({e})")


class AplayOut:
    """Raw PCM into aplay on the Pi."""

    def __init__(self, log=print):
        self.log = log
        self.proc = None

    def open(self):
        _amp(True, self.log)
        self.proc = subprocess.Popen(
            ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(RATE), "-c", "1", "-B", "150000"],
            stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def write(self, pcm):
        try:
            self.proc.stdin.write(pcm)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, AttributeError) as e:
            raise IOError(f"speaker output failed: {e}") from e

    def close(self):
        p, self.proc = self.proc, None
        if p:
            try:
                p.stdin.close()
                p.wait(timeout=2)       # let the last bit play
            except Exception:
                p.kill()
        _amp(False, self.log)


class FakeOut:
    """Dry run: just counts what would have been played."""

    def __init__(self, log=print):
        self.bytes = 0
        self.opened = 0

    def open(self):
        self.opened += 1

    def write(self, pcm):
        self.bytes += len(pcm)

    def close(self):
        pass


class Talk:
    def __init__(self, out, log=print):
        self.out = out
        self.log = log
        self.lock = threading.Lock()
        self.who = None             # (client id, name) of the phone talking
        self.last = 0.0
        threading.Thread(target=self._watchdog, name="talk", daemon=True).start()

    def talking(self):
        with self.lock:
            return self.who[1] if self.who else None

    def start(self, cid, name):
        with self.lock:
            if self.who and self.who[0] != cid:
                raise Busy(self.who[1])
            if not self.who:
                self.out.open()
                self.log(f"talk: {name} is talking")
            self.who = (cid, name)
            self.last = time.monotonic()

    def feed(self, cid, pcm):
        with self.lock:
            if not self.who or self.who[0] != cid:
                raise Busy(self.who[1] if self.who else "nobody")
            if len(pcm) % 2:
                pcm = pcm[:-1]
            self.out.write(pcm)
            self.last = time.monotonic()

    def stop(self, cid=None):
        """Stop talking. cid None (Stop button, shutdown) hangs up whoever it is."""
        with self.lock:
            if not self.who or (cid is not None and self.who[0] != cid):
                return
            self.who = None
        self.out.close()

    def _watchdog(self):
        while True:
            time.sleep(0.25)
            with self.lock:
                stale = self.who and time.monotonic() - self.last > IDLE_STOP
            if stale:
                self.stop()
