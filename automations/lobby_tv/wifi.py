"""Back to the TV's Wi-Fi by herself.

The office has two Wi-Fi routers. 12/31, 5:31pm: the Wi-Fi blinked, Lucy 6 came back on the
other one, and the lobby TV was dark until somebody asked on 1/2. Both routers hand out the
same kind of addresses, so nothing looked wrong: she was online, the TV was on, and neither
could see the other. Megan 2027-01-02: "Yes, set it up".

So the router the TV last played through is remembered (wifi.json, only on this Lucy). When
the TV has been missing a few minutes AND she's on another router, her Wi-Fi goes off and on,
which puts her back on the one picked last by hand. A Mac won't join a saved Wi-Fi by name
without its password, and turning it off and on doesn't need one (tried on Lucy 6, 1/2).

The TV just being off never does this: the router is the same one then. Nor does it happen
at night or while any report is running here.
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
from typing import Callable

MISSING = 180                      # seconds without the TV before looking at the Wi-Fi
FIRST_WAIT, LAST_WAIT = 600, 3600  # between tries: 10 minutes, then double, up to an hour
REMEMBER_EVERY = 300
# Always running on a Lucy. Anything else from automations/ is a report or a send.
ALWAYS_ON = ("automations.day_orchestrator.mini_control", "automations.shared.session_holder",
             "automations.lobby_tv.run")


def _run(*cmd: str, wait: float = 15) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=wait).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def device() -> str:
    """The Wi-Fi's name on this Mac (en0, en1). '' = no Wi-Fi, or not a Mac."""
    if sys.platform != "darwin":
        return ""
    hit = re.search(r"Hardware Port: Wi-Fi\s+Device: (\S+)", _run("networksetup", "-listallhardwareports"))
    return hit.group(1) if hit else ""


def router() -> str:
    """The hardware address of the router this Mac is on over Wi-Fi. '' = can't tell."""
    wifi = device()
    way = _run("route", "-n", "get", "default") if wifi else ""
    gate = re.search(r"gateway: ([\d.]+)", way)
    if not gate or not re.search(rf"interface: {wifi}\b", way):
        return ""
    _run("ping", "-c", "1", "-W", "900", gate.group(1))
    hit = re.search(r" at ([0-9a-f:]{11,17}) on ", _run("arp", "-n", gate.group(1)))
    return ":".join(p.zfill(2) for p in hit.group(1).split(":")) if hit else ""


def busy() -> bool:
    """Is a report or a send running here? Not being able to tell counts as yes."""
    running = _run("ps", "-Awwo", "command")
    found = re.findall(r" -m (automations\.[\w.]+)", running)
    return not running or any(m not in ALWAYS_ON for m in found)


def off_and_on() -> None:
    wifi = device()
    if not wifi:
        return
    _run("networksetup", "-setairportpower", wifi, "off")
    try:
        time.sleep(4)
    finally:
        _run("networksetup", "-setairportpower", wifi, "on")
    time.sleep(12)


class Wifi:
    def __init__(self, read: Callable[[str], dict], write: Callable[[str, dict], None]):
        self.read, self.write = read, write
        self.lost = self.remembered = self.next_try = 0.0
        self.wait = FIRST_WAIT

    def seen(self) -> None:
        """The TV is playing: this is the right router."""
        self.lost, self.next_try, self.wait = 0.0, 0.0, FIRST_WAIT
        if time.time() < self.remembered + REMEMBER_EVERY:
            return
        self.remembered = time.time()
        here = router()
        if here and here != self.read("wifi.json").get("router"):
            self.write("wifi.json", {"router": here})

    def missing(self, allowed: bool) -> bool:
        """The TV can't be found. True = the Wi-Fi was turned off and on."""
        now = time.time()
        self.lost = self.lost or now
        right = self.read("wifi.json").get("router")
        if not allowed or not right or now - self.lost < MISSING or now < self.next_try:
            return False
        here = router()
        if not here or here == right or busy():
            self.next_try = now + 30           # look again soon; nothing was touched
            return False
        self.next_try, self.wait = now + self.wait, min(self.wait * 2, LAST_WAIT)
        off_and_on()
        return True
