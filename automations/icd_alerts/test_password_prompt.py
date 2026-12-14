"""A refused password pops the password box on the office Mac, not the
browser sign-in (Khalil, 2026-09-22/23)."""
import inspect
import unittest

from automations.icd_alerts import autoprompt as AP, run as R


class PasswordPromptTest(unittest.TestCase):
    def test_the_password_system_runs_set_login(self):
        spec = AP.SYSTEMS["saraplus_password"]
        self.assertEqual(spec["module"], "automations.icd_alerts.run")
        self.assertEqual(spec["args"], ["--set-login"])

    def test_a_refused_password_picks_the_box(self):
        src = inspect.getsource(R.cmd_once)
        self.assertIn('"did not accept" in str(e)', src)
        self.assertIn('autoprompt.offer("saraplus_password"', src)
        self.assertIn('autoprompt.offer_saraplus(att_key', src)

    def test_a_forced_new_password_picks_the_box_too(self):
        """Raf 2026-12-12: SaraPlus forced a new password and the browser
        window opened twice instead of the box that takes it."""
        from automations.icd_alerts import sara_read
        from automations.shared import saraplus as S
        msg = str(sara_read._as_owner_problem(S.SaraPasswordChangeRequired("x")))
        src = inspect.getsource(R.cmd_once)
        self.assertIn('"NEW password" in str(e)', src)
        self.assertIn("NEW password", msg)
        self.assertNotIn("did not accept", msg)
        self.assertNotIn("alerts app", msg,
                         "there is no alerts app an owner can open")
        self.assertIn("password box", msg)

    def test_the_code_wall_never_picks_the_password_box(self):
        from automations.icd_alerts import sara_read
        from automations.shared import saraplus as S
        msg = str(sara_read._as_owner_problem(S.SaraPasscodeWall("x")))
        self.assertNotIn("NEW password", msg)
        self.assertNotIn("did not accept", msg)

    def test_a_good_new_password_clears_the_hold(self):
        src = inspect.getsource(R.cmd_set_login)
        self.assertLess(src.index("clear_sara_hold()"), src.index("That worked"))


if __name__ == "__main__":
    unittest.main()
