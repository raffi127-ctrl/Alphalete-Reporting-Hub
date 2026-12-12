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
    def setUp(self):
        sleep = mock.patch.object(P.time, "sleep")
        self.slept = sleep.start()
        self.addCleanup(sleep.stop)

    def test_the_whole_list_in_one_call(self):
        rows = [row(i) for i in range(1771)]
        page = FakePage(rows, view=968)
        got, total, view = P.fetch_all(page, BODY)
        self.assertEqual((len(got), total, view), (1771, 1771, 968))
        reads = [c for c in page.calls
                 if c.get("show30fltr") == "true" and c["length"] != "1"]
        self.assertEqual([(c["start"], c["length"]) for c in reads],
                         [("0", "1871")])
        # the page's own ids ride along untouched
        self.assertTrue(all(c["accountId"] == "5046" and c["rqst"] == "TOKEN"
                            for c in page.calls))

    def test_a_server_cap_is_paged_through_not_taken_as_the_end(self):
        page = FakePage([row(i) for i in range(2500)], cap=1000)
        got, total, _ = P.fetch_all(page, BODY)
        self.assertEqual(len(got), 2500)
        reads = [c["start"] for c in page.calls
                 if c.get("show30fltr") == "true" and c["length"] != "1"]
        self.assertEqual(reads, ["0", "1000", "2000"])

    def test_zero_on_the_server_is_an_empty_list(self):
        got, total, view = P.fetch_all(FakePage([]), BODY)
        self.assertEqual((got, total, view), ([], 0, 0))

    def test_a_list_that_moved_under_a_paged_read_is_read_again(self):
        """12/12: 11280 came back with one applicant twice."""
        class Moving(FakePage):
            reads = 0

            def evaluate(self, js, arg=None):
                q = dict(parse_qsl(arg[1]))
                out = super().evaluate(js, arg)
                if q.get("show30fltr") == "true" and q["start"] == "20":
                    Moving.reads += 1
                    if Moving.reads == 1:      # first read: shifted a row
                        j = json.loads(out["text"])
                        j["data"] = [self.rows[19]] + j["data"][:-1]
                        out = {"status": 200, "text": json.dumps(j)}
                return out
        page = Moving([row(i) for i in range(60)], cap=20)
        got, total, _ = P.fetch_all(page, BODY)
        self.assertEqual(len(got), 60)
        self.assertEqual(len({g["popId"] for g in got}), 60)

    def test_paging_that_keeps_repeating_fails(self):
        page = FakePage([row(i) for i in range(40)], cap=20, repeat=True)
        with self.assertRaises(P.PullError):
            P.fetch_all(page, BODY)

    def test_short_answer_fails_instead_of_passing_as_whole(self):
        class Short(FakePage):
            def evaluate(self, js, arg=None):
                got = json.loads(super().evaluate(js, arg)["text"])
                start = int(dict(parse_qsl(arg[1]))["start"])
                got["recordsTotal"] = got["recordsFiltered"] = 968
                got["data"] = got["data"][:20] if start == 0 else []
                return {"status": 200, "text": json.dumps(got)}
        with self.assertRaises(P.PullError):
            # 20 then nothing — 20 of 968 must not pass
            P.fetch_all(Short([row(i) for i in range(968)]), BODY)

    def test_no_account_in_the_pages_request_fails(self):
        with self.assertRaises(P.PullError):
            P.fetch_all(FakePage([row(1)]), "method=getSimpleCallListNew")

    def test_a_random_error_page_gets_the_same_call_again(self):
        class Flaky(FakePage):
            fails = 2

            def evaluate(self, js, arg=None):
                q = dict(parse_qsl(arg[1]))
                if q["length"] != "1" and Flaky.fails:
                    Flaky.fails -= 1
                    self.calls.append(q)
                    return {"status": 200, "text":
                            "<div><b>The request can not be processed!</b>"
                            "</div>"}
                return super().evaluate(js, arg)
        page = Flaky([row(i) for i in range(614)])
        got, total, _ = P.fetch_all(page, BODY)
        self.assertEqual(len(got), 614)
        reads = [c["length"] for c in page.calls if c["length"] != "1"]
        self.assertEqual(reads, ["714", "714", "714"])    # same ask, not smaller
        self.assertEqual([c.args[0] for c in self.slept.call_args_list],
                         list(P.RETRY_PAUSES))

    def test_the_error_pages_words_reach_the_log(self):
        class Broken(FakePage):
            def evaluate(self, js, arg=None):
                return {"status": 200, "text": "\t\r\n<div style=\"background:"
                        "url('images/errBg.png')\"><b>Element ZIP is "
                        "undefined</b></div>"}
        with self.assertRaises(P.AnswerError) as ctx:
            P.fetch_all(Broken([]), BODY)
        self.assertIn("Element ZIP is undefined", str(ctx.exception))

    def test_http_error_fails(self):
        class Down(FakePage):
            def evaluate(self, js, arg=None):
                return {"status": 500, "text": "boom"}
        with self.assertRaises(P.PullError):
            P.fetch_all(Down([]), BODY)


class Listener(unittest.TestCase):
    """ListCall keeps the page's own request body, attached before load."""

    class Req:
        def __init__(self, url, body, method="POST"):
            self.url, self.post_data, self.method = url, body, method

    class Page:
        def __init__(self, fire_on_refresh=None):
            self.handlers, self.fire_on_refresh = [], fire_on_refresh

        def on(self, ev, fn):
            self.handlers.append(fn)

        def remove_listener(self, ev, fn):
            self.handlers.remove(fn)

        def emit(self, req):
            for fn in list(self.handlers):
                fn(req)

        def evaluate(self, js, arg=None):     # the Refresh click
            if self.fire_on_refresh:
                self.emit(self.fire_on_refresh)

        def wait_for_timeout(self, ms):
            pass

    def test_keeps_the_list_call_and_ignores_others(self):
        page = self.Page()
        listen = P.ListCall(page)
        page.emit(self.Req("https://x/components/sms_unread.cfc", "method=a"))
        page.emit(self.Req("https://x" + P.DATA_PATH, BODY))
        self.assertEqual(listen.wait(timeout_s=1), BODY)
        self.assertEqual(page.handlers, [])      # detached afterwards

    def test_refresh_makes_the_call_when_the_load_was_missed(self):
        page = self.Page(fire_on_refresh=self.Req(
            "https://x" + P.DATA_PATH, BODY))
        listen = P.ListCall(page)
        with mock.patch.object(P.time, "time",
                               side_effect=[0, 0, 11, 11, 12, 12, 13]):
            self.assertEqual(listen.wait(timeout_s=45), BODY)

    def test_never_seen_fails(self):
        page = self.Page()
        listen = P.ListCall(page)
        with mock.patch.object(P.time, "time",
                               side_effect=[0, 0, 11, 11, 50, 50, 50]):
            with self.assertRaises(P.PullError):
                listen.wait(timeout_s=45)
        self.assertEqual(page.handlers, [])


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
