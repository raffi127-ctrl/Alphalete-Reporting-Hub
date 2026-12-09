"""octo_close: the browser quits by itself (CDP Browser.close), the way a
person's close does, and the API stop is only the fallback (Carlos
2026-12-08: accounts kept coming up signed out after our closes)."""
import unittest
from unittest import mock

from automations.oat_processing import octo_lookup as O


class _Cdp:
    def __init__(self, sent, boom=False):
        self.sent, self.boom = sent, boom

    def send(self, method, params=None):
        self.sent.append(method)
        if self.boom:
            raise RuntimeError("Target page, context or browser has been closed")
        return {}


class _Browser:
    def __init__(self, boom=False):
        self.sent = []
        self.boom = boom

    def new_browser_cdp_session(self):
        return _Cdp(self.sent, self.boom)


class OctoClose(unittest.TestCase):
    def setUp(self):
        self.sleep = mock.patch.object(O.time, "sleep", lambda s: None).start()
        self.stop = mock.patch.object(O, "octo_stop").start()
        self.addCleanup(mock.patch.stopall)

    def test_browser_quits_itself_and_no_api_stop(self):
        b = _Browser(boom=True)             # the link drops as Chrome quits: not an error
        with mock.patch.object(O, "_api", return_value=[{"uuid": "other"}]):
            self.assertEqual(O.octo_close("u1", b, log=lambda m: None), "closed")
        self.assertEqual(b.sent, ["Browser.close"])
        self.stop.assert_not_called()

    def test_still_open_after_the_wait_falls_back_to_the_api_stop(self):
        b = _Browser()
        clock = iter(range(0, 10000, 5))
        with mock.patch.object(O, "_api", return_value=[{"uuid": "u1"}]), \
                mock.patch.object(O.time, "time", lambda: next(clock)):
            self.assertEqual(O.octo_close("u1", b, log=lambda m: None), "stopped")
        self.stop.assert_called_once_with("u1")

    def test_octo_not_answering_is_not_taken_for_closed(self):
        b = _Browser()
        clock = iter(range(0, 10000, 5))
        with mock.patch.object(O, "_api", side_effect=OSError("refused")), \
                mock.patch.object(O.time, "time", lambda: next(clock)):
            self.assertEqual(O.octo_close("u1", b, log=lambda m: None), "stopped")
        self.stop.assert_called_once_with("u1")

    def test_no_browser_is_the_old_api_stop(self):
        self.assertEqual(O.octo_close("u1", None, log=lambda m: None), "stopped")
        self.stop.assert_called_once_with("u1")


if __name__ == "__main__":
    unittest.main()
