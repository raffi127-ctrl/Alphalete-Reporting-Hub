"""pull_call_list: the Call Hub data call, paged whole, written as the
export file the audit's readers already parse.

  python -m unittest automations.sms_audit.test_pull_call_list
"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl

from automations.sms_audit import pull_call_list as P


def row(i, label="LM 3         ", code="left-msg", entered="12/11/2026"):
    return {"popId": 1000 + i, "id": 5000 + i, "first": "Ann{}".format(i),
            "last": "Lee", "board": "Indeed", "email": "a{}@x.com".format(i),
            "phone": "+1 (469) 555-{:04d}".format(i), "cellPhone": "",
            "rating": 0, "jobs": "AT&T Retail Associate, McKinney, TX",
            "entered": entered, "statusLabel": label, "status": code}


class FakePage:
    """Answers the hub's data call from a list, the way the server does."""

    def __init__(self, rows, *, cap=None, repeat=False, view=None):
        self.rows, self.cap, self.repeat = rows, cap, repeat
        self.view = len(rows) if view is None else view
        self.calls = []

    def evaluate(self, js, arg=None):
        path, body = arg
        q = dict(parse_qsl(body, keep_blank_values=True))
        self.calls.append(q)
        start, length = int(q["start"]), int(q["length"])
        if self.cap:
            length = min(length, self.cap)
        if q.get("show30fltr") != "true":
            total = self.view
            data = self.rows[:min(length, total)]
        else:
            total = len(self.rows)
            data = self.rows[0 if self.repeat else start:][:length]
            if self.repeat and start:
                data = self.rows[:length]
        return {"status": 200, "text": json.dumps(
            {"recordsTotal": total, "recordsFiltered": total, "data": data})}


BODY = ("method=getSimpleCallListNew&start=0&length=20&filterStr=&mode=active"
        "&rqst=TOKEN&accountId=5046&userId=1&show30fltr=false")


class StatusWording(unittest.TestCase):
    def test_grid_labels_become_the_exports_words(self):
        self.assertEqual(P.export_status("LM 3         "), "Left Message 3")
        self.assertEqual(P.export_status("LM 12"), "Left Message 12")
        self.assertEqual(P.export_status("ON HOLD"), "On Hold")
        self.assertEqual(P.export_status("NO ANSWER"), "No Answer")
        self.assertEqual(P.export_status("OPEN"), "OPEN")
        self.assertEqual(P.export_status("OPEN (CAME OFF HOLD)"),
                         "Open (Came Off Hold)")

    def test_every_called_status_still_reads_as_called(self):
        from automations.sms_audit.analyze import CALLED
        for lab in ("LM 1", "LM 9", "ON HOLD", "NO ANSWER", "OPEN",
                    "OPEN (CAME OFF HOLD)"):
            self.assertTrue(P.export_status(lab).startswith(CALLED), lab)


class FetchAll(unittest.TestCase):
    def test_reads_every_row_across_pages(self):
        rows = [row(i) for i in range(2500)]
        page = FakePage(rows, view=968)
        got, total, view = P.fetch_all(page, BODY, chunk=1000)
        self.assertEqual((len(got), total, view), (2500, 2500, 968))
        asked = [c for c in page.calls if c.get("show30fltr") == "true"]
        self.assertEqual([c["start"] for c in asked], ["0", "1000", "2000"])
        # the page's own ids ride along untouched
        self.assertTrue(all(c["accountId"] == "5046" and c["rqst"] == "TOKEN"
                            for c in page.calls))

    def test_a_server_cap_is_paged_through_not_taken_as_the_end(self):
        page = FakePage([row(i) for i in range(1771)], cap=500)
        got, total, _ = P.fetch_all(page, BODY, chunk=2000)
        self.assertEqual(len(got), 1771)

    def test_zero_on_the_server_is_an_empty_list(self):
        got, total, view = P.fetch_all(FakePage([]), BODY)
        self.assertEqual((got, total, view), ([], 0, 0))

    def test_paging_that_repeats_itself_fails(self):
        page = FakePage([row(i) for i in range(40)], cap=20, repeat=True)
        with self.assertRaises(P.PullError):
            P.fetch_all(page, BODY, chunk=20)

    def test_short_answer_fails_instead_of_passing_as_whole(self):
        class Short(FakePage):
            def evaluate(self, js, arg=None):
                got = json.loads(super().evaluate(js, arg)["text"])
                start = int(dict(parse_qsl(arg[1]))["start"])
                got["recordsTotal"] = got["recordsFiltered"] = 968
                got["data"] = got["data"][:20] if start == 0 else []
                return {"status": 200, "text": json.dumps(got)}
        page = Short([row(i) for i in range(968)])
        page.calls = []
        with self.assertRaises(P.PullError):
            # one batch of 20 then an empty one — 20 of 968 must not pass
            P.fetch_all(page, BODY)

    def test_no_account_in_the_pages_request_fails(self):
        with self.assertRaises(P.PullError):
            P.fetch_all(FakePage([row(1)]), "method=getSimpleCallListNew")

    def test_http_error_fails(self):
        class Down(FakePage):
            def evaluate(self, js, arg=None):
                return {"status": 500, "text": "boom"}
        with self.assertRaises(P.PullError):
            P.fetch_all(Down([]), BODY)


class ExportFile(unittest.TestCase):
    """The file pull_call_list writes is read by the audit's readers
    exactly as they read Megan's hand export."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        rows = [row(1, "LM 1"), row(2, "ON HOLD", "on-hold", "11/30/2026"),
                row(3, "OPEN (CAME OFF HOLD)", "open-hold")]
        (self.dir / "callList_11280.xls").write_text(
            P.export_html(rows, "call list office=11280 rows=3"),
            encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_call_list_loader(self):
        from automations.sms_audit import call_list as CL
        import datetime as dt
        with mock.patch.object(CL, "LOOK_IN", (self.dir,)):
            got, src = CL.load_call_list("11280")
        people = [g for g in got if g["saved"]]
        self.assertEqual(len(people), 3)
        self.assertEqual(people[0]["name"], "Ann1 Lee")
        self.assertEqual(people[0]["phone"], "4695550001")
        self.assertEqual(people[0]["status"], "Left Message 1")
        self.assertEqual(people[1]["saved"], dt.date(2026, 11, 30))
        self.assertEqual(people[1]["status"], "On Hold")

    def test_analyze_contact_lookup(self):
        from automations.sms_audit import analyze as A
        from automations.sms_audit import call_list as CL
        with mock.patch.object(CL, "LOOK_IN", (self.dir,)), \
                mock.patch.object(A, "OUTPUT_DIR", self.dir):
            contact = A.load_contact("11280")
        self.assertEqual(contact["call"]["4695550002"], "On Hold")
        self.assertEqual(A.reached_another_way(contact, "4695550001"),
                         (False, True))

    def test_never_reached_reader(self):
        from automations.sms_audit import never_reached_xlsx as NR
        with mock.patch.object(NR, "EXPORT_DIRS", [self.dir]):
            book = NR.call_status()["11280"]
        self.assertEqual(book["4695550003"], "Open (Came Off Hold)")
        self.assertEqual(len(book), 3)

    def test_empty_list_writes_a_readable_empty_file(self):
        from automations.sms_audit import call_list as CL
        (self.dir / "callList_23965.xls").write_text(
            P.export_html([], "call list office=23965 rows=0"),
            encoding="utf-8")
        with mock.patch.object(CL, "LOOK_IN", (self.dir,)):
            got, src = CL.load_call_list("23965")
        self.assertTrue(src)
        self.assertEqual([g for g in got if g["saved"]], [])


class NewestFileWins(unittest.TestCase):
    def test_a_stale_hand_export_does_not_shadow_the_pull(self):
        from automations.sms_audit import call_list as CL
        with tempfile.TemporaryDirectory() as a, \
                tempfile.TemporaryDirectory() as b:
            old = Path(a) / "callList_11280.xls"
            new = Path(b) / "callList_11280.xls"
            old.write_text("old", encoding="utf-8")
            new.write_text("new", encoding="utf-8")
            past = time.time() - 86400 * 70
            os.utime(old, (past, past))
            with mock.patch.object(CL, "LOOK_IN", (Path(a), Path(b))):
                self.assertEqual(CL.export_files("11280")[0], new)


if __name__ == "__main__":
    unittest.main()
