#!/usr/bin/env python3
"""Spidey's own Wi-Fi: when no known Wi-Fi is around, become one.

Installed as a service by setup/spidey-wifi.sh. The Pi's radio does one job at
a time, so this switches between two:

  home     joined to a Wi-Fi the Pi already knows (NetworkManager does this)
  hotspot  the "Spidey" network, controller at http://10.42.0.1:8080

No Wi-Fi for GRACE seconds: look for a known one, else start the hotspot.
While the hotspot is up and no phone has used it for LOOK_EVERY seconds, drop
it briefly and look again, so Spidey goes back to home Wi-Fi by itself.

Standard library only; everything goes through nmcli.
"""

import os
import subprocess
import sys
import time

AP_UUID = "5b1de700-0b07-4c0a-9a7e-5b1de75b1de7"   # same id as in spidey-wifi.sh
TEST_FILE = "/run/spidey-wifi-test"   # holds the uptime at which a test ends
GRACE = 60          # s without Wi-Fi before switching (boot or dropped)
LOOK_EVERY = 600    # s with no phone on the hotspot before looking for home
TEST_SECONDS = 600
POLL = 5


def run(*cmd, timeout=90):
    """(ok, output) of a command. Never raises."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stdout if r.returncode == 0 else r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)


class Radio:
    """The nmcli calls, for one Wi-Fi device."""

    def __init__(self, dev, run=run):
        self.dev = dev
        self.run = run

    def mode(self):
        """'hotspot', 'home', or None when not (yet) connected to anything."""
        ok, out = self.run("nmcli", "-t", "-f", "GENERAL.STATE,GENERAL.CON-UUID",
                           "device", "show", self.dev)
        if not ok:
            return None
        info = dict(line.split(":", 1) for line in out.splitlines() if ":" in line)
        if not info.get("GENERAL.STATE", "").startswith("100"):
            return None
        return "hotspot" if info.get("GENERAL.CON-UUID") == AP_UUID else "home"

    def phones(self):
        """Devices joined to the hotspot, or None if we can't tell."""
        ok, out = self.run("iw", "dev", self.dev, "station", "dump")
        return sum(l.startswith("Station ") for l in out.splitlines()) if ok else None

    def hotspot_up(self):
        self.run("nmcli", "radio", "wifi", "on")
        return self.run("nmcli", "-w", "30", "connection", "up", "uuid", AP_UUID,
                        "ifname", self.dev)

    def hotspot_down(self):
        self.run("nmcli", "-w", "15", "connection", "down", "uuid", AP_UUID)

    def known(self):
        """Saved Wi-Fi networks that join by themselves, last used first: [(uuid, ssid)]."""
        ok, out = self.run("nmcli", "-t", "-f", "TIMESTAMP,UUID,TYPE,AUTOCONNECT",
                           "connection", "show")
        found = []
        for line in out.splitlines() if ok else []:
            stamp, uuid, kind, auto = (line.split(":") + [""] * 4)[:4]
            if kind == "802-11-wireless" and auto == "yes" and uuid != AP_UUID:
                found.append((int(stamp or 0), uuid))
        nets = []
        for _, uuid in sorted(found, reverse=True):
            ok, ssid = self.run("nmcli", "-e", "no", "-g", "802-11-wireless.ssid",
                                "connection", "show", "uuid", uuid)
            if ok and ssid:
                nets.append((uuid, ssid))
        return nets

    def visible(self):
        ok, out = self.run("nmcli", "-t", "-e", "no", "-f", "SSID", "device", "wifi",
                           "list", "ifname", self.dev, "--rescan", "yes")
        return {s for s in out.splitlines() if s} if ok else set()

    def join(self, uuid):
        return self.run("nmcli", "-w", "45", "connection", "up", "uuid", uuid,
                        "ifname", self.dev)


def test_ends(path=TEST_FILE):
    """When the running hotspot test ends (time.monotonic), or 0."""
    try:
        with open(path) as f:
            return float(f.read())
    except (OSError, ValueError):
        return 0.0


class Keeper:
    """Decides what the radio should be doing. Call tick() every few seconds."""

    def __init__(self, radio, log=print, now=time.monotonic, sleep=time.sleep,
                 test_ends=test_ends):
        self.radio, self.log, self.now, self.sleep = radio, log, now, sleep
        self.test_ends = test_ends
        self.offline_since = None
        self.idle_since = None      # hotspot up with no phone on it since
        self.testing = False
        self.last = None

    def tick(self):
        mode = self.radio.mode()
        if mode != self.last:
            self.log(f"wifi: {mode or 'not connected'}")
            self.last = mode
        t = self.now()

        if t < self.test_ends():
            self.testing = True
            if mode != "hotspot":
                self.start_hotspot()
            return
        if self.testing:
            self.testing = False
            self.log("test over")
            if mode == "hotspot":
                self.home_or_hotspot(drop=True)
                return

        if mode == "home":
            self.offline_since = self.idle_since = None
        elif mode == "hotspot":
            self.offline_since = None
            if self.idle_since is None or self.radio.phones() != 0:
                self.idle_since = t     # in use, or we can't tell: leave it alone
            elif t - self.idle_since >= LOOK_EVERY:
                self.home_or_hotspot(drop=True)
        else:
            self.idle_since = None
            if self.offline_since is None:
                self.offline_since = t
            elif t - self.offline_since >= GRACE:
                self.home_or_hotspot()

    def home_or_hotspot(self, drop=False):
        self.offline_since = self.idle_since = None
        if drop:
            self.log("looking for a known Wi-Fi (hotspot off for a moment)")
            self.radio.hotspot_down()
        if not self.join_known():
            self.start_hotspot()

    def join_known(self):
        known = self.radio.known()
        tried = set()
        for _ in range(3 if known else 0):   # the first scan after a hotspot is often empty
            if self.radio.mode() == "home":
                return True                  # NetworkManager got there first
            seen = self.radio.visible()
            for uuid, ssid in known:
                if ssid in seen and uuid not in tried:
                    tried.add(uuid)
                    ok, out = self.radio.join(uuid)
                    self.log(f"joining {ssid!r}: {'ok' if ok else out}")
                    if ok:
                        return True
            self.sleep(4)
        return self.radio.mode() == "home"

    def start_hotspot(self):
        ok, out = self.radio.hotspot_up()
        self.log("hotspot is up" if ok else f"hotspot failed, will retry: {out}")


def main(argv):
    if argv[1:] == ["test"]:
        with open(TEST_FILE, "w") as f:
            f.write(str(time.monotonic() + TEST_SECONDS))
        return
    if len(argv) != 2:
        sys.exit("usage: spidey_wifi.py <wifi device> | test")
    keeper = Keeper(Radio(argv[1]), log=lambda m: print(m, flush=True))
    while True:
        try:
            keeper.tick()
        except Exception as e:      # whatever happens, keep trying to be reachable
            print(f"unexpected: {e!r}", flush=True)
        time.sleep(POLL)


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"      # nmcli in English
    main(sys.argv)
