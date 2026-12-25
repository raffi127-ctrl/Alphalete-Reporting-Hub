"""Pretend names and a pretend Sterling page. Nothing real is opened."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import status as T  # noqa: E402


class Names(unittest.TestCase):
    def test_fit(self):
        self.assertEqual(T.fit("Doe, Jane", "Doe, Jane Marie"), "full")
        self.assertEqual(T.fit("De La Cruz, Ana", "De la Cruz Peña, Ana"), "full")
        self.assertEqual(T.fit("Ruiz Soto, Ana", "Ruiz, Ana"), "part")
        self.assertEqual(T.fit("Doe, Jane", "Doe, John"), "")
        self.assertEqual(T.fit("Doe, Jane", "Roe, Jane"), "")


class Page(unittest.TestCase):
    def test_reads_an_invite_and_ignores_others(self):
        from patchright.sync_api import sync_playwright
        html = """<html><body><input id=quickSearchTextbox><div id=o></div><script>
          document.querySelector('input').addEventListener('keydown', e => { if (e.key != 'Enter') return;
            o.innerHTML = '<h2>Order Search for x</h2>' + [['ID','Candidate','Status'],['1','Doe, John','Archived Order'],
              ['2','Doe, Jane Marie','Pending Invite']].map(r => '<div role=row><span col-id=id>'+r[0]+
              '</span><span col-id=candidateName>'+r[1]+'</span><span col-id=status>'+r[2]+'</span></div>').join('') })
          </script></body></html>"""
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            page = b.new_page()
            page.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html", body=html))
            got = T.look_up(page, "Doe, Jane")
            b.close()
        self.assertEqual([(g["fit"], g["status"]) for g in got], [("full", "Pending Invite")])


class Job(unittest.TestCase):
    def go(self, **kw):
        with mock.patch.object(T.S, "load_creds", return_value={"username": "u", "password": "p"}), \
                mock.patch.object(T.S, "sign_in", **kw) as si, mock.patch.object(T.S, "snap"), \
                mock.patch.object(T, "look_up", side_effect=[[{"status": "Pending Invite"}], ValueError()]), \
                mock.patch("patchright.sync_api.sync_playwright"):
            return si, T.run_job({"people": [{"first": "Jane", "last": "Doe"},
                                             {"first": "Al", "last": "Roe"}]}, log=lambda m: None)

    def test_answers_and_one_failure_does_not_stop_it(self):
        si, r = self.go()
        self.assertEqual(si.call_args[1], {"attended": False})
        self.assertEqual(r["status"], "done")
        self.assertEqual(r["people"]["Jane Doe"][0]["status"], "Pending Invite")
        self.assertIn("ValueError", r["people"]["Al Roe"])

    def test_someone_else_signed_in_stops_it(self):
        _, r = self.go(side_effect=T.S.Stop("someone else is signed in"))
        self.assertEqual(r["status"], "error")
        self.assertIn("someone else", r["error"])


class Report(unittest.TestCase):
    def test_no_names_leave_the_mac(self):
        with mock.patch.object(T.S, "load_creds", return_value={"username": "u", "password": "p"}), \
                mock.patch.object(T.S, "sign_in"), mock.patch.object(T.S, "say"), \
                mock.patch.object(T, "look_up", return_value=T.matches("Doe, Jane", [
                    {"candidateName": "Doe, Jane", "status": "Pending Invite"}])), \
                mock.patch("patchright.sync_api.sync_playwright"), \
                mock.patch.object(T.S, "report", return_value=True) as told:
            self.assertEqual(T.main(["Doe, Jane"] * 4), 0)
        self.assertEqual(told.call_count, 2)
        self.assertNotIn("Doe", str(told.call_args_list))
        self.assertIn("Pending Invite", str(told.call_args_list))


class UpdateNow(unittest.TestCase):
    def ask(self, took):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from automations.icd_alerts import selfupdate
        from carlos_sterling import status
        with tempfile.TemporaryDirectory() as t:
            stamp = Path(t) / "stamp"
            stamp.write_text("today")
            with mock.patch.object(selfupdate, "STAMP", stamp), \
                    mock.patch.object(selfupdate, "run", return_value=took) as ran:
                got = status.run_job({"what": "update"}, log=lambda m: None)
            return got, stamp.exists(), ran.call_count

    def test_clears_its_own_stamp_and_updates_once(self):
        got, stamped, ran = self.ask(True)
        self.assertEqual((got["status"], stamped, ran), ("done", False, 1))

    def test_nothing_replaced_is_not_called_done(self):
        self.assertEqual(self.ask(False)[0]["status"], "error")


if __name__ == "__main__":
    unittest.main()
