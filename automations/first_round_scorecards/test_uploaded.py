import datetime as dt
import unittest

from automations.first_round_scorecards import day_pdf, fathom, uploaded as up, zoom_local

D = dt.date


def f(name, made="2026-12-16T22:00:00.000Z", mod=None, folder=""):
    return {"name": name, "createdTime": made, "modifiedTime": mod or made, "folder": folder}


class DayTest(unittest.TestCase):
    def test_whatsapp_name_wins(self):
        x = f("WhatsApp Ptt 2026-12-11 at 8.22.00 AM.ogg", "2026-12-14T21:55:00.000Z")
        self.assertEqual(up.file_day(x, [D(2026, 12, 14)]), D(2026, 12, 11))

    def test_subfolder_date(self):
        self.assertEqual(up.file_day(f("Slot 9:45.m4a", folder="12/14"), [D(2026, 12, 16)]),
                         D(2026, 12, 14))

    def test_folder_name_that_is_no_date(self):
        self.assertEqual(up.file_day(f("a.m4a", folder="Zoom 45/99"), []), D(2026, 12, 16))

    def test_zoom_is_when_it_was_saved_not_uploaded(self):
        x = f("audio2782775939.m4a", "2026-12-16T15:56:00.000Z", "2026-12-15T18:37:00.000Z")
        self.assertEqual(up.file_day(x, [D(2026, 12, 14), D(2026, 12, 16)]), D(2026, 12, 15))

    def test_uploaded_next_morning_counts_for_the_day_typed(self):
        x = f("New Recording.m4a", "2026-12-16T14:40:00.000Z")
        self.assertEqual(up.file_day(x, [D(2026, 12, 15)]), D(2026, 12, 15))
        self.assertEqual(up.file_day(x, [D(2026, 12, 15), D(2026, 12, 16)]), D(2026, 12, 16))

    def test_late_night_utc_is_still_that_day_in_texas(self):
        self.assertEqual(up.file_day(f("x.m4a", "2026-12-17T02:00:00.000Z"), []), D(2026, 12, 16))


class StartTest(unittest.TestCase):
    def up_meeting(self):
        x = {"key": "k", "id": "i", "name": "audio1.m4a", "day": D(2026, 12, 16),
             "who": "Ana", "owner": ""}
        return up.meeting(x, {"minutes": 10.0, "lines": [["00:00:01", "hi"]]})

    def test_slot(self):
        day = D(2026, 12, 16)
        self.assertEqual(up.slot_start("Slot 9;45.m4a", day).hour, 9)
        self.assertEqual(up.slot_start("2:15.m4a", day).hour, 14)
        self.assertIsNone(up.slot_start("Los Ceibos 17.m4a", day))
        self.assertIsNone(up.slot_start("WhatsApp Ptt 2026-12-11 at 8.22.00 AM.ogg", day))

    def test_unknown_time_is_never_shown_as_real(self):
        m = self.up_meeting()
        up.use_slot(m)
        self.assertFalse(m["time_known"])
        self.assertEqual(day_pdf._start_text(m, " CT"), "Uploaded")
        self.assertEqual(fathom.minutes({k: v for k, v in m.items() if k != "transcript"}), 10)

    def test_booked_slot_stands_in(self):
        m = self.up_meeting()
        m["scheduled_ct"] = dt.datetime(2026, 12, 16, 13, 15, tzinfo=fathom.CT)
        up.use_slot(m)
        self.assertEqual(day_pdf._start_text(m, " CT"), "1:15 PM CT")
        self.assertEqual(fathom.minutes({k: v for k, v in m.items() if k != "transcript"}), 10)

    def test_fathom_clock_unchanged(self):
        self.assertEqual(day_pdf._start_text({"recording_start_time": "2026-12-16T14:53:00Z"}, " CT"),
                         "8:53 AM CT")


class RowsTest(unittest.TestCase):
    def test_fathom_links_and_docs_left_out(self):
        base = "https://drive.google.com/drive/folders/abc?usp=sharing"
        rows = [["2026-12-16", "Ana B", base, "", "X (Y) — Rafael Hidalgo"],
                ["2026-12-14", "Ana B", base, "", "X — Carlos Hidalgo"],
                ["2026-12-16", "Ana B", "https://fathom.video/share/z", "", ""],
                ["2026-12-16", "Eva C", "https://docs.google.com/document/d/q/edit", "", ""],
                ["2026-12-16", "Eva C", "https://drive.google.com/file/d/f1/view", "", ""]]
        got = up.rows_for([D(2026, 12, 16)], rows)
        self.assertEqual([(e["who"], e["id"]) for e in got], [("Ana B", "abc"), ("Eva C", "f1")])
        self.assertEqual(got[0]["days"], [D(2026, 12, 14), D(2026, 12, 16)])
        self.assertEqual(got[0]["offices"], {D(2026, 12, 16): "Rafael Hidalgo"})


class FathomTest(unittest.TestCase):
    def test_same_interview_found_by_what_the_applicant_said(self):
        script = "our hiring process has two steps and this is the first one so tell me about yourself "
        a = script + "i worked at a bakery in dallas for three years with my cousin"
        b = script + "i just finished school and i drive a truck on weekends for my dad"
        day = up.FathomDay([{"id": i, "transcript": [{"text": t}]} for i, t in enumerate((a, b))])
        top, second, hit = day.best(a)
        self.assertEqual((up.verdict(top, second), hit["id"]), ("same", 0))
        top, second, _ = day.best("we sold cars in miami before the store closed down last summer")
        self.assertEqual(up.verdict(top, second), "new")

    def test_measured_on_12_16(self):
        self.assertEqual(up.verdict(.83, .61), "same")
        self.assertEqual(up.verdict(.64, .34), "same")
        self.assertEqual(up.verdict(.61, .58), "unsure")
        self.assertEqual(up.verdict(.23, .23), "new")

    def test_no_fathom_that_day(self):
        self.assertIsNone(up.FathomDay([]).best("anything at all said here")[2])


class SpeedTest(unittest.TestCase):
    def test_compares_and_leaves_the_saved_grade_alone(self):
        from unittest import mock
        import numpy as np
        from automations.first_round_scorecards import grade
        from automations.shared import pkg
        x = {"key": "k", "id": "i", "name": "a 1.m4a", "day": D(2026, 12, 16), "who": "Ana", "owner": ""}
        saved = {"minutes": 1.0, "start": "", "lines": [["00:00:01", "hi there"]], "result": {"s": 80}}
        with mock.patch.object(up, "find", return_value=([x], [])), \
                mock.patch.object(up, "_cache", return_value=saved), \
                mock.patch.object(up, "_keep") as keep, mock.patch.object(up, "_download"), \
                mock.patch.object(pkg, "ensure") as fw, \
                mock.patch.object(zoom_local, "_decode", return_value=np.zeros(16000 * 60)), \
                mock.patch.object(zoom_local, "hear", return_value=[(1.0, 2.0, "Hi there")]), \
                mock.patch.object(grade, "grade_checked", return_value={"s": 90}), \
                mock.patch.object(grade, "score", side_effect=lambda r: {"score": r["s"]}):
            text, bad = up.speed_test(D(2026, 12, 16))
        self.assertEqual(bad, 0)
        self.assertIn("a 1: 80 → 90  (mismo texto 100%)", text)
        self.assertEqual(fw.return_value.WhisperModel.call_args.kwargs["device"], "mps")
        keep.assert_not_called()


class CountTest(unittest.TestCase):
    def test_counts_without_saving_grading_or_posting(self):
        from unittest import mock
        import numpy as np
        from automations.first_round_scorecards import grade
        from automations.shared import pkg, slack_metrics_post as smp
        files = [{"key": k, "id": k, "name": k + ".m4a", "who": "Ana"} for k in ("a", "b")]
        said = "i worked at a bakery in dallas for three years with my cousin"
        other = "we sold cars in miami before the store closed down last summer"
        with mock.patch.object(up, "find", return_value=(files, [])), \
                mock.patch.object(up, "_keep") as keep, mock.patch.object(up, "_download"), \
                mock.patch.object(pkg, "ensure"), mock.patch.object(smp, "_client") as slack, \
                mock.patch.object(grade, "grade_checked") as graded, \
                mock.patch.object(fathom, "meetings_on",
                                  return_value=[{"transcript": [{"text": said}]}]), \
                mock.patch.object(zoom_local, "_decode", return_value=np.zeros(16000 * 600)), \
                mock.patch.object(zoom_local, "hear", side_effect=[[(0, 1, said)], [(0, 1, other)]]):
            self.assertEqual(up.main(["--date", "2026-12-16", "--count", "--post"]), 0)
        for never in (keep, slack, graded):
            never.assert_not_called()


class CapAndBatchTest(unittest.TestCase):
    def run_build(self, n, skips=(), used=None, batch=None):
        """build() on n recordings of one person; (graded, note, how many heard)."""
        from unittest import mock
        from automations.first_round_scorecards import grade, names, run
        from automations.shared import pkg
        day = D(2026, 12, 18)
        files = [{"key": f"k{i}", "id": f"k{i}", "name": f"{i}.m4a", "day": day, "who": "Ana",
                  "owner": "", "modifiedTime": f"2026-12-18T{10 + i}:00:00Z"} for i in range(n)]
        self.saved = {}

        def listen(f, _):
            return {"minutes": 10, "lines": [["00:00:01", "hi"]] * 40,
                    "skip": "Fathom recorded it too" if f["key"] in skips else ""}
        self.normal = mock.Mock(return_value={"s": 1})
        with mock.patch.object(up, "find", return_value=(files, [])), \
                mock.patch.object(up, "listen", side_effect=listen) as heard, \
                mock.patch.object(pkg, "ensure"), mock.patch.object(fathom, "meetings_on", return_value=[]), \
                mock.patch.object(names, "load_safe", return_value=None), \
                mock.patch.object(run, "_add_scheduled"), \
                mock.patch.object(up, "_keep", side_effect=self.saved.__setitem__), \
                mock.patch.object(grade, "batch_send", return_value="b1") as self.send, \
                mock.patch.object(grade, "batch_read", side_effect=batch or (
                    lambda b, until: {k: "msg" for k in self.send.call_args.args[0]})), \
                mock.patch.object(grade, "answer", return_value={"s": 2}), \
                mock.patch.object(grade, "grade", self.normal):
            out, note = up.build([day], used=used)
        return out.get(day, {}).get("Ana", []), note, heard.call_count

    def test_five_a_day_at_random_and_the_rest_never_heard(self):
        rows, note, heard = self.run_build(12)
        self.assertEqual((len(rows), heard, note["over"]), (5, 5, 7))
        from automations.first_round_scorecards import run
        self.assertEqual({m["recording_id"] for m, _, _ in rows}, {
            "upload-" + k for k in sorted((f"k{i}" for i in range(12)), key=run.drawn)[:5]})
        self.normal.assert_not_called()

    def test_one_fathom_has_does_not_use_up_a_place(self):
        from automations.first_round_scorecards import run
        rows, note, heard = self.run_build(
            12, skips=set(sorted((f"k{i}" for i in range(12)), key=run.drawn)[:2]))
        self.assertEqual((len(rows), heard, len(note["fathom"])), (5, 7, 2))

    def test_what_fathom_recorded_counts_too(self):
        from unittest import mock
        with mock.patch.object(up, "in_fathom", return_value=3):
            rows, _, heard = self.run_build(9)
        self.assertEqual((len(rows), heard), (2, 2))

    def test_what_an_earlier_night_graded_counts(self):
        rows, note, _ = self.run_build(4, used={"2026-12-18|Ana": 3})
        self.assertEqual((len(rows), note["used"]["2026-12-18|Ana"]), (2, 5))

    def test_batch_not_done_waits_for_the_next_night_and_keeps_its_id(self):
        rows, note, _ = self.run_build(2, batch=lambda b, until: None)
        self.assertEqual((rows, len(note["later"]), note["failed"]), ([], 2, []))
        self.assertEqual({h["batch"] for h in self.saved.values()}, {"b1"})
        self.normal.assert_not_called()

    def test_one_the_batch_could_not_do_is_graded_directly(self):
        rows, _, _ = self.run_build(2, batch=lambda b, until: {"k0": "msg", "k1": None})
        self.assertEqual([r["s"] for _, r, _ in rows], [2, 1])
        self.assertEqual(self.normal.call_count, 1)


class SafeTest(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        on = mock.patch.object(up, "LIVE", True)
        on.start()
        self.addCleanup(on.stop)

    def test_off_means_nothing_runs(self):
        from unittest import mock
        now = dt.datetime(2026, 12, 18, 19, 5, tzinfo=fathom.CT)
        with mock.patch.object(up, "LIVE", False), mock.patch.object(up, "build") as build:
            self.assertEqual((up.night(now), up.post_ready(now.date())), (0, 0))
        build.assert_not_called()

    def test_night_hours(self):
        at = lambda d, h, m=0: up.night_of(dt.datetime(2026, 12, d, h, m, tzinfo=fathom.CT))
        self.assertIsNone(at(18, 18, 59))
        self.assertEqual(at(18, 19), D(2026, 12, 18))
        self.assertEqual(at(19, 2, 29), D(2026, 12, 18))      # Friday's night, Saturday's clock
        self.assertIsNone(at(19, 2, 30))
        self.assertIsNone(at(19, 20))                         # Saturday
        self.assertIsNone(at(21, 1))                          # Sunday's night

    def test_no_backlog_and_no_weekend(self):
        self.assertEqual(up.night_days(D(2026, 12, 18)), [D(2026, 12, 18)])
        self.assertEqual(up.night_days(D(2026, 12, 21)), [D(2026, 12, 21), D(2026, 12, 18)])

    def test_grades_survive_the_trip(self):
        at = dt.datetime(2026, 12, 18, 9, 45, tzinfo=fathom.CT)
        sent = {D(2026, 12, 18): {"Ana": [({"recording_id": "upload-k", "scheduled_ct": at}, {"s": 1}, ""),
                                          ({"recording_id": "upload-j", "scheduled_ct": ""}, None, "short")]}}
        self.assertEqual(up._unpack(up._pack(D(2026, 12, 18), sent)), sent)

    def test_posted_once_and_only_after_the_days_own_post(self):
        from unittest import mock
        from automations.first_round_scorecards import board, drive_auth, run
        day = D(2026, 12, 18)
        svc = mock.MagicMock()
        svc.files().list().execute.return_value = {"files": [{"id": "f1", "name": "2026-12-18.json"}]}
        svc.files().get_media().execute.return_value = up._pack(
            day, {day: {"Ana": [({"recording_id": "upload-k"}, {"s": 1}, "")]}}).encode()
        book = {"_days_done": []}
        with mock.patch.object(drive_auth, "service", return_value=svc), \
                mock.patch.object(up, "_handoff", return_value="h"), \
                mock.patch.object(run, "_ledger", side_effect=lambda: book), \
                mock.patch.object(run, "_save", side_effect=book.update), \
                mock.patch.object(board, "update"), \
                mock.patch.object(run, "post", side_effect=[1, 0]) as post:
            up.post_ready(day)
            self.assertEqual(post.call_count, 0)              # Fathom's post isn't out yet
            book["_days_done"] = [day.isoformat()]
            up.post_ready(day)                                # failed: tried again
            up.post_ready(day)
            up.post_ready(day)
        self.assertEqual(post.call_count, 2)

    def test_night_runs_once_and_never_resends(self):
        from unittest import mock
        from automations.first_round_scorecards import doc, drive_auth
        day, saved = D(2026, 12, 18), {}
        now = dt.datetime(2026, 12, 18, 19, 5, tzinfo=fathom.CT)
        note = {"files": 1, "closed": [], "fathom": [], "skipped": [], "failed": [], "later": [],
                "over": 0, "used": {"2026-12-18|Ana": 1}, "minutes": 10, "took": 3}
        rows = {day: {"Ana": [({"recording_id": "upload-k"}, {"s": 1}, "")]}}
        with mock.patch.object(up, "build", return_value=(rows, note)) as build, \
                mock.patch.object(drive_auth, "service"), mock.patch.object(doc, "_folder"), \
                mock.patch.object(up, "_cache", side_effect=lambda k: saved.get(k, {})), \
                mock.patch.object(up, "_keep", side_effect=saved.__setitem__):
            self.assertEqual(up.night(now), 0)
            self.assertEqual(up.night(now + dt.timedelta(hours=1)), 0)
            self.assertEqual(build.call_count, 1)
            up.night(now + dt.timedelta(days=3))
        self.assertEqual(build.call_args.kwargs["skip"], {"upload-k"})
        self.assertEqual(build.call_args.kwargs["used"], {"2026-12-18|Ana": 1})

    def test_whatsapp_notes_are_small(self):
        got = zoom_local.pick_audio([{"name": "a.ogg", "size": "900000"},
                                     {"name": "b.m4a", "size": "900000"},
                                     {"name": "c.ogg", "size": "90000"}])
        self.assertEqual([x["name"] for x in got], ["a.ogg"])


if __name__ == "__main__":
    unittest.main()
