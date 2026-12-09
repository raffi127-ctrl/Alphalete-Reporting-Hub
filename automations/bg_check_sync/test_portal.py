"""Review / Unperformable inside a pending order, read off Sterling's portal
(Megan 2026-12-09). Offline: no browser, no relay, no sheet.

    python -m pytest automations/bg_check_sync/test_portal.py -q
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from automations.bg_check_sync import parse, portal
from automations.icd_alerts import sterling_status as SS


def _person(first, last, current=parse.TAKEN_PENDING):
    return SimpleNamespace(first=first, last=last, current=current,
                           key=f"{last.lower()}|{first.lower()}")


def _decision(p, new=None):
    return SimpleNamespace(person=p, new_status=new, reason="")


class TheVerdict(unittest.TestCase):
    """What the office box decides from the Submitted Services table."""

    def test_a_validator_at_review_inside_a_pending_order(self):
        got = SS.verdict([
            {"service": "Locator Select", "status": "Complete", "result": "CLEAR"},
            {"service": "State Search (Validator)", "status": "Complete", "result": "REVIEW"},
            {"service": "County Court Search", "status": "Pending", "result": "2026-12-11"}])
        self.assertEqual(got, (SS.REVIEW, ["State Search (Validator)"]))

    def test_an_unperformable_ssn_trace_beats_a_review(self):
        v, flagged = SS.verdict([
            {"service": "SSN Trace", "status": "Complete", "result": "UNPERFORMABLE"},
            {"service": "County", "status": "Complete", "result": "CONSIDER"}])
        self.assertEqual((v, flagged), (SS.UNPERFORMABLE, ["SSN Trace"]))

    def test_a_late_county_search_is_just_pending(self):
        self.assertEqual(SS.verdict([
            {"service": "DOJ Sex Offender Search", "status": "Complete", "result": "PASSED"},
            {"service": "County Court Search", "status": "Pending", "result": "2026-12-16"}]),
            (SS.PENDING, []))

    def test_passed_is_not_mistaken_for_a_review_word(self):
        self.assertEqual(SS.verdict([{"service": "x", "status": "Complete",
                                      "result": "PASSED"}])[0], SS.PENDING)


class PickingTheOrder(unittest.TestCase):
    ROWS = [
        {"id": "60000001", "candidate": "Fournier, Ada", "status": "Archived Invite",
         "package": "Sterling - Elite", "created": "2026-11-25"},
        {"id": "1880000002", "candidate": "Fournier, Ada Marie", "status": "Pending",
         "package": "Sterling - Elite", "created": "2026-11-25"},
        {"id": "1", "candidate": "Fournier, Ada", "status": "Completed",
         "package": "Drug Screen – 4 Panel", "created": "2026-11-26"}]

    def test_the_check_not_the_invite_nor_the_drug_screen(self):
        got, why = SS.pick_check(self.ROWS, "Ada", "Fournier")
        self.assertEqual((got["id"], why), ("1880000002", ""))

    def test_only_an_invite_is_nothing_run_yet(self):
        got, why = SS.pick_check(self.ROWS[:1], "Ada", "Fournier")
        self.assertIsNone(got)
        self.assertIn("nothing run yet", why)


class SearchWording(unittest.TestCase):
    """12/9: "First Last" with a two-word surname brought back every Garcia
    and the check said "no Sterling order" for someone who had one. "Last,
    First" goes first. Made-up names -- this repo is public."""

    def test_last_comma_first_is_tried_first(self):
        self.assertEqual(SS.search_terms("Luis", "Ortega Ruiz"),
                         ["Ortega Ruiz, Luis", "Luis Ortega Ruiz"])

    def test_a_two_word_surname_still_fits_the_row(self):
        self.assertTrue(SS._fits("Luis", "Ortega Ruiz", "Ortega Ruiz, Luis M"))
        self.assertTrue(SS._fits("Dana", "Vega Soto", "Vega Soto, Dana"))


class Writing(unittest.TestCase):
    """The Hub side: only forward, and only when the emails say less."""

    V = {"fournier|ada": {"status": "read", "verdict": "Review",
                               "flagged": ["State Search (Validator)"], "name": "Ada Fournier"}}

    def test_taken_pending_becomes_review_when_live(self):
        d = _decision(_person("Ada", "Fournier"))
        self.assertEqual(portal.overlay_one(d, self.V, live=True, log=lambda *_: None),
                         parse.REVIEW)
        self.assertEqual(d.new_status, parse.REVIEW)

    def test_off_says_so_and_writes_nothing(self):
        d = _decision(_person("Ada", "Fournier"))
        said = []
        self.assertEqual(portal.overlay_one(d, self.V, live=False, log=said.append),
                         parse.REVIEW)
        self.assertIsNone(d.new_status)
        self.assertIn("would mark Ada Fournier Review", said[0])

    def test_a_score_pass_from_email_always_wins(self):
        d = _decision(_person("Ada", "Fournier"), new=parse.PASSED)
        self.assertIsNone(portal.overlay_one(d, self.V, live=True, log=lambda *_: None))
        self.assertEqual(d.new_status, parse.PASSED)

    def test_never_lowers_what_the_sheet_already_says(self):
        for cur in (parse.REVIEW, parse.PASSED, parse.FAILED, parse.UNPERFORMABLE):
            d = _decision(_person("Ada", "Fournier", current=cur))
            self.assertIsNone(portal.overlay_one(d, self.V, live=True, log=lambda *_: None), cur)
            self.assertIsNone(d.new_status)

    def test_a_person_sterling_could_not_find_changes_nothing(self):
        v = {"fournier|ada": {"status": "not_found", "verdict": ""}}
        d = _decision(_person("Ada", "Fournier"))
        self.assertIsNone(portal.overlay_one(d, v, live=True, log=lambda *_: None))


class AskingAndCollecting(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "portal.json"
        self.jobs = {}

    def _request(self, office, kind, payload, mode):
        self.assertEqual((office, kind, mode), (portal.OFFICE, portal.JOB_KIND, "live"))
        jid = f"j{len(self.jobs) + 1}"
        self.jobs[jid] = payload
        return jid

    def test_ask_once_then_wait_then_collect_the_answer(self):
        people = [_person("Ada", "Fournier"), _person("Ben", "Okafor"),
                  _person("Ben", "Okafor")]
        r = portal.ask(people, dry_run=False, log=lambda *_: None, path=self.path,
                       request_job=self._request)
        self.assertEqual(r["asked"], 2)                 # the duplicate asked once
        again = portal.ask(people, dry_run=False, log=lambda *_: None, path=self.path,
                           request_job=self._request)
        self.assertEqual(again["asked"], 0)             # within ASK_EVERY_H

        answer = {"answered": True, "result": {"status": "done", "people": {
            "Ada Fournier": {"status": "read", "verdict": "Review",
                                  "flagged": ["State Search (Validator)"]},
            "Ben Okafor": {"status": "read", "verdict": "pending", "flagged": []}}}}
        got = portal.collect(log=lambda *_: None, path=self.path,
                             job_status=lambda o, j: answer)
        self.assertEqual(got["fournier|ada"]["verdict"], "Review")
        self.assertEqual(got["okafor|ben"]["verdict"], "pending")

    def test_dry_run_asks_nobody(self):
        r = portal.ask([_person("Ada", "Fournier")], dry_run=True,
                       log=lambda *_: None, path=self.path, request_job=self._request)
        self.assertEqual((r["asked"], self.jobs), (0, {}))

    def test_an_old_answer_is_not_used(self):
        portal.ask([_person("Ada", "Fournier")], dry_run=False, log=lambda *_: None,
                   path=self.path, request_job=self._request)
        answer = {"answered": True, "result": {"status": "done", "people": {
            "Ada Fournier": {"status": "read", "verdict": "Review", "flagged": []}}}}
        portal.collect(log=lambda *_: None, path=self.path, job_status=lambda o, j: answer)
        st = portal._load(self.path)
        st["verdicts"]["fournier|ada"]["at"] = (
            dt.datetime.now() - dt.timedelta(hours=portal.FRESH_H + 1)).isoformat()
        portal._save(st, self.path)
        self.assertEqual(portal.collect(log=lambda *_: None, path=self.path,
                                        job_status=lambda o, j: answer), {})


class HourlyAskTest(unittest.TestCase):
    """Megan 2026-12-09: the BG status updates every hour, so the next hourly
    run (which lands a few seconds UNDER an hour later) must ask again."""

    def test_the_next_hourly_run_asks_again(self):
        import datetime as dt
        p = _person("Ada", "Fournier")
        now = portal._now()
        last = (now - dt.timedelta(minutes=59, seconds=40)).isoformat(timespec="seconds")
        self.assertEqual(portal.due([p], {"asked": {p.key: last}}, now), [p])

    def test_not_twice_in_the_same_run(self):
        import datetime as dt
        p = _person("Ada", "Fournier")
        now = portal._now()
        last = (now - dt.timedelta(minutes=5)).isoformat(timespec="seconds")
        self.assertEqual(portal.due([p], {"asked": {p.key: last}}, now), [])


if __name__ == "__main__":
    unittest.main()
