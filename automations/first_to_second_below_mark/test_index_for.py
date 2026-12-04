import unittest
from unittest import mock

from automations.first_to_second_below_mark import ars_reports as ars

CACHED = {ars._key("Andre Burton"): ("ARS REPORT (1) - A to C", "Andre Burton")}
FRESH = dict(CACHED, **{ars._key("Hasan Salame"): ("ARS REPORT (2) - D to I", "Hasan Salame")})


class T(unittest.TestCase):
    def setUp(self):
        self._saved = ars._INDEX_CACHE

    def tearDown(self):
        ars._INDEX_CACHE = self._saved

    def _run(self, owners):
        with mock.patch.object(ars, "_index", return_value=dict(CACHED)), \
             mock.patch.object(ars, "load_aliases", return_value={}), \
             mock.patch.object(ars, "build_index", return_value=dict(FRESH)) as b, \
             mock.patch.object(ars, "save_index") as save:
            idx = ars.index_for(owners, logfn=lambda m: None)
        return idx, b, save

    def test_no_miss_no_rebuild(self):
        idx, b, _ = self._run(["Andre Burton"])
        b.assert_not_called()
        self.assertEqual(idx, CACHED)

    def test_miss_rebuilds_in_memory_never_saves(self):
        idx, b, save = self._run(["Andre Burton", "Hasan Salame"])
        b.assert_called_once()
        save.assert_not_called()
        self.assertEqual(ars.find_tab("Hasan Salame", idx, {}), FRESH[ars._key("Hasan Salame")])


if __name__ == "__main__":
    unittest.main()
