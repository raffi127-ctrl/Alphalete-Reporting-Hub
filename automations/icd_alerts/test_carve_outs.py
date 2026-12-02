"""Raf and AO stay on OUR machines. Confirmed by Megan, 2026-09-13.

THE DIRECTION THIS PROTECTS AGAINST ITS OWN MOMENTUM. Megan the same day:
"going forward, all knocks and sara+ postings will be done from the ICD
personal machines." That is right for ICD offices, and it will be tempting to
finish the job by moving the last two holdouts as well. She said not to:

  * RAF'S REPORTS SHOULD NOT CHANGE (2026-09-12, said twice, the second time
    while correcting a change that had touched his board). gap_alerts is his.
  * THE AO OFFICE IS ALPHALETE'S OWN, not an ICD's. alphalete_sales_board
    reads SaraPlus on a machine we own, with a login we control, and nobody
    asked for that to move.

These are cheap import-level assertions rather than behaviour tests on
purpose: the failure mode they guard is a whole module being rewired to the
relay, which shows up here long before any of its own tests notice.

RAF'S PART WAS LIFTED, ONE REPORT AT A TIME (Megan 2026-12-01, lucy-cleanup
3.8): Raf now has his own ECO machine (his MacBook) and said to use it. His
knocks may come from his machine's relay row, but only through a report on
RAF_RELAY_READERS below, each switched on separately by Megan (TK fill first,
gap alerts last). gap_alerts stays pinned until its own switch. AO is
unchanged: still Alphalete's own office, still read here.
"""
from __future__ import annotations

import ast
import re
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _imports(path: pathlib.Path):
    """Every module this file imports, however it spells it."""
    tree = ast.parse(path.read_text())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
            out.update("%s.%s" % (node.module, a.name) for a in node.names)
    return out


class RafStaysOnOurMachines(unittest.TestCase):

    PATHS = ("automations/gap_alerts/run.py",
             "automations/gap_alerts/config.py")

    # THE ONE CARVE-OUT IN THE CARVE-OUT (Megan 2026-09-26): Raf asked for
    # Lucy's call-outs on his own reps and on Carlos's guests, so gap_alerts
    # borrows the call-out WORDING (gap_callouts) and the Slack client
    # (post._slack) from icd_alerts. Neither touches the relay workbook.
    # What stays forbidden is the relay itself, so the second assertion
    # names its readers by symbol rather than by module.
    ALLOWED = {"automations.icd_alerts",
               "automations.icd_alerts.gap_callouts",
               "automations.icd_alerts.post"}
    # approved_channels is NOT on this list on purpose: Carlos's guest
    # call-outs land in the room his Sara+ alerts already use, and that room
    # is looked up from the Office Channels tab (Megan 2026-09-26). That is a
    # channel id, not a rep's counts -- Raf's board never reads a relay row.
    RELAY_SYMBOLS = ("RELAY_SPREADSHEET_ID", "approved_knocks",
                     "approved_texts", "RELAY_TAB", "KNOCKS_TAB",
                     "open_by_key")

    def test_gap_alerts_does_not_read_the_icd_relay(self):
        for rel in self.PATHS:
            mods = _imports(ROOT / rel)
            leaked = [m for m in mods
                      if ("icd_alerts" in m or "icd_signup" in m) and m not in self.ALLOWED]
            self.assertEqual(leaked, [], "%s now reads the ICD relay. Raf's "
                                         "reports are not supposed to change "
                                         "(Megan 2026-09-12)." % rel)
            text = (ROOT / rel).read_text()
            used = [s for s in self.RELAY_SYMBOLS if s in text]
            self.assertEqual(used, [], "%s reaches into the ICD relay (%s). "
                                       "Raf's boards come from OwnerVille, "
                                       "never the relay." % (rel, used))


class RafsKnocksFromHisOwnMachineOnly(unittest.TestCase):
    """The 2026-12-01 lift, kept narrow: a Raf report may read the relay only
    if it is on this list, and only Raf's own row (never another office's)."""

    # report file -> the relay functions it may call. Add a report here only
    # when Megan switches it to Raf's machine (card step 3.8.4).
    RAF_RELAY_READERS = {
        "automations/alphalete_production/tk_fill.py": {"todays_rows"},
    }

    def test_tk_fill_reads_only_rafs_own_row(self):
        from automations.alphalete_production import tk_fill as T
        self.assertEqual((T.RELAY_KEY, T.RELAY_OWNER), ("raf", "Rafael Hidalgo"))

    def test_listed_readers_call_only_their_listed_relay_functions(self):
        for rel, allowed in self.RAF_RELAY_READERS.items():
            text = (ROOT / rel).read_text()
            called = set(re.findall(r"\bKR\.(\w+)\(", text))
            self.assertTrue(called, "%s no longer reads the relay; take it "
                                    "off RAF_RELAY_READERS" % rel)
            self.assertEqual(called - allowed, set(),
                             "%s reads more of the relay than it was cleared "
                             "for (%s)" % (rel, sorted(called - allowed)))

    def test_rafs_relay_switch_is_off_unless_turned_on(self):
        src = (ROOT / "automations/alphalete_production/tk_fill.py").read_text()
        self.assertIn('os.environ.get("TK_FILL_RELAY", "").strip() == "1"', src)


class AOStaysOnOurMachines(unittest.TestCase):

    PATHS = ("automations/alphalete_sales_board/run.py",
             "automations/alphalete_sales_board/sara.py")

    def test_the_ao_sweep_does_not_read_the_icd_relay(self):
        for rel in self.PATHS:
            mods = _imports(ROOT / rel)
            leaked = [m for m in mods if "icd_alerts" in m or "icd_signup" in m]
            self.assertEqual(leaked, [], "%s now reads the ICD relay. AO is "
                                         "Alphalete's own office, not an ICD's "
                                         "(Megan 2026-09-13)." % rel)

    def test_the_ao_sweep_still_reads_saraplus_directly(self):
        # The other direction: if this ever stops being true, AO has been
        # migrated and nobody said to.
        mods = _imports(ROOT / "automations/alphalete_sales_board/sara.py")
        self.assertTrue(any("saraplus" in m for m in mods),
                        "AO no longer reads SaraPlus directly")


if __name__ == "__main__":
    unittest.main()


class EitherOfThemCanFinishTheSetUp(unittest.TestCase):
    """Megan or Eve, not Megan only (Megan 2026-09-13).

    Nothing ever BLOCKED Eve from approving an office -- but the room check
    was hardcoded to Megan's id, so when Eve ran it she was told whether MEGAN
    was in the channel, which is the one thing she did not ask and the one
    thing she could not act on.
    """

    def test_the_runner_is_reported_on_even_if_unlisted(self):
        from automations.icd_alerts import approve as A, offices as O
        # Somebody approving who is not on APPROVERS -- a third person helping
        # out -- must still be told when THEY are the one missing.
        gone = A._missing_people(list(O.APPROVERS), "USOMEBODYELSE")
        self.assertIn("you", gone)

    def test_everyone_present_reports_nothing(self):
        from automations.icd_alerts import approve as A, offices as O
        present = list(O.APPROVERS)
        self.assertEqual(A._missing_people(present, present[0]), [])

    def test_a_missing_approver_is_named(self):
        from automations.icd_alerts import approve as A, offices as O
        both = list(O.APPROVERS)
        # Megan in the room, Eve not: Eve is the one named.
        self.assertEqual(A._missing_people([both[0]], both[0]), ["Eve"])
        # and the other way round
        self.assertEqual(A._missing_people([both[1]], both[1]), ["Megan"])

    def test_both_approvers_are_on_the_list(self):
        from automations.icd_alerts import offices as O
        self.assertEqual(sorted(O.APPROVERS.values()), ["Eve", "Megan"])
        for uid in O.APPROVERS:
            # A DM conversation id (D...) is not a user id, and the membership
            # check compares against user ids -- a D here would report somebody
            # missing forever.
            self.assertTrue(uid.startswith("U"),
                            "%s is not a user id" % uid)

    def test_a_missing_person_never_blocks_an_approval(self):
        """Lucy missing is fatal; a person missing is a ten-second fix in Slack.

        Blocking on it would leave an office waiting on a click that has
        nothing to do with them.
        """
        from automations.icd_alerts import approve as A
        src = pathlib.Path(A.__file__).read_text()
        # the fatal one appends to `problems` and continues; the people one
        # only decorates the printed line
        self.assertIn('problems.append("%s — Lucy Reporting is not in it"', src)
        self.assertNotIn("problems.append(\"%s — Megan", src)

    def test_lucy_is_still_checked_by_id_not_by_whoever_is_running_it(self):
        """The token is per MACHINE. Asking auth_test "is Lucy here" from
        Megan's laptop answers about Megan, says yes, and approves a room the
        poster cannot reach."""
        from automations.icd_alerts import approve as A
        self.assertEqual(A.LUCY_REPORTING, "U0BCG8F9B5Z")
        src = pathlib.Path(A.__file__).read_text()
        self.assertIn("if LUCY_REPORTING not in members", src)
