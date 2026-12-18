"""The by-zip crosstab reads the same under Tableau's old and new column names."""
import tempfile
import unittest
from pathlib import Path

from automations.int_wow_penetration import pull

ROWS = [["Total general", "Total", "1.20%"],
        ["4.5%", "Sam Park", "3.00%"], ["4.5%", "Sam Park", "6.00%"]]


def parse(pct, owner):
    text = "\n".join("\t".join(r) for r in
                     [[pct, owner, "Assigned Fiber Lead Penetration"]] + ROWS)
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "x.csv"
        p.write_bytes(text.encode("utf-16"))
        return pull.parse_csv(p, verbose=False)


class T(unittest.TestCase):
    def test_old_and_new_names(self):
        for names in (("Office Lead Penetration (Fixed)", "Account_Owner_Name__c"),
                      ("Office Lead Penetration", "Owner Name")):
            got = parse(*names)
            self.assertEqual(got["owners"], {"Sam Park": "4.50%"})
            self.assertEqual(got["national"], "1.20%")


if __name__ == "__main__":
    unittest.main()
