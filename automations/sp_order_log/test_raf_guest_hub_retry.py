"""Raf's SaraPlus pull tries the order history page again before giving up."""
import datetime as dt
import unittest
from unittest import mock

from automations.nds_metrics.customer_email import HUB_TRIES
from automations.rc_contact_sync import sara
from automations.sp_order_log import raf_guest

DAY = dt.date(2026, 12, 26)


def run_pull(fail_times):
    """(result or error, page loads, browser context) with SaraPlus faked."""
    page, ctx = mock.MagicMock(), mock.MagicMock()
    page.evaluate.return_value = True          # Raf's customer type is locked
    opens = {"n": 0}

    def open_panel(_page, log=print):
        opens["n"] += 1
        if opens["n"] <= fail_times:
            raise sara.SaraError("the panel never appeared")

    with mock.patch("patchright.sync_api.sync_playwright"), \
            mock.patch("automations.alphalete_sales_board.config.creds",
                       return_value={"email": "x", "password": "x"}), \
            mock.patch("automations.shared.saraplus.login_healing",
                       return_value=(ctx, page, "https://x/")), \
            mock.patch.object(sara, "open_order_history_panel", open_panel), \
            mock.patch.object(sara, "_set_telerik_date"), \
            mock.patch.object(sara, "_submit"), \
            mock.patch("automations.rc_contact_sync.status_probe._export_csv",
                       return_value=b"csv"):
        try:
            out = raf_guest.pull(DAY, DAY, log=lambda *a: None)
        except sara.SaraError as e:
            out = e
    return out, page.goto.call_count, ctx


class HubRetry(unittest.TestCase):
    def test_first_load_works(self):
        out, loads, _ = run_pull(0)
        self.assertEqual((out, loads), (b"csv", 1))

    def test_reloads_when_the_panel_does_not_open(self):
        out, loads, ctx = run_pull(1)
        self.assertEqual((out, loads), (b"csv", 2))
        ctx.close.assert_called_once()

    def test_still_fails_loudly_after_every_try(self):
        out, loads, ctx = run_pull(99)
        self.assertIsInstance(out, sara.SaraError)
        self.assertEqual(loads, HUB_TRIES)
        ctx.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
