#!/usr/bin/env bash
# Installs the SunFounder robot-hat, vilib and picrawler libraries.
# Run with: sudo bash setup/install_sunfounder.sh
# Libraries are cloned in /home/user/sunfounder (NOT ~/picrawler, which is our project).
set -u
SF=/home/user/sunfounder
LOG=/home/user/picrawler/logs/install_$(date +%Y%m%d_%H%M%S).log
if [ "$(id -u)" -ne 0 ]; then echo "Run with sudo"; exit 1; fi
exec > >(tee -a "$LOG") 2>&1
echo "== apt update"; apt-get update
echo "== base packages"; apt-get install -y git python3-pip python3-setuptools python3-smbus i2c-tools
echo "== robot-hat"; (cd "$SF/robot-hat" && python3 install.py)
echo "== vilib";     (cd "$SF/vilib" && python3 install.py)
echo "== picrawler"; pip3 install "$SF/picrawler" --break-system-packages
echo "== add user to hardware groups"; usermod -aG i2c,spi,gpio,video,audio user || true
echo; echo "Install log saved to $LOG"
echo "DONE. Reboot when convenient (sudo reboot) so I2C/SPI and group changes take effect."
