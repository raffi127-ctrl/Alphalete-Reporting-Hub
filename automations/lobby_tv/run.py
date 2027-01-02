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
play it shows output/lobby_tv/black.mp4, so it looks off.

4:00pm-11:00pm on the same days it plays output/lobby_tv/evening instead (Megan 2026-12-30:
"the clips and map and promos and some photos all on a roll"). The map and promotions in
there are links to the daytime ones, so a new week's promotions show up in both. Nothing in
there = black. After 4:00pm someone who picks up the remote keeps the TV until 11:00pm.
A new roll comes from roll.py and waits in evening_next until this one isn't on the screen.

Each folder is played as one long joined video, so one thing sweeps into the next with no
gap (joined.py). Whenever a folder changes, its separate files play until it's joined again.

When Lucy 6 lands on the office's other Wi-Fi router she can't see the TV; wifi.py puts her
back (Megan 2027-01-02).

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
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo

from automations.lobby_tv import joined, server, tv
from automations.lobby_tv.wifi import Wifi

HOME = Path(__file__).resolve().parents[2] / "output" / "lobby_tv"
CENTRAL = ZoneInfo("America/Chicago")
START, STOP = dt.time(8, 0), dt.time(16, 0)
NIGHT = dt.time(23, 0)      # black from here, whatever the evening left on the screen
DAYS = (0, 1, 2, 3, 4, 5)
TICK = 5            # seconds between looks at the TV
HANDS_OFF = 60      # someone stopped it by hand: wait this long before starting again
WAKE_EVERY = 60
FROZEN = 60         # the same second of the same video for this long = the TV's player froze
LEAVE_AFTER, RESTART_AFTER = 45, 120     # seconds of refusals before leaving the player / restarting
RESTART_EVERY = 1800
SETTLED = 60        # a folder that hasn't changed for this long is ready to be joined
JOIN_AGAIN = 1800   # after a join that failed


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


def loose(reel: str = "videos") -> List[Path]:
    """The separate files. reel = "videos" (daytime), "evening" (the roll after 4pm) or "black". is_file: the
    evening's promotions link leads nowhere in a week without promotions, so it's skipped."""
    if reel == "black":
        return [HOME / "black.mp4"]
    d = HOME / reel
    return sorted((p for p in d.glob("*.mp4") if not p.name.startswith(".") and p.is_file()),
                  key=lambda p: p.name.lower()) if d.is_dir() else []


def videos(reel: str = "videos") -> List[Path]:
    """What plays: the joined video of that folder when there's an up-to-date one."""
    files = loose(reel)
    return (joined.ready(HOME, reel, files) if reel != "black" else []) or files


def wanted(when: dt.datetime, choice: dict) -> bool:
    if choice.get("day") == when.date().isoformat() and choice.get("mode") in ("on", "off"):
        until = choice.get("until")
        return choice["mode"] == "on" and (not until or when.time() < dt.time.fromisoformat(until))
    return when.weekday() in DAYS and START <= when.time() < STOP


def stretch(when: dt.datetime) -> str:
    """Which stretch this is: the day, the evening (4:00pm on, playing days) or the night
    until 8:00am."""
    if START <= when.time() < NIGHT:
        evening = when.time() >= STOP and when.weekday() in DAYS
        return f"{when.date()} {'evening' if evening else 'day'}"
    return f"{when.date() - dt.timedelta(days=when.time() < START)} night"


class Lobby:
    def __init__(self, port: int = server.PORT):
        self.port, self.screen = port, None          # screen = the TV, once found
        self.n = int(time.time())                    # play number; never reused after a restart
        self.up = self.n + 1                         # play number of the one lined up after it
        self.files = {}                              # play number -> video
        self.lined_up = False
        self.started = False                         # this video has really been on the screen
        self.tries = 0
        self.quiet_until = self.press_at = 0.0
        self.wakes = self.misses = 0
        self.playing = False
        self.spot, self.spot_since = None, 0.0       # how far into the video it was, and since when
        self.refused_since = self.restart_at = 0.0
        self.left_player = False
        self.reel = "videos"                         # which of videos() is on the TV
        self.said = ""
        self.joining, self.join_at, self.folders = None, 0.0, {}     # the joiner, when to look again, what it saw
        self.wifi = Wifi(_read, _write)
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

    @staticmethod
    def _title(video: Path) -> str:
        """What the TV may show on its own bar."""
        return "Alphalete" if joined.is_joined(video) else video.stem

    def _name(self, at: str = "0:00:00") -> str:
        return joined.showing(self.files[self.n], at)

    def _number(self, url: str) -> Optional[int]:
        hit = re.search(rf":{self.port}/play/(\d+)\.mp4", url or "")
        return int(hit.group(1)) if hit else None

    def _after(self, last: Optional[Path]) -> Path:
        """The next video by name, read fresh, so a file added or swapped just joins in."""
        names = videos(self.reel)
        later = [v for v in names if last and v.name.lower() > last.name.lower()]
        return (later or names)[0]

    def _show(self, reel: str) -> None:
        """Change over between the videos, the evening roll and black. Skips the number already
        lined up on the TV, so whatever it's on now counts as old and gets replaced."""
        if self.reel != reel:
            self.reel = reel
            self.n = self.up + 1
            self.up = self.n + 1
            self.files[self.n] = None
            self.lined_up = self.started = False
            self.tries, self.quiet_until = 0, 0.0

    def _moved_on(self, n: int) -> None:
        """The TV went on by itself to the one lined up."""
        self.files.pop(self.n, None)
        self.n, self.up, self.lined_up, self.tries = n, n + 1, False, 0

    def _frozen(self, at: dict) -> bool:
        """12/30, 9:53pm: the TV said PLAYING for an hour with the picture stuck, then refused
        every video until morning. A video that's really playing moves on."""
        spot = (at["url"], at.get("at", ""))
        if not re.match(r"\d+:\d\d:\d\d", spot[1]) or spot != self.spot:
            self.spot, self.spot_since = spot, time.time()
        return time.time() - self.spot_since >= FROZEN

    def unstick(self) -> None:
        """The TV answers but refuses everything. What a person would do, one step at a time:
        stop, leave the player, then restart the TV by holding the power button."""
        now, token = time.time(), _read("tv.json").get("token", "")
        self.refused_since = self.refused_since or now
        stuck = now - self.refused_since
        try:
            if stuck >= RESTART_AFTER and token and now >= self.restart_at and self._power() == "on":
                self.restart_at = now + RESTART_EVERY
                self.say("the TV's player is stuck; restarting the TV")
                tv.remote(self.screen["ip"], token, "KEY_POWER", wait=10, hold=8)
                self.refused_since, self.left_player = 0.0, False
            elif stuck >= LEAVE_AFTER and token and not self.left_player:
                self.left_player = True
                self.say("the TV's player is stuck; leaving it")
                tv.remote(self.screen["ip"], token, "KEY_EXIT", wait=10)
            elif self.screen:
                tv.call(self.screen, "Stop")
        except OSError as e:
            print(f"that didn't work: {str(e)[:120]}", flush=True)

    def _on_screen(self) -> None:
        self.refused_since, self.left_player = 0.0, False
        if not self.started:
            self.started, self.tries = True, 0
        if self.lined_up and self.files.get(self.up) not in (None, self._after(self.files.get(self.n))):
            # The folder changed. A joined video runs 20 minutes: don't play the old one again.
            self.files.pop(self.up)
            self.up, self.lined_up, self.tries = self.up + 1, False, 0
        if not self.lined_up:
            self._line_up()

    def play_next(self, again: bool = False) -> None:
        last = self.files.get(self.n)
        nxt = last if again and last in videos(self.reel) else self._after(last)
        self.n = self.up
        self.up = self.n + 1
        self.files[self.n] = nxt
        self.lined_up = self.started = False
        tv.play(self.screen, self._url(self.n), self._title(nxt), nxt.stat().st_size)
        self.playing = True

    def _line_up(self) -> None:
        nxt = self._after(self.files.get(self.n))
        self.files[self.up] = nxt
        self.tries += 1
        try:
            tv.line_up(self.screen, self._url(self.up), self._title(nxt), nxt.stat().st_size)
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
        self._show("videos")
        at = tv.now(self.screen)
        n = self._number(at["url"])
        if at["state"] in ("PLAYING", "TRANSITIONING"):
            if n is None:
                self.playing = False
                return self.say("someone else is playing something on the TV; leaving it alone")
            if n == self.up and n in self.files:      # it moved on to the one lined up
                self._moved_on(n)
            elif n != self.n:                         # black, or from before a restart
                self.play_next()
                return self.say(f"sent {self._name()} to the TV")
            self.playing, self.quiet_until = True, 0.0
            if at["state"] == "TRANSITIONING":
                return self.say("the TV is loading it; if it asks, press Allow with the remote")
            if self._frozen(at):
                self.say("the picture froze; sending the next video")
                self.spot = None
                return self.play_next()
            self._on_screen()
            return self.say(f"playing {self._name(at.get('at', ''))}")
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
        self.say(f"sent {self._name()} to the TV")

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

    def keep_on(self, when: dt.datetime, clips: bool = True) -> None:
        """Outside the daytime videos: the TV stays on, with the evening clips or black. They
        go up once a stretch; if someone leaves them with the remote, the TV is theirs until
        the next one."""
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
        now = stretch(when)
        reel = "evening" if clips and now.endswith("evening") and videos("evening") else "black"
        self._show(reel)
        self.playing = False
        at = tv.now(self.screen)
        busy = at["state"] in ("PLAYING", "TRANSITIONING")
        n = None if at["state"] == "NO_MEDIA_PRESENT" else self._number(at["url"])
        if busy and n == self.up and n in self.files:
            self._moved_on(n)
        if busy and n == self.n:
            if at["state"] == "PLAYING" and self._frozen(at):
                self.say("the picture froze; sending the next video")
                self.spot = None
                self.play_next()
                self.playing = False
                return
            if at["state"] == "PLAYING":
                # Noted here too: the TV can answer "error" to a Play that worked.
                if _read("black.json").get("stretch") != now:
                    _write("black.json", {"stretch": now})
                self._on_screen()
            return self.say("black until the next start time" if reel == "black"
                            else f"playing {self._name(at.get('at', ''))}")
        if n is None:                                      # not one of ours: a person, or just turned on
            if _read("black.json").get("stretch") == now:
                return self.say("someone is using the TV; leaving it alone")
            if busy and not now.endswith("night"):
                return self.say("someone else is playing something on the TV; leaving it alone")
        again = n == self.n and not self.started
        if again and self.tries >= 5 and reel == "evening":
            again = False                                  # one bad clip can't hold up the rest
        if again and self.tries >= 5:
            return self.say(f"the TV won't show {self.files[self.n].stem}")
        self.tries = self.tries + 1 if again else 0
        self.play_next(again)
        self.playing = False
        _write("black.json", {"stretch": now})
        self.say(f"sent {self._name()} to the TV")

    def change_roll(self) -> None:
        """A new after-hours roll waits until the old one is off the screen: a file taken away
        mid-play freezes the picture, and a new order could repeat what just played."""
        new, roll, before = (HOME / n for n in ("evening_next", "evening", "evening_before"))
        if self.reel == "evening" or not new.is_dir():
            return
        try:
            shutil.rmtree(before, ignore_errors=True)
            if roll.is_dir():
                roll.rename(before)
            new.rename(roll)
            print(f"{dt.datetime.now(CENTRAL):%a %H:%M:%S} new after-hours roll: "
                  f"{len(videos('evening'))} in it", flush=True)
        except OSError as e:
            self.say(f"couldn't change the after-hours roll: {e}")

    def join(self) -> None:
        """Keeps the joined videos up to date, one folder at a time, next to the playing."""
        if self.joining is not None:
            if self.joining.poll() is None:
                return
            if self.joining.returncode:
                print("joining the videos didn't work; the separate ones keep playing", flush=True)
                self.join_at = time.time() + JOIN_AGAIN
            self.joining = None
        if time.time() < self.join_at:
            return
        for reel in ("videos", "evening"):
            files = loose(reel)
            try:
                if len(files) < 2 or joined.ready(HOME, reel, files):
                    continue
                now = joined.made_from(files)
            except OSError:
                continue
            if self.folders.get(reel) != now:          # still being copied in, maybe
                self.folders[reel], self.join_at = now, time.time() + SETTLED
                return
            print(f"{dt.datetime.now(CENTRAL):%a %H:%M:%S} joining the {len(files)} in {reel}", flush=True)
            self.joining = subprocess.Popen([sys.executable, "-m", "automations.lobby_tv.joined", reel],
                                            cwd=HOME.parents[1])
            return

    def look(self, when: dt.datetime) -> None:
        choice = _read("choice.json")
        on = wanted(when, choice)
        off = choice.get("mode") == "off" and choice.get("day") == when.date().isoformat()
        try:
            self.keep_playing() if on else self.keep_on(when, clips=not off)
            if self.screen:
                self.wifi.seen()
            elif self.wifi.missing(allowed=not stretch(when).endswith("night")):
                self.say("on the wrong Wi-Fi router for the TV; turned the Wi-Fi off and on")
        except tv.Refused as e:
            self.say(f"the TV refused: {str(e)[:120]}")
            self.unstick()
        except OSError as e:
            self.say(f"the TV didn't answer: {str(e)[:120]}")

    def loop(self) -> None:
        while True:
            self.change_roll()
            self.join()
            self.look(dt.datetime.now(CENTRAL))
            time.sleep(TICK if self.reel != "black" or not self.started else 20)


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
                          "tv": _read("tv.json").get("name"), "videos": [v.name for v in loose()],
                          "evening": [v.name for v in loose("evening")],
                          "joined": [r for r in ("videos", "evening") if videos(r) != loose(r)],
                          "choice": _read("choice.json")}, indent=1))
        return 0
    Lobby().loop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
