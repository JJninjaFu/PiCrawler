# PiCrawler Project

JJ & Michael's SunFounder PiCrawler (4-legged spider robot) on a Raspberry Pi 5.

## Layout
- `setup/` - one-time setup scripts for the Pi
- `src/picrawler_app/` - our robot programs
- `remote/` - phone remote: `sudo python3 remote/server.py`, then open http://picrawler.local:8080 (see `remote/README.md`)
  - away from home: `sudo bash setup/spidey-wifi.sh` once gives Spidey its own Wi-Fi and starts the remote at power-on
- `tests/` - tests (runnable without hardware)
- `logs/` - install/run logs (not tracked in git)

SunFounder libraries live in `~/sunfounder/` of the user who ran sudo (robot-hat, vilib, picrawler).

## Setup
```bash
sudo bash setup/install_sunfounder.sh
sudo reboot
```

## Leg kinematics
`src/picrawler_app/leg.py` is plain Python (standard library only), so the robot and the simulator can share it.

- `ik(x, y, z)` gives the joint angles (hip yaw, femur pitch, knee) that put a foot at a point in the leg frame (mm, +x out from the body, +z up). It raises `Unreachable` outside the workspace.
- `fk(angles)` and `joint_positions(angles)` go the other way (the second is for drawing the leg).
- `to_servo` / `from_servo` convert to and from SunFounder's `(alpha, beta, gamma)` servo angles, and `servo_in_limits` checks the library's limits.
- `LegGeometry` holds the segment lengths. The defaults (coxa 33, femur 48, tibia 78 mm) are SunFounder's constants; measure the real robot to confirm.

## 3D simulator
`sim/index.html` is a browser simulator (three.js r128 from cdnjs, no build step). Live at https://jjninjafu.github.io/PiCrawler/sim/ once GitHub Pages is on (Settings > Pages > Deploy from a branch > `main`, `/ (root)`). Locally: `python3 -m http.server` in the repo root, then open http://localhost:8000/sim/ (`file://` won't load `leg.js`).

- **Walk**: left stick (or WASD, gamepad left stick) moves and strafes, right stick (Q/E, arrows, gamepad right stick) turns. Creep (one leg at a time) or Trot (diagonal pairs), Wave, and a Demo that drives itself. Settings has body height, foot spread, stride, turn, lift and cycle time.
- **Joints**: one slider per servo in SunFounder's alpha/beta/gamma, limited to the library's ranges. "Copy angles" copies all 12 as JSON.
- The Angles panel shows each leg's servo angles live; red means past a servo limit or out of reach.
- `sim/leg.js` is a port of `leg.py`. **Change both together**: `tests/test_leg_js.py` runs the JS under Node and checks it against the Python (skipped without Node).
- The robot model is the full PiCrawler CAD assembly (plates, brackets, servos, horns, screws, Pi 5, Robot HAT, camera, HC-SR04, battery) from the MIT-licensed FreeCAD model in [SpiritualCreations42/PiCrawler-Upgrades](https://github.com/SpiritualCreations42/PiCrawler-Upgrades), converted to `sim/picrawler-model.bin` (1.8 MB gzipped) by `sim/tools/`. Each part rides the joint it is bolted to, so the legs move like the real robot. The CAD confirms SunFounder's leg lengths (coxa 32.7, femur 48.2, tibia 77.3 mm) and the 77 mm hip square. If the file fails to load, a simple built-in model is shown.
- Still to check on the real robot: leg order (RF, LF, LR, RR like SunFounder's library) and which way positive gamma turns.
- Test hook: `window.__sim.sim(seconds, {fwd, str, turn})` steps headless, `__sim.frame()` renders.

## Dances and tricks
`src/picrawler_app/moves.py` holds our own moves as keyframed poses: Groove, Twist, Hula, Headbang, Tap dance, Wave combo, Victory, and a Full routine that chains them (about a minute). A pose is the body's offset and tilt (x, y, z, roll, pitch, yaw) plus an offset per foot; feet on the ground stay planted while the body moves.

- `check(move)` samples a move at 100 Hz and refuses it unless every foot is reachable, every servo stays 3 degrees inside SunFounder's limits, no servo moves faster than 300 degrees a second at the fastest tempo, and the body's centre stays at least 15 mm inside the feet that are on the ground. So at most one foot is ever up, and only after the body has leaned off it. `tests/test_moves.py` runs this on every move.
- To add a move: write a function like `groove()` with `Move.to(seconds, x=..., roll=..., feet={RF: (dx, dy, dz)})`, use `_lift`/`_drop` for any foot that leaves the ground, end with `.home()`, add it to `MOVES`, then run `PYTHONPATH=src python3 -m picrawler_app.moves` to check it and regenerate `sim/moves.json`.
- In the sim: the **Dance** button lists the moves with a tempo slider. On the phone remote they are extra trick buttons.

## Tests
No hardware needed: `python3 -m unittest` (or `pytest`) from the repo root.

## Status
- [x] Pi set up (Raspberry Pi OS trixie, Python 3.13)
- [x] SunFounder libraries installed (robot-hat 2.5.8, vilib 0.4.0, picrawler 2.1.4)
- [ ] Robot assembled
- [ ] Servos calibrated
