"""The lobby TV: plays the videos in output/lobby_tv/videos, in name order, over and
over, 8:00am-4:00pm Central, Monday to Saturday. Runs on Lucy 6:
Lucy 5's Mac blocks Python from reaching other devices on the Wi-Fi.

Megan 2026-12-29: "We need to be able to remotely run it" / "we can run till 4
everyday" / "any of the lucy's as long as it doesn't interfere with anything else".

The TV plays the file itself; this only hands it over and checks on it. No window, no
browser, nothing on Lucy's own screen.

The TV itself goes on at 7:00am on playing days and off at 10:00pm every day ("turn off
at 10pm and wake up at 7am"). Once each: outside playing hours the remote wins.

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
TV_ON, TV_OFF = dt.time(7, 0), dt.time(22, 0)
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
        self.said = ""
        self.srv = server.start(self.files.get, lambda: (self.screen or {}).get("ip", ""), port)
        self.port = self.srv.server_address[1]

    def say(self, text: str) -> None:
        if text != self.said:
            print(f"{dt.datetime.now(CENTRAL):%a %H:%M:%S} {text}", flush=True)
            self.said = text
        _write("status.json", {"at": int(time.time()), "now": text})

    def find(self) -> Optional[dict]:
        """The chosen TV: at its last address, or searched for if that moved. A search
        can miss a TV that's there, so it's never the only way."""
        saved = _read("tv.json")
        if not saved.get("id"):
            return None
        for url in dict.fromkeys(u for u in ((self.screen or {}).get("url"), saved.get("url")) if u):
            t = tv.describe(url)
            if t and t["id"] == saved["id"]:
                self.screen = t
                return t
        self.screen = next((t for t in tv.find_all() if t["id"] == saved["id"]), None)
        if self.screen:
            _write("tv.json", dict(saved, url=self.screen["url"]))
        return self.screen

    def _url(self, n: int) -> str:
        return f"http://{tv.my_ip(self.screen['ip'])}:{self.port}/play/{n}.mp4"

    def _number(self, url: str) -> Optional[int]:
        hit = re.search(rf":{self.port}/play/(\d+)\.mp4", url or "")
        return int(hit.group(1)) if hit else None

    def _after(self, last: Optional[Path]) -> Path:
        """The next video by name, read fresh, so a file added or swapped just joins in."""
        names = videos()
        later = [v for v in names if last and v.name.lower() > last.name.lower()]
        return (later or names)[0]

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
        at = tv.now(self.screen)
        n = self._number(at["url"])
        if at["state"] in ("PLAYING", "TRANSITIONING"):
            if n is None:
                self.playing = False
                return self.say("someone else is playing something on the TV; leaving it alone")
            if n == self.n + 1:                       # it moved on to the one lined up
                self.files.pop(self.n, None)
                self.n, self.lined_up, self.tries = n, False, 0
            elif n != self.n:                         # left over from before a restart
                self.play_next()
            self.playing, self.quiet_until = True, 0.0
            if at["state"] == "TRANSITIONING":
                return self.say("the TV is loading it; if it asks, press Allow with the remote")
            if not self.started:
                self.started, self.tries = True, 0
            if not self.lined_up:
                self._line_up()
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

    def power(self, when: dt.datetime) -> None:
        """On at TV_ON, off at TV_OFF, each once a day and only when nothing should play."""
        if when.weekday() in DAYS and TV_ON <= when.time() < START:
            job = "on"
        elif when.time() >= TV_OFF:
            job = "off"
        else:
            return
        done, today = _read("power.json"), when.date().isoformat()
        if done.get(job) == today or not _read("tv.json").get("id"):
            return
        state = self._power()
        self.misses = 0 if state else self.misses + 1      # one missed answer isn't "off"
        if job == "on" and state != "on":
            self.say("turning the TV on")
            return self.turn_on()
        if job == "off" and (state == "on" or (not state and self.misses < 3)):
            if state and time.time() >= self.press_at:     # it still says "on" while shutting down
                self.press_at = time.time() + WAKE_EVERY
                self.say("turning the TV off")
                self._press_power()
            return
        _write("power.json", dict(done, **{job: today}))
        self.wakes = self.misses = 0
        self.say(f"the TV is {job}")

    def loop(self) -> None:
        was = None
        while True:
            on = wanted(dt.datetime.now(CENTRAL), _read("choice.json"))
            try:
                if on:
                    self.keep_playing()
                elif was is not False:
                    if self.playing or was is None:
                        self.finish()
                    self.playing = False
                    self.say("off until the next start time")
                if not on:
                    self.power(dt.datetime.now(CENTRAL))
            except OSError as e:
                self.say(f"the TV didn't answer: {str(e)[:120]}")
                on = on or (False if was is False else None)   # end of day not done: try again
            was = on
            time.sleep(TICK if on is not False else 20)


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
        print("Allowed. Lucy can turn it off too.")
    except OSError as e:
        print(f"Playing will work, turning it off won't yet: {e}")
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
