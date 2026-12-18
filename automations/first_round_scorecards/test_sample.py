"""The random 5 a day per interviewer (Megan 2026-12-18)."""
import datetime as dt
import unittest
from unittest import mock

from automations.first_round_scorecards import grade, names, run, uploaded, zooms

DAY = dt.date(2026, 12, 18)


def rec(i, who="Ana", owner="Rafael Hidalgo", lines=40):
    text = [{"timestamp": "00:00:01", "text": f"Hi, my name is {who}", "speaker": {"display_name": "Z"}}]
    return {"recording_id": i, "owner": owner, "recorded_by": {"name": "Z", "email": "z@x.com"},
            "recording_start_time": f"2026-12-18T{14 + i // 60:02d}:{i % 60:02d}:00Z",
            "recording_end_time": "2026-12-18T23:00:00Z", "share_url": "u",
            "transcript": text * lines}


class DrawTest(unittest.TestCase):
    def test_five_each_not_the_first_five_and_the_same_on_a_retry(self):
        ms = [rec(i) for i in range(20)] + [rec(i, "Bea") for i in range(20, 23)]
        now, _ = run.draw(ms)
        ana = [m["recording_id"] for m in now if m["recording_id"] < 20]
        self.assertEqual((len(ana), len(now)), (5, 8))
        self.assertNotEqual(sorted(ana), [0, 1, 2, 3, 4])
        self.assertEqual({m["recording_id"] for m in run.draw(ms[::-1])[0]},
                         {m["recording_id"] for m in now})

    def test_posted_ones_count_and_nothing_is_added_to_a_full_day(self):
        ms = [rec(i) for i in range(20)]
        first = {str(m["recording_id"]) for m in run.draw(ms)[0]}
        self.assertEqual(run.draw(ms, first)[0], [])
        self.assertEqual(len(run.draw(ms, set(list(first)[:3]))[0]), 2)

    def test_same_first_name_in_two_offices_is_two_people(self):
        ms = [rec(i) for i in range(8)] + [rec(i, owner="Jairo Ruiz") for i in range(8, 16)]
        self.assertEqual(len(run.draw(ms)[0]), 10)


class BuildTest(unittest.TestCase):
    def go(self, ms, batch, not_interview=(), done=()):
        self.direct = mock.Mock(side_effect=lambda t, **k: {"is_interview": True, "interviewer_name": "Ana"})
        sent = []

        def send(asks):
            sent.append(list(asks))
            return f"b{len(sent)}"
        self.sent = sent
        with mock.patch.object(run.fathom, "meetings_on", return_value=ms), \
                mock.patch.object(zooms, "owner", side_effect=lambda m, _: m["owner"]), \
                mock.patch.object(zooms, "zoom_of", return_value={}), \
                mock.patch.object(names, "load_safe", return_value=None), \
                mock.patch.object(run, "_add_scheduled"), \
                mock.patch.object(grade, "batch_send", side_effect=send), \
                mock.patch.object(grade, "batch_stop") as self.stop, \
                mock.patch.object(grade, "batch_read", side_effect=batch or (
                    lambda b, until: {k: k for k in sent[int(b[1:]) - 1]})), \
                mock.patch.object(grade, "answer", side_effect=lambda msg, **k: {
                    "is_interview": msg not in not_interview, "interviewer_name": "Ana"}), \
                mock.patch.object(grade, "grade", self.direct):
            return run.build(DAY, do_grade=True, sample=True, skip=done)

    def test_batch_grades_the_five(self):
        out = self.go([rec(i) for i in range(12)], None)
        self.assertEqual((len(out["Ana"]), len(self.sent), len(self.sent[0])), (5, 1, 5))
        self.direct.assert_not_called()

    def test_not_an_interview_is_replaced(self):
        ms = [rec(i) for i in range(12)]
        bad = str(run.draw(ms)[0][0]["recording_id"])
        out = self.go(ms, None, not_interview={bad})
        self.assertEqual(sum(1 for _, r, _ in out["Ana"] if r), 5)

    def test_slow_batch_is_stopped_and_the_rest_graded_directly(self):
        out = self.go([rec(i) for i in range(12)], lambda b, until: None)
        self.assertEqual((len(out["Ana"]), self.direct.call_count), (5, 5))
        self.stop.assert_called_once_with("b1")

    def test_batch_down_grades_directly(self):
        out = self.go([rec(i) for i in range(3)], mock.Mock(side_effect=OSError("x")))
        self.assertEqual((len(out["Ana"]), self.direct.call_count), (3, 3))

    def test_uploads_count_the_fathom_ones_of_the_same_office(self):
        ms = [rec(i) for i in range(4)] + [rec(9, owner="Jairo Ruiz")]
        self.assertEqual(uploaded.in_fathom(ms, "Ana Lopez", "Rafael Hidalgo"), 4)
        self.assertEqual(uploaded.in_fathom(ms, "Bea", "Rafael Hidalgo"), 0)


if __name__ == "__main__":
    unittest.main()
