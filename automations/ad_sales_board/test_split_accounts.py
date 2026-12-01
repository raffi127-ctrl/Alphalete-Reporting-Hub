"""One title + city on two Indeed accounts keeps one board line per account.

Carlos 2026-11-30: Hawk posted 'AT&T Sales Representative' in Dallas 75211
while Revolt's ad with the same title was live in Dallas 75220. The pipeline
keyed an ad on (title, city), so the two became one family: one board row, one
since-live window (restarted at the newer posting) and both accounts'
applicants summed. These tests pin the two halves of the fix -- the split ad
comes apart by account, and every other ad is handled exactly as before.

    python -m unittest automations.ad_sales_board.test_split_accounts
"""
import datetime as dt
import unittest
from collections import OrderedDict

from automations.ad_sales_board import since_live
from automations.indeed_source_report import parse

TODAY = dt.date(2026, 11, 30)
REVOLT, HAWK = "jobs@revoltconsultingmarketing.com", "hr@hawkspecializedmarketing.com"
TITLE, CITY = "AT&T Sales Representative", "Dallas, TX"


def serial(y, m, d):
    return (dt.date(y, m, d) - dt.date(1899, 12, 30)).days


def group(inbox, title, city, apps, b2=0):
    rec = parse.blank()
    rec.update(apps=apps, scl=apps, b2=b2)
    return dict(inbox=inbox, title=title, city=city, base=parse.base_role(title),
                rec=rec, variants=1, titles=[title])


def tab_row(we, posted, account, title, loc, closed=""):
    return [we, posted, closed, account, "", title, "$60", "No", loc]


TAB = [
    tab_row("12/6/2026", serial(2026, 11, 11), "Magma Inc Marketing",
            "Account Representative (Spanish Required)", "Irving, TX 75061"),
    tab_row("12/6/2026", serial(2026, 11, 5), "Revolt Consulting Marketing", TITLE, "Dallas, TX 75220"),
    tab_row("12/6/2026", serial(2026, 11, 30), "Hawk Specialized Marketing", TITLE, "Dallas, TX 75211"),
    tab_row("12/6/2026", serial(2026, 11, 30), "Fast Track Strategies",
            "AT&T Wireless Associate (Spanish Required)", "Arlington, TX 76010"),
    tab_row("12/6/2026", serial(2026, 11, 4), "Iron Sales Group",
            "AT&T Wireless Associate (Spanish Required)", "Dallas, TX 75206"),
    tab_row("12/6/2026", serial(2026, 11, 27), "Peak Sales Strategies",
            "Verizon Sales Representative", "Fort Worth, TX 76109"),
    # last week's block: the same Revolt ad carried, and an older Fast Track version
    tab_row("11/29/2026", serial(2026, 11, 5), "Revolt Consulting Marketing", TITLE, "Dallas, TX 75220",
            closed=serial(2026, 11, 25)),
    tab_row("11/29/2026", serial(2026, 11, 11), "Fast Track Strategies",
            "AT&T Wireless Associate (Spanish Required)", "Arlington, TX 76010",
            closed=serial(2026, 11, 25)),
]


class FakeSheet:
    def __init__(self, rows):
        self.rows = rows

    def get_values(self, _sess, _rng):
        return [list(r) for r in self.rows]


def old_fold(groups, registry):
    """parse.fold_into_registry as it was before the split existed."""
    out = OrderedDict()
    for g in groups:
        fam = parse.claim_registry_ad(g["title"], g["city"], registry)
        if fam is None:
            out[("raw", id(g))] = g
            continue
        rt, rc = fam
        key = (parse._canon_text(rt), parse._canon_text(rc))
        t = out.get(key)
        if t is None:
            out[key] = dict(g, title=rt, city=rc, base=parse.base_role(rt))
        else:
            for f in parse.FIELDS:
                t["rec"][f] += g["rec"][f]
    res = list(out.values())
    res.sort(key=lambda g: -g["rec"]["apps"])
    return [(g["inbox"], g["title"], g["city"], dict(g["rec"])) for g in res]


class MatchAccount(unittest.TestCase):
    def test_each_inbox_finds_its_own_account(self):
        both = ["Revolt Consulting Marketing", "Hawk Specialized Marketing"]
        self.assertEqual(parse.match_account(REVOLT, both), "Revolt Consulting Marketing")
        self.assertEqual(parse.match_account(HAWK, both), "Hawk Specialized Marketing")

    def test_spellings_that_only_share_a_prefix(self):
        self.assertEqual(parse.match_account("x@wedgestrategies.com", ["W Edge", "Peak Sales Strategies"]), "W Edge")
        self.assertEqual(parse.match_account("x@ironsalesteam.com", ["Iron Sales Group", "Pinnacle Growth Acquisitions"]),
                         "Iron Sales Group")
        self.assertEqual(parse.match_account("x@ascendraacquisitions.com", ["New Ascendra", "Haus Specialized Marketing"]),
                         "New Ascendra")

    def test_no_guessing(self):
        both = ["Revolt Consulting Marketing", "Hawk Specialized Marketing"]
        self.assertIsNone(parse.match_account("x@marketmindstx.com", both))        # a third account
        self.assertIsNone(parse.match_account("x@peaksales.com", ["Peak Sales Strategies", "Peak Sales Group"]))  # a tie
        self.assertIsNone(parse.match_account("", both))


class Fold(unittest.TestCase):
    REG = [(TITLE, CITY), ("Verizon Sales Representative", "Fort Worth, TX"),
           ("Account Representative (Spanish Required)", "Irving, TX")]

    def groups(self):
        return [group(REVOLT, TITLE, CITY, 9, b2=2), group(HAWK, TITLE, CITY, 13),
                group(HAWK, TITLE, "", 2),                       # a cityless piece of Hawk's ad
                group("a@peaksalesstrategiestx.com", "Verizon Sales Representative", "Fort Worth, TX", 14),
                group("a@peaksalesstrategiestx.com", "Verizon Sales Representative", "", 3),
                group("m@magmaincmarketing.com", "Account Representative", "Irving, TX", 6),
                group("z@riot.com", "Something Else", "Plano, TX", 4)]

    def shape(self, res):
        return [(g["inbox"], g["title"], g["city"], dict(g["rec"])) for g in res]

    def test_without_a_split_nothing_changes(self):
        for split in (None, set(), {("some other ad", "waco, tx")}):
            got, _log = parse.fold_into_registry(self.groups(), self.REG, split)
            self.assertEqual(self.shape(got), old_fold(self.groups(), self.REG))

    def test_the_split_ad_keeps_one_row_per_account(self):
        split = {(parse._canon_text(TITLE), parse._canon_text(CITY))}
        got, _log = parse.fold_into_registry(self.groups(), self.REG, split)
        dallas = {g["inbox"]: g["rec"]["apps"] for g in got if g["title"] == TITLE}
        self.assertEqual(dallas, {REVOLT: 9, HAWK: 15})            # Hawk's cityless piece joined Hawk, not Revolt
        self.assertEqual({g["city"] for g in got if g["title"] == TITLE}, {CITY})

    def test_every_other_ad_is_identical_with_the_split_on(self):
        split = {(parse._canon_text(TITLE), parse._canon_text(CITY))}
        got, _log = parse.fold_into_registry(self.groups(), self.REG, split)
        rest = [x for x in self.shape(got) if x[1] != TITLE]
        self.assertEqual(rest, [x for x in old_fold(self.groups(), self.REG) if x[1] != TITLE])


class LiveAds(unittest.TestCase):
    def setUp(self):
        self._sheet = since_live.sheet
        since_live.sheet = FakeSheet(TAB)

    def tearDown(self):
        since_live.sheet = self._sheet

    def test_only_the_shared_ad_is_split_and_each_account_keeps_its_own_date(self):
        ads, split = since_live._live_ads_split(None, TODAY)
        key = (parse._canon_text(TITLE), parse._canon_text(CITY))
        self.assertEqual(set(split), {key})
        self.assertEqual(sorted(split[key]), ["Hawk Specialized Marketing", "Revolt Consulting Marketing"])
        dallas = {a: d for t, c, d, a in ads if t == TITLE}
        self.assertEqual(dallas, {"Revolt Consulting Marketing": dt.date(2026, 11, 5),
                                  "Hawk Specialized Marketing": dt.date(2026, 11, 30)})

    def test_every_other_ad_is_what_live_ads_always_returned(self):
        ads, _split = since_live._live_ads_split(None, TODAY)
        old = since_live._live_ads(None, TODAY)
        self.assertEqual([(t, c, d) for t, c, d, a in ads if not a], [x for x in old if x[0] != TITLE])
        # the registry the board folds into is the same list of (title, city), each once
        self.assertEqual(list(dict.fromkeys((t, c) for t, c, _d, _a in ads)), [(t, c) for t, c, _d in old])

    def test_same_title_in_different_cities_is_not_split(self):
        _ads, split = since_live._live_ads_split(None, TODAY)
        self.assertNotIn((parse._canon_text("AT&T Wireless Associate (Spanish Required)"),
                          parse._canon_text("Arlington, TX")), split)

    def test_no_shared_ad_means_no_split_at_all(self):
        since_live.sheet = FakeSheet([r for r in TAB if r[3] != "Hawk Specialized Marketing"])
        ads, split = since_live._live_ads_split(None, TODAY)
        self.assertEqual(split, {})
        self.assertEqual([(t, c, d) for t, c, d, _a in ads], since_live._live_ads(None, TODAY))
        self.assertTrue(all(a == "" for _t, _c, _d, a in ads))


class SumByFamily(unittest.TestCase):
    def test_split_family_sums_per_account_and_the_rest_as_before(self):
        split = {(parse._canon_text(TITLE), parse._canon_text(CITY)):
                 ["Revolt Consulting Marketing", "Hawk Specialized Marketing"]}
        ads = [(TITLE, CITY, dt.date(2026, 11, 5), "Revolt Consulting Marketing"),
               (TITLE, CITY, dt.date(2026, 11, 30), "Hawk Specialized Marketing"),
               ("Verizon Sales Representative", "Fort Worth, TX", dt.date(2026, 11, 27), "")]
        groups = [group(REVOLT, TITLE, CITY, 183, b2=16), group(HAWK, TITLE, CITY, 13),
                  group("x@marketmindstx.com", TITLE, CITY, 5),            # fits neither account: left out
                  group("a@peaksalesstrategiestx.com", "Verizon Sales Representative", "Fort Worth, TX", 28),
                  group("b@someoneelse.com", "Verizon Sales Representative", "", 2)]
        by_fam, shown = since_live.sum_by_family(groups, ads, split)
        self.assertEqual(by_fam[(TITLE, CITY, "Revolt Consulting Marketing")]["apps"], 183)
        self.assertEqual(by_fam[(TITLE, CITY, "Revolt Consulting Marketing")]["b2"], 16)
        self.assertEqual(by_fam[(TITLE, CITY, "Hawk Specialized Marketing")]["apps"], 13)
        self.assertEqual(by_fam[("Verizon Sales Representative", "Fort Worth, TX", "")]["apps"], 30)
        self.assertEqual(shown, {(TITLE, CITY, "Revolt Consulting Marketing"): parse.account_name(REVOLT),
                                 (TITLE, CITY, "Hawk Specialized Marketing"): parse.account_name(HAWK)})

    def test_header_ends_with_the_account_column(self):
        self.assertEqual(since_live.HEADERS[14:], ["Updated", "Account"])
        self.assertEqual(len(since_live.HEADERS), 16)


if __name__ == "__main__":
    unittest.main()
