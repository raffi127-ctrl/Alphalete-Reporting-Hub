"""A dropped connection mid-send must not hang or mail twice (Megan 2027-01-01).
Offline: SMTP and IMAP are mocked.

    python -m unittest automations.captainship_drafts.test_mailer
"""
from __future__ import annotations

import smtplib
import socket
import unittest
from email.message import EmailMessage
from unittest import mock

from automations.captainship_drafts import mailer as M


def _msg():
    m = EmailMessage()
    m["To"], m["Subject"], m["From"] = "a@example.com", "S 12/31", "b@example.com"
    m.set_content("x")
    return m


class Send(unittest.TestCase):
    def setUp(self):
        from automations.shared import delivery_ledger
        for p in (mock.patch.object(M, "app_password", lambda: "x"),
                  mock.patch.object(M, "_ssl_context", lambda: None),
                  mock.patch.object(delivery_ledger, "record")):
            p.start()
            self.addCleanup(p.stop)

    def _run(self, effects, in_sent=False):
        conns = [mock.Mock() for _ in effects]
        for c, e in zip(conns, effects):
            c.send_message.side_effect = e
        sent = (mock.Mock(side_effect=in_sent) if isinstance(in_sent, Exception)
                else mock.Mock(return_value=in_sent))
        with mock.patch.object(M.smtplib, "SMTP_SSL", side_effect=conns) as ssl, \
                mock.patch.object(M, "_in_sent", sent):
            try:
                M.Mailer(logfn=lambda *_: None).send(_msg())
                err = None
            except Exception as e:  # noqa: BLE001
                err = e
        return sum(c.send_message.call_count for c in conns), sent, ssl, err

    def test_there_is_a_time_limit(self):
        n, sent, ssl, err = self._run([None])
        self.assertEqual((n, err), (1, None))
        self.assertEqual(ssl.call_args.kwargs["timeout"], M.TIMEOUT_S)
        sent.assert_not_called()

    def test_a_drop_or_a_timeout_sends_again(self):
        for e in (socket.timeout("timed out"), ConnectionResetError(),
                  smtplib.SMTPServerDisconnected("gone")):
            n, _s, _ssl, err = self._run([e, None])
            self.assertEqual((n, err), (2, None), repr(e))

    def test_gmail_already_took_it(self):
        n, _s, _ssl, err = self._run([socket.timeout()], in_sent=True)
        self.assertEqual((n, err), (1, None))

    def test_cannot_tell_fails_instead_of_guessing(self):
        n, _s, _ssl, err = self._run([socket.timeout()], in_sent=OSError("no net"))
        self.assertEqual(n, 1)
        self.assertIsInstance(err, OSError)

    def test_a_refusal_is_not_retried(self):
        n, sent, _ssl, err = self._run([smtplib.SMTPRecipientsRefused({})])
        self.assertEqual(n, 1)
        self.assertIsInstance(err, smtplib.SMTPRecipientsRefused)
        sent.assert_not_called()

    def test_same_message_same_id(self):
        a, b = _msg(), _msg()
        self.assertEqual(M._stamp_id(a), M._stamp_id(b))
        self.assertEqual(a["Message-ID"], M._stamp_id(a))


if __name__ == "__main__":
    unittest.main()
