"""Walking gait that can strafe in any direction and rotate at the same time.

A Python port of the browser sim's gait (sim/index.html, ``stepGait``), so the
sim and the robot walk the same way. Standard library only.

Frames (millimetres):
    body   +X right, +Y forward, +Z up, origin at the body centre in the plane
           of the hip yaw axes.
    world  same axes as the body at the moment the gait started; the body
           moves and turns in it while stance feet stay put.
    leg    SunFounder's per-leg frame (the one ``leg.py`` and ``Picrawler``
           ``do_step`` coordinates use): +x straight out sideways, +y away from
           the body centre along the body's length (forward for the front
           legs, backward for the rear ones), +z up. Standing home is
           (45, 45, -50), i.e. SunFounder's X_DEFAULT, Y_DEFAULT, Z_DEFAULT.

Leg order is SunFounder's: right front, left front, left rear, right rear.

Feet are planned in the world frame. A stance foot never moves there, so it
can't slip; a swing foot lifts and lands where it will straddle its home spot
for the next stance, given the current command.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .leg import SERVO_LIMITS, Unreachable, ik, to_servo

# name, sx, sy: leg frame -> body frame is bodyX = mx + sx*x, bodyY = my + sy*y
LEGS = (("RF", 1, 1), ("LF", -1, 1), ("LR", -1, -1), ("RR", 1, -1))
HALF_SIDE = 38.5      # hip axes sit on a 77 mm square (SunFounder LENGTH_SIDE)

def _offsets(duty, mids):
    """Phase offsets that put each leg's swing midpoint at mids[i] (cycle fraction)."""
    return tuple((duty + (1 - duty) / 2 - m) % 1 for m in mids)


# mid: where in the cycle each leg (RF, LF, LR, RR) is halfway through its swing.
# sway: (side, fore/aft) body lean in mm, see Gait.sway_at.
GAITS = {
    # One foot up at a time: right rear, right front, then left rear, left front.
    # While the right legs step the body leans left, and the other way round,
    # so its weight sits inside the triangle of the three feet on the ground.
    # Going from the right pair to the left pair the weight has to cross the
    # middle, which is only safe with all four feet down, so those two gaps
    # (0.275..0.425 and 0.775..0.925 of the cycle) are long and the lean moves
    # slowly through them instead of lurching.
    "creep": {"duty": 0.85, "mid": (0.2, 0.7, 0.5, 0.0), "sway": (28.0, 12.0)},
    # Diagonal pairs, two feet up at a time, no sway: the remote's "fast" walk.
    # Each foot spends half the cycle on the ground instead of 85%, so at the
    # same servo speed the body moves about three times as fast. The weight
    # sits on the line between the two grounded feet, so it can rock a little.
    # Use trot_settings(): the creep strides are out of reach for it.
    "trot": {"duty": 0.5, "mid": (0.75, 0.25, 0.75, 0.25), "sway": None},
}
for _g in GAITS.values():
    _g["off"] = _offsets(_g["duty"], _g["mid"])


@dataclass
class Settings:
    height: float = 50.0    # hip axis above the ground (SunFounder Z_DEFAULT)
    spread: float = 45.0    # home foot at (spread + out, spread) in each leg frame
    out: float = 15.0       # extra sideways reach of the home foot: a wider, steadier
                            # stance than SunFounder's (45, 45), and room for the sway
    stride: float = 70.0    # stride length at full stick, walking forward
    stride_back: float = 60.0  # stride length at full stick, walking backward
    stride_side: float = 40.0  # stride length at full stick, walking sideways
    # (the strides are as long as the leg reach and servo limits allow with the
    # sway on; tests/test_gait.py checks every stick combination)
    turn_deg: float = 16.0  # body turn per stance at full stick
    lift: float = 20.0      # foot lift during swing
    cycle: float = 2.0      # seconds per gait cycle
    sway_in: float = 0.6    # seconds to lean into / out of the sway when starting / stopping


def trot_settings(cycle=1.0):
    """Settings for the trot. With no sway the feet can't lean as far, so the
    strides are shorter (the front feet would swing behind the hip yaw limit);
    the turn per step is longer, since nothing has to balance across it."""
    return Settings(stride=55.0, stride_back=50.0, stride_side=40.0, turn_deg=24.0,
                    cycle=cycle)


def settings_for(kind, cycle):
    return trot_settings(cycle) if kind == "trot" else Settings(cycle=cycle)


def _rot(a, x, y):
    c, s = math.cos(a), math.sin(a)
    return x * c - y * s, x * s + y * c


@dataclass
class Gait:
    s: Settings = field(default_factory=Settings)
    kind: str = "creep"

    def __post_init__(self):
        self.mount = [(sx * HALF_SIDE, sy * HALF_SIDE) for _, sx, sy in LEGS]
        self.reset()

    # ---- frames -----------------------------------------------------------
    def home_body(self, i):
        _, sx, sy = LEGS[i]
        mx, my = self.mount[i]
        return mx + sx * (self.s.spread + self.s.out), my + sy * self.s.spread

    def _to_world(self, px, py, bx=None, by=None, yaw=None):
        bx = self.x if bx is None else bx
        by = self.y if by is None else by
        yaw = self.yaw if yaw is None else yaw
        u, v = _rot(yaw, px, py)
        return bx + u, by + v

    def _to_body(self, wx, wy):
        return _rot(-self.yaw, wx - self.x, wy - self.y)

    # ---- state ------------------------------------------------------------
    def reset(self):
        """Body at the origin, every foot on the ground at home."""
        self.x = self.y = self.yaw = 0.0
        self.phase = 0.0
        self.idle = math.inf        # standing still: the first command leans in before stepping
        self.feet = [[*self._to_world(*self.home_body(i)), 0.0] for i in range(4)]
        self.swing = [False] * 4
        self.start = [f[:] for f in self.feet]
        self.ramp = 0.0             # 0..1 how much of the sway is in use
        self.holding = False        # leaning in before the first step

    @property
    def settled(self):
        """True when no foot is in the air, the body is centred again and the
        command has been zero for a whole cycle."""
        return self.idle > self.s.cycle and not any(self.swing) and self.ramp <= 0.0

    def sway_at(self, phase):
        """Body lean (body frame, mm) for this point in the creep cycle, full strength.

        Side to side it is one smooth wave per cycle: furthest left (away from
        the right legs) halfway between the RR and RF swings, furthest right
        between LR and LF. Fore and aft it is two waves per cycle: forward
        while a rear foot is up, back while a front foot is up."""
        sw = GAITS[self.kind]["sway"]
        if not sw:
            return 0.0, 0.0
        side, fore = sw
        t = 2 * math.pi * phase
        return -side * math.cos(t - 2 * math.pi * 0.1), fore * math.cos(2 * t)

    def sway(self):
        sx, sy = self.sway_at(self.phase)
        return sx * self.ramp, sy * self.ramp

    def speeds(self, fwd, strafe, turn):
        g = GAITS[self.kind]
        t_st = g["duty"] * self.s.cycle
        # Share one "full stick" between the three: walking diagonally or
        # walking while turning makes each part smaller, so feet stay in reach.
        m = abs(fwd) + abs(strafe) + abs(turn)
        k = 1 / m if m > 1 else 1
        vx = strafe * k * self.s.stride_side / t_st
        vy = fwd * k * (self.s.stride if fwd >= 0 else self.s.stride_back) / t_st
        w = -turn * k * math.radians(self.s.turn_deg) / t_st   # turn > 0 is clockwise (right)
        return vx, vy, w, t_st

    def step(self, dt, fwd=0.0, strafe=0.0, turn=0.0):
        """Advance dt seconds. fwd/strafe/turn are -1..1 (strafe > 0 is right,
        turn > 0 turns right). Returns the four foot targets in leg frames."""
        g = GAITS[self.kind]
        vx, vy, w, t_st = self.speeds(fwd, strafe, turn)
        moving = math.sqrt(fwd * fwd + strafe * strafe + turn * turn) > 0.05
        lean = dt / self.s.sway_in if g["sway"] else 1.0
        if moving and self.settled:
            # Start in an all-feet-down gap just before the first swing, then
            # lean into the sway before lifting anything.
            first = min(range(4), key=lambda i: g["mid"][i])
            self.phase = (g["mid"][first] - (1 - g["duty"]) / 2 - 0.005) % 1
            self.holding = bool(g["sway"])
        self.idle = 0.0 if moving else self.idle + dt
        if self.holding:
            self.ramp = min(1.0, self.ramp + lean)
            self.holding = moving and self.ramp < 1.0
            return self.leg_coords()
        if self.idle > self.s.cycle and not any(self.swing):
            self.ramp = max(0.0, self.ramp - lean)     # all feet home: lean back to centre
            if self.ramp <= 0.0:
                self.recentre()
            return self.leg_coords()
        if moving:
            self.ramp = min(1.0, self.ramp + lean)
        self.phase = (self.phase + dt / self.s.cycle) % 1
        self.yaw += w * dt
        dx, dy = _rot(self.yaw, vx * dt, vy * dt)
        self.x += dx
        self.y += dy
        duty = g["duty"]
        for i in range(4):
            p = (self.phase + g["off"][i]) % 1
            in_swing = p >= duty
            if in_swing and not self.swing[i] and self.idle > self.s.cycle:
                in_swing = False    # every foot has stepped home once: don't start another
            if in_swing and not self.swing[i]:
                self.start[i] = self.feet[i][:]
            self.swing[i] = in_swing
            if not in_swing:
                self.feet[i][2] = 0.0
                continue
            sw = (p - duty) / (1 - duty)
            t_left = (1 - sw) * (1 - duty) * self.s.cycle
            yaw_t = self.yaw + w * t_left                  # body pose at touchdown
            ox, oy = _rot(self.yaw + w * t_left / 2, vx * t_left, vy * t_left)
            hx, hy = self.home_body(i)
            half = t_st / 2                                 # land half a stance ahead
            hx, hy = _rot(w * half, hx, hy)
            tx, ty = self._to_world(hx + vx * half, hy + vy * half, self.x + ox, self.y + oy, yaw_t)
            e = sw * sw * (3 - 2 * sw)
            a = self.start[i]
            # Lift and land with zero vertical speed (16 u^2 (1-u)^2 peaks at
            # 1 halfway), so the foot never snaps off or slaps down.
            self.feet[i] = [a[0] + (tx - a[0]) * e, a[1] + (ty - a[1]) * e,
                            self.s.lift * 16 * sw * sw * (1 - sw) * (1 - sw)]
        return self.leg_coords()

    def recentre(self):
        """Move the world origin back to the body (keeps numbers small)."""
        feet = [[*self._to_body(f[0], f[1]), f[2]] for f in self.feet]
        start = [[*self._to_body(f[0], f[1]), f[2]] for f in self.start]
        self.x = self.y = self.yaw = 0.0
        self.feet, self.start = feet, start

    def leg_coords(self):
        """Foot targets in each leg's frame: [[x, y, z]] * 4, SunFounder order."""
        out = []
        swx, swy = self.sway()
        for i, (_, sx, sy) in enumerate(LEGS):
            bx, by = self._to_body(self.feet[i][0], self.feet[i][1])
            bx, by = bx - swx, by - swy        # body leaned by the sway
            mx, my = self.mount[i]
            out.append([sx * (bx - mx), sy * (by - my), self.feet[i][2] - self.s.height])
        return out

    def cog_world(self):
        """Where the body centre (roughly the centre of mass) is, in the world frame."""
        swx, swy = self.sway()
        return self._to_world(swx, swy)

    def home_coords(self):
        return [[self.s.spread + self.s.out, self.s.spread, -self.s.height] for _ in range(4)]


# ---- servos ---------------------------------------------------------------

def leg_servo_angles(coord):
    """Leg-frame foot -> SunFounder (alpha, beta, gamma), or None if unreachable."""
    try:
        return to_servo(ik(*coord))
    except Unreachable:
        return None


def servo_list(coords, last=None):
    """Four foot targets -> the 12 angles Picrawler.servo_write_all expects.

    Same layout and clamping as Picrawler.set_angle: per leg [beta, alpha,
    gamma], beta to -90..90, alpha to -10..90, gamma to -60..60. A leg whose
    foot is out of reach keeps its angles from ``last`` (or home).
    Returns (angles, clamped) where clamped says if any limit was hit.
    """
    out, clamped = [], False
    lim = SERVO_LIMITS
    for i, c in enumerate(coords):
        a = leg_servo_angles(c)
        if a is None:
            clamped = True
            if last is not None:
                out += list(last[i * 3:i * 3 + 3])
                continue
            a = to_servo(ik(45, 45, -50))
        alpha, beta, gamma = a
        vals = [(beta, lim["beta"]), (alpha, lim["alpha"]), (gamma, lim["gamma"])]
        for v, (lo, hi) in vals:
            cv = min(hi, max(lo, v))
            clamped |= cv != v
            out.append(cv)
    return out, clamped
