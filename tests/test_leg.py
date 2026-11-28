"""Leg kinematics tests. Standard library only: python -m unittest"""

import math
import random
import unittest

from picrawler_app.leg import (
    DEFAULT, LegAngles, LegGeometry, Unreachable, fk, from_servo, ik,
    joint_positions, reachable, servo_in_limits, to_servo,
)


def close(a, b, tol=1e-6):
    return all(abs(p - q) <= tol for p, q in zip(a, b))


def sunfounder_coord2polar(x, y, z, A=48, B=78, C=33):
    """SunFounder's Picrawler.coord2polar maths, without its clamping."""
    w = math.hypot(x, y)
    v = w - C
    u = math.hypot(z, v)
    beta = math.acos((B**2 + A**2 - u**2) / (2 * B * A))
    alpha = math.atan2(z, v) + math.acos((A**2 + u**2 - B**2) / (2 * A * u))
    gamma = math.atan2(y, x)
    return (90 - math.degrees(alpha), math.degrees(beta) - 90, -(math.degrees(gamma) - 45))


def random_reachable(rng, g=DEFAULT):
    while True:
        p = (rng.uniform(-170, 170), rng.uniform(-170, 170), rng.uniform(-130, 130))
        if reachable(*p, g):
            return p


class TestKnownPoses(unittest.TestCase):
    def test_straight_leg(self):
        a = ik(DEFAULT.coxa + DEFAULT.femur + DEFAULT.tibia, 0, 0)
        self.assertTrue(close(a.as_tuple(), (0, 0, 180), 1e-3))

    def test_right_angle_knee(self):
        # femur level, tibia straight down
        g = DEFAULT
        a = ik(g.coxa + g.femur, 0, -g.tibia)
        self.assertTrue(close(a.as_tuple(), (0, 0, 90), 1e-6))

    def test_yaw(self):
        a = ik(0, 100, -40)
        self.assertAlmostEqual(a.hip_yaw, 90)
        a = ik(-50, -50, -40)
        self.assertAlmostEqual(a.hip_yaw, -135)

    def test_knee_is_up(self):
        # SunFounder's default stand pose: foot at (60, 0, -30)
        a = ik(60, 0, -30)
        hip, femur_axis, knee, foot = joint_positions(a)
        # knee sits above the straight line from femur axis to foot
        t = (knee[0] - femur_axis[0]) / (foot[0] - femur_axis[0])
        line_z = femur_axis[2] + t * (foot[2] - femur_axis[2])
        self.assertGreater(knee[2], line_z)


class TestRoundTrip(unittest.TestCase):
    def test_fk_of_ik(self):
        rng = random.Random(1)
        for _ in range(2000):
            p = random_reachable(rng)
            self.assertTrue(close(fk(ik(*p)), p, 1e-6), p)

    def test_segment_lengths_preserved(self):
        rng = random.Random(2)
        g = DEFAULT
        for _ in range(300):
            hip, f, k, foot = joint_positions(ik(*random_reachable(rng)))
            self.assertAlmostEqual(math.dist(hip, f), g.coxa)
            self.assertAlmostEqual(math.dist(f, k), g.femur)
            self.assertAlmostEqual(math.dist(k, foot), g.tibia)

    def test_other_geometry(self):
        g = LegGeometry(coxa=20, femur=60, tibia=60)
        rng = random.Random(3)
        for _ in range(500):
            p = random_reachable(rng, g)
            self.assertTrue(close(fk(ik(*p, g), g), p, 1e-6), p)


class TestWorkspace(unittest.TestCase):
    def test_too_far(self):
        with self.assertRaises(Unreachable):
            ik(200, 0, 0)

    def test_too_close(self):
        # inside the fold radius |tibia - femur| = 30 mm around the femur axis
        with self.assertRaises(Unreachable):
            ik(DEFAULT.coxa + 10, 0, 0)

    def test_on_yaw_axis(self):
        with self.assertRaises(Unreachable):
            ik(0, 0, -80)
        self.assertFalse(reachable(0, 0, -80))

    def test_edge_noise_is_clamped(self):
        g = DEFAULT
        a = ik(g.coxa + g.reach_max + 1e-8, 0, 0)
        self.assertAlmostEqual(a.knee, 180, places=3)

    def test_bad_geometry(self):
        with self.assertRaises(ValueError):
            LegGeometry(femur=0)


class TestSunFounderConvention(unittest.TestCase):
    def test_matches_library(self):
        rng = random.Random(4)
        for _ in range(2000):
            p = random_reachable(rng)
            # SunFounder clamps the femur-to-foot distance to 30..91.58 mm
            r = math.hypot(p[0], p[1]) - DEFAULT.coxa
            if not 31 < math.hypot(r, p[2]) < 91:
                continue
            ours = to_servo(ik(*p))
            theirs = sunfounder_coord2polar(*p)
            # gamma can differ by 360 when atan2 wraps
            d_gamma = (ours[2] - theirs[2] + 180) % 360 - 180
            self.assertTrue(close(ours[:2], theirs[:2], 1e-6), p)
            self.assertAlmostEqual(d_gamma, 0, places=6)

    def test_servo_round_trip(self):
        a = LegAngles(12.5, -30.0, 75.0)
        self.assertTrue(close(from_servo(*to_servo(a)).as_tuple(), a.as_tuple()))

    def test_stand_pose_in_limits(self):
        self.assertTrue(servo_in_limits(*to_servo(ik(60, 0, -30))))
        self.assertFalse(servo_in_limits(-20, 0, 0))  # alpha below -10
        self.assertFalse(servo_in_limits(0, 0, 70))  # gamma past 60


if __name__ == "__main__":
    unittest.main()
