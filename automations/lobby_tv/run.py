"""The lobby TV: plays the videos in output/lobby_tv/videos, in name order, over and
over, 8:00am-4:00pm Central, Monday to Saturday. Runs on Lucy 6:
Lucy 5's Mac blocks Python from reaching other devices on the Wi-Fi.

Megan 2026-12-29: "We need to be able to remotely run it" / "we can run till 4
everyday" / "any of the lucy's as long as it doesn't interfere with anything else".

The TV plays the file itself; this only hands it over and checks on it. No window, no
browser, nothing on Lucy's own screen.

The TV itself is never turned off (Megan 2026-12-30: "keep it on"). After a night off it
had left the Wi-Fi and couldn't be woken; a few minutes after going off, it can. So it's
looked at all day and night and turned back on if it goes off. When no videos should
play it shows output/lobby_tv/black.mp4, so it looks off. Someone who picks up the
remote then keeps the TV until 10:00pm.

    python -m automations.lobby_tv.run                 the job (always on)
    python -m automations.lobby_tv.run --find          list the TVs, plays nothing
    python -m automations.lobby_tv.run --pair "Lobby"  choose the TV, once
    python -m automations.lobby_tv.run --status
    python -m automations.lobby_tv.run --set off|on|auto   off/on last until midnight
    python -m automations.lobby_tv.run --set on --until 17:00   today only
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo

from automations.lobby_tv import server, tv

HOME = Path(__file__).resolve().parents[2] / "output" / "lobby_tv"
CENTRAL = ZoneInfo("America/Chicago")
START, STOP = dt.time(8, 0), dt.time(16, 0)
NIGHT = dt.time(22, 0)      # black again from here, whatever the evening left on the screen
DAYS = (0, 1, 2, 3, 4, 5)
TICK = 5            # seconds between looks at the TV
HANDS_OFF = 60      # someone stopped it by hand: wait this long before starting again
WAKE_EVERY = 60


def _read(name: str) -> dict:
    try:
        return json.loads((HOME / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(name: str, data: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = HOME / (name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(HOME / name)


def videos() -> List[Path]:
    d = HOME / "videos"
    return sorted((p for p in d.glob("*.mp4") if not p.name.startswith(".")),
                  key=lambda p: p.name.lower()) if d.is_dir() else []


def wanted(when: dt.datetime, choice: dict) -> bool:
    if choice.get("day") == when.date().isoformat() and choice.get("mode") in ("on", "off"):
        until = choice.get("until")
        return choice["mode"] == "on" and (not until or when.time() < dt.time.fromisoformat(until))
    return when.weekday() in DAYS and START <= when.time() < STOP


def stretch(when: dt.datetime) -> str:
    """Which quiet stretch this is: the day until 10:00pm, or the night until 8:00am."""
    if START <= when.time() < NIGHT:
        return f"{when.date()} day"
    return f"{when.date() - dt.timedelta(days=when.time() < START)} night"


class Lobby:
    def __init__(self, port: int = server.PORT):
        self.port, self.screen = port, None          # screen = the TV, once found
        self.n = int(time.time())                    # play number; never reused after a restart
        self.files = {}                              # play number -> video
        self.lined_up = False
        self.started = False                         # this video has really been on the screen
        self.tries = 0
        self.quiet_until = self.press_at = 0.0
        self.wakes = self.misses = 0
        self.playing = False
        self.black = False                           # showing the black picture, not the videos
        self.said = ""
        self.srv = server.start(self.files.get, lambda: (self.screen or {}).get("ip", ""), port)
        self.port = self.srv.server_address[1]

    def say(self, text: str) -> None:
        if text != self.said:
            print(f"{dt.datetime.now(CENTRAL):%a %H:%M:%S} {text}", flush=True)
            self.said = text
        _write("status.json", {"at": int(time.time()), "now": text})

    @staticmethod
    def _same(t: dict, saved: dict) -> bool:
        """Renaming the TV gives it a new id (12/30: it was lost for 20 minutes), so its
        Wi-Fi hardware address, which never changes, counts too."""
        if t["id"] == saved["id"]:
            return True
        mac = (saved.get("mac") or "").lower()
        return bool(mac) and (tv.info(t["ip"]).get("wifiMac") or "").lower() == mac

    def find(self) -> Optional[dict]:
        """The chosen TV: at its last address, or searched for if that moved. A search
        can miss a TV that's there, so it's never the only way."""
        saved = _read("tv.json")
        if not saved.get("id"):
            return None
        found = None
        for url in dict.fromkeys(u for u in ((self.screen or {}).get("url"), saved.get("url")) if u):
            t = tv.describe(url)
            if t and self._same(t, saved):
                found = t
                break
        if not found:
            around = tv.find_all()
            found = (next((t for t in around if t["id"] == saved["id"]), None)
                     or next((t for t in around if self._same(t, saved)), None))
        self.screen = found
        if found and any(found[k] != saved.get(k) for k in ("id", "name", "url")):
            _write("tv.json", dict(saved, id=found["id"], name=found["name"], url=found["url"]))
        return self.screen

    def _url(self, n: int) -> str:
        return f"http://{tv.my_ip(self.screen['ip'])}:{self.port}/play/{n}.mp4"

    def _number(self, url: str) -> Optional[int]:
        hit = re.search(rf":{self.port}/play/(\d+)\.mp4", url or "")
        return int(hit.group(1)) if hit else None

    def _after(self, last: Optional[Path]) -> Path:
        """The next video by name, read fresh, so a file added or swapped just joins in."""
        if self.black:
            return HOME / "black.mp4"
        names = videos()
        later = [v for v in names if last and v.name.lower() > last.name.lower()]
        return (later or names)[0]

    def _show(self, black: bool) -> None:
        """Change over between the videos and black. Skips the number already lined up on
        the TV, so whatever it's on now counts as old and gets replaced."""
        if self.black != black:
            self.black = black
            self.n += 2
            self.files[self.n] = None
            self.lined_up = self.started = False
            self.tries, self.quiet_until = 0, 0.0

    def _moved_on(self, n: int) -> None:
        """The TV went on by itself to the one lined up."""
        self.files.pop(self.n, None)
        self.n, self.lined_up, self.tries = n, False, 0

    def _on_screen(self) -> None:
        if not self.started:
            self.started, self.tries = True, 0
        if not self.lined_up:
            self._line_up()

    def play_next(self, again: bool = False) -> None:
        last = self.files.get(self.n)
        nxt = last if again and last in videos() else self._after(last)
        self.n += 1
        self.files[self.n] = nxt
        self.lined_up = self.started = False
        tv.play(self.screen, self._url(self.n), nxt.stem, nxt.stat().st_size)
        self.playing = True

    def _line_up(self) -> None:
        nxt = self._after(self.files.get(self.n))
        self.files[self.n + 1] = nxt
        self.tries += 1
        try:
            tv.line_up(self.screen, self._url(self.n + 1), nxt.stem, nxt.stat().st_size)
            self.lined_up = True
        except OSError as e:
            self.lined_up = self.tries >= 3      # give up on this one; it still loops below
            print(f"couldn't line up the next video: {e}", flush=True)

    def keep_playing(self) -> None:
        if not videos():
            return self.say("no videos in the folder yet")
        if not _read("tv.json").get("id"):
            return self.say("no TV chosen yet")
        if self.find() is None or tv.info(self.screen["ip"]).get("PowerState") == "standby":
            self.turn_on()
            return self.say("the TV is off or not on the Wi-Fi; trying to wake it")
        self.wakes = 0
        self._show(black=False)
        at = tv.now(self.screen)
        n = self._number(at["url"])
        if at["state"] in ("PLAYING", "TRANSITIONING"):
            if n is None:
                self.playing = False
                return self.say("someone else is playing something on the TV; leaving it alone")
            if n == self.n + 1:                       # it moved on to the one lined up
                self._moved_on(n)
            elif n != self.n:                         # black, or from before a restart
                self.play_next()
                return self.say(f"sent {self.files[self.n].stem} to the TV")
            self.playing, self.quiet_until = True, 0.0
            if at["state"] == "TRANSITIONING":
                return self.say("the TV is loading it; if it asks, press Allow with the remote")
            self._on_screen()
            return self.say(f"playing {self.files[self.n].stem}")
        if at["state"] == "PAUSED_PLAYBACK" and n == self.n:
            tv.call(self.screen, "Play", Speed="1")
            return
        if self.playing and at["state"] == "NO_MEDIA_PRESENT":
            # Someone left the video with the remote. A finished video reads STOPPED.
            self.playing, self.quiet_until = False, time.time() + HANDS_OFF
        if time.time() < self.quiet_until:
            return self.say("someone stopped it; starting again in a minute")
        # Stopped without ever starting = nobody pressed Allow yet: same video again, and
        # only move on after a few goes so one bad file can't hold up the rest.
        again = n == self.n and not self.started and self.tries < 5
        self.tries = self.tries + 1 if again else 0
        self.play_next(again)
        self.say(f"sent {self.files[self.n].stem} to the TV")

    def finish(self) -> None:
        """Once, at the end of the day: stop our video. If someone is watching something
        else by then, it's theirs."""
        if self.find() is None:
            return
        if self._number(tv.now(self.screen)["url"]) is None:
            return
        tv.call(self.screen, "Stop")

    def _power(self) -> str:
        return tv.info(self.screen["ip"]).get("PowerState", "") if self.find() else ""

    def _press_power(self) -> None:
        tv.remote(self.screen["ip"], _read("tv.json").get("token", ""), "KEY_POWER", wait=10)

    def turn_on(self) -> None:
        """Once a minute. The power button also turns a TV OFF, so it's only pressed when
        the TV itself says it's asleep, and only after a wake-up call didn't do it."""
        if time.time() < self.press_at:
            return
        self.press_at = time.time() + WAKE_EVERY
        self.wakes += 1
        if self.wakes % 2 == 0 and _read("tv.json").get("token") and self._power() == "standby":
            self._press_power()
        else:
            tv.wake(_read("tv.json").get("mac", ""))

    def keep_on(self, when: dt.datetime) -> None:
        """When no videos should play: the TV stays on, and black. Black goes up once a
        stretch; if someone leaves it with the remote, the TV is theirs until the next one."""
        if not _read("tv.json").get("id"):
            return self.say("no TV chosen yet")
        state = self._power()
        self.misses = 0 if state else self.misses + 1      # one missed answer isn't "off"
        if state != "on":
            if state or self.misses >= 3:
                _write("black.json", {})                   # black again once it's back
                self.turn_on()
                self.say("the TV went off; turning it back on")
            return
        self.wakes = 0
        if not (HOME / "black.mp4").is_file():
            if self.playing:
                self.finish()
                self.playing = False
            return self.say("the TV is on; no black picture in the folder")
        self._show(black=True)
        self.playing = False
        at, now = tv.now(self.screen), stretch(when)
        busy = at["state"] in ("PLAYING", "TRANSITIONING")
        n = None if at["state"] == "NO_MEDIA_PRESENT" else self._number(at["url"])
        if busy and n is not None and n == self.n + 1:
            self._moved_on(n)
        if busy and n == self.n:
            if at["state"] == "PLAYING":
                # Noted here too: the TV can answer "error" to a Play that worked.
                if _read("black.json").get("stretch") != now:
                    _write("black.json", {"stretch": now})
                self._on_screen()
            return self.say("black until the next start time")
        if n is None:                                      # not one of ours: a person, or just turned on
            if _read("black.json").get("stretch") == now:
                return self.say("someone is using the TV; leaving it alone")
            if busy and now.endswith("day"):
                return self.say("someone else is playing something on the TV; leaving it alone")
        again = n == self.n and not self.started
        if again and self.tries >= 5:
            return self.say("the TV won't show the black picture")
        self.tries = self.tries + 1 if again else 0
        self.play_next(again)
        self.playing = False
        _write("black.json", {"stretch": now})
        self.say("sent the black picture to the TV")

    def loop(self) -> None:
        while True:
            when = dt.datetime.now(CENTRAL)
            on = wanted(when, _read("choice.json"))
            try:
                self.keep_playing() if on else self.keep_on(when)
            except OSError as e:
                self.say(f"the TV didn't answer: {str(e)[:120]}")
            time.sleep(TICK if on or not self.started else 20)


def pair(name: str) -> int:
    hits = [t for t in tv.find_all() if t["name"].strip().lower() == name.strip().lower()]
    if len(hits) != 1:
        print(f"{len(hits)} TVs are called {name!r}; nothing changed. The TV has to be on, "
              "on the office Wi-Fi, and have its own name.")
        return 1
    t, facts = hits[0], tv.info(hits[0]["ip"])
    saved = {"id": t["id"], "name": t["name"], "model": t["model"], "url": t["url"],
             "mac": facts.get("wifiMac", "")}
    _write("tv.json", saved)
    print(f"Chosen: {t['name']} ({t['model']}). Press Allow on the TV now...")
    try:
        saved["token"] = tv.remote(t["ip"])
        _write("tv.json", saved)
        print("Allowed. Lucy can turn it back on with the power button too.")
    except OSError as e:
        print(f"Playing will work, the power button won't yet: {e}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--pair", metavar="NAME")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--set", choices=("on", "off", "auto"))
    ap.add_argument("--until", metavar="HH:MM", help="with --set on: stop at this time today")
    a = ap.parse_args(argv)
    if a.until:
        dt.time.fromisoformat(a.until)      # a typo stops here, not in the running job
        if a.set != "on":
            ap.error("--until goes with --set on")
    if a.find:
        for t in tv.find_all():
            print(f"{t['name']}  ({t['model']})")
        return 0
    if a.pair:
        return pair(a.pair)
    if a.set:
        _write("choice.json", {"mode": a.set, "day": dt.datetime.now(CENTRAL).date().isoformat(),
                               "until": a.until})
    if a.set or a.status:
        s = _read("status.json")
        print(json.dumps({"now": s.get("now"), "seconds_ago": int(time.time() - s.get("at", 0)),
                          "tv": _read("tv.json").get("name"), "videos": [v.name for v in videos()],
                          "choice": _read("choice.json")}, indent=1))
        return 0
    Lobby().loop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
