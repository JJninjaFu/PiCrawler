# Phone remote

Drive Spidey from a phone browser: a floating joystick (it appears under your thumb) to walk and turn, buttons for tricks, a speed slider, a big STOP, and the live camera. No app, nothing to install on the phone.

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

If the `picrawler` library isn't installed, it falls back to dry run on its own and says so.

## Two phones at once

JJ and Michael can both open it at the same time. Both see the camera and both can drive.

- The newest command wins. A trick button cancels a walk, and pushing the stick cancels a trick.
- STOP from either phone always works, and it holds: a phone that was already holding the stick has to let go and push again to keep walking. That phone's screen says who stopped it.
- The page asks "Who's driving?" the first time and each person types their name, so you always know who drove. Tap the phones count in the top bar to change it. The bottom of the video shows who sent the last command by name.

## Safety

- **Dead man:** the phone repeats the joystick every 0.15 s. If the Pi hears nothing for 0.7 s (phone locked, Wi-Fi dropped, app switched), Spidey stops walking.
- **STOP** takes effect after the leg move in progress (moves are played one step at a time, not a whole gait cycle).
- The battery voltage is in the top bar; it turns orange under 7.0 V and red under 6.6 V (two 18650 cells).
- Anyone on the same Wi-Fi who knows the address can drive it. There is no password.

## Keyboard (laptop)

W A S D or arrows to drive, Space to stop, 1 to 9 for the trick buttons.

## Files

- `server.py` web server (standard library only)
- `controller.py` the one thread that moves the robot, the stop logic and the button list (`ACTIONS`)
- `camera.py` shared MJPEG stream: one encoder for all viewers, and only while someone is watching
- `static/index.html` the phone page
- `../tests/test_remote.py` hardware-free tests (`python3 -m unittest`)

## What has and hasn't been tested

Tested in the cloud with `--dry-run`: the unit tests, and two emulated phones (portrait and landscape) driving, stopping each other and watching the stream together, plus three simultaneous stream viewers.

Not tested yet, because the robot isn't built:

- Real servo moves through SunFounder's `Picrawler` (the gait and trick names come from its `MoveList`).
- The real camera through `vilib` (we read `Vilib.img` and encode it ourselves rather than using vilib's own port 9000 server).
- `robot_hat.utils.get_battery_voltage()` and the voltage thresholds.
- Speed: the slider goes 20 to 100 and is passed straight to SunFounder's `speed`; their keyboard example uses 50 to 90, so very low values may be slow or jerky.
