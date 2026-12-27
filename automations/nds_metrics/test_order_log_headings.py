"""A heading somebody changed on the NDS Order Log tab stops the rewrite."""
import unittest
from unittest import mock

from automations.nds_metrics import order_log_tab as T


def tab(change=None, row=None):
    hdr = list(T.HEADERS)
    for old, new in (change or {}).items():
        hdr[hdr.index(old)] = new
    return [hdr, row or ["x"] * len(hdr)]


class LostColumns(unittest.TestCase):
    def test_a_normal_tab_is_safe(self):
        self.assertEqual(T.lost_columns(tab()), [])
        self.assertEqual(T.lost_columns([]), [])

    def test_a_blank_heading_over_data(self):
        for blank in ("", " "):
            bad = T.lost_columns(tab({"Customer": blank}))
            self.assertEqual(len(bad), 1)
            self.assertIn("column L is headed (blank)", bad[0])
            self.assertIn("missing heading: Customer", bad[0])

    def test_every_heading_is_covered(self):
        for h in T.HEADERS:
            self.assertEqual(len(T.lost_columns(tab({h: ""}))), 1, h)

    def test_a_typo_in_a_heading(self):
        self.assertIn("'Custmer'", T.lost_columns(tab({"Customer": "Custmer"}))[0])

    def test_an_old_name_we_know_is_safe(self):
        self.assertEqual(T.lost_columns(tab({"Cancel / Disconnect Date": "Disconnect Date"})), [])

    def test_a_column_new_in_the_code_is_safe(self):
        hdr = [h for h in T.HEADERS if h != "Tracking Number"]
        self.assertEqual(T.lost_columns([hdr, ["x"] * len(hdr)]), [])

    def test_a_blank_heading_over_an_empty_column_is_safe(self):
        row = ["x"] * len(T.HEADERS)
        row[T._COL["Port Status"]] = ""
        self.assertEqual(T.lost_columns(tab({"Port Status": ""}, row)), [])


class PushRefuses(unittest.TestCase):
    def push(self, values, **kw):
        ws = mock.MagicMock()
        ws.get_all_values.return_value = values
        with mock.patch("automations.recruiting_report.fill.open_by_key"), \
                mock.patch("automations.recruiting_report.fill._retry", side_effect=lambda f: f()), \
                mock.patch.object(T, "_ensure_tab", return_value=ws), \
                mock.patch("automations.shared.section_drop_alert.alert") as alert, \
                mock.patch("automations.shared.section_drop_alert.resolved") as resolved:
            try:
                T.push([], log=lambda *a: None, **kw)
                err = None
            except RuntimeError as e:
                err = str(e)
        return ws, alert, resolved, err

    def test_blank_heading_writes_nothing_and_alerts(self):
        ws, alert, resolved, err = self.push(tab({"Customer": " "}))
        self.assertIn("heading was changed", err)
        for write in (ws.clear, ws.update, ws.resize):
            write.assert_not_called()
        alert.assert_called_once()
        resolved.assert_not_called()

    def test_a_sandbox_copy_does_not_alert(self):
        _, alert, _, err = self.push(tab({"Customer": " "}), sheet_id="copy")
        self.assertIn("heading was changed", err)
        alert.assert_not_called()


if __name__ == "__main__":
    unittest.main()
