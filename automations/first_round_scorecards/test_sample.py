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
        now = run.draw(ms)[0]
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

    def test_two_offices_or_rooms_are_still_one_person(self):
        ms = [rec(i) for i in range(8)] + [rec(i, owner="Jairo Ruiz") for i in range(8, 16)]
        self.assertEqual(len(run.draw(ms)[0]), 5)

    def test_an_applicants_name_is_not_another_interviewer(self):
        t = names.Tracker([], ["Ana Lopez", "Bea Diaz"])
        ms = [rec(i) for i in range(8)] + [rec(i, f"Zed{'x' * i}") for i in range(8, 14)]
        self.assertEqual(len(run.draw(ms, tracker=t)[0]), 5)

    def test_two_people_who_share_a_first_name_get_five_each(self):
        day = DAY.isoformat()
        t = names.Tracker([["1", "a", day, "Ana Lopez", "X"], ["2", "b", day, "Ana Diaz", "Y"]],
                          ["Ana Lopez", "Ana Diaz"], (), [["a", "Rafael Hidalgo"], ["b", "Jairo Ruiz"]])
        ms = [rec(i) for i in range(8)] + [rec(i, owner="Jairo Ruiz") for i in range(8, 16)]
        self.assertEqual(len(run.draw(ms, tracker=t)[0]), 10)


class CapTest(unittest.TestCase):
    def rows(self, a, b):
        return [({"recording_id": i}, {"s": 1}, "") for i in range(a, b)]

    def test_never_over_five_counting_what_is_posted(self):
        none = ({"recording_id": 99}, None, "short")
        got = run.cap({"Ana": self.rows(0, 11) + [none], "Bea": self.rows(20, 23)}, {})
        self.assertEqual((len(got["Ana"]), len(got["Bea"])), (6, 3))      # 5 scored + the short one
        saved = {str(i): {"name": "Ana", "row": [{}, {"s": 1}, ""]} for i in range(50, 53)}
        self.assertEqual(len(run.cap({"Ana": self.rows(0, 5)}, saved)["Ana"]), 2)
        saved.update({str(i): {"name": "Ana", "row": [{}, {"s": 1}, ""]} for i in range(53, 55)})
        self.assertEqual(run.cap({"Ana": self.rows(0, 5)}, saved), {})

    def test_post_holds_the_limit_for_the_uploads(self):
        seen = []
        saved = {str(i): {"name": "Ana", "row": [{}, {"s": 1}, ""]} for i in range(50, 54)}
        from automations.shared import slack_metrics_post as smp
        with mock.patch.object(smp, "_client"), mock.patch.object(run, "_saved", return_value=saved), \
                mock.patch.object(run, "_ledger", return_value={}), \
                mock.patch.object(run, "_open_day_thread", return_value="1.1"), \
                mock.patch.object(run, "_fill_index"), mock.patch.object(run, "_remember"), \
                mock.patch.object(run, "_post_day_pdf",
                                  side_effect=lambda *a, **k: seen.append(len(a[5])) or "1.2"):
            run.post(DAY, {"Ana": self.rows(0, 5)}, preview=False, one_thread=True, write_docs=False)
        self.assertEqual(seen, [1])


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
                mock.patch.object(run, "_add_scheduled"), mock.patch.object(run, "_saved", return_value={}), \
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

    def test_different_guesses_that_turn_out_to_be_one_person_stay_at_five(self):
        out = self.go([rec(i) for i in range(6)] + [rec(i, "Zed") for i in range(6, 12)], None)
        self.assertEqual(sum(1 for _, r, _ in out["Ana"] if r), 5)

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

    def test_uploads_count_the_fathom_ones_of_every_office(self):
        ms = [rec(i) for i in range(4)] + [rec(9, owner="Jairo Ruiz")]
        self.assertEqual(uploaded.in_fathom(ms, "Ana Lopez"), 5)
        self.assertEqual(uploaded.in_fathom(ms, "Bea"), 0)


if __name__ == "__main__":
    unittest.main()
