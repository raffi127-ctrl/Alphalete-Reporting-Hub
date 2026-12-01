"""AT&T attestations for a bundle somebody sent BY HAND (Megan 2026-12-01:
"Should Lucy tick BG, drug test and service for reps whose Digi Docs were sent
by hand?" -- "Yes"). These people may already have some boxes ticked, and a
second click un-ticks: every box is read first, only an empty one is clicked.

    python -m unittest automations.obcl_ov_sweep.test_attest_hand_sent
"""
import unittest
from unittest import mock

from automations.obcl_ov_sweep import owner_submit as OS

BG = OS.ov.config.BG_CHECK_TICK[0]
D1, D2 = OS.ov.config.DRUG_TEST_TICK
SVC = OS.ov.config.SERVICE_RADIO
OOF = SVC + "-OOF"


class _Page:
    def wait_for_timeout(self, ms):
        pass


class _Box:
    def __init__(self, on=False):
        self.on, self.clicks, self.page = on, 0, _Page()

    def count(self):
        return 1

    def is_checked(self):
        return self.on

    def click(self, timeout=0, force=False):
        self.clicks += 1
        self.on = not self.on

    def evaluate(self, js):
        self.click()


class _Many:
    def __init__(self, first):
        self.first = first


class _Label:
    def __init__(self, box):
        self.box, self.clicks = box, 0

    def count(self):
        return 1

    def get_attribute(self, name):
        return None

    def locator(self, sel):
        return _Many(self.box if self.box is not None else _NoBox())

    def scroll_into_view_if_needed(self, timeout=0):
        pass

    def click(self, timeout=0):
        self.clicks += 1
        if self.box is not None:
            self.box.on = not self.box.on


class _NoBox:
    def count(self):
        return 0


class _Modal:
    def __init__(self, on=(), no_input=()):
        self.boxes = {t: (None if t in no_input else _Box(t in on))
                      for t in (BG, D1, D2, SVC, OOF)}
        self.labels = {t: _Label(b) for t, b in self.boxes.items()}

    def locator(self, sel, has_text=None):
        return _Many(self.labels[has_text])

    def get_by_text(self, text, exact=False):
        return _Many(self.labels[text])


def _run(modal, *, dry=False):
    with mock.patch.object(OS.ov, "open_set_status",
                           return_value=(modal, "Ann Rep")), \
         mock.patch.object(OS.ov, "_expand"), \
         mock.patch.object(OS.ov, "_click_any") as save:
        out = OS.attest_hand_sent(_Page(), "Ann Rep", dry_run=dry)
    return out, save


class AttestHandSent(unittest.TestCase):
    def test_all_empty_ticks_all_four_and_saves(self):
        m = _Modal()
        (outcome, detail, ticked), save = _run(m)
        self.assertEqual("attested", outcome, detail)
        self.assertEqual([BG, D1, D2, SVC], ticked)
        self.assertTrue(all(m.boxes[t].on for t in (BG, D1, D2, SVC)))
        save.assert_called_once()

    def test_a_box_ticked_by_hand_is_never_clicked(self):
        # Joseph Garcia: BG already Pending in OwnerVille.
        m = _Modal(on=(BG,))
        (outcome, _d, ticked), _ = _run(m)
        self.assertEqual("attested", outcome)
        self.assertNotIn(BG, ticked)
        self.assertEqual(0, m.labels[BG].clicks + m.boxes[BG].clicks)
        self.assertTrue(m.boxes[BG].on)

    def test_everything_ticked_clicks_nothing(self):
        m = _Modal(on=(BG, D1, D2, SVC))
        (outcome, _d, ticked), save = _run(m)
        self.assertEqual("already", outcome)
        self.assertEqual([], ticked)
        save.assert_not_called()
        self.assertTrue(all(lab.clicks == 0 for lab in m.labels.values()))

    def test_out_of_footprint_service_is_left_alone(self):
        m = _Modal(on=(OOF,))
        (outcome, _d, ticked), _ = _run(m)
        self.assertNotIn(SVC, ticked)
        self.assertFalse(m.boxes[SVC].on)
        self.assertTrue(m.boxes[OOF].on)

    def test_a_box_it_cannot_read_is_never_clicked(self):
        m = _Modal(no_input=(D2,))
        (outcome, detail, ticked), _ = _run(m)
        self.assertEqual("refused", outcome)
        self.assertIn("CHECK BY HAND", detail)
        self.assertEqual(0, m.labels[D2].clicks)
        self.assertEqual([BG, D1, SVC], ticked)

    def test_dry_walk_clicks_nothing(self):
        m = _Modal()
        (outcome, detail, ticked), save = _run(m, dry=True)
        self.assertEqual("would attest", outcome)
        self.assertIn("drug screen", detail)
        save.assert_not_called()
        self.assertFalse(any(b.on for b in m.boxes.values() if b))

    def test_the_gate_is_on(self):
        from automations.obcl_ov_sweep import config
        self.assertIs(config.ATT_ATTEST_LIVE, True)


if __name__ == "__main__":
    unittest.main()
