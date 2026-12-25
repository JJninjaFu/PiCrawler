#!/usr/bin/env bash
# Spidey's own Wi-Fi, and the phone remote starting by itself at power-on.
#
#   sudo bash ~/picrawler/setup/spidey-wifi.sh          install (safe to run again)
#   sudo bash ~/picrawler/setup/spidey-wifi.sh test     hotspot on for 10 minutes, then back
#   sudo bash ~/picrawler/setup/spidey-wifi.sh status   what is running, and the password
#   sudo bash ~/picrawler/setup/spidey-wifi.sh off      undo everything
#
# Installing never drops the Wi-Fi you are on, and needs nothing downloaded on
# a normal Raspberry Pi OS. See "Use Spidey anywhere" in remote/README.md.
set -euo pipefail
export LC_ALL=C

SSID=Spidey
IP=10.42.0.1
AP_UUID=5b1de700-0b07-4c0a-9a7e-5b1de75b1de7     # same id as in spidey_wifi.py
PROFILE=/etc/NetworkManager/system-connections/Spidey.nmconnection
UNITS=/etc/systemd/system
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

die() { echo; echo "STOPPED: $*"; exit 1; }
usage() { sed -n '4,7s/^# *//p' "${BASH_SOURCE[0]}"; }
saved_password() { [ ! -f "$PROFILE" ] || sed -n 's/^psk=//p' "$PROFILE"; }

need_root() {
  [ "$(id -u)" -eq 0 ] || die "put sudo in front: sudo bash $0 $*"
}

wifi_device() { nmcli -t -f DEVICE,TYPE,STATE device | awk -F: '$2 == "wifi" { print $1 ":" $3; exit }'; }

check_system() {
  command -v systemctl >/dev/null || die "this system has no systemd, so nothing can be set to start at power-on."
  command -v nmcli >/dev/null || die "NetworkManager is not installed. This script needs it to run the Wi-Fi."
  systemctl is-active --quiet NetworkManager || die "NetworkManager is installed but not running, so something else runs the Wi-Fi here. Nothing was changed."
  local found; found=$(wifi_device)
  [ -n "$found" ] || die "no Wi-Fi device found."
  WIFI=${found%%:*}
  [ "${found#*:}" != unmanaged ] || die "NetworkManager is not in charge of the Wi-Fi ($WIFI) here. This is usual on Ubuntu Server. Nothing was changed."
  if [ ! -x /usr/sbin/dnsmasq ]; then
    echo "Installing dnsmasq-base (it gives phones their address)..."
    apt-get install -y dnsmasq-base || die "dnsmasq-base is missing and could not be downloaded. Connect Spidey to the internet and run this again."
  fi
}

ask_password() {
  local old new
  old=$(saved_password)
  [ -n "$old" ] || old="spider-$(od -An -N4 -tu4 /dev/urandom | awk '{ printf "%06d", $1 % 1000000 }')"
  echo
  echo "Pick a password for the $SSID Wi-Fi: at least 8 letters or numbers."
  while :; do
    read -r -p "Password (or just press Enter for $old): " new || new=
    new=${new:-$old}
    if [[ $new =~ ^[A-Za-z0-9_.!-]{8,63}$ ]]; then PASSWORD=$new; return; fi
    echo "That won't work. Use 8 or more letters or numbers, no spaces."
  done
}

write_profile() {
  # Written as a file, not with "nmcli connection add", so it is the same on
  # systems where NetworkManager stores its profiles through netplan.
  # rsn + ccmp + pmf=1 (off) is plain WPA2, which the Pi's Wi-Fi chip and phones agree on.
  (umask 077; cat > "$PROFILE" <<CONF
[connection]
id=Spidey
uuid=$AP_UUID
type=wifi
interface-name=$WIFI
autoconnect=false

[wifi]
mode=ap
ssid=$SSID
band=bg
channel=6

[wifi-security]
key-mgmt=wpa-psk
proto=rsn;
pairwise=ccmp;
group=ccmp;
pmf=1
psk=$PASSWORD

[ipv4]
method=shared
address1=$IP/24

[ipv6]
method=disabled
CONF
  )
  chmod 600 "$PROFILE"
  nmcli connection load "$PROFILE" >/dev/null
  nmcli connection show uuid "$AP_UUID" >/dev/null || die "NetworkManager did not accept the $SSID network."
}

write_units() {
  local py; py=$(command -v python3)
  cat > "$UNITS/spidey-wifi.service" <<UNIT
[Unit]
Description=Spidey Wi-Fi: known network, else its own hotspot
After=NetworkManager.service

[Service]
ExecStart="$py" "$REPO/setup/spidey_wifi.py" $WIFI
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
  # Same environment as "sudo python3 remote/server.py": the servo calibration
  # is read from HOME, and SunFounder's code may look at SUDO_USER.
  cat > "$UNITS/spidey-remote.service" <<UNIT
[Unit]
Description=Spidey phone remote
After=network.target sound.target

[Service]
Environment="HOME=$HOME" USER=root LOGNAME=root
Environment="SUDO_USER=${SUDO_USER:-root}" "SUDO_UID=${SUDO_UID:-0}" "SUDO_GID=${SUDO_GID:-0}"
WorkingDirectory=$REPO
ExecStart="$py" "$REPO/remote/server.py"
Restart=on-failure
RestartSec=5
RestartPreventExitStatus=3
KillMode=mixed
TimeoutStopSec=20

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
}

install() {
  need_root
  check_system
  ask_password
  write_profile
  write_units
  systemctl enable --quiet spidey-wifi spidey-remote
  systemctl restart spidey-wifi      # leaves a working Wi-Fi connection alone
  cat <<DONE

DONE. Write this down:

  Wi-Fi name:  $SSID
  Password:    $PASSWORD
  Controller:  http://$IP:8080

The remote starts by itself next time Spidey is switched on.
At home, Spidey still uses the normal Wi-Fi and http://$(hostname).local:8080
Next: put Spidey on the floor and type:  sudo reboot
DONE
}

test_hotspot() {
  need_root test
  systemctl is-active --quiet spidey-wifi || die "not installed yet. Run it without the word test first."
  cat <<INFO
In a few seconds Spidey leaves this Wi-Fi and starts its own for 10 minutes.
This window will freeze if you are connected over Wi-Fi. That is normal.

  1. On your phone join the Wi-Fi "$SSID", password $(saved_password)
  2. Open http://$IP:8080

After 10 minutes (or a restart) it goes back to the normal Wi-Fi.
INFO
  sleep 3
  python3 "$REPO/setup/spidey_wifi.py" test
}

status() {
  need_root status
  local s
  for s in spidey-wifi spidey-remote; do
    echo "$s: $(systemctl is-active "$s" || true), at power-on: $(systemctl is-enabled "$s" 2>/dev/null || echo no)"
  done
  echo "Wi-Fi now: $(nmcli -t -f NAME,TYPE connection show --active | sed -n 's/:802-11-wireless$//p')"
  echo "Hotspot: $SSID, password: $(saved_password)"
  echo "Last messages:"
  journalctl -u spidey-wifi -u spidey-remote -n 15 --no-pager -o cat || true
}

off() {
  need_root off
  echo "Undoing. If you are on the $SSID Wi-Fi you will be disconnected now."
  systemctl disable --now spidey-wifi spidey-remote 2>/dev/null || true
  rm -f "$UNITS/spidey-wifi.service" "$UNITS/spidey-remote.service" /run/spidey-wifi-test
  systemctl daemon-reload
  nmcli connection delete uuid "$AP_UUID" >/dev/null 2>&1 || true
  rm -f "$PROFILE"
  echo "Undone. Start the remote by hand again with: sudo python3 $REPO/remote/server.py"
}

case ${1:-install} in
  install) install ;;
  test) test_hotspot ;;
  status) status ;;
  off) off ;;
  *) usage; exit 2 ;;
esac
