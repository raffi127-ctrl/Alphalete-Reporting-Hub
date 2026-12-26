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


FORM = """<html><body><h2>New Order Settings</h2>
<div><input id=position-input><input type=hidden name=position></div>
<div><input id=screeningPackage-input><input type=hidden name=screeningPackage></div>
<input type=hidden name=billingCode value=123><input id=locationOfEmployment>
<div id=menu></div><button id=next>Next</button><div id=more></div><script>
window.sent = 0;
const lists = {position: ['Sterling - Elite', 'Drug Screen', 'NBR'],
  screeningPackage: ['4 Panel Drug Screen', 'Drug Screen \u2013 4 Panel', 'NBR']};
function menu(items, cls, pick) { const m = document.getElementById('menu'); m.innerHTML = '';
  items.forEach(t => { const d = document.createElement('div'); d.className = cls; d.textContent = t;
    d.onclick = () => { pick(t); m.innerHTML = '' }; m.appendChild(d) }) }
Object.keys(lists).forEach(k => document.getElementById(k + '-input').onclick = () =>
  menu(lists[k], 'list__option', t => document.querySelector('[name=' + k + ']').value = t));
const loc = document.getElementById('locationOfEmployment');
loc.onkeyup = () => menu(['Testville OK, USA', 'Testville TX, USA'], 'locationSuggestion', t => loc.value = t);
document.getElementById('next').onclick = () => { const m = document.getElementById('more');
  m.innerHTML = '<p>Add Candidate</p><p>Bulk Upload</p><input type=file accept=".csv,.txt"><p id=n></p>' +
    '<button onclick="window.sent++">Send Invites</button>';
  m.querySelector('input').onchange = async e => { const t = await e.target.files[0].text(); window.csv = t;
    document.getElementById('n').textContent = 'Bulk candidates uploaded: ' + (t.trim().split('\\n').length - 1) + ' found' } };
</script></body></html>"""


class DrugTest(unittest.TestCase):
    JANE = {"first": "Jane", "last": "Doe", "email": "jane@example.com"}

    def form(self, people, state="TX"):
        from patchright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            page = b.new_page()
            page.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=FORM))
            out = {}
            try:
                with mock.patch.object(T.S, "snap"):
                    T.fill_drug_order(page, people, "Testville", state, out)
                out["sent"] = page.evaluate("window.sent", isolated_context=False)
                out["csv"] = page.evaluate("window.csv", isolated_context=False)
            except T.S.Stop as e:
                out["error"] = str(e)
            finally:
                b.close()
        return out

    def test_fills_the_whole_form_and_never_sends(self):
        out = self.form([self.JANE])
        self.assertNotIn("error", out)
        self.assertEqual((out["position"], out["package"]), ("Drug Screen", "Drug Screen \u2013 4 Panel"))
        self.assertEqual((out["place"], out["found"], out["sent"]), ("Testville TX, USA", 1, 0))
        self.assertEqual(out["csv"], "First,Last,Email\r\nJane,Doe,jane@example.com\r\n")
        self.assertEqual(out["step"], "stopped before Send")

    def test_never_takes_the_wrong_state(self):
        self.assertIn("never offered", self.form([self.JANE], state="NM")["error"])

    def test_pick(self):
        self.assertEqual(T.pick_drug(["Elite", "Drug Test X"]), "Drug Test X")
        for bad in ([], ["Elite", "NBR"], ["Drug A", "Drug B"]):
            with self.assertRaises(T.S.Stop):
                T.pick_drug(bad)

    def go(self, looks, people=None, **extra):
        people = people or [self.JANE, dict(self.JANE, first="Al", email="al@example.com")]
        with mock.patch.object(T.S, "load_creds", return_value={"username": "u", "password": "p"}), \
                mock.patch.object(T.S, "sign_in"), mock.patch.object(T.S, "snap"), \
                mock.patch.object(T, "look_up", side_effect=looks), \
                mock.patch.object(T, "fill_drug_order") as fill, \
                mock.patch("patchright.sync_api.sync_playwright"):
            r = T.run_job(dict({"what": "drugtest", "people": people, "city": "Testville", "state": "TX"},
                               **extra), log=lambda m: None)
        return fill, r

    def test_someone_with_an_order_is_left_out(self):
        fill, r = self.go([[{"package": "Drug Screen \u2013 4 Panel"}], [{"package": "Elite"}]])
        self.assertEqual((r["status"], r["would_order"], r["sent"]), ("done", ["Al Doe"], 0))
        self.assertIn("already", r["left_out"]["Jane Doe"])
        self.assertEqual(len(fill.call_args[0][1]), 1)

    def test_unsure_means_left_out(self):
        fill, r = self.go([ValueError(), ValueError()])
        self.assertEqual(r["status"], "error")
        fill.assert_not_called()

    def test_asking_it_to_send_is_refused(self):
        fill, r = self.go([], live=True)
        self.assertEqual(r["status"], "error")
        fill.assert_not_called()

    def test_no_code_presses_send(self):
        src = Path(T.__file__).read_text().lower()
        self.assertNotIn("send invite", src)


if __name__ == "__main__":
    unittest.main()
