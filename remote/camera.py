"""Camera feed shared by every phone.

One thread encodes JPEGs (only while someone is watching) and every viewer
reads the newest one, so a second phone costs almost nothing extra.
"""

import threading
import time


class Camera:
    def __init__(self, source, fps=15, quality=70, swap_rb=False, log=print):
        self.source = source        # callable -> image array (BGR) or None
        self.swap_rb = swap_rb      # True if the source hands us RGB (blue faces, orange sky)
        self.fps = fps
        self.quality = quality
        self.log = log
        self.cond = threading.Condition()
        self.jpeg = None
        self.seq = 0
        self.viewers = 0
        self.on = True              # False = camera off for everyone (saves battery)
        self.running = True
        threading.Thread(target=self._loop, name="camera", daemon=True).start()

    def _loop(self):
        import cv2
        params = [int(cv2.IMWRITE_JPEG_QUALITY), self.quality]
        while self.running:
            t = time.monotonic()
            if self.viewers and self.on:
                try:
                    img = self.source()
                    if img is not None:
                        if self.swap_rb:
                            img = img[:, :, ::-1]
                        ok, buf = cv2.imencode(".jpg", img, params)
                        if ok:
                            with self.cond:
                                self.jpeg = buf.tobytes()
                                self.seq += 1
                                self.cond.notify_all()
                except Exception as e:
                    self.log(f"camera frame failed: {e}")
                    time.sleep(1)
            time.sleep(max(0.0, 1 / self.fps - (time.monotonic() - t)))

    def set_on(self, on):
        """Camera on/off for every phone. Off stops our encoder and, on the
        robot, the Pi camera itself (the source's ``pause``), which is where
        most of the camera's CPU and battery go."""
        on = bool(on)
        if on == self.on:
            return
        self.on = on
        pause = getattr(self.source, "pause", None)
        if pause:
            try:
                pause(not on)
            except Exception as e:
                self.log(f"camera: could not turn {'on' if on else 'off'} ({e})")

    def frames(self):
        """Generator of JPEG bytes for one viewer."""
        with self.cond:
            self.viewers += 1
        try:
            seen = 0          # seq 0 = no frame yet
            while self.running:
                with self.cond:
                    self.cond.wait_for(lambda: self.seq != seen or not self.running, timeout=2)
                    if self.seq == seen:
                        continue
                    seen, jpeg = self.seq, self.jpeg
                yield jpeg
        finally:
            with self.cond:
                self.viewers -= 1


def tune_exposure(Vilib, ev=0.5, log=print):
    """vilib asks for 60 fps, which caps exposure at 1/60 s and makes indoor
    video dark. Let auto exposure go down to 10 fps when it needs light, keep
    auto white balance on, and brighten a little (ev, in stops)."""
    try:
        Vilib.set_controls({
            "AeEnable": True,
            "AwbEnable": True,
            "FrameDurationLimits": (33333, 100000),
            "ExposureValue": float(ev),
        })
        log(f"camera: auto exposure up to 1/10 s, EV {ev:+.1f}")
    except Exception as e:
        log(f"camera: could not set exposure controls ({e})")


def vilib_source(size=(640, 480), ev=0.5, log=print):
    """Start the Pi camera through SunFounder's vilib and return a frame getter.
    The getter's ``pause(True)`` closes the camera and ``pause(False)`` starts
    it again (the camera off / on button)."""
    from vilib import Vilib

    def start():
        # camera_start() waits forever if the camera is missing (its thread exits),
        # so start it on the side and give up after a while.
        threading.Thread(target=Vilib.camera_start, kwargs={"size": size}, daemon=True).start()
        t = time.monotonic()
        while not Vilib.camera_run:
            if time.monotonic() - t > 15:
                raise RuntimeError("camera did not start (check the ribbon cable, try rpicam-hello)")
            time.sleep(0.1)
        tune_exposure(Vilib, ev, log)

    start()
    log("camera: vilib started")

    def get():
        img = Vilib.img
        return img if hasattr(img, "shape") else None

    def pause(off):
        if off:
            Vilib.camera_close()
            log("camera: off")
        else:
            threading.Thread(target=start, daemon=True).start()
            log("camera: on")
    get.pause = pause
    return get


def test_pattern_source(size=(640, 480)):
    """Moving test card for dry runs (needs numpy + opencv)."""
    import cv2
    import numpy as np
    w, h = size
    t0 = time.monotonic()

    def get():
        t = time.monotonic() - t0
        img = np.zeros((h, w, 3), np.uint8)
        img[:] = (40, 36, 32)
        for i in range(0, w, 40):
            cv2.line(img, (i, 0), (i, h), (60, 56, 50), 1)
        x = int((w - 80) * (0.5 + 0.5 * np.sin(t)))
        cv2.rectangle(img, (x, h // 2 - 40), (x + 80, h // 2 + 40), (0, 184, 245), -1)
        cv2.putText(img, f"DRY RUN  {time.strftime('%H:%M:%S')}", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2, cv2.LINE_AA)
        return img
    return get
