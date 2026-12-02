"""OwnerVille badge check gives up when OwnerVille stops answering (2026-12-02).

12/1: all 213 lookups of the 7pm cleanup timed out one by one, the run took
4 hours and held Lucy 1's ownerville session the whole time.

    python -m unittest automations.second_round_contacts.test_ownerville_give_up
"""
import contextlib
import unittest
from unittest import mock

from automations.second_round_contacts import ownerville as OV


@contextlib.contextmanager
def _fake_session(**_kw):
    yield object()


class GiveUpTest(unittest.TestCase):
    def _run(self, lookup, names_by_campaign, **kw):
        calls = []

        def counted(page, name):
            calls.append(name)
            return lookup(name)

        logs = []
        with mock.patch("automations.digi_docs.ownerville.session", _fake_session), \
                mock.patch.object(OV, "_open_progress", lambda page, campaign: None), \
                mock.patch.object(OV, "progress_for", counted):
            out = OV.progress_many(names_by_campaign, log=logs.append, **kw)
        return out, calls, logs

    def test_stops_after_errors_in_a_row(self):
        def broken(name):
            raise TimeoutError("ownerville down")
        names = {"RES-AT&T": ["P%d" % i for i in range(213)]}
        out, calls, logs = self._run(broken, names)
        self.assertEqual(len(calls), OV.GIVE_UP_AFTER)
        self.assertTrue(all(v is None for v in out.values()))
        self.assertTrue(any("stopped answering" in l and "208" in l for l in logs))

    def test_names_never_checked_read_as_none(self):
        def broken(name):
            raise TimeoutError()
        names = {"A": ["x1", "x2", "x3"], "B": ["y1", "y2"]}
        out, calls, _ = self._run(broken, names, give_up_after=2)
        self.assertEqual(calls, ["x1", "x2"])
        self.assertIsNone(out.get("y2"))     # what run.py's progress.get() sees

    def test_not_found_is_not_an_error(self):
        # A miss (None) is the normal answer for most names: it never trips it.
        names = {"RES-AT&T": ["P%d" % i for i in range(30)]}
        out, calls, _ = self._run(lambda n: None, names)
        self.assertEqual(len(calls), 30)

    def test_one_good_answer_resets_the_count(self):
        seq = iter([TimeoutError(), TimeoutError(), 100, TimeoutError(),
                    TimeoutError(), 40, 0])

        def flaky(name):
            v = next(seq)
            if isinstance(v, Exception):
                raise v
            return v
        names = {"RES-AT&T": ["n%d" % i for i in range(7)]}
        out, calls, _ = self._run(flaky, names, give_up_after=3)
        self.assertEqual(len(calls), 7)
        self.assertEqual(out["n2"], 100)
        self.assertEqual(out["n6"], 0)


if __name__ == "__main__":
    unittest.main()
