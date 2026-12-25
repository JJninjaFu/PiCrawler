# Phone remote

Drive Spidey from a phone browser: two floating sticks (each appears under your thumb), buttons for tricks, a speed slider, a big STOP, and the live camera. No app, nothing to install on the phone.

## Controls

- **Left stick (yellow): walk.** Push any way to walk that way: forward, back, sideways, or any diagonal, faster the further you push.
- **Right stick (orange, over the bottom right of the camera): rotate.** Left/right only. Use it on its own to spin in place, or together with the left stick to walk and turn at the same time.
- **walk: smooth / fast / classic** switches the walking style (tap to go to the next one):
  - *smooth* (default) is our own gait (`src/picrawler_app/gait.py`, ported from the sim). It can strafe and rotate at once. One foot is up at a time (creep): right rear, right front, left rear, left front. The body sways to keep its weight over the three feet on the ground (left while the right feet step, right while the left feet step, and forward/back a little), and it leans in before the first step and back to centre after the last.
  - *fast* is the same two sticks on a trot: diagonal feet step together (right front with left rear, then the other pair), with no sway. At speed 100 it walks about 120 mm/s (smooth: about 37) and turns about 53 degrees a second (smooth: about 8), so a full spin takes about 7 s. Strides are a little shorter (55 forward, 50 back, 40 sideways) and each step turns 24 degrees. The weight sits on the line between the two grounded feet, so expect a little rocking; use smooth when you want it steady.
  - *classic* is SunFounder's built-in forward/back/turn moves, as before. They can't strafe, so a sideways push turns. Use it if smooth misbehaves.
- **speed** is gentle (40) at start. In smooth mode it sets the step rhythm: 20 is 3.2 s per full cycle of all four legs, 100 is 2.0 s. In fast mode, 1.6 s to 0.9 s. Strides are 70 mm forward, 60 mm back and 40 mm sideways at full stick.
- **Stand** stands up. **Rest** sits down and lets the servos go limp so they stop drawing current (saves battery); it turns into **Wake**, which stands back up. Pushing a stick or picking a dance also wakes it. There is no automatic rest.
- **Dance** opens the list of dances and tricks: Hula first, then our other dances, then SunFounder's (Wave, SunFounder dance, Push-up, the looks). Pick one and the list closes.
- **📷 on / off** turns the camera off for every phone, which stops the Pi camera itself, not just the video (saves a little battery). Tap again to turn it back on; it takes a second or two.
- **🎤 talk** is a toggle: tap it to start sending your voice to the robot's speaker, tap again to stop. It hangs up by itself after 2 minutes. One phone talks at a time; the others see who. It only works on the secure page, see below.
- **Our dances** (Hula, Headbang, Groove, Twist, Tap dance, Wave combo, Victory, Full routine) are at the top of the Dance list. They play through the same 50 Hz rate-limited servo path as smooth mode, and the speed slider sets their tempo: 40 plays them at about two thirds of their designed pace, 100 at 1.2x. Preview them in the sim first (Dance button).
- **colours: fixed / raw** swaps red and blue in the camera feed. Fixed is the default because the feed came out blue on the robot.

## Use Spidey anywhere (its own Wi-Fi)

After a one time setup, switching Spidey on is all you do. The remote starts by itself. If a Wi-Fi that Spidey knows is around, it joins that, as before. If not, it makes its own Wi-Fi called **Spidey**, and your phone joins that. No internet or phone hotspot needed.

### Day to day, away from home

1. Switch Spidey on, on the floor with room for its legs (they move when the remote starts). Wait about 2 minutes.
2. On your phone, go to Settings > Wi-Fi, join **Spidey** and type the password you picked.
3. In Safari open `http://10.42.0.1:8080` (type the `http://` part too).

Your phone may say there is no internet connection. That is right, stay on it. If the page won't load, turn off Cellular Data and any VPN, then try again. `http://picrawler.local:8080` may work too, but the number is the sure one. The talk button's secure page is `https://10.42.0.1:8443`.

At home nothing changes: `http://picrawler.local:8080` on the normal Wi-Fi.

### Set it up at Teresa's (over Wi-Fi)

1. Switch Spidey on and connect with Pi Connect (Remote shell).
2. Type these by hand, pressing Enter after each:

```bash
cd ~/picrawler
git pull
sudo bash setup/spidey-wifi.sh
```

3. Pick a password when it asks (or press Enter for the one it suggests) and write it down.
4. Put Spidey on the floor and type `sudo reboot`.
5. Try the hotspot before you rely on it. Reconnect and type `sudo bash ~/picrawler/setup/spidey-wifi.sh test`. Spidey switches to its own Wi-Fi for 10 minutes, then comes back. The Pi Connect window freezes meanwhile, which is normal.

### Set it up with a monitor and keyboard

1. Plug the monitor and keyboard into Spidey and switch it on.
2. It needs internet once, to get this update. Click the Wi-Fi icon at the top right and join the Wi-Fi there, or plug in a network cable. (No desktop? Type `sudo nmtui`.)
3. Open Terminal and do steps 2 to 5 above. The screen stays on during the test, so you can watch.

Spidey remembers a Wi-Fi you join this way and will use it from then on when it is in range. Your phone then has to be on that same Wi-Fi.

### Undo it, check on it, change the password

```bash
sudo bash ~/picrawler/setup/spidey-wifi.sh off      # undo everything
sudo bash ~/picrawler/setup/spidey-wifi.sh status   # what is running, and the password
sudo bash ~/picrawler/setup/spidey-wifi.sh          # run it again to change the password
```

### Good to know

- The remote now runs from power-on, so don't also start it by hand. If you do, it says it is already running and leaves the robot alone.
- **Before running calibration or SunFounder's examples**, stop the remote so two programs don't fight over the servos: `sudo systemctl stop spidey-remote`. Start it again with `sudo systemctl start spidey-remote`, and use `restart` after a `git pull`.
- If home Wi-Fi drops for a minute, Spidey switches to its own. When no phone has used that for 10 minutes, it switches off for under a minute to look for home Wi-Fi again.
- On its own Wi-Fi, Spidey has no internet, so Pi Connect and `git pull` don't work there.
- Anyone with the Spidey password can drive it.
- It needs NetworkManager (Raspberry Pi OS and Ubuntu Desktop have it). On Ubuntu Server it stops and says so without changing anything.

## Start it by hand (on the Pi)

```bash
cd ~/picrawler
sudo python3 remote/server.py
```

It prints the addresses to open, for example:

```
http://picrawler.local:8080
http://192.168.1.42:8080
```

Open one on any phone on the same Wi-Fi. Sideways, the controls are on the left and the camera on the right; upright, the camera is on top. Ctrl+C stops the server, and the robot sits down first.

### Talk button: the secure page (one time per phone)

Phones only let a web page use the microphone over https, so the server also runs a secure copy of the page on port 8443 (it prints the address, for example `https://picrawler.local:8443`). The robot signs its own certificate (made once with `openssl` and kept in `~/.config/spidey-remote/`), so the first time each phone opens it you get a "not private" warning:

- **iPhone (Safari):** tap **Show Details**, then **visit this website**, then **Visit Website** again.
- **Android (Chrome):** tap **Advanced**, then **Proceed to ...**.

Then allow the microphone when the page asks. Tapping the talk button on the plain http page shows these steps with a link. Everything else works the same on either page.

The audio is 16 kHz mono, sent in small chunks while talk is on, and played with `aplay` on the Robot HAT's sound card, which the server finds in `aplay -l` at startup.

**No sound?** If `aplay -l` only lists `vc4hdmi` cards, the HAT's speaker driver isn't set up, and the server prints a big WARNING at startup (the phones say so too while someone talks). Fix it once on the Pi with `sudo robot_hat speaker setup` (older robot_hat versions: `sudo bash i2samp.sh` from SunFounder's robot-hat folder), then reboot. After the reboot `aplay -l` should show a `sndrpihifiberry` (or `googlevoicehat`) card. The amp is switched on with `robot_hat`'s `enable_speaker` while someone talks and off after. If the phone stops sending for 1.5 s (locked, Wi-Fi gone) it hangs up.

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
| `--https-port 8443` | Secure port for the talk button (`0` turns it off) |
| `--no-talk` | No talk button |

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

W/S or up/down for forward and back, A/D sideways, Q/E or left/right to rotate, Space to stop, R for Rest, 1 to 9 for the first nine entries in the Dance list.

## Files

- `server.py` web server (standard library only)
- `controller.py` the one thread that moves the robot, the stop logic and the button list (`ACTIONS`)
- `camera.py` shared MJPEG stream: one encoder for all viewers, and only while someone is watching. It also loosens vilib's 60 fps setting so auto exposure can use up to 1/10 s indoors.
- `../src/picrawler_app/gait.py` the strafe/rotate gait (`../tests/test_gait.py` checks every stick combination stays reachable and inside the servo limits)
- `tricks.py` plays our dances (`../src/picrawler_app/moves.py`) on the robot thread
- `static/index.html` the phone page
- `../setup/spidey-wifi.sh` installs the Wi-Fi fallback and start at power-on; `../setup/spidey_wifi.py` is the service that picks home Wi-Fi or hotspot (`../tests/test_wifi.py`)
- `talk.py` the talk button: one talker at a time, phone audio into `aplay`
- `../tests/test_remote.py`, `../tests/test_talk.py` hardware-free tests (`python3 -m unittest`)

## What has and hasn't been tested

Classic mode, smooth mode, the camera (with the colour fix) and the multi-phone rules have run on the real robot. Everything else was tested in the cloud with `--dry-run` and the unit tests.

Not tested on the robot yet:

- Spidey's own Wi-Fi and the remote starting at power-on. The setup script ran against a real NetworkManager in the cloud, but there was no Wi-Fi radio there.
- Fast mode (the trot). First time: speed 40, hand near it. If it rocks too much or a foot scuffs, lower the speed or go back to smooth.
- Rest: whether the servos really go limp when their pulse stops (`pulse_width(0)`), and the small settle when they switch back on.
- Camera off and back on (`Vilib.camera_close`, then `camera_start` again).
- The battery voltage thresholds.
- The talk button on the real speaker, and on iPhone Safari with the self-signed certificate (tested only in headless Chromium with a fake mic).
- Our dances. First time: speed 20 or 40, one move at a time, hand near the robot. The stability check assumes the weight is centred on the body; if it tips toward a lifted leg, `SHIFT` in `moves.py` (how far the body leans first) is the number to raise.
