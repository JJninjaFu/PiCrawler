"""Dances and tricks (src/picrawler_app/moves.py): safe, in sync with the sim,
and playable on the phone remote. No hardware needed."""

import json
import math
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

from picrawler_app import moves as M
from picrawler_app.gait import Gait

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "remote"))
import controller as C  # noqa: E402
import tricks as T      # noqa: E402

NODE = shutil.which("node")


class MovesAreSafe(unittest.TestCase):
    def test_every_move_passes_the_checks(self):
        for m in M.MOVES.values():
            with self.subTest(move=m.name):
                self.assertEqual(M.check(m), [])

    def test_starts_and_ends_standing(self):
        home = Gait().home_coords()
        for m in M.MOVES.values():
            for coords in (next(m.frames()), list(m.frames())[-1]):
                for c, h in zip(coords, home):
                    self.assertTrue(all(abs(a - b) < 1e-6 for a, b in zip(c, h)), m.name)

    def test_never_more_than_one_foot_up(self):
        for m in M.MOVES.values():
            t = 0.0
            while t <= m.duration:
                _, feet = m.pose(t)
                self.assertLessEqual(sum(f[2] >= M.GROUND for f in feet), 1, f"{m.name} t={t:.2f}")
                t += 0.01

    def test_neutral_matches_the_gait_stand(self):
        self.assertEqual([[round(v, 9) for v in c] for c in M.leg_coords(*M.NEUTRAL)],
                         Gait().home_coords())

    def test_check_catches_a_bad_move(self):
        # lifting a foot without leaning away first must be refused
        m = M.Move("bad", "Bad").to(0.5, feet={M.RF: (0, 0, 20)}).home(0.5)
        self.assertTrue(any("support" in p for p in M.check(m)))
        # two feet up at once too
        m = M.Move("bad2", "Bad").to(0.7, x=-16, y=-16).to(0.5, feet={M.RF: (0, 0, 20), M.LR: (0, 0, 20)}).home()
        self.assertTrue(any("support" in p for p in M.check(m)))

    def test_body_moves_but_planted_feet_stay_put(self):
        # roll right: in the leg frames the right feet come up toward the hips
        body = (0, 0, 0, 10, 0, 0)
        rf, lf, _, _ = M.leg_coords(body, M.NEUTRAL[1])
        self.assertGreater(rf[2], -50)
        self.assertLess(lf[2], -50)
        # turn left: the right front foot swings backward relative to the body
        rf, *_ = M.leg_coords((0, 0, 0, 0, 0, 10), M.NEUTRAL[1])
        self.assertLess(rf[1], 45)

    def test_stopping_part_way_settles_safely(self):
        for m in M.MOVES.values():
            if m.name == "routine":
                continue
            t = 0.0
            while t < m.duration:
                s = T.settle_move(m.pose(t))
                problems = [p for p in M.check(s, dt=0.02, tempo=1.0)]
                self.assertEqual(problems, [], f"stop {m.name} at {t:.1f}s")
                t += 0.25


class SimInSync(unittest.TestCase):
    def test_moves_json_is_up_to_date(self):
        self.assertEqual(M.SIM_JSON.read_text(), M.to_json(),
                         "run: PYTHONPATH=src python3 -m picrawler_app.moves")

    @unittest.skipUnless(NODE, "node not installed")
    def test_js_matches_python(self):
        data = json.loads(M.SIM_JSON.read_text())
        cases = []
        for mv in data["moves"]:
            dur = mv["keys"][-1][0]
            for k in range(25):
                cases.append({"name": mv["name"], "t": dur * k / 24 + (0.013 if k < 24 else 0)})
        runner = r"""
const P = require(process.argv[1]);
const D = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8')), moves = D.moves, stance = D.stance;
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map(c => {
  const m = moves.find(x => x.name === c.name);
  const [b, f] = P.pose(m, c.t);
  return P.legCoords(b, f, stance);
})));
"""
        out = subprocess.run([NODE, "-e", runner, str(ROOT / "sim" / "moves.js"), str(M.SIM_JSON)],
                             input=json.dumps(cases), capture_output=True, text=True, check=True)
        js = json.loads(out.stdout)
        # Python plays from the rounded JSON too, so the comparison is exact
        for c, got in zip(cases, js):
            mv = next(x for x in data["moves"] if x["name"] == c["name"])
            m = M.Move(mv["name"], mv["label"], [(k[0], tuple(k[1]), tuple(map(tuple, k[2])), k[3]) for k in mv["keys"]])
            want = M.leg_coords(*m.pose(c["t"]))
            for a, b in zip(sum(want, []), sum(got, [])):
                self.assertAlmostEqual(a, b, places=6, msg=f"{c}")


class OnTheRemote(unittest.TestCase):
    def setUp(self):
        self.bot = C.FakeCrawler()
        self.ctl = C.Controller(self.bot, dry_run=True, log=lambda m: None).start()

    def tearDown(self):
        self.ctl.shutdown(sit=False)

    def wait(self, cond, timeout):
        t = time.monotonic()
        while time.monotonic() - t < timeout:
            if cond():
                return True
            time.sleep(0.02)
        return False

    def test_buttons_are_listed(self):
        for name, m in M.MOVES.items():
            self.assertEqual(C.ACTIONS[name][0], m.label)
        self.assertIn("dance", C.ACTIONS)   # SunFounder's own still there

    def test_tempo_range(self):
        self.assertAlmostEqual(T.tempo_for(20), 0.5)
        self.assertAlmostEqual(T.tempo_for(100), M.TEMPO_MAX)
        self.assertLess(T.tempo_for(C.SPEED_DEFAULT), 0.75)    # gentle by default

    def test_plays_a_trick_to_the_end(self):
        self.ctl.set_speed(100)
        self.ctl.action("twist", by="JJ")
        self.assertTrue(self.wait(lambda: self.ctl.state()["doing"] == "trick: twist", 2))
        writes = self.bot.writes
        dur = M.MOVES["twist"].duration / T.tempo_for(100)
        self.assertTrue(self.wait(lambda: self.ctl.state()["doing"] == "idle", dur + 3))
        self.assertGreater(self.bot.writes - writes, dur / 0.02 * 0.7)
        self.assertIsNone(self.ctl.state()["error"])
        for c, h in zip(self.bot.current_coord, Gait().home_coords()):
            self.assertLess(math.dist(c, h), 0.5)

    def test_stop_mid_lift_puts_the_foot_down_and_stands(self):
        self.ctl.set_speed(100)
        self.ctl.action("tap_dance", by="JJ")
        # wait until the robot is standing on three feet with the fourth up
        up = lambda: sorted(c[2] for c in self.bot.current_coord)  # noqa: E731
        self.assertTrue(self.wait(lambda: self.bot.writes and up()[2] < -49 and up()[3] > -40, 6))
        self.ctl.stop(by="Michael")
        self.assertTrue(self.wait(lambda: self.ctl.state()["doing"] == "idle", 3))
        for c, h in zip(self.bot.current_coord, Gait().home_coords()):
            self.assertLess(math.dist(c, h), 0.5)


if __name__ == "__main__":
    unittest.main()
