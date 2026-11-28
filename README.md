# PiCrawler Project

JJ & Michael's SunFounder PiCrawler (4-legged spider robot) on a Raspberry Pi 5.

## Layout
- `setup/` - one-time setup scripts for the Pi
- `src/picrawler_app/` - our robot programs
- `tests/` - tests (runnable without hardware)
- `logs/` - install/run logs (not tracked in git)

SunFounder libraries live in `~/sunfounder/` of the user who ran sudo (robot-hat, vilib, picrawler).

## Setup
```bash
sudo bash setup/install_sunfounder.sh
sudo reboot
```

## Status
- [x] Pi set up (Raspberry Pi OS trixie, Python 3.13)
- [x] SunFounder libraries installed (robot-hat 2.5.8, vilib 0.4.0, picrawler 2.1.4)
- [ ] Robot assembled
- [ ] Servos calibrated
