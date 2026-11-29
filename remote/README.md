# Phone remote

Drive Spidey from a phone browser: two floating sticks (each appears under your thumb), buttons for tricks, a speed slider, a big STOP, and the live camera. No app, nothing to install on the phone.

## Controls

- **Left stick (yellow): walk.** Push any way to walk that way: forward, back, sideways, or any diagonal, faster the further you push.
- **Right stick (orange, over the bottom right of the camera): rotate.** Left/right only. Use it on its own to spin in place, or together with the left stick to walk and turn at the same time.
- **walk: smooth / classic** switches the walking style:
  - *smooth* (default) is our own gait (`src/picrawler_app/gait.py`, ported from the sim). It can strafe and rotate at once. One foot is up at a time (creep): right rear, right front, left rear, left front. The body sways to keep its weight over the three feet on the ground (left while the right feet step, right while the left feet step, and forward/back a little), and it leans in before the first step and back to centre after the last.
  - *classic* is SunFounder's built-in forward/back/turn moves, as before. They can't strafe, so a sideways push turns. Use it if smooth misbehaves.
- **speed** is gentle (40) at start. In smooth mode it sets the step rhythm: 20 is 3.2 s per full cycle of all four legs, 100 is 2.0 s. Strides are 70 mm forward, 60 mm back and 40 mm sideways at full stick.
- **Our dances** (Groove, Twist, Hula, Headbang, Tap dance, Wave combo, Victory, Full routine) come after SunFounder's tricks. They play through the same 50 Hz rate-limited servo path as smooth mode, and the speed slider sets their tempo: 40 plays them at about two thirds of their designed pace, 100 at 1.2x. Preview them in the sim first (Dance button).
- **colours: fixed / raw** swaps red and blue in the camera feed. Fixed is the default because the feed came out blue on the robot.

## Start it (on the Pi)

```bash
cd ~/PiCrawler
sudo python3 remote/server.py
```

It prints the addresses to open, for example:

```
http://picrawler.local:8080
http://192.168.1.42:8080
```

Open one on any phone on the same Wi-Fi. Sideways, the controls are on the left and the camera on the right; upright, the camera is on top. Ctrl+C stops the server, and the robot sits down first.

Run it with `sudo` the same way you ran SunFounder's calibration (`examples/0_calibration.py`), because the servo offsets are saved in the home folder of whoever ran it (`~/.config/.picrawler.config`).

Options:

| Flag | What it does |
|------|--------------|
| `--port 8080` | Port to serve on |
| `--dry-run` | No servos; a moving test card instead of the camera. Works on any computer. |
| `--no-camera` | Skip the camera (saves CPU) |
| `--no-sit` | Don't sit down when the server stops |
| `--no-swap-rb` | Start with camera colours raw (no red/blue swap) |
| `--ev 0.5` | Camera brightness in stops, -2 to 2 |

If the `picrawler` library isn't installed, it falls back to dry run on its own and says so.

## Two phones at once

JJ and Michael can both open it at the same time. Both see the camera and both can drive.

- The newest command wins. A trick button cancels a walk, and pushing the stick cancels a trick.
- STOP from either phone always works, and it holds: a phone that was already holding the stick has to let go and push again to keep walking. That phone's screen says who stopped it.
- The page asks "Who's driving?" the first time and each person types their name, so you always know who drove. Tap the phones count in the top bar to change it. The bottom of the video shows who sent the last command by name.

## Safety

- **Dead man:** the phone repeats the joystick every 0.15 s. If the Pi hears nothing for 0.7 s (phone locked, Wi-Fi dropped, app switched), Spidey stops walking.
- **STOP**: in smooth mode the robot freezes within 20 ms and puts any lifted foot straight down. During one of our dances, a lifted foot goes back down on its spot while the body is still leaned off it, then the body returns to the normal stand with all four feet down. In classic mode it takes effect after the leg move in progress.
- **Smooth mode limits:** every foot target is checked against the leg's reach and SunFounder's servo limits, and no servo is allowed to move faster than 428 degrees a second (SunFounder's own servo limit; the gait stays under it even at speed 100, so the limit is only a safety net). Every 10 s of walking the console prints `gait timing`: how long a servo write takes and how many 20 ms ticks ran late. If `late_pct` is high, the Pi can't keep up and that alone would make the walk stutter. Servo angles go through `Picrawler.servo_write_all`, so your calibration offsets are applied.
- **Getting into smooth mode** from a SunFounder pose (sitting, or SunFounder's stand, which has two feet tucked in) raises the body in place, then moves each foot that is off its spot with a lift, one foot at a time, so no loaded foot gets dragged.
- The battery voltage is in the top bar; it turns orange under 7.0 V and red under 6.6 V (two 18650 cells).
- Anyone on the same Wi-Fi who knows the address can drive it. There is no password.

## Keyboard (laptop)

W/S or up/down for forward and back, A/D sideways, Q/E or left/right to rotate, Space to stop, 1 to 9 for the trick buttons.

## Files

- `server.py` web server (standard library only)
- `controller.py` the one thread that moves the robot, the stop logic and the button list (`ACTIONS`)
- `camera.py` shared MJPEG stream: one encoder for all viewers, and only while someone is watching. It also loosens vilib's 60 fps setting so auto exposure can use up to 1/10 s indoors.
- `../src/picrawler_app/gait.py` the strafe/rotate gait (`../tests/test_gait.py` checks every stick combination stays reachable and inside the servo limits)
- `tricks.py` plays our dances (`../src/picrawler_app/moves.py`) on the robot thread
- `static/index.html` the phone page
- `../tests/test_remote.py` hardware-free tests (`python3 -m unittest`)

## What has and hasn't been tested

Classic mode, the camera and the multi-phone rules have run on the real robot. Everything else was tested in the cloud with `--dry-run` and the unit tests.

Not tested on the robot yet:

- Smooth mode. First time: keep a hand near it, start at speed 40, and try each direction slowly. If a leg looks wrong, press STOP and switch to classic.
- The camera colour swap and exposure change (red/blue swapped in our encoder; exposure through `Vilib.set_controls`).
- The battery voltage thresholds.
- Our dances. First time: speed 20 or 40, one move at a time, hand near the robot. The stability check assumes the weight is centred on the body; if it tips toward a lifted leg, `SHIFT` in `moves.py` (how far the body leans first) is the number to raise.
