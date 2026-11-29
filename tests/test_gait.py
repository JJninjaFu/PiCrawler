"""Strafe/rotate gait tests. Standard library only: python3 -m unittest"""

import itertools
import math
import unittest

from picrawler_app.gait import GAITS, Gait, Settings, leg_servo_angles, servo_list
from picrawler_app.leg import servo_in_limits

DT = 0.02
COMMANDS = [(f, s, t) for f, s, t in itertools.product((-1, -0.5, 0, 0.5, 1), repeat=3)]


def run(g, seconds, cmd):
    out = []
    for _ in range(int(seconds / DT)):
        out.append(g.step(DT, *cmd))
    return out


class GaitTest(unittest.TestCase):
    def test_home_is_sunfounder_stand(self):
        g = Gait()
        self.assertEqual(g.leg_coords(), [[45, 45, -50]] * 4)
        # home pose = SunFounder's X_DEFAULT/Y_DEFAULT/Z_DEFAULT, gamma 0
        a = leg_servo_angles([45, 45, -50])
        self.assertAlmostEqual(a[2], 0.0, places=6)

    def test_every_command_reachable_and_in_limits(self):
        for kind in GAITS:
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
            for v, h in zip(c, (45, 45, -50)):
                self.assertAlmostEqual(v, h, delta=1.0)

    def test_no_jumps_when_starting_again(self):
        g = Gait()
        run(g, 2, (1, 0, 0))
        run(g, 2 * g.s.cycle + 0.5, (0, 0, 0))
        self.assertTrue(g.settled)
        prev = g.leg_coords()
        for _ in range(int(4 / DT)):
            now = g.step(DT, 0.3, -1, 0.5)
            for a, b in zip(prev, now):
                self.assertLess(math.dist(a, b), 6.0)   # mm per 20 ms tick (normal swing peaks ~4)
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
