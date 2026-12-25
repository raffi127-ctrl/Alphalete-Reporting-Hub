import datetime as dt
import os
import tempfile
import unittest
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path
from unittest import mock

from carlos_sterling import signin as S

NOW = dt.datetime(2026, 12, 25, 18, 0, tzinfo=dt.timezone.utc)


def mail(sent, sender=S.SENDER, text="Your authentication code is 123456."):
    m = EmailMessage()
    m["From"], m["Date"] = sender, format_datetime(sent)
    m.set_content(text)
    return m.as_bytes()


class Codes(unittest.TestCase):
    def test_reads_a_fresh_code(self):
        self.assertEqual(S.code_in(mail(NOW), NOW), "123456")

    def test_ignores_an_old_code_and_other_senders(self):
        self.assertEqual(S.code_in(mail(NOW - dt.timedelta(minutes=9)), NOW), "")
        self.assertEqual(S.code_in(mail(NOW, "x@evil.com"), NOW), "")


class Safety(unittest.TestCase):
    def test_portal_is_the_real_host_only(self):
        self.assertTrue(S.on_portal("https://secure.sterlingdirect.com/home"))
        self.assertFalse(S.on_portal("https://x.com/?u=secure.sterlingdirect.com"))
        self.assertFalse(S.on_portal(S.LOGIN_URL))

    def test_login_file_is_private(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(S, "HOME", Path(d)), \
                mock.patch.object(S, "CREDS", Path(d) / "login.json"):
            S.save_creds({"username": "u", "password": "p"})
            S.save_creds({"username": "u", "password": "p2"})
            self.assertEqual(os.stat(str(S.CREDS)).st_mode & 0o777, 0o600)
            self.assertEqual(S.load_creds()["password"], "p2")

    def test_unattended_never_signs_anyone_out(self):
        page = mock.Mock()
        page.inner_text.return_value = "Multiple user alert"
        with self.assertRaises(S.Stop):
            S.handle_in_use(page, attended=False)
        page.get_by_role.assert_not_called()

    def test_a_failed_login_is_not_saved_and_the_password_never_shows(self):
        out = []
        with mock.patch.object(S, "ask_creds", return_value={"username": "u", "password": "hunter2"}), \
                mock.patch.object(S, "run", side_effect=ValueError("typed hunter2")), \
                mock.patch.object(S, "save_creds") as save, \
                mock.patch.object(S, "say", out.append), \
                mock.patch.object(S, "report", side_effect=out.append):
            self.assertEqual(S.main(["--setup"]), 1)
        save.assert_not_called()
        self.assertNotIn("hunter2", " ".join(map(str, out)))


if __name__ == "__main__":
    unittest.main()
