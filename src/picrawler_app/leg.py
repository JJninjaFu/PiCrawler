"""Inverse and forward kinematics for one PiCrawler leg.

Plain Python (only ``math``), no hardware needed.

Leg frame (millimetres, origin at the hip yaw axis):
    +x  straight out from the body along the leg's neutral direction
    +y  sideways, so that a positive hip yaw swings the leg toward +y
    +z  up (a foot on the ground under a standing robot has z < 0)

Joints, as geometric angles in degrees:
    hip_yaw      rotation about z; 0 points the leg along +x
    femur_pitch  femur elevation above horizontal; positive lifts the knee
    knee         interior angle between femur and tibia; 180 is a straight leg

The knee always solves "knee up" (knee above the line from hip to foot),
which is how a spider leg and the SunFounder library both bend.

Default lengths are SunFounder's own constants (``Picrawler.A/B/C`` in
sunfounder/picrawler): coxa 33, femur 48, tibia 78 mm. They should be
checked against the assembled robot.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


class Unreachable(ValueError):
    """The requested foot position is outside the leg's workspace."""


@dataclass(frozen=True)
class LegGeometry:
    coxa: float = 33.0   # hip yaw axis to femur pitch axis (horizontal)
    femur: float = 48.0  # femur pitch axis to knee
    tibia: float = 78.0  # knee to foot tip

    def __post_init__(self):
        if self.coxa < 0 or self.femur <= 0 or self.tibia <= 0:
            raise ValueError("femur and tibia must be positive, coxa not negative")

    @property
    def reach_min(self) -> float:
        """Shortest femur-axis-to-foot distance (knee fully folded)."""
        return abs(self.femur - self.tibia)

    @property
    def reach_max(self) -> float:
        """Longest femur-axis-to-foot distance (leg straight)."""
        return self.femur + self.tibia


DEFAULT = LegGeometry()


@dataclass(frozen=True)
class LegAngles:
    hip_yaw: float
    femur_pitch: float
    knee: float

    def as_tuple(self):
        return (self.hip_yaw, self.femur_pitch, self.knee)


def _planar(x: float, y: float, z: float, g: LegGeometry):
    """Distance from the femur axis to the foot, in the leg's vertical plane."""
    r = math.hypot(x, y) - g.coxa  # horizontal, measured from the femur axis
    return r, z, math.hypot(r, z)


def reachable(x: float, y: float, z: float, g: LegGeometry = DEFAULT, tol: float = 1e-9) -> bool:
    if math.hypot(x, y) < 1e-9:
        return False  # straight down the yaw axis: yaw is undefined
    _, _, d = _planar(x, y, z, g)
    return g.reach_min - tol <= d <= g.reach_max + tol


def ik(x: float, y: float, z: float, g: LegGeometry = DEFAULT) -> LegAngles:
    """Joint angles that put the foot at (x, y, z) in the leg frame.

    Raises ``Unreachable`` if the point is out of reach. Points a hair outside
    (floating point noise at full stretch or full fold) are clamped.
    """
    if math.hypot(x, y) < 1e-9:
        raise Unreachable("foot on the hip yaw axis: yaw is undefined")
    yaw = math.atan2(y, x)
    r, h, d = _planar(x, y, z, g)
    eps = 1e-6
    if d < g.reach_min - eps or d > g.reach_max + eps:
        raise Unreachable(
            f"foot ({x:.1f}, {y:.1f}, {z:.1f}) is {d:.1f} mm from the femur axis; "
            f"reach is {g.reach_min:.1f} to {g.reach_max:.1f} mm"
        )
    if d < 1e-9:
        raise Unreachable("foot on the femur axis: pitch is undefined")
    A, B = g.femur, g.tibia
    cos_knee = (A * A + B * B - d * d) / (2 * A * B)
    knee = math.acos(max(-1.0, min(1.0, cos_knee)))
    cos_off = (A * A + d * d - B * B) / (2 * A * d)
    off = math.acos(max(-1.0, min(1.0, cos_off)))  # femur above the hip-foot line
    pitch = math.atan2(h, r) + off
    return LegAngles(math.degrees(yaw), math.degrees(pitch), math.degrees(knee))


def joint_positions(angles: LegAngles, g: LegGeometry = DEFAULT):
    """Hip, femur axis, knee and foot positions (leg frame), for drawing."""
    yaw = math.radians(angles.hip_yaw)
    pitch = math.radians(angles.femur_pitch)
    tib = pitch - (math.pi - math.radians(angles.knee))  # tibia direction
    r_knee = g.coxa + g.femur * math.cos(pitch)
    z_knee = g.femur * math.sin(pitch)
    r_foot = r_knee + g.tibia * math.cos(tib)
    z_foot = z_knee + g.tibia * math.sin(tib)
    c, s = math.cos(yaw), math.sin(yaw)

    def p(r, z):
        return (r * c, r * s, z)

    return [(0.0, 0.0, 0.0), p(g.coxa, 0.0), p(r_knee, z_knee), p(r_foot, z_foot)]


def fk(angles: LegAngles, g: LegGeometry = DEFAULT):
    """Foot position (x, y, z) for the given joint angles."""
    return joint_positions(angles, g)[-1]


# --- SunFounder servo convention -------------------------------------------
# Picrawler.coord2polar returns [alpha, beta, gamma] where
#   alpha = 90 - femur_pitch      (femur servo)
#   beta  = knee - 90             (tibia servo)
#   gamma = 45 - hip_yaw          (hip servo)
# Its leg frame has the 45 degree mount angle folded into gamma, so a leg
# pointing straight out diagonally is gamma = 0.
#
# Servo limits come from Picrawler.limit_angle. Note the library sends each
# leg to the servos as [beta, alpha, gamma] (see do_action), so limit_angle's
# first limit (-90..90) applies to beta and its second (-10..90) to alpha.

SERVO_LIMITS = {"alpha": (-10.0, 90.0), "beta": (-90.0, 90.0), "gamma": (-60.0, 60.0)}


def to_servo(angles: LegAngles):
    """Geometric angles -> SunFounder (alpha, beta, gamma) in degrees."""
    return (90.0 - angles.femur_pitch, angles.knee - 90.0, 45.0 - angles.hip_yaw)


def from_servo(alpha: float, beta: float, gamma: float) -> LegAngles:
    """SunFounder (alpha, beta, gamma) -> geometric angles."""
    return LegAngles(45.0 - gamma, 90.0 - alpha, beta + 90.0)


def servo_in_limits(alpha: float, beta: float, gamma: float) -> bool:
    vals = {"alpha": alpha, "beta": beta, "gamma": gamma}
    return all(lo <= vals[k] <= hi for k, (lo, hi) in SERVO_LIMITS.items())
