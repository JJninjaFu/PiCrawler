"""Strafe/rotate gait tests. Standard library only: python3 -m unittest"""

import itertools
import math
import unittest

from picrawler_app.gait import GAITS, Gait, Settings, leg_servo_angles, servo_list, trot_settings
from picrawler_app.leg import servo_in_limits

DT = 0.02
COMMANDS = [(f, s, t) for f, s, t in itertools.product((-1, -0.5, 0, 0.5, 1), repeat=3)]


def support_margin(g):
    """Distance (mm) from the body centre to the nearest edge of the grounded
    feet's polygon; negative = outside (tipping). None if under 3 feet down."""
    pts = [(f[0], f[1]) for i, f in enumerate(g.feet) if not g.swing[i] and f[2] <= 1e-6]
    if len(pts) < 3:
        return None
    px, py = g.cog_world()
    cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    pts.sort(key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
    m = 1e9
    for a, b in zip(pts, pts[1:] + pts[:1]):
        ex, ey = b[0] - a[0], b[1] - a[1]
        m = min(m, (ex * (py - a[1]) - ey * (px - a[0])) / math.hypot(ex, ey))
    return m


def run(g, seconds, cmd):
    out = []
    for _ in range(int(seconds / DT)):
        out.append(g.step(DT, *cmd))
    return out


class GaitTest(unittest.TestCase):
    def test_home_is_sunfounder_stand(self):
        g = Gait()
        self.assertEqual(g.leg_coords(), g.home_coords())
        self.assertEqual(g.home_coords()[0], [60, 45, -50])   # a bit wider than SunFounder's (45, 45)

    def test_every_command_reachable_and_in_limits(self):
        for kind in ("creep",):
            for cycle in (1.0, 2.0, 2.6):
                for cmd in COMMANDS:
                    g = Gait(Settings(cycle=cycle), kind)
                    for coords in run(g, 2 * cycle, cmd):
                        for c in coords:
                            a = leg_servo_angles(c)
                            self.assertIsNotNone(a, f"{kind} {cmd} unreachable {c}")
                            self.assertTrue(servo_in_limits(*a), f"{kind} {cmd} {c} -> {a}")

    def test_moves_the_way_the_stick_points(self):
        cases = {(1, 0, 0): (0, 1), (-1, 0, 0): (0, -1), (0, 1, 0): (1, 0), (0, -1, 0): (-1, 0),
                 (0.7, 0.7, 0): (1, 1), (-0.7, 0.7, 0): (1, -1)}
        for cmd, (ex, ey) in cases.items():
            g = Gait()
            run(g, 6, cmd)
            d = math.hypot(g.x, g.y)
            self.assertGreater(d, 60, cmd)
            self.assertGreater((g.x * ex + g.y * ey) / (d * math.hypot(ex, ey)), 0.95, cmd)
            self.assertLess(abs(g.yaw), 1e-9, cmd)

    def test_rotates_in_place(self):
        g = Gait()
        run(g, 6, (0, 0, 1))
        self.assertLess(g.yaw, -math.radians(30))     # right = clockwise = negative yaw
        self.assertLess(math.hypot(g.x, g.y), 1e-6)
        g = Gait()
        run(g, 6, (0, 0, -1))
        self.assertGreater(g.yaw, math.radians(30))

    def test_stance_feet_do_not_slip_and_creep_lifts_one_at_a_time(self):
        g = Gait()
        prev = None
        for _ in range(int(6 / DT)):
            g.step(DT, 0.6, 0.5, 0.4)
            self.assertLessEqual(sum(g.swing), 1)
            if prev:
                for i in range(4):
                    if not g.swing[i] and not prev[1][i]:
                        self.assertAlmostEqual(g.feet[i][0], prev[0][i][0], places=6)
                        self.assertAlmostEqual(g.feet[i][1], prev[0][i][1], places=6)
            prev = ([f[:] for f in g.feet], g.swing[:])

    def test_settles_home_after_release(self):
        g = Gait()
        run(g, 3, (1, 0.5, 0.3))
        coords = run(g, 2 * g.s.cycle + 0.5, (0, 0, 0))[-1]
        self.assertTrue(g.settled)
        for c in coords:
            for v, h in zip(c, g.home_coords()[0]):
                self.assertAlmostEqual(v, h, delta=1.0)

    def test_weight_stays_over_the_feet(self):
        """Creep: the body centre stays inside the triangle of grounded feet.
        Without the sway it sat right on the edge, so the robot tipped each step."""
        worst = 1e9
        for cmd in COMMANDS:
            if not any(cmd):
                continue
            g = Gait()
            for k in range(int(8 / DT)):
                g.step(DT, *cmd)
                if k * DT > 1.0:
                    m = support_margin(g)
                    if m is not None:
                        worst = min(worst, m)
                        self.assertGreater(m, 1.0, f"{cmd} margin {m:.1f} mm")
        self.assertGreater(worst, 1.0)

    def test_starts_by_leaning_before_lifting(self):
        g = Gait()
        g.step(DT, 1, 0, 0)
        self.assertFalse(any(g.swing))
        t = DT
        while not any(g.swing):
            g.step(DT, 1, 0, 0)
            t += DT
        self.assertGreater(t, g.s.sway_in * 0.9)
        self.assertGreater(support_margin(g), 3.0)

    def test_no_jumps_when_starting_again(self):
        g = Gait()
        run(g, 2, (1, 0, 0))
        run(g, 2 * g.s.cycle + 0.5, (0, 0, 0))
        self.assertTrue(g.settled)
        prev = g.leg_coords()
        for _ in range(int(4 / DT)):
            now = g.step(DT, 0.3, -1, 0.5)
            for a, b in zip(prev, now):
                self.assertLess(math.dist(a, b), 8.0)   # mm per 20 ms tick (normal swing peaks ~6)
            prev = now

    def test_servo_speeds_stay_under_the_cap(self):
        """At the fastest cycle no servo needs more than SunFounder's 428 deg/s,
        so the rate limiter never clips (clipping = lag, then a catch-up jerk)."""
        worst = 0.0
        for cmd in COMMANDS:
            g = Gait(Settings(cycle=2.0))
            last = None
            for _ in range(int(6 / DT)):
                a, _ = servo_list(g.step(DT, *cmd), last)
                if last:
                    worst = max(worst, max(abs(p - q) for p, q in zip(a, last)) / DT)
                last = a
        self.assertLess(worst, 428)

    def test_trot_reachable_fast_and_under_the_cap(self):
        """Fast mode: every stick combination stays in reach and inside the
        servo limits from its slowest to its fastest cycle, and no servo needs
        more than 428 deg/s even at the fastest."""
        worst = 0.0
        for cycle in (0.9, 1.6):
            for cmd in COMMANDS:
                g = Gait(trot_settings(cycle), "trot")
                last = None
                for _ in range(int(3 * cycle / DT)):
                    a, clamped = servo_list(g.step(DT, *cmd), last)
                    self.assertFalse(clamped, f"{cmd} cycle {cycle}")
                    if last:
                        worst = max(worst, max(abs(p - q) for p, q in zip(a, last)) / DT)
                    last = a
        self.assertLess(worst, 428)

    def test_trot_is_faster_than_creep(self):
        """At speed 100 the trot walks about 3x and turns about 5x as fast."""
        def go(g, cmd):
            run(g, 6, cmd)
            return g.y, math.degrees(g.yaw)
        cy, _ = go(Gait(Settings(cycle=2.0)), (1, 0, 0))
        ty, _ = go(Gait(trot_settings(0.9), "trot"), (1, 0, 0))
        _, cr = go(Gait(Settings(cycle=2.0)), (0, 0, 1))
        _, tr = go(Gait(trot_settings(0.9), "trot"), (0, 0, 1))
        self.assertGreater(ty, 2.5 * cy)
        self.assertGreater(abs(tr), 4.5 * abs(cr))
        self.assertLess(tr, 0)        # turn > 0 is clockwise: yaw goes negative

    def test_trot_settles_and_restarts_without_jumps(self):
        g = Gait(trot_settings(0.9), "trot")
        run(g, 2, (1, 0, 0.5))
        run(g, 2.5, (0, 0, 0))
        self.assertTrue(g.settled)
        prev = g.leg_coords()
        for _ in range(int(3 / DT)):
            now = g.step(DT, -0.5, 1, -0.5)
            for a, b in zip(prev, now):
                self.assertLess(math.dist(a, b), 12.0)
            prev = now

    def test_servo_list_layout_and_clamp(self):
        angles, clamped = servo_list([[45, 45, -50]] * 4)
        self.assertEqual(len(angles), 12)
        self.assertFalse(clamped)
        alpha, beta, gamma = leg_servo_angles([45, 45, -50])
        self.assertEqual(angles[:3], [beta, alpha, gamma])   # Picrawler.set_angle order
        # unreachable foot keeps the last good angles
        last = list(range(12))
        angles, clamped = servo_list([[500, 0, 0]] + [[45, 45, -50]] * 3, last)
        self.assertTrue(clamped)
        self.assertEqual(angles[:3], [0, 1, 2])


if __name__ == "__main__":
    unittest.main()
