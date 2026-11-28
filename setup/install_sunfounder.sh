#!/usr/bin/env bash
# Installs the SunFounder robot-hat, vilib and picrawler libraries.
# Run with: sudo bash setup/install_sunfounder.sh  (from your normal user, not a root shell)
# Libraries are cloned in ~/sunfounder of the user who ran sudo (NOT this repo).
# The script downloads them if they are missing, so it works on a fresh Pi.
# Any failed step stops the script and says which step failed.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then echo "Run with sudo"; exit 1; fi
RUN_USER=${SUDO_USER:-}
if [ -z "$RUN_USER" ] || [ "$RUN_USER" = root ]; then
  echo "ERROR: run this with sudo from your normal user, so files end up owned by you."; exit 1
fi
RUN_HOME=$(getent passwd "$RUN_USER" | cut -d: -f6)
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SF=$RUN_HOME/sunfounder
LOG=$REPO/logs/install_$(date +%Y%m%d_%H%M%S).log
mkdir -p "$(dirname "$LOG")" "$SF"
exec > >(tee -a "$LOG") 2>&1
STEP=start
trap 'rc=$?; echo; echo "FAILED during step: $STEP (exit code $rc). Nothing after it ran."; echo "Full log: $LOG"' ERR
step() { STEP=$1; echo "== $1"; }
echo "Installing for user $RUN_USER (home $RUN_HOME), repo $REPO"
step "apt update"; apt-get update
step "base packages"; apt-get install -y git python3-pip python3-setuptools python3-smbus i2c-tools
# Download any SunFounder library that isn't already there (safe to re-run).
step "fetch robot-hat"; [ -d "$SF/robot-hat" ] || git clone -b 2.5.x --depth=1 https://github.com/sunfounder/robot-hat.git "$SF/robot-hat"
step "fetch vilib";     [ -d "$SF/vilib" ]     || git clone --depth=1 https://github.com/sunfounder/vilib.git "$SF/vilib"
step "fetch picrawler"; [ -d "$SF/picrawler" ] || git clone --depth=1 https://github.com/sunfounder/picrawler.git "$SF/picrawler"
chown -R "$RUN_USER:" "$SF" "$(dirname "$LOG")"
step "install robot-hat"; (cd "$SF/robot-hat" && python3 install.py)
step "install vilib";     (cd "$SF/vilib" && python3 install.py)
step "install picrawler"; pip3 install "$SF/picrawler" --break-system-packages
step "add $RUN_USER to hardware groups"
GROUPS_OK=$(for g in i2c spi gpio video audio; do getent group "$g" >/dev/null && printf "%s," "$g"; done; true)
[ -z "$GROUPS_OK" ] || usermod -aG "${GROUPS_OK%,}" "$RUN_USER"
trap - ERR
echo; echo "Install log saved to $LOG"
echo "DONE. Reboot when convenient (sudo reboot) so I2C/SPI and group changes take effect."
