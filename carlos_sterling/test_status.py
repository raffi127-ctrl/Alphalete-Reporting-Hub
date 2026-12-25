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


if __name__ == "__main__":
    unittest.main()
