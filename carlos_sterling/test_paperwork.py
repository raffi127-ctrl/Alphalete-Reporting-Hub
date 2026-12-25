import unittest

from carlos_sterling import paperwork as W

ROSTER = """<html><body><a href=#>Active</a><a href=#>Pending</a><a href=#>All Employees</a>
<table><thead><tr><th>First Name</th><th>Last Name</th><th>Pay</th><th>Status</th></tr>
<tr><td><input placeholder="First Name"></td><td><input placeholder="Last Name"></td><td>
<button onclick="go()">Apply Filters</button></td></tr></thead><tbody id=b></tbody></table><script>
const P=[['Jon','Smyth','$9','Active'],['Ana','Diaz Ruiz','$8','Pending'],['Bob','Diaz','$7','Terminated']];
function go(){const [f,l]=[...document.querySelectorAll('input')].map(i=>i.value.toLowerCase());
 b.innerHTML=P.filter(p=>p[0].toLowerCase().includes(f)&&p[1].toLowerCase().includes(l))
 .map(p=>'<tr>'+p.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')}</script></body></html>"""


class Names(unittest.TestCase):
    def test_fit(self):
        self.assertEqual(W.fit("Ana Maria", "Diaz", "Ana", "Diaz Ruiz"), "same")
        self.assertEqual(W.fit("John", "Smith", "Jon", "Smyth"), "close")
        self.assertEqual(W.fit("Ana", "Diaz", "Diaz", "Ana"), "close")
        self.assertEqual(W.fit("Ana", "Diaz", "Bob", "Diaz"), "")

    def test_envelopes(self):
        got = W.envelopes("Draft Sort:Sent No Envelopes Sent Sort:Sent Sent12/9/26 Ana Diaz Docs AD "
                          "Showing 1 of 1 Completed Sort:Sent Complete12/10/26 New Hire AD")
        self.assertEqual(got, [["Sent", "12/9/26", "Ana Diaz Docs AD"], ["Complete", "12/10/26", "New Hire AD"]])
        self.assertEqual(W.envelopes("Sent Sort:Sent No Envelopes"), [])


class BlueInk(unittest.TestCase):
    def open(self, html, creds=None):
        """Blue Ink behind its real address. -> what somebody's look-up returns."""
        import tempfile
        from pathlib import Path
        from unittest import mock
        from patchright.sync_api import sync_playwright
        real = W.blueink.open_browser

        def fake(p, hidden):
            ctx, page = real(p, hidden)
            ctx.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html", body=html))
            return ctx, page
        with tempfile.TemporaryDirectory() as t, \
                mock.patch.object(W.blueink, "PROFILE", Path(t) / "p"), \
                mock.patch.object(W.blueink, "open_browser", fake), \
                mock.patch.object(W.S, "load_creds", return_value=creds or {}), \
                sync_playwright() as p:
            ctx, page = W.open_blueink(p)
            try:
                return W.look_blueink(page, {"first": "Ana", "last": "Diaz", "email": "ana@x.com"})
            finally:
                ctx.close()

    def test_wide_window_and_search(self):
        page = """<html><style>@media (max-width:1300px){input{display:none}}</style><body>
          <input placeholder="Search..." onkeydown="if(event.key=='Enter')
            o.innerText = this.value=='ana@x.com' ? 'Completed Sort:Sent Complete12/9/26 Docs AD' : 'No Envelopes'">
          <div id=o>Sent1/1/26 Someone Else</div></body></html>"""
        self.assertEqual(self.open(page), {"ana@x.com": [["Complete", "12/9/26", "Docs AD"]]})

    def test_signed_out_with_nothing_saved_says_so(self):
        with self.assertRaisesRegex(W.S.Stop, "signed out"):
            self.open("<html><body><input id=loginForm-email></body></html>")


class Roster(unittest.TestCase):
    def test_search(self):
        from patchright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            page = b.new_page()
            page.set_content(ROSTER)
            W.press(page, "all employees")
            look = lambda f, l: W.look_apex(page, {"first": f, "last": l})
            self.assertEqual(look("Ana", "Diaz"), [["same", "Ana", "Diaz Ruiz", "pending"]])
            self.assertEqual(look("Jon", "Smith"), [["close", "Jon", "Smyth", "active"]])
            self.assertEqual(look("Zed", "Nobody"), [])
            b.close()


if __name__ == "__main__":
    unittest.main()
