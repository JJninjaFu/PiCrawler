"""Robot side of the phone remote.

One worker thread owns the robot. Phones only change the shared intent
(drive direction, queued action, stop), so two phones never talk to the
servos at the same time. The newest command wins and Stop always wins.

Moves are played one leg step at a time (not with SunFounder's blocking
do_action), so Stop takes effect after the current step instead of after a
whole gait cycle.
"""

import threading
import time

# Buttons on the phone. name -> (label, SunFounder MoveList name)
ACTIONS = {
    "stand": ("Stand", "stand"),
    "sit": ("Sit", "sit"),
    "wave": ("Wave", "wave"),
    "dance": ("Dance", "dance"),
    "push_up": ("Push-up", "push up"),
    "look_left": ("Look left", "look left"),
    "look_right": ("Look right", "look right"),
    "look_up": ("Look up", "look up"),
    "look_down": ("Look down", "look down"),
}

GAITS = ("forward", "backward", "turn left", "turn right")

DEADZONE = 0.25     # joystick deflection (0..1) that counts as "centered"
DRIVE_TIMEOUT = 0.7  # s without a joystick update -> stop walking (dead man)
SPEED_MIN, SPEED_MAX = 20, 100


def pick_gait(x, y):
    """Joystick (x right, y forward, each -1..1) -> gait name or None."""
    if (x * x + y * y) ** 0.5 < DEADZONE:
        return None
    if abs(y) >= abs(x):
        return "forward" if y > 0 else "backward"
    return "turn right" if x > 0 else "turn left"


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


class FakeCrawler:
    """Stands in for picrawler.Picrawler when there is no hardware."""

    class _Moves:
        def __init__(self):
            self.stand_position = 0

        def __getitem__(self, name):
            n = {"dance": 8, "push up": 6, "wave": 5}.get(name, 4 if name in GAITS else 2)
            return [[[45, 45, -50]] * 4 for _ in range(n)]

    def __init__(self, log=None):
        self.move_list = self._Moves()
        self.stand_position = 0
        self.steps = 0
        self.log = log

    def do_step(self, step, speed=50):
        # A real servo move takes longer at low speed; keep it roughly similar.
        self.steps += 1
        time.sleep(0.05 + 0.25 * (1 - speed / 100))


class Controller:
    def __init__(self, crawler, dry_run=False, log=print):
        self.crawler = crawler
        self.dry_run = dry_run
        self.log = log
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.speed = 70             # set from the phone slider
        self.drive = (0.0, 0.0)
        self.drive_t = 0.0
        self.pending = None         # queued action name
        self.stop_gen = 0           # bumped by every Stop
        self.latched = False        # True after Stop until someone re-presses the stick
        self.doing = "idle"
        self.last_by = None         # name of the phone that sent the newest command
        self.last_t = 0.0
        self.error = None
        self.running = True
        self.thread = threading.Thread(target=self._loop, name="robot", daemon=True)

    def start(self):
        self.thread.start()
        return self

    # ---- called from HTTP threads -------------------------------------
    def set_drive(self, x, y, by=None, press=False):
        """press=True marks a fresh touch of the stick (not a repeat while held).

        After a Stop, repeats from a stick that was already held are ignored,
        so a Stop from one phone holds even if the other phone keeps pushing.
        Letting go and pushing again drives again.
        """
        x, y = clamp(float(x), -1, 1), clamp(float(y), -1, 1)
        with self.lock:
            if press:
                self.latched = False
            if self.latched:
                return
            self.drive = (x, y)
            self.drive_t = time.monotonic()
            if pick_gait(x, y):
                self.pending = None   # driving cancels a queued trick
                self._mark(by)
        self.wake.set()

    def set_speed(self, speed, by=None):
        with self.lock:
            self.speed = int(clamp(float(speed), SPEED_MIN, SPEED_MAX))
            self._mark(by)

    def action(self, name, by=None):
        if name not in ACTIONS:
            raise KeyError(name)
        with self.lock:
            self.pending = name
            self.drive = (0.0, 0.0)
            self.latched = True       # a held stick elsewhere can't cut the trick short
            self.stop_gen += 1        # interrupt whatever is running now
            self._mark(by)
        self.wake.set()

    def stop(self, by=None):
        with self.lock:
            self.pending = None
            self.drive = (0.0, 0.0)
            self.stop_gen += 1
            self.latched = True
            self._mark(by)
        self.wake.set()

    def state(self):
        with self.lock:
            return {
                "doing": self.doing,
                "speed": self.speed,
                "last_by": self.last_by,
                "last_age": round(time.monotonic() - self.last_t, 1) if self.last_t else None,
                "dry_run": self.dry_run,
                "error": self.error,
                "latched": self.latched,
            }

    def shutdown(self, sit=True):
        """Stop, optionally sit down, and end the worker."""
        self.stop()
        self.running = False
        self.wake.set()
        self.thread.join(timeout=5)
        if sit:
            try:
                self._play("sit", 40, None)
            except Exception as e:  # never block shutdown on a servo error
                self.log(f"sit on exit failed: {e}")

    def _mark(self, by):
        self.last_by = by
        self.last_t = time.monotonic()

    # ---- worker thread -------------------------------------------------
    def _next(self):
        with self.lock:
            gen = self.stop_gen
            if self.pending:
                name, self.pending = self.pending, None
                return ACTIONS[name][1], gen
            if time.monotonic() - self.drive_t > DRIVE_TIMEOUT:
                self.drive = (0.0, 0.0)
            return pick_gait(*self.drive), gen

    def _loop(self):
        while self.running:
            move, gen = self._next()
            if not move:
                with self.lock:
                    self.doing = "idle"
                self.wake.wait(0.1)
                self.wake.clear()
                continue
            with self.lock:
                self.doing = move
                speed = self.speed
            try:
                self._play(move, speed, gen)
                self.error = None
            except Exception as e:
                self.error = str(e)
                self.log(f"move {move!r} failed: {e}")
                time.sleep(0.5)

    def _play(self, move, speed, gen):
        """Same steps as Picrawler.do_action(move, 1, speed), checking Stop between steps."""
        c = self.crawler
        c.move_list.stand_position = c.stand_position
        if move in GAITS:
            c.stand_position = (c.stand_position + 1) & 1
        for step in c.move_list[move]:
            if gen is not None and gen != self.stop_gen:
                return
            c.do_step(step, speed=speed)
