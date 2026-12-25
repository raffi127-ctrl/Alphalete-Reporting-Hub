"""Carlos 2026-12-25: his Indeed alerts (Octo billing / lookups, and the
"back live" notes) go to him alone, not the group DM with Megan and Eve."""
import unittest
from unittest import mock

from automations.icd_alerts import post as P
from automations.icd_alerts import billing_holds as BH


class OwnerOnlyIndeed(unittest.TestCase):
    def test_stage_rule(self):
        self.assertTrue(P.owner_only_stage("carlos", "octo-billing"))
        self.assertTrue(P.owner_only_stage("carlos", "octo-lookup"))
        self.assertFalse(P.owner_only_stage("carlos", "signin-saraplus"))
        self.assertFalse(P.owner_only_stage("kash", "octo-billing"))

    def test_owner_only_dms_the_owner_alone(self):
        sent, groups = [], []
        office = mock.Mock(slack_user_id="UOWNER")
        with mock.patch.object(P.O, "get", lambda k: office), \
             mock.patch.object(P, "_dm", lambda u, t: sent.append(u)), \
             mock.patch.object(P, "_group_dm", lambda us, t: groups.append(us)):
            to = P.dm_office_people("carlos", "x", owner_only=True, log=lambda m: None)
        self.assertEqual(to, ["UOWNER"])
        self.assertEqual(sent, ["UOWNER"])
        self.assertEqual(groups, [])

    def test_no_owner_id_falls_back_to_the_group(self):
        groups = []
        office = mock.Mock(slack_user_id="")
        with mock.patch.object(P.O, "get", lambda k: office), \
             mock.patch.object(P.O, "helpers_for", lambda k: []), \
             mock.patch.object(P, "_group_dm", lambda us, t: groups.append(us)):
            P.dm_office_people("carlos", "x", owner_only=True, log=lambda m: None)
        self.assertEqual(len(groups), 1)

    def test_back_live_note_is_owner_only(self):
        got = []
        with mock.patch.object(P, "dm_office_people",
                               lambda k, t, **kw: got.append((k, kw))):
            BH._dm_office("carlos", "back live")
        self.assertEqual(got, [("carlos", {"owner_only": True})])


if __name__ == "__main__":
    unittest.main()
