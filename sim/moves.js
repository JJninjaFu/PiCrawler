/* Plays the keyframed tricks from sim/moves.json (generated from
 * src/picrawler_app/moves.py). pose() and legCoords() are ports of
 * Move.pose and moves.leg_coords; tests/test_moves.py runs this file under
 * Node and compares it with the Python. Keep the two in sync.
 *
 * Works as a browser script (window.PiMoves) and as a CommonJS module.
 */
(function (root) {
  'use strict';
  const HALF_SIDE = 38.5;
  const LEGS = [[1, 1], [-1, 1], [-1, -1], [1, -1]];   // RF, LF, LR, RR: sx, sy
  const R = Math.PI / 180;

  // move: {keys: [[t, body6, feet4x3, ease], ...]} -> [body6, feet4x3] at time t
  function pose(move, t) {
    const k = move.keys;
    if (t <= 0) return [k[0][1], k[0][2]];
    if (t >= k[k.length - 1][0]) return [k[k.length - 1][1], k[k.length - 1][2]];
    let lo = 0, hi = k.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (k[mid][0] <= t) lo = mid; else hi = mid; }
    const [t0, b0, f0] = k[lo], [t1, b1, f1, ease] = k[hi];
    let u = (t - t0) / (t1 - t0);
    if (ease === 'smooth') u = u * u * (3 - 2 * u);
    const mix = (a, b) => a + (b - a) * u;
    return [b0.map((a, i) => mix(a, b1[i])), f0.map((p, i) => p.map((a, j) => mix(a, f1[i][j])))];
  }

  // body -> ground rotation: yaw about z, then pitch about x, then roll about y
  function rotMatrix(roll, pitch, yaw) {
    const [cr, sr, cp, sp, cw, sw] = [Math.cos(roll * R), Math.sin(roll * R), Math.cos(pitch * R),
      Math.sin(pitch * R), Math.cos(yaw * R), Math.sin(yaw * R)];
    const Rz = [[cw, -sw, 0], [sw, cw, 0], [0, 0, 1]];
    const Rx = [[1, 0, 0], [0, cp, -sp], [0, sp, cp]];
    const Ry = [[cr, 0, sr], [0, 1, 0], [-sr, 0, cr]];
    const mul = (A, B) => A.map((row, i) => [0, 1, 2].map(j => row.reduce((s, _, k) => s + A[i][k] * B[k][j], 0)));
    return mul(mul(Rz, Rx), Ry);
  }

  // pose -> foot targets in each leg frame (what leg.js ik() takes), SunFounder order
  // stance: home foot at (x, y) in each leg frame with the hips height above the floor
  function legCoords(body, feet, stance = { height: 50, x: 60, y: 45 }) {
    const { height } = stance;
    const [x, y, z, roll, pitch, yaw] = body;
    const M = rotMatrix(roll, pitch, yaw);
    const c = [x, y, height + z];
    return LEGS.map(([sx, sy], i) => {
      const p = [sx * (HALF_SIDE + stance.x) + feet[i][0], sy * (HALF_SIDE + stance.y) + feet[i][1], feet[i][2]];
      const v = p.map((a, j) => a - c[j]);
      const b = [0, 1, 2].map(j => M[0][j] * v[0] + M[1][j] * v[1] + M[2][j] * v[2]);
      return [sx * (b[0] - sx * HALF_SIDE), sy * (b[1] - sy * HALF_SIDE), b[2]];
    });
  }

  const duration = move => move.keys[move.keys.length - 1][0];
  const api = { pose, legCoords, duration, rotMatrix };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.PiMoves = api;
})(typeof window !== 'undefined' ? window : this);
