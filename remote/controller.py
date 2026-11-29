"""Robot side of the phone remote.

One worker thread owns the robot. Phones only change the shared intent
(drive direction, queued action, stop), so two phones never talk to the
servos at the same time. The newest command wins and Stop always wins.

Three walking modes:
  smooth   our own gait (src/picrawler_app/gait.py, same as the sim): strafe
           in any direction with the left stick and rotate with the right,
           both at once. One foot up at a time with the body swaying over the
           others. Servos are written 50 times a second through
           Picrawler.servo_write_all, which applies the calibration offsets.
  fast     the same sticks on a trot (diagonal pairs of feet together, no
           sway): about 3x the walking speed and 5x the turning speed.
  classic  SunFounder's built-in forward/backward/turn moves, played one leg
           step at a time so Stop lands after the current step.
"""

import math
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from picrawler_app.gait import Gait, servo_list, settings_for  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tricks  # noqa: E402  our own dances (remote/tricks.py)

# Buttons on the phone. name -> (label, SunFounder MoveList name)
ACTIONS = {
    "stand": ("Stand", "stand"),
    "sit": ("Sit", "sit"),
    "wave": ("Wave", "wave"),
    "dance": ("SunFounder dance", "dance"),
    "push_up": ("Push-up", "push up"),
    "look_left": ("Look left", "look left"),
    "look_right": ("Look right", "look right"),
    "look_up": ("Look up", "look up"),
    "look_down": ("Look down", "look down"),
}
ACTIONS.update(tricks.ACTIONS)   # Groove, Twist, Hula, ... (src/picrawler_app/moves.py)

# What the phone shows: MAIN as buttons (next to Rest and the Dance menu),
# DANCES in the Dance menu in this order (Hula first, our own dances, then
# SunFounder's). "sit" is still an action, but the Rest button does it now.
MAIN = ("stand",)
_FIRST = ("hula", "headbang")
DANCES = tuple(_FIRST) + tuple(k for k in tricks.ACTIONS if k not in _FIRST) + (
    "wave", "dance", "push_up", "look_left", "look_right", "look_up", "look_down")

GAITS = ("forward", "backward", "turn left", "turn right")

DEADZONE = 0.25     # stick deflection (0..1) that counts as "centered"
DRIVE_TIMEOUT = 0.7  # s without a joystick update -> stop walking (dead man)
SPEED_MIN, SPEED_MAX = 20, 100
SPEED_DEFAULT = 40   # gentle until the new gait has been seen on the robot
MODES = ("smooth", "fast", "classic")
TICK = 0.02          # smooth gait servo update period (50 Hz)
MAX_DPS = 428        # smooth gait safety cap (deg/s), SunFounder's own servo limit.
                     # The gait itself stays under it at every speed (tests check),
                     # because a clipped servo lags and then catches up: a jerk.
CYCLE_SLOW, CYCLE_FAST = 3.2, 2.0   # seconds per gait cycle at speed 20 and 100
TROT_SLOW, TROT_FAST = 1.6, 0.9     # the same for fast mode (tests check the servo cap)


def pick_gait(x, y, r=0.0):
    """Classic mode: sticks (x strafe, y forward, r rotate) -> SunFounder move or None.
    SunFounder can't strafe, so a sideways push turns, like the old single stick."""
    if abs(r) >= DEADZONE and abs(r) >= math.hypot(x, y):
        return "turn right" if r > 0 else "turn left"
    if math.hypot(x, y) < DEADZONE:
        return None
    if abs(y) >= abs(x):
        return "forward" if y > 0 else "backward"
    return "turn right" if x > 0 else "turn left"


def deadzone(v):
    """Rescale so the stick reads 0 inside the dead zone and still reaches 1."""
    if abs(v) < DEADZONE / 2:
        return 0.0
    return math.copysign((abs(v) - DEADZONE / 2) / (1 - DEADZONE / 2), v)


def cycle_for(speed, mode="smooth"):
    """Speed slider (20..100) -> seconds per gait cycle: smooth 3.2 s .. 2.0 s,
    fast 1.6 s .. 0.9 s."""
    f = (clamp(speed, SPEED_MIN, SPEED_MAX) - SPEED_MIN) / (SPEED_MAX - SPEED_MIN)
    slow, fast = (TROT_SLOW, TROT_FAST) if mode == "fast" else (CYCLE_SLOW, CYCLE_FAST)
    return slow - (slow - fast) * f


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

    class _Servo:
        def __init__(self):
            self.pw = None

        def pulse_width(self, v):
            self.pw = v

    def __init__(self, log=None):
        self.move_list = self._Moves()
        self.stand_position = 0
        self.steps = 0
        self.writes = 0
        self.log = log
        self.servo_positions = [0.0] * 12
        self.servo_list = [self._Servo() for _ in range(12)]
        self.current_coord = [[45, 0, -30], [70, 0, -30], [70, 0, -30], [45, 45, -30]]  # sitting

    def do_step(self, step, speed=50):
        # A real servo move takes longer at low speed; keep it roughly similar.
        self.steps += 1
        if isinstance(step, list):
            self.current_coord = [list(c) for c in step]
            self.servo_positions = servo_list(step, self.servo_positions)[0]
        time.sleep(0.05 + 0.25 * (1 - speed / 100))

    def servo_write_all(self, angles):
        self.writes += 1


class Controller:
    def __init__(self, crawler, dry_run=False, log=print):
        self.crawler = crawler
        self.dry_run = dry_run
        self.log = log
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.speed = SPEED_DEFAULT  # set from the phone slider
        self.mode = "smooth"
        self.drive = (0.0, 0.0, 0.0)  # strafe, forward, rotate
        self.drive_t = 0.0
        self.pending = None         # queued action name
        self.rest = False           # Rest button: sat down with the servos let go
        self.stop_gen = 0           # bumped by every Stop
        self.latched = False        # True after Stop until someone re-presses the stick
        self.doing = "idle"
        self.last_by = None         # name of the phone that sent the newest command
        self.last_t = 0.0
        self.error = None
        self.timing = None          # smooth gait: servo write time and late ticks
        self.relaxed = 0            # servos let go by the last Rest
        self.running = True
        self.thread = threading.Thread(target=self._loop, name="robot", daemon=True)

    def start(self):
        self.thread.start()
        return self

    # ---- called from HTTP threads -------------------------------------
    def set_drive(self, x, y, r=0.0, by=None, press=False):
        """press=True marks a fresh touch of the stick (not a repeat while held).

        After a Stop, repeats from a stick that was already held are ignored,
        so a Stop from one phone holds even if the other phone keeps pushing.
        Letting go and pushing again drives again.
        """
        x, y, r = (clamp(float(v), -1, 1) for v in (x, y, r))
        with self.lock:
            if press:
                self.latched = False
            if self.latched:
                return
            self.drive = (x, y, r)
            self.drive_t = time.monotonic()
            if pick_gait(x, y, r):
                self.pending = None   # driving cancels a queued trick
                self.rest = False     # and wakes it from Rest
                self._mark(by)
        self.wake.set()

    def set_speed(self, speed, by=None):
        with self.lock:
            self.speed = int(clamp(float(speed), SPEED_MIN, SPEED_MAX))
            self._mark(by)

    def set_mode(self, mode, by=None):
        if mode not in MODES:
            raise KeyError(mode)
        with self.lock:
            if mode != self.mode:
                self.mode = mode
                self.stop_gen += 1    # finish the current walk cleanly before switching
                self.drive = (0.0, 0.0, 0.0)
            self._mark(by)
        self.wake.set()

    def action(self, name, by=None):
        if name not in ACTIONS:
            raise KeyError(name)
        with self.lock:
            self.pending = name
            self.rest = False
            self.drive = (0.0, 0.0, 0.0)
            self.latched = True       # a held stick elsewhere can't cut the trick short
            self.stop_gen += 1        # interrupt whatever is running now
            self._mark(by)
        self.wake.set()

    def set_rest(self, on, by=None):
        """Rest on: stop, sit down and let the servos go limp (no holding
        current, saves battery). Rest off: stand up. Pushing a stick or a
        trick button also ends a rest."""
        with self.lock:
            if bool(on) == self.rest:
                return
            self.rest = bool(on)
            self.pending = "_rest" if on else "stand"
            self.drive = (0.0, 0.0, 0.0)
            self.latched = True
            self.stop_gen += 1
            self._mark(by)
        self.wake.set()

    def stop(self, by=None):
        with self.lock:
            self.pending = None
            self.drive = (0.0, 0.0, 0.0)
            self.stop_gen += 1
            self.latched = True
            self._mark(by)
        self.wake.set()

    def state(self):
        with self.lock:
            return {
                "doing": self.doing,
                "speed": self.speed,
                "mode": self.mode,
                "last_by": self.last_by,
                "last_age": round(time.monotonic() - self.last_t, 1) if self.last_t else None,
                "dry_run": self.dry_run,
                "error": self.error,
                "latched": self.latched,
                "rest": self.rest,
                "timing": self.timing,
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
    def _drive_now(self):
        """Current sticks, zeroed by the dead man if the phones went quiet. Lock held."""
        if time.monotonic() - self.drive_t > DRIVE_TIMEOUT:
            self.drive = (0.0, 0.0, 0.0)
        return self.drive

    def _next(self):
        with self.lock:
            gen = self.stop_gen
            if self.pending:
                name, self.pending = self.pending, None
                return ("_rest" if name == "_rest" else ACTIONS[name][1]), gen
            x, y, r = self._drive_now()
            if self.mode in ("smooth", "fast"):
                return ("smooth" if pick_gait(x, y, r) else None), gen
            return pick_gait(x, y, r), gen

    def _loop(self):
        while self.running:
            move, gen = self._next()
            if not move:
                with self.lock:
                    self.doing = "resting" if self.rest else "idle"
                self.wake.wait(0.1)
                self.wake.clear()
                continue
            with self.lock:
                self.doing = {"smooth": "walking", "_rest": "resting"}.get(move, move)
                speed = self.speed
            try:
                if move == "smooth":
                    self._walk(gen)
                elif move == "_rest":
                    self._rest(gen)
                elif tricks.is_trick(move):
                    tricks.play(self, move, gen)
                else:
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

    def _rest(self, gen):
        """Sit, then stop the servo pulses so the servos go limp. The next
        servo write (standing up, walking, a trick) switches them back on."""
        self._play("sit", 40, gen)
        if gen != self.stop_gen:
            return
        n = 0
        for s in getattr(self.crawler, "servo_list", None) or []:
            try:
                s.pulse_width(0)    # robot_hat PWM: 0 = no pulse, the servo lets go
                n += 1
            except Exception as e:
                self.log(f"rest: could not relax a servo ({e})")
                break
        self.relaxed = n

    # ---- smooth gait -----------------------------------------------------
    def _stopped(self, gen):
        return gen != self.stop_gen or not self.running

    def _home_feet(self, gait, gen):
        """Get from whatever pose SunFounder left us in to the gait's standing
        pose without dragging loaded feet: raise the body in place, then move
        each foot that is off home with a lift, one at a time."""
        c = self.crawler
        home = gait.home_coords()
        cur = [list(p) for p in (getattr(c, "current_coord", None) or home)]
        z0 = home[0][2]
        if any(abs(p[2] - z0) > 2 for p in cur):
            cur = [[p[0], p[1], z0] for p in cur]
            c.do_step([q[:] for q in cur], speed=40)
        for i in (0, 2, 1, 3):          # RF, LR, LF, RR: diagonal order keeps it stable
            if self._stopped(gen):
                return False
            if math.dist(cur[i][:2], home[i][:2]) < 4:
                continue
            up = z0 + gait.s.lift
            for p in ([cur[i][0], cur[i][1], up], [home[i][0], home[i][1], up], home[i]):
                cur[i] = list(p)
                c.do_step([q[:] for q in cur], speed=70)
        if hasattr(c.move_list, "z_current"):
            c.move_list.z_current = z0     # SunFounder moves now know we're standing
        return True

    def _write(self, coords, dt):
        """Send four foot targets to the servos, rate limited, calibration applied
        by Picrawler.servo_write_all."""
        c = self.crawler
        last = list(getattr(c, "servo_positions", None) or [0.0] * 12)
        target, _ = servo_list(coords, last)
        lim = MAX_DPS * dt
        out = [a + clamp(t - a, -lim, lim) for a, t in zip(last, target)]
        c.servo_write_all(out)
        c.servo_positions = out
        c.current_coord = [list(p) for p in coords]

    def _walk(self, gen):
        """Run the strafe/rotate gait until the sticks are released and the feet
        have stepped home, or until Stop / a trick / a mode change."""
        with self.lock:
            mode = self.mode
        kind = "trot" if mode == "fast" else "creep"
        gait = Gait(settings_for(kind, cycle_for(self.speed, mode)), kind)
        if not self._home_feet(gait, gen):
            return
        coords = gait.leg_coords()
        nxt = time.monotonic()
        ticks = late = 0
        write_s = worst = 0.0
        report = time.monotonic() + 10
        while not self._stopped(gen):
            with self.lock:
                x, y, r = self._drive_now()
                speed = self.speed
            gait.s.cycle = cycle_for(speed, mode)
            coords = gait.step(TICK, deadzone(y), deadzone(x), deadzone(r))
            t0 = time.monotonic()
            self._write(coords, TICK)
            w = time.monotonic() - t0
            ticks += 1
            write_s += w
            worst = max(worst, w)
            if t0 - nxt > TICK / 2:
                late += 1
            if t0 > report:
                # If writes take most of a tick the Pi can't keep up and the
                # walk stutters; this shows on the console and in /api/state.
                self.timing = {"write_ms": round(1000 * write_s / ticks, 1),
                               "worst_ms": round(1000 * worst, 1),
                               "late_pct": round(100 * late / ticks)}
                self.log(f"gait timing: {self.timing}")
                ticks = late = 0
                write_s = worst = 0.0
                report = t0 + 10
            if gait.settled and not pick_gait(x, y, r):
                return
            nxt += TICK
            time.sleep(max(0.0, nxt - time.monotonic()))
            if time.monotonic() - nxt > 0.2:   # fell behind (slow I2C?): don't try to catch up
                nxt = time.monotonic()
        # Stopped mid-step: put any lifted foot straight down where it is.
        z0 = -gait.s.height
        start = [p[:] for p in coords]
        if any(p[2] > z0 + 1 for p in start):
            n = 12
            for k in range(1, n + 1):
                self._write([[p[0], p[1], p[2] + (z0 - p[2]) * k / n] for p in start], TICK)
                time.sleep(TICK)
