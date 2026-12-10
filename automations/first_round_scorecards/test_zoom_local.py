import unittest

from automations.first_round_scorecards import zoom_local as z

VTT = """WEBVTT


00:00:00.696 --> 00:00:01.240
Okay, perfect.

00:00:03.544 --> 00:00:20.544
Our hiring process has two steps.
This is the first one.

00:01:05.000 --> 00:01:06.000
Yes, ma'am.
"""


class VttTest(unittest.TestCase):
    def test_cues_become_unlabeled_lines(self):
        self.assertEqual(z.vtt_lines(VTT), [
            "[00:00:00] ?: Okay, perfect.",
            "[00:00:03] ?: Our hiring process has two steps. This is the first one.",
            "[00:01:05] ?: Yes, ma'am.",
        ])

    def test_empty(self):
        self.assertEqual(z.vtt_lines("WEBVTT\n\n"), [])


class PartTest(unittest.TestCase):
    def test_with_magic(self):
        self.assertEqual(z.part_number("video11619521492.vtt", "619521492"), 11)
        self.assertEqual(z.part_number("video1619521492.vtt", "619521492"), 1)

    def test_not_a_part(self):
        self.assertEqual(z.part_number("chat.txt", "619521492"), 0)


class NaturalTest(unittest.TestCase):
    def test_phone_memos_sort_by_number(self):
        names = ["Potos\u00ed 61.m4a", "Potos\u00ed 9.m4a", "Potos\u00ed 55.m4a"]
        self.assertEqual(sorted(names, key=z._natural),
                         ["Potos\u00ed 9.m4a", "Potos\u00ed 55.m4a", "Potos\u00ed 61.m4a"])


class PickAudio(unittest.TestCase):
    def test_zoom_without_vtt_keeps_audio_drops_video_and_blips(self):
        # Vicky's 'Dic 2' folder, 12/8 + 12/9 (two recordings, one folder)
        files = [{"name": n, "size": str(sz)} for n, sz in [
            ("audio1552257983.m4a", 13649869), ("video1552257983.mp4", 115184844),
            ("audio2552257983.m4a", 153447), ("video2552257983.mp4", 366620),
            ("audio3552257983.m4a", 29115), ("video3552257983.mp4", 70874),
            ("audio1756073996.m4a", 7280720), ("video1756073996.mp4", 46400295),
            ("audio2756073996.m4a", 8261332), ("video2756073996.mp4", 97600363),
            ("recording.conf", 127), ("recording (1).conf", 127)]]
        got = sorted(f["name"] for f in z.pick_audio(files))
        self.assertEqual(got, ["audio1552257983.m4a", "audio1756073996.m4a",
                               "audio2756073996.m4a"])

    def test_phone_memos_untouched(self):
        files = [{"name": "Potosí 57.m4a", "size": "4000000"},
                 {"name": "Potosí 58.m4a", "size": "6000000"}]
        self.assertEqual(len(z.pick_audio(files)), 2)

    def test_video_alone_is_kept(self):
        self.assertEqual(len(z.pick_audio([{"name": "video1123456789.mp4",
                                            "size": "90000000"}])), 1)


if __name__ == "__main__":
    unittest.main()
