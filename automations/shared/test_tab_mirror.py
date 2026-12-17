"""python -m unittest automations.shared.test_tab_mirror"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.shared import tab_mirror as T

CANCEL = "Cancel Rate - Sahil (ATT Fiber)"
ACT = "Activation Rate - Sahil (ATT Fiber)"
CANCEL_DST = T.MIRRORS[0].dst_title      # its name on the shared sheet
ACT_DST = T.MIRRORS[1].dst_title


class FakeWs:
    def __init__(self, book, title):
        self.book, self.title = book, title

    def copy_to(self, dst_id):
        return self.book.world[dst_id].receive_copy(self.title)


class FakeBook:
    def __init__(self, world, key, titles, fail_batch=False):
        self.world, self.key = world, key
        self.sheets = [{"sheetId": 100 + i, "title": t, "index": i}
                       for i, t in enumerate(titles)]
        self.next_id = 900
        self.batches = []
        self.meta = []          # spreadsheet-level developer metadata
        self.fail_batch = fail_batch
        world[key] = self

    def worksheet(self, title):
        assert any(s["title"] == title for s in self.sheets), title
        return FakeWs(self, title)

    def fetch_sheet_metadata(self, params=None):
        return {"sheets": [{"properties": dict(s)} for s in self.sheets],
                "developerMetadata": [dict(d) for d in self.meta]}

    def receive_copy(self, title):
        name = T.COPY_PREFIX + title
        n = 2
        while any(s["title"] == name for s in self.sheets):
            name = f"{T.COPY_PREFIX}{title} {n}"
            n += 1
        sid = self.next_id
        self.next_id += 1
        self.sheets.append({"sheetId": sid, "title": name,
                            "index": len(self.sheets)})
        return {"sheetId": sid, "title": name}

    def batch_update(self, body):
        reqs = body["requests"]
        self.batches.append(reqs)
        only_cleanup = all("deleteSheet" in r for r in reqs)
        if self.fail_batch and not only_cleanup:
            raise RuntimeError("boom")
        for r in reqs:
            if "deleteSheet" in r:
                sid = r["deleteSheet"]["sheetId"]
                self.sheets = [s for s in self.sheets if s["sheetId"] != sid]
            elif "updateSheetProperties" in r:
                p = r["updateSheetProperties"]["properties"]
                s = next(x for x in self.sheets if x["sheetId"] == p["sheetId"])
                s["title"] = p["title"]
                if "index" in p:
                    self.sheets.remove(s)
                    self.sheets.insert(p["index"], s)
            elif "createDeveloperMetadata" in r:
                d = dict(r["createDeveloperMetadata"]["developerMetadata"])
                d["metadataId"] = 5000 + len(self.meta)
                self.meta.append(d)
            elif "updateDeveloperMetadata" in r:
                u = r["updateDeveloperMetadata"]
                mid = u["dataFilters"][0]["developerMetadataLookup"]["metadataId"]
                next(d for d in self.meta if d["metadataId"] == mid)[
                    "metadataValue"] = u["developerMetadata"]["metadataValue"]
        for i, s in enumerate(self.sheets):
            s["index"] = i

    def titles(self):
        return [s["title"] for s in self.sheets]


def _world(dst_titles, fail_batch=False):
    world: dict = {}
    FakeBook(world, T.CAPTAINSHIP_METRICS, ["Cancel Rate - Wayne (ATT Fiber)",
                                            CANCEL, ACT])
    FakeBook(world, T.SAHIL_SHARED, dst_titles, fail_batch=fail_batch)
    return world


def _patched(world):
    return mock.patch.multiple(
        "automations.recruiting_report.fill",
        open_by_key=lambda key, client=None: world[key],
        _retry=lambda fn, *a, **k: fn(*a, **k))


class TabMirrorTest(unittest.TestCase):
    def test_only_listed_tabs_from_the_real_book(self):
        got = T.mirrors_for(T.CAPTAINSHIP_METRICS,
                            [CANCEL, "Cancel Rate - Wayne (ATT Fiber)"])
        self.assertEqual([m.tab for m in got], [CANCEL])
        # a sandbox fill never reaches the shared sheet
        self.assertEqual(T.mirrors_for("sandbox-id", [CANCEL]), [])

    def test_first_copy_creates_the_tab(self):
        world = _world(["Sheet1"])
        with _patched(world):
            self.assertEqual(T.mirror_tab(T.MIRRORS[0], logfn=lambda *_: None),
                             "created")
        self.assertEqual(world[T.SAHIL_SHARED].titles(), ["Sheet1", CANCEL_DST])

    def test_next_copy_replaces_in_place_and_sweeps_leftovers(self):
        world = _world(["Sheet1", CANCEL_DST, ACT_DST, T.COPY_PREFIX + CANCEL,
                        T.COPY_PREFIX + CANCEL + " notes"])
        dst = world[T.SAHIL_SHARED]
        old_id = dst.sheets[1]["sheetId"]
        with _patched(world):
            self.assertEqual(T.mirror_tab(T.MIRRORS[0], logfn=lambda *_: None),
                             "replaced")
        # same position, old one gone, the killed run's copy swept, a tab
        # someone merely NAMED alike is left alone
        self.assertEqual(dst.titles(), ["Sheet1", CANCEL_DST, ACT_DST,
                                        T.COPY_PREFIX + CANCEL + " notes"])
        self.assertNotIn(old_id, [s["sheetId"] for s in dst.sheets])
        self.assertEqual(len(dst.batches), 1)   # one atomic swap

    def test_a_renamed_and_moved_copy_keeps_its_name_and_place(self):
        world = _world(["Sheet1"])
        dst = world[T.SAHIL_SHARED]
        quiet = dict(logfn=lambda *_: None)
        with _patched(world):
            T.mirror_tab(T.MIRRORS[0], **quiet)          # first copy
            T.mirror_tab(T.MIRRORS[1], **quiet)
            # a person renames the cancel tab and drags it to the front
            s = next(x for x in dst.sheets if x["title"] == CANCEL_DST)
            s["title"] = "Sahil - Cancels (renamed by hand)"
            dst.sheets.remove(s)
            dst.sheets.insert(0, s)
            for i, x in enumerate(dst.sheets):
                x["index"] = i
            T.mirror_tab(T.MIRRORS[0], **quiet)          # next day
            T.mirror_tab(T.MIRRORS[0], **quiet)          # and the day after
        self.assertEqual(dst.titles(), ["Sahil - Cancels (renamed by hand)",
                                        "Sheet1", ACT_DST])
        self.assertEqual(len(dst.meta), 2)               # one note per mirror

    def test_failed_swap_keeps_old_tab_and_removes_the_copy(self):
        world = _world(["Sheet1", CANCEL_DST, ACT_DST], fail_batch=True)
        dst = world[T.SAHIL_SHARED]
        before = [dict(s) for s in dst.sheets]
        logs = []
        with _patched(world):
            failed = T.after_fill(T.CAPTAINSHIP_METRICS, [CANCEL, ACT],
                                  logfn=logs.append)
        self.assertEqual(failed, [CANCEL, ACT])      # one failure didn't stop the next
        self.assertEqual(dst.sheets, before)
        self.assertTrue(any("FAILED" in line for line in logs))

    def test_office_tab_lands_under_its_shared_name(self):
        world = _world(["Sheet1"])
        FakeBook(world, T.SAHIL_OFFICE, ["Lucy Wireless Churn",
                                         "Lucy New INT Churn"])
        with _patched(world):
            self.assertEqual(T.after_fill(T.SAHIL_OFFICE, ["Lucy New INT Churn"],
                                          logfn=lambda *_: None), [])
            T.after_fill(T.SAHIL_OFFICE, ["Lucy New INT Churn"],
                         logfn=lambda *_: None)      # 2nd day: replaced
        self.assertEqual(world[T.SAHIL_SHARED].titles(),
                         ["Sheet1", "Sahil's Office - New INT Churn"])
        # another office's churn tab (same title, other sheet) is never copied
        self.assertEqual(T.mirrors_for("some-other-office", ["Lucy New INT Churn"]),
                         [])

    def test_dry_run_touches_nothing(self):
        world = _world(["Sheet1"])
        with _patched(world):
            failed = T.after_fill(T.CAPTAINSHIP_METRICS, [CANCEL],
                                  dry_run=True, logfn=lambda *_: None)
        self.assertEqual(failed, [])
        self.assertEqual(world[T.SAHIL_SHARED].titles(), ["Sheet1"])


if __name__ == "__main__":
    unittest.main()
