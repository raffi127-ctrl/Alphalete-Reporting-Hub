"""An owner who changed captain counts for the new one, whatever Tableau says."""
import csv
import datetime as dt
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from automations.fiber_activations import captain_pull as CP
from automations.fiber_activations import pull as P

ACT_HEAD = ["Captain's Bonus Teams v2", "ICD Owner Name", *P.DAYS,
            "Total Activations"]
PSS_HEAD = ["ICD Owner Name", "Rep", "Product Type (Broken Out)", "Monday",
            "Product Total"]
ACT = {"Chan": {"CHAN PARK": 10, "SAM PARK": 4}, "Sahil": {"SAHIL MULTANI": 6}}
PSS = {"Chan": {"CHAN PARK": 289, "SAM PARK": 12}, "Sahil": {"SAHIL MULTANI": 145}}


def _write(path, rows):
    with open(path, "w", encoding="utf-16-le", newline="") as f:
        f.write("\ufeff")
        csv.writer(f, delimiter="\t").writerows(rows)


def _fake_download(url, sheet, out, **_):
    team = sheet.split("(")[-1].rstrip(")")
    if sheet.startswith("CB Activations"):
        n, own = len(P.DAYS), ACT.get(team, {"X": 1})
        rows = [ACT_HEAD, ["Grand Total", "Total", *[sum(own.values())] * n,
                           sum(own.values())]]
        rows += [[f"{team}'s Team", o, *[v] * n, v] for o, v in own.items()]
    elif sheet.startswith("CB Appr"):
        rows = [["T", "O", "60 Day New Internet Churn Rate", "Rolling 4 Weeks"],
                ["Grand Total", "Total", "5%", "75%"]]
    else:
        team = next((t for t in PSS if f"={t}%27s" in url), None)
        own = PSS.get(team, {"X": 1})
        tot = sum(own.values())
        rows = [PSS_HEAD, ["Sales Total", "Total", "Total", tot, tot]]
        for o, v in own.items():
            rows += [[f"{o}\n[office]", "Total", "Total", v, v],
                     [f"{o}\n[office]", "Rep One", "Total", v, v],
                     [f"{o}\n[office]", "Rep One", "NEW INTERNET", v, v]]
    _write(out, rows)


@contextmanager
def _page(**_):
    yield None


class AdoptedOwner(unittest.TestCase):
    def _run(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(P, "discover_teams",
                                  return_value=["Chan", "Sahil"]), \
                mock.patch.object(CP, "download_crosstab_patchright",
                                  _fake_download), \
                mock.patch.object(CP, "shared_page", _page), \
                mock.patch.object(CP, "tableau_session", _page), \
                mock.patch.object(CP, "close_shared_session"):
            return CP.pull_run(dt.date(2026, 12, 23), Path(d))

    def test_sam_counts_for_sahil_not_chan(self):
        r = self._run()
        chan, sahil = r.captains["Chan"], r.captains["Sahil"]
        self.assertEqual((chan.eow, sahil.eow), (289, 157))
        self.assertEqual((chan.activations, sahil.activations), (10, 10))
        self.assertEqual(set(chan.per_day.values()), {10})
        self.assertEqual(set(sahil.per_day.values()), {10})
        self.assertEqual(r.country_activations, 20)     # country never moves

    def test_no_adoption_no_change(self):
        with mock.patch.dict(CP.pins.ADOPTED, {}, clear=True):
            r = self._run()
        self.assertEqual((r.captains["Chan"].eow, r.captains["Sahil"].eow),
                         (301, 145))


if __name__ == "__main__":
    unittest.main()
