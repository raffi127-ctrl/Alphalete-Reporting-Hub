"""python -m unittest automations.lobby_tv.test_roll   (no Drive, no TV)"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.lobby_tv import roll


class PretendDrive:
    def __init__(self):
        self.kept, self.sent, self.got = {}, [], []

    def folder(self, make=False):
        return "F" if make or self.kept else None

    def files(self, folder):
        return {n: n for n in self.kept}

    def put(self, folder, name, data, have=None):
        self.kept[name] = data
        self.sent.append(name)

    def get(self, file_id):
        self.got.append(file_id)
        return self.kept[file_id]


class Roll(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mac, self.home = Path(tmp.name) / "mac", Path(tmp.name) / "lucy"
        (self.home / "videos").mkdir(parents=True)
        (self.home / "evening").mkdir()
        (self.home / "evening" / "01 Old.mp4").write_bytes(b"old")
        (self.home / "videos" / "1a Locations map.mp4").write_bytes(b"map")
        self.mac.mkdir()
        self.drive = PretendDrive()
        p = mock.patch("builtins.print")
        p.start()
        self.addCleanup(p.stop)

    def send(self, *clips):
        items = [{"title": t, "file": str(self.mac / t)} for t in clips]
        for t in clips:
            if not (self.mac / t).exists():
                (self.mac / t).write_bytes(t.encode())
        items.insert(1, {"title": "Map", "link": "1a Locations map.mp4"})
        order = self.mac / "order.json"
        order.write_text(json.dumps(items), encoding="utf-8")
        return roll.send(order, self.drive)

    def waiting(self):
        d = self.home / "evening_next"
        return {p.name: p.read_bytes() for p in d.iterdir()} if d.is_dir() else None

    def test_arrives_in_order_and_leaves_the_playing_roll_alone(self):
        self.send("A", "B")
        self.assertEqual(self.drive.sent[-1], roll.ORDER)          # never a half-sent roll
        try:
            self.assertEqual(roll.fetch(self.drive, self.home), 0)
        except OSError:
            self.skipTest("this computer doesn't allow links")
        self.assertEqual(self.waiting(), {"01 A.mp4": b"A", "02 Map.mp4": b"map", "03 B.mp4": b"B"})
        self.assertEqual([p.name for p in (self.home / "evening").iterdir()], ["01 Old.mp4"])

    def test_only_new_clips_travel(self):
        self.send("A", "B")
        try:
            roll.fetch(self.drive, self.home)
        except OSError:
            self.skipTest("this computer doesn't allow links")
        self.drive.sent, self.drive.got = [], []
        self.send("C", "A")
        roll.fetch(self.drive, self.home)
        self.assertEqual((len(self.drive.sent), len(self.drive.got)), (2, 2))    # C and the order
        self.assertEqual(sorted(self.waiting()), ["01 C.mp4", "02 Map.mp4", "03 A.mp4"])

    def test_a_damaged_clip_changes_nothing(self):
        self.send("A")
        clip = next(n for n in self.drive.kept if n != roll.ORDER)
        self.drive.kept[clip] = b"cut short"
        with self.assertRaises(SystemExit):
            roll.fetch(self.drive, self.home)
        self.assertIsNone(self.waiting())

    def test_nothing_on_drive_changes_nothing(self):
        self.assertEqual(roll.fetch(self.drive, self.home), 1)
        self.assertIsNone(self.waiting())

    def test_same_title_twice_is_not_sent(self):
        with self.assertRaises(SystemExit):
            self.send("A", "A")
        self.assertEqual(self.drive.sent, [])


if __name__ == "__main__":
    unittest.main()
