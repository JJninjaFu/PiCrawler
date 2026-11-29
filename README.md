# PiCrawler Project

JJ & Michael's SunFounder PiCrawler (4-legged spider robot) on a Raspberry Pi 5.

## Layout
- `setup/` - one-time setup scripts for the Pi
- `src/picrawler_app/` - our robot programs
- `remote/` - phone remote: `sudo python3 remote/server.py`, then open http://picrawler.local:8080 (see `remote/README.md`)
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

## Tests
No hardware needed: `python3 -m unittest` (or `pytest`) from the repo root.

## Status
- [x] Pi set up (Raspberry Pi OS trixie, Python 3.13)
- [x] SunFounder libraries installed (robot-hat 2.5.8, vilib 0.4.0, picrawler 2.1.4)
- [ ] Robot assembled
- [ ] Servos calibrated
