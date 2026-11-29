/* Leg kinematics for one PiCrawler leg: a line-for-line port of
 * src/picrawler_app/leg.py. Keep the two in sync; tests/test_leg_js.py runs
 * this file under Node and compares it with the Python on random points.
 *
 * Leg frame (mm, origin at the hip yaw axis): +x out along the leg's neutral
 * direction, +y sideways (positive hip yaw swings toward +y), +z up.
 * Angles in degrees: hip_yaw, femur_pitch (above horizontal), knee (interior,
 * 180 = straight). Knee always solves "knee up".
 *
 * Works as a browser script (window.PiLeg) and as a CommonJS module.
 */
(function (root) {
  'use strict';
  const D = 180 / Math.PI;

  class Unreachable extends Error {}

  function geometry(coxa = 33, femur = 48, tibia = 78) {
    if (coxa < 0 || femur <= 0 || tibia <= 0) throw new Error('femur and tibia must be positive, coxa not negative');
    return { coxa, femur, tibia, reachMin: Math.abs(femur - tibia), reachMax: femur + tibia };
  }
  const DEFAULT = geometry();

  function planar(x, y, z, g) {
    const r = Math.hypot(x, y) - g.coxa;
    return [r, z, Math.hypot(r, z)];
  }

  function reachable(x, y, z, g = DEFAULT, tol = 1e-9) {
    if (Math.hypot(x, y) < 1e-9) return false;
    const d = planar(x, y, z, g)[2];
    return g.reachMin - tol <= d && d <= g.reachMax + tol;
  }

  const clamp1 = v => Math.max(-1, Math.min(1, v));

  /* Returns {hip_yaw, femur_pitch, knee}; throws Unreachable. */
  function ik(x, y, z, g = DEFAULT) {
    if (Math.hypot(x, y) < 1e-9) throw new Unreachable('foot on the hip yaw axis: yaw is undefined');
    const yaw = Math.atan2(y, x);
    const [r, h, d] = planar(x, y, z, g);
    const eps = 1e-6;
    if (d < g.reachMin - eps || d > g.reachMax + eps)
      throw new Unreachable(`foot is ${d.toFixed(1)} mm from the femur axis; reach is ${g.reachMin.toFixed(1)} to ${g.reachMax.toFixed(1)} mm`);
    if (d < 1e-9) throw new Unreachable('foot on the femur axis: pitch is undefined');
    const A = g.femur, B = g.tibia;
    const knee = Math.acos(clamp1((A * A + B * B - d * d) / (2 * A * B)));
    const off = Math.acos(clamp1((A * A + d * d - B * B) / (2 * A * d)));
    const pitch = Math.atan2(h, r) + off;
    return { hip_yaw: yaw * D, femur_pitch: pitch * D, knee: knee * D };
  }

  /* Hip, femur axis, knee, foot as [x, y, z] in the leg frame. */
  function jointPositions(a, g = DEFAULT) {
    const yaw = a.hip_yaw / D, pitch = a.femur_pitch / D;
    const tib = pitch - (Math.PI - a.knee / D);
    const rK = g.coxa + g.femur * Math.cos(pitch), zK = g.femur * Math.sin(pitch);
    const rF = rK + g.tibia * Math.cos(tib), zF = zK + g.tibia * Math.sin(tib);
    const c = Math.cos(yaw), s = Math.sin(yaw);
    const p = (r, z) => [r * c, r * s, z];
    return [[0, 0, 0], p(g.coxa, 0), p(rK, zK), p(rF, zF)];
  }

  const fk = (a, g = DEFAULT) => jointPositions(a, g)[3];

  /* SunFounder servo convention (see leg.py):
   * alpha = 90 - femur_pitch, beta = knee - 90, gamma = 45 - hip_yaw */
  const SERVO_LIMITS = { alpha: [-10, 90], beta: [-90, 90], gamma: [-60, 60] };
  const toServo = a => [90 - a.femur_pitch, a.knee - 90, 45 - a.hip_yaw];
  const fromServo = (alpha, beta, gamma) => ({ hip_yaw: 45 - gamma, femur_pitch: 90 - alpha, knee: beta + 90 });
  function servoInLimits(alpha, beta, gamma) {
    const v = { alpha, beta, gamma };
    return Object.keys(SERVO_LIMITS).every(k => SERVO_LIMITS[k][0] <= v[k] && v[k] <= SERVO_LIMITS[k][1]);
  }

  const api = { Unreachable, geometry, DEFAULT, reachable, ik, jointPositions, fk, SERVO_LIMITS, toServo, fromServo, servoInLimits };
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.PiLeg = api;
})(typeof self !== 'undefined' ? self : this);
