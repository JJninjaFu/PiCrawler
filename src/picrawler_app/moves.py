"""Custom tricks and dances for the PiCrawler, as keyframed poses.

Standard library only, so the robot, the tests and the sim share one copy.
``python3 -m picrawler_app.moves`` writes ``sim/moves.json`` for the browser
sim (a test checks it is up to date).

A pose is the body's position and tilt plus where each foot is:

    body   [x, y, z, roll, pitch, yaw] relative to the normal stand, in the
           ground frame the move started in. mm and degrees. +x right,
           +y forward, +z up; roll > 0 leans right, pitch > 0 lifts the nose,
           yaw > 0 turns left.
    feet   per leg (SunFounder order RF, LF, LR, RR) [dx, dy, dz]: offset of
           the foot from its standing spot, in the same ground frame. A foot
           with dz = 0 is on the ground and stays put while the body moves.

Every move starts and ends in the normal stand, so moves can be chained.
Keyframes are joined with a smooth ease (stop at each key) or linearly (for
keys that sample a curve). ``check()`` samples a move and verifies, at every
step, that every foot is reachable, every servo is inside SunFounder's limits
with a margin, the body's centre stays over the feet that are on the ground
with a margin (so at most one foot is ever up, and only after the body has
shifted away from it), and no servo has to move faster than the remote's
rate limit.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from .gait import HALF_SIDE, LEGS, Settings
from .leg import DEFAULT as GEOM, SERVO_LIMITS, Unreachable, ik, to_servo

RF, LF, LR, RR = range(4)
GROUND = 0.5         # mm: a foot lower than this counts as on the ground
MARGIN = 15.0        # mm: body centre must stay this far inside the support area
SERVO_MARGIN = 3.0   # degrees inside SunFounder's limits
REACH_MARGIN = 4.0   # mm inside the leg's reach
MAX_RATE = 300.0     # deg/s, same as the remote's MAX_DPS
TEMPO_MAX = 1.2      # fastest tempo the remote allows (moves are checked at it)

_STAND = Settings()
NEUTRAL = ((0.0,) * 6, ((0.0, 0.0, 0.0),) * 4)


@dataclass
class Move:
    name: str
    label: str
    keys: list = field(default_factory=list)   # [(t, body6, feet4x3, ease)]

    @property
    def duration(self):
        return self.keys[-1][0]

    # ---- building --------------------------------------------------------
    def _last(self):
        if not self.keys:
            self.keys.append((0.0, NEUTRAL[0], NEUTRAL[1], "smooth"))
        return self.keys[-1]

    def to(self, dt, ease="smooth", feet=None, **body):
        """Add a key dt seconds after the last one. Body fields (x, y, z,
        roll, pitch, yaw) and feet ({leg: (dx, dy, dz)}) not given are kept."""
        t, b, f, _ = self._last()
        b = list(b)
        for k, v in body.items():
            b["x y z roll pitch yaw".split().index(k)] = float(v)
        f = [tuple(p) for p in f]
        for i, p in (feet or {}).items():
            f[i] = tuple(float(v) for v in p)
        self.keys.append((round(t + dt, 6), tuple(b), tuple(f), ease))
        return self

    def hold(self, dt):
        return self.to(dt)

    def home(self, dt=0.8):
        return self.to(dt, x=0, y=0, z=0, roll=0, pitch=0, yaw=0,
                       feet={i: (0, 0, 0) for i in range(4)})

    def then(self, other):
        """Append another move (both start and end at the normal stand)."""
        t0 = self._last()[0]
        for t, b, f, e in other.keys[1:]:
            self.keys.append((round(t0 + t, 6), b, f, e))
        return self

    # ---- playing ---------------------------------------------------------
    def pose(self, t):
        """(body6, feet4x3) at time t seconds."""
        k = self.keys
        if t <= 0:
            return k[0][1], k[0][2]
        if t >= k[-1][0]:
            return k[-1][1], k[-1][2]
        lo, hi = 0, len(k) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if k[mid][0] <= t:
                lo = mid
            else:
                hi = mid
        t0, b0, f0, _ = k[lo]
        t1, b1, f1, ease = k[hi]
        u = (t - t0) / (t1 - t0)
        if ease == "smooth":
            u = u * u * (3 - 2 * u)
        mix = lambda a, b: a + (b - a) * u  # noqa: E731
        body = tuple(mix(a, b) for a, b in zip(b0, b1))
        feet = tuple(tuple(mix(a, b) for a, b in zip(p, q)) for p, q in zip(f0, f1))
        return body, feet

    def frames(self, dt=0.02, tempo=1.0, s=_STAND):
        """Foot targets in leg frames (what Gait.leg_coords returns), every dt
        seconds of real time. tempo > 1 plays faster."""
        n = max(1, math.ceil(self.duration / tempo / dt))
        for k in range(n + 1):
            yield leg_coords(*self.pose(min(self.duration, k * dt * tempo)), s)


# ---- geometry ----------------------------------------------------------------

def _home_ground(i, s=_STAND):
    _, sx, sy = LEGS[i]
    return sx * (HALF_SIDE + s.spread + s.out), sy * (HALF_SIDE + s.spread)   # = Gait.home_body


def _rot_matrix(roll, pitch, yaw):
    """Body -> ground rotation: yaw about z, then pitch about x, then roll about y."""
    r, p, w = (math.radians(a) for a in (roll, pitch, yaw))
    cr, sr, cp, sp, cw, sw = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(w), math.sin(w)
    Rz = ((cw, -sw, 0), (sw, cw, 0), (0, 0, 1))
    Rx = ((1, 0, 0), (0, cp, -sp), (0, sp, cp))
    Ry = ((cr, 0, sr), (0, 1, 0), (-sr, 0, cr))
    mul = lambda A, B: tuple(tuple(sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)) for i in range(3))  # noqa: E731
    return mul(mul(Rz, Rx), Ry)


def feet_ground(feet, s=_STAND):
    """Foot positions in the ground frame (z = 0 is the floor)."""
    out = []
    for i, d in enumerate(feet):
        hx, hy = _home_ground(i, s)
        out.append((hx + d[0], hy + d[1], d[2]))
    return out


def leg_coords(body, feet, s=_STAND):
    """Pose -> foot targets in each leg's frame, SunFounder order."""
    x, y, z, roll, pitch, yaw = body
    R = _rot_matrix(roll, pitch, yaw)
    c = (x, y, s.height + z)
    out = []
    for i, p in enumerate(feet_ground(feet, s)):
        v = [p[j] - c[j] for j in range(3)]
        b = [sum(R[k][j] * v[k] for k in range(3)) for j in range(3)]   # R^T v
        _, sx, sy = LEGS[i]
        out.append([sx * (b[0] - sx * HALF_SIDE), sy * (b[1] - sy * HALF_SIDE), b[2]])
    return out


def support_margin(body, feet, s=_STAND):
    """How far (mm) the body centre is inside the polygon of grounded feet.
    Negative means outside (it would tip). Fewer than three feet down: -inf."""
    pts = [(p[0], p[1]) for p in feet_ground(feet, s) if p[2] < GROUND]
    if len(pts) < 3:
        return -math.inf
    cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    pts.sort(key=lambda p: math.atan2(p[1] - cy, p[0] - cx))   # counter-clockwise
    x, y = body[0], body[1]
    m = math.inf
    for a, b in zip(pts, pts[1:] + pts[:1]):
        ex, ey = b[0] - a[0], b[1] - a[1]
        m = min(m, (ex * (y - a[1]) - ey * (x - a[0])) / math.hypot(ex, ey))
    return m


def servo_angles(coords):
    """12 angles in Picrawler.servo_write_all order ([beta, alpha, gamma] per leg).
    Raises Unreachable if any foot is out of reach."""
    out = []
    for c in coords:
        alpha, beta, gamma = to_servo(ik(*c))
        out += [beta, alpha, gamma]
    return out


def check(move, dt=0.01, tempo=TEMPO_MAX, s=_STAND):
    """List of problems (empty when the move is safe). See the module docstring."""
    problems = []
    last = None
    t = 0.0
    lim = SERVO_LIMITS
    while True:
        body, feet = move.pose(t)
        coords = leg_coords(body, feet, s)
        where = f"{move.name} t={t:.2f}s"
        m = support_margin(body, feet, s)
        if m < MARGIN:
            problems.append(f"{where}: body centre {m:.1f} mm inside support (need {MARGIN})")
        for i, c in enumerate(coords):
            d = math.hypot(math.hypot(c[0], c[1]) - GEOM.coxa, c[2])
            if not (GEOM.reach_min + REACH_MARGIN <= d <= GEOM.reach_max - REACH_MARGIN):
                problems.append(f"{where}: {LEGS[i][0]} foot near the edge of reach ({d:.1f} mm)")
        try:
            ang = servo_angles(coords)
        except Unreachable as e:
            problems.append(f"{where}: {e}")
            ang = None
        if ang:
            for i in range(4):
                for name, v in zip(("beta", "alpha", "gamma"), ang[i * 3:i * 3 + 3]):
                    lo, hi = lim[name]
                    if not lo + SERVO_MARGIN <= v <= hi - SERVO_MARGIN:
                        problems.append(f"{where}: {LEGS[i][0]} {name} {v:.1f} near limit {lo}..{hi}")
            if last:
                rate = max(abs(a - b) for a, b in zip(ang, last)) / (dt / tempo)
                if rate > MAX_RATE:
                    problems.append(f"{where}: servo at {rate:.0f} deg/s (max {MAX_RATE:.0f})")
            last = ang
        if t >= move.duration or len(problems) > 20:
            break
        t = min(move.duration, t + dt)
    b, f = move.pose(move.duration)
    if any(abs(v) > 1e-6 for v in b) or any(abs(v) > 1e-6 for p in f for v in p):
        problems.append(f"{move.name}: does not end in the normal stand")
    return problems


# ---- the moves -------------------------------------------------------------

SHIFT = 16.0    # mm the body leans away from a foot before lifting it

# lean direction to take weight off each leg: away from it, toward the opposite corner
_AWAY = {i: (-LEGS[i][1] * SHIFT, -LEGS[i][2] * SHIFT) for i in range(4)}


def _lift(m, leg, up, dt=0.5, **body):
    """Lean away from a leg (feet all down), then raise it to offset ``up``."""
    ax, ay = _AWAY[leg]
    m.to(0.7, x=ax, y=ay, **body)
    return m.to(dt, feet={leg: up})


def _drop(m, leg, dt=0.5):
    """Put a lifted leg back on its spot, then centre the body."""
    m.to(dt, feet={leg: (0, 0, 0)})
    return m.to(0.6, x=0, y=0)


def groove():
    """Bob down on the beat and rock side to side."""
    m = Move("groove", "Groove")
    for k in range(8):
        side = 1 if k % 2 == 0 else -1
        m.to(0.34, z=-12, roll=8 * side, x=6 * side)
        m.to(0.34, z=4, roll=0, x=0)
    return m.home(0.5)


def twist():
    """Feet planted, swing the body left and right like a twist."""
    m = Move("twist", "Twist")
    m.to(0.5, z=-6)
    for k in range(6):
        side = 1 if k % 2 == 0 else -1
        m.to(0.45, yaw=14 * side, roll=-4 * side, z=-10 if k % 2 else -4)
    return m.home(0.6)


def hula():
    """Hips in circles, tilting into each one. Feet planted."""
    m = Move("hula", "Hula")
    n, laps, r = 16, 3, 14.0
    for k in range(1, n * laps + 1):
        a = 2 * math.pi * k / n
        g = min(1.0, k / n, (n * laps - k) / n * 2)   # ramp the circle in and out
        g = max(g, 0.0)
        m.to(0.09, ease="linear", x=r * g * math.cos(a), y=r * g * math.sin(a),
             roll=7 * g * math.cos(a), pitch=-7 * g * math.sin(a), z=-6 * g)
    return m.home(0.5)


def headbang():
    """Nod the front of the body down hard, four times, then a big one."""
    m = Move("headbang", "Headbang")
    m.to(0.6, y=-8, z=-4)
    for _ in range(4):
        m.to(0.4, pitch=-11, z=-6)
        m.to(0.42, pitch=5, z=-2)
    m.to(0.7, pitch=-12, z=-6).hold(0.4)
    return m.home(0.7)


def tap_dance():
    """Each foot taps the floor twice in turn (one foot up at a time)."""
    m = Move("tap_dance", "Tap dance")
    for leg in (RF, LR, LF, RR):
        _lift(m, leg, (0, 0, 22), 0.35)
        for _ in range(2):
            m.to(0.18, feet={leg: (0, 0, 2)})
            m.to(0.2, feet={leg: (0, 0, 22)})
        _drop(m, leg, 0.3)
    return m.home(0.3)


def wave_combo():
    """Wave hello with the right front leg, then the left."""
    m = Move("wave_combo", "Wave combo")
    for leg in (RF, LF):
        sx = LEGS[leg][1]
        _lift(m, leg, (4 * sx, 18, 52), 0.7, z=-6, pitch=6)
        for k in range(4):
            m.to(0.36, feet={leg: ((14 if k % 2 else -8) * sx, 20, 54)})
        m.to(0.3, feet={leg: (4 * sx, 18, 52)})
        _drop(m, leg, 0.6)
    return m.home(0.5)


def victory():
    """Crouch low, rear up, then pump the right front leg in the air."""
    m = Move("victory", "Victory")
    m.to(0.7, z=-18).hold(0.3)                         # crouch
    m.to(0.6, z=4, pitch=6, y=-10)                    # rise and puff up
    _lift(m, RF, (-10, 12, 60), 0.6, z=4, pitch=6)
    for _ in range(3):
        m.to(0.3, feet={RF: (-6, 18, 46)})
        m.to(0.34, feet={RF: (-10, 12, 62)})
    m.hold(0.8)
    _drop(m, RF, 0.7)
    return m.home(0.7)


def routine():
    """The full routine: everything, back to back."""
    m = Move("routine", "Full routine")
    for part in (groove(), twist(), hula(), headbang(), tap_dance(), wave_combo(), victory()):
        m.then(part)
    return m


MOVES = {m.name: m for m in (groove(), twist(), hula(), headbang(), tap_dance(),
                             wave_combo(), victory(), routine())}


# ---- export for the sim ----------------------------------------------------

SIM_JSON = Path(__file__).resolve().parents[2] / "sim" / "moves.json"


def to_json():
    data = {"note": "Generated by python3 -m picrawler_app.moves from src/picrawler_app/moves.py. Do not edit.",
            "stance": {"height": _STAND.height, "x": _STAND.spread + _STAND.out, "y": _STAND.spread},
            "moves": [{"name": m.name, "label": m.label,
                       "keys": [[t, [round(v, 3) for v in b], [[round(v, 3) for v in p] for p in f], e]
                                for t, b, f, e in m.keys]}
                      for m in MOVES.values()]}
    return json.dumps(data, separators=(",", ":")) + "\n"


if __name__ == "__main__":
    bad = [p for m in MOVES.values() for p in check(m)]
    for p in bad:
        print(p)
    SIM_JSON.write_text(to_json())
    print(f"wrote {SIM_JSON} ({len(MOVES)} moves); {len(bad)} problems")
