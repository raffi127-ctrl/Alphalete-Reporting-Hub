"""Eve 12/16: a sheet person whose photo is in ANOTHER office's thread gets it;
a screenshot reply rating one person missing from the sheet adds them."""
import datetime as dt
import unittest

from automations.ad_photo_threads import collect, config

DAY = dt.date(2026, 12, 15)
IMG = {"id": "F1", "mimetype": "image/png"}


class _Book:
    ads: list = []

    def find_in_text(self, text):
        return None


def _rep(*cands):
    return collect.DayReport(day=DAY, book=_Book(), candidates=list(cands))


def _cand(name):
    return collect.Candidate(name=name, title_raw="", interviewer="", qualify="Qualify",
                             stars="", source="X")


class OtherOffice(unittest.TestCase):
    def setUp(self):
        config.use(config.office("rafael"))
        collect._OTHER_DAY_REPLIES[DAY] = [
            {"ts": "1.1", "_channel": "COTHER", "files": [IMG],
             "text": "11.45\n\u2022 Pat Example - Customer service / Wireless Associate :x:"},
            {"ts": "1.2", "_channel": "COTHER", "files": [],
             "text": "\u2022 Sam Sample - no screenshot here"},
        ]

    def tearDown(self):
        collect._OTHER_DAY_REPLIES.pop(DAY, None)

    def test_photo_taken_from_other_thread(self):
        a, b, c = _cand("Pat Example"), _cand("Sam Sample"), _cand("Lee Nobody")
        collect.photos_from_other_offices(None, DAY, _rep(a, b, c))
        self.assertEqual(a.images, [IMG])
        self.assertEqual(b.images, [])
        self.assertEqual(c.images, [])

    def test_own_channel_ignored(self):
        own = collect.source_channels()[0]
        collect._OTHER_DAY_REPLIES[DAY][0]["_channel"] = own
        a = _cand("Pat Example")
        collect.photos_from_other_offices(None, DAY, _rep(a))
        self.assertEqual(a.images, [])


class Unlisted(unittest.TestCase):
    def test_reads_the_person(self):
        p = collect.unlisted_person("*5:00 Pat Jean-Example* :white_check_mark: :star:2:star: (Late) "
                                    "wants sales -AT&amp;T Agent- Miami FL")
        self.assertEqual((p["name"], p["qualify"], p["stars"]), ("Pat Jean-Example", "Qualify", "2"))
        p = collect.unlisted_person("Sam Sample, 3.30 PM :x: NO. Not a good fit.")
        self.assertEqual((p["name"], p["qualify"]), ("Sam Sample", "Disqualify"))

    def test_no_verdict_or_chatter_is_nobody(self):
        for t in ("9.15\nYesenia Example - server - loose her connection, can we RR?",
                  "*9:15*\n\u2022 Deb Example: she asked for a RR :warning:",
                  "Hey team, just sharing something from today :joy:",
                  "8.15 - NO SHOW",
                  "A One :white_check_mark:\nB Two :x:"):
            self.assertIsNone(collect.unlisted_person(t), t)

    def test_added_from_unpaired(self):
        rep = _rep(_cand("Pat Listed"))
        rep.unpaired = [
            {"source": "X", "names": [], "images": [IMG], "ts": "2.1",
             "text": "*5:00 Pat Jean-Example* :white_check_mark: :star:2:star:"},
            {"source": "X", "names": [], "images": [IMG], "ts": "2.2",
             "text": "Pat Listed :white_check_mark:"},
            {"source": "X", "names": [], "images": [IMG], "ts": "2.3", "text": "can we RR?"},
        ]
        collect.add_unlisted(rep)
        names = [c.name for c in rep.candidates]
        self.assertEqual(names, ["Pat Listed", "Pat Jean-Example"])
        self.assertEqual(rep.candidates[1].images, [IMG])
        self.assertEqual([u["ts"] for u in rep.unpaired], ["2.2", "2.3"])

    def test_on_the_sheet_another_day_is_not_added(self):
        rep = _rep()
        rep.unpaired = [{"source": "X", "names": [], "images": [IMG], "ts": "3.1",
                         "text": "Pat Moved :white_check_mark:"}]
        tabs = {"T": [{config.COL_NAME: "Pat Moved", config.COL_DATE: "12/11/2026"}]}
        collect.add_unlisted(rep, tabs)
        self.assertEqual(rep.candidates, [])
        self.assertEqual(len(rep.unpaired), 1)


if __name__ == "__main__":
    unittest.main()
