"""Check that sim/leg.js (the browser simulator's copy of the leg math) agrees
with src/picrawler_app/leg.py. Runs the JS under Node; skipped if Node is not
installed (the Pi doesn't need it)."""

import json
import random
import shutil
import subprocess
import unittest
from pathlib import Path

from picrawler_app.leg import (
    LegAngles, LegGeometry, Unreachable, fk, from_servo, ik, joint_positions,
    reachable, servo_in_limits, to_servo,
)

LEG_JS = Path(__file__).resolve().parent.parent / "sim" / "leg.js"
NODE = shutil.which("node")

RUNNER = r"""
const L = require(process.argv[1]);
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = cases.map(c => {
  const g = L.geometry(...c.g);
  let ik = null;
  try { const a = L.ik(...c.p, g); ik = [a.hip_yaw, a.femur_pitch, a.knee]; }
  catch (e) { if (!(e instanceof L.Unreachable)) throw e; }
  const a = { hip_yaw: c.a[0], femur_pitch: c.a[1], knee: c.a[2] };
  const fa = L.fromServo(...c.s);
  return {
    ik, reach: L.reachable(...c.p, g), joints: L.jointPositions(a, g),
    servo: L.toServo(a), from: [fa.hip_yaw, fa.femur_pitch, fa.knee],
    lim: L.servoInLimits(...c.s),
  };
});
process.stdout.write(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node not installed")
class TestJsMatchesPython(unittest.TestCase):
    def test_random_points(self):
        rng = random.Random(7)
        geos = [(33, 48, 78), (20, 60, 90), (0, 50, 50)]
        cases = []
        for i in range(600):
            g = geos[i % len(geos)]
            p = (rng.uniform(-170, 170), rng.uniform(-170, 170), rng.uniform(-130, 130))
            a = (rng.uniform(-90, 90), rng.uniform(-90, 90), rng.uniform(10, 180))
            s = (rng.uniform(-100, 100), rng.uniform(-100, 100), rng.uniform(-70, 70))
            cases.append({"g": g, "p": p, "a": a, "s": s})
        res = subprocess.run(
            [NODE, "-e", RUNNER, str(LEG_JS)], input=json.dumps(cases),
            capture_output=True, text=True, check=True,
        )
        out = json.loads(res.stdout)
        n_reach = 0
        for c, js in zip(cases, out):
            g = LegGeometry(*c["g"])
            try:
                want = ik(*c["p"], g).as_tuple()
                n_reach += 1
            except Unreachable:
                want = None
            if want is None:
                self.assertIsNone(js["ik"], c)
            else:
                self.assertIsNotNone(js["ik"], c)
                for w, j in zip(want, js["ik"]):
                    self.assertAlmostEqual(w, j, places=9)
            self.assertEqual(reachable(*c["p"], g), js["reach"])
            a = LegAngles(*c["a"])
            for pw, pj in zip(joint_positions(a, g), js["joints"]):
                for w, j in zip(pw, pj):
                    self.assertAlmostEqual(w, j, places=9)
            for w, j in zip(to_servo(a), js["servo"]):
                self.assertAlmostEqual(w, j, places=9)
            for w, j in zip(from_servo(*c["s"]).as_tuple(), js["from"]):
                self.assertAlmostEqual(w, j, places=9)
            self.assertEqual(servo_in_limits(*c["s"]), js["lim"])
        self.assertGreater(n_reach, 50)  # make sure both branches got exercised


if __name__ == "__main__":
    unittest.main()
