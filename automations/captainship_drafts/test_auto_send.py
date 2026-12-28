"""El envío automático de los Captainship Reports (Eve 2026-10-05).

Fija las tres condiciones que puso Eve y la regla de qué se re-arma y qué frena:
  * una sección faltante (la nota amarilla, como Fiber Activations de Tony) no
    sale sola;
  * un tracker de Tableau atrasado ESPERA callado (sin ✅); si se pone al día
    re-arma y sale; a las 12:00 CT re-arma con lo que haya y sale igual;
  * lo que ve la revisión visual se re-arma UNA vez y, si sigue, frena;
  * si la revisión visual no puede correr, NO sale (falla cerrado);
  * los avisos van una vez, y a corrections en un solo hilo por día.
"""
from __future__ import annotations

import datetime as dt
import os
import sys
import tempfile
import time
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

from automations.captainship_drafts import auto_send as A
from automations.captainship_drafts import config, email_build

DAY = dt.date(2026, 10, 6)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 400


def _write_eml(out: Path, key: str, *, pending: str = "", cid_ok: bool = True):
    msg = EmailMessage()
    msg["Subject"] = "x"
    body = '<div>Hi</div><img src="cid:img1@x">'
    if pending:
        body += (f'<div>— {pending} {email_build.PENDING_MARK} '
                 f'(re-run after fixing the source) —</div>')
    msg.set_content("x")
    msg.add_alternative(body, subtype="html")
    msg.get_payload()[1].add_related(
        PNG, "image", "png", cid="<img1@x>" if cid_ok else "<other@x>")
    p = out / f"captainship_draft_{key}_{DAY:%Y%m%d}.eml"
    prev = p.stat().st_mtime_ns if p.exists() else None
    p.write_bytes(bytes(msg))
    # A rewrite inside the same clock tick (Windows) keeps the old mtime, and
    # review_gate tells a rebuilt draft by its mtime changing: nudge it.
    if prev is not None and p.stat().st_mtime_ns == prev:
        os.utime(p, ns=(prev + 1_000_000, prev + 1_000_000))


def _clean_visual(_today, _key):
    return {"ok": True, "issues": []}


def _no_tableau(_today=None):
    return {}, {}, []


def _at(hour, minute=0):
    """Fija la hora Central que ve auto_send (el corte de Tableau es 12:00)."""
    return mock.patch.object(
        A, "_ct_now", lambda: dt.datetime.combine(DAY, dt.time(hour, minute)))


def _cant_look(_today, _key, prior=()):
    raise RuntimeError("no API key")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        p = mock.patch.object(A, "_OUTPUT_DIR", self.tmp)
        p.start()
        self.addCleanup(p.stop)
        self.fiber = next(c.key for c in config.CAPTAINS if c.flavor == "fiber")
        self.b2b = next(c.key for c in config.CAPTAINS if c.flavor == "b2b")
        # Never read the real board from a test.
        q = mock.patch.object(A, "board_shortfalls", lambda _t: [])
        q.start()
        self.addCleanup(q.stop)


class TestStructural(Base):
    def test_missing_draft(self):
        self.assertEqual(A.structural_issues(DAY, self.fiber),
                         ["the draft was never built"])

    def test_pending_section_is_named(self):
        _write_eml(self.tmp, self.fiber, pending="Fiber Activations PNG")
        got = A.structural_issues(DAY, self.fiber)
        self.assertEqual(len(got), 1)
        self.assertIn("Fiber Activations PNG", got[0])

    def test_broken_image(self):
        _write_eml(self.tmp, self.fiber, cid_ok=False)
        self.assertTrue(any("broken image" in r
                            for r in A.structural_issues(DAY, self.fiber)))

    def test_clean(self):
        _write_eml(self.tmp, self.fiber)
        self.assertEqual(A.structural_issues(DAY, self.fiber), [])


class TestJudge(Base):
    def test_clean_sends(self):
        _write_eml(self.tmp, self.fiber)
        v = A.judge(DAY, [self.fiber], state={}, visual=_clean_visual,
                    tableau=_no_tableau, verbose=False)[self.fiber]
        self.assertTrue(v.send)

    def test_missing_section_rebuilds_once_then_holds(self):
        _write_eml(self.tmp, self.fiber, pending="Fiber Activations PNG")
        state = {}
        v = A.judge(DAY, [self.fiber], state=state, visual=_clean_visual,
                    tableau=_no_tableau, verbose=False)[self.fiber]
        self.assertTrue(v.fixable and not v.blocked)
        state["rebuilds"][self.fiber] = 1
        v = A.judge(DAY, [self.fiber], state=state, visual=_clean_visual,
                    tableau=_no_tableau, verbose=False)[self.fiber]
        self.assertFalse(v.send)
        self.assertTrue(v.blocked and not v.fixable)

    def test_stale_tracker_waits_only_that_flavor(self):
        _write_eml(self.tmp, self.fiber)
        _write_eml(self.tmp, self.b2b)
        tab = lambda _t: ({"tableau:tracker_att": "only through 10/4"}, {}, [])
        with _at(9):
            out = A.judge(DAY, [self.fiber, self.b2b], state={},
                          visual=_clean_visual, tableau=tab, verbose=False)
        v = out[self.fiber]
        self.assertFalse(v.send)
        self.assertEqual((v.blocked, v.fixable), ([], []))
        self.assertIn("Tableau not updated", v.waiting[0])
        self.assertEqual(v.held_reasons(), [A.TABLEAU_WAIT])
        self.assertTrue(out[self.b2b].send)

    def test_still_stale_at_noon_rebuilds_once_then_sends(self):
        """Eve 2026-10-21: no frenar por Tableau. Al corte se re-arma con lo
        último que haya, y ese re-armado sale aunque siga atrasado."""
        _write_eml(self.tmp, self.fiber)
        tab = lambda _t: ({"tableau:tracker_att": "behind"}, {}, [])
        state = {}
        with _at(12):
            v = A.judge(DAY, [self.fiber], state=state, visual=_clean_visual,
                        tableau=tab, verbose=False)[self.fiber]
            self.assertEqual(v.fixable, [A.TABLEAU_DEADLINE_REBUILD])
            self.assertEqual((v.blocked, v.waiting), ([], []))
            state["tableau_rebuilt"] = [self.fiber]
            v = A.judge(DAY, [self.fiber], state=state, visual=_clean_visual,
                        tableau=tab, verbose=False)[self.fiber]
        self.assertTrue(v.send)

    def test_a_real_problem_still_holds_after_the_noon_rebuild(self):
        _write_eml(self.tmp, self.fiber, pending="Fiber Activations PNG")
        tab = lambda _t: ({"tableau:tracker_att": "behind"}, {}, [])
        state = {"tableau_rebuilt": [self.fiber], "rebuilds": {self.fiber: 1}}
        with _at(13):
            v = A.judge(DAY, [self.fiber], state=state, visual=_clean_visual,
                        tableau=tab, verbose=False)[self.fiber]
        self.assertTrue(v.blocked)

    def test_tracker_caught_up_rebuilds_once(self):
        _write_eml(self.tmp, self.fiber)
        tab = lambda _t: ({}, {"tableau:tracker_att": "fresh"}, [])
        state = {}
        # no freshness files = can't tell when it caught up -> rebuild (old way)
        self.patch_no_marks = mock.patch.object(
            A, "caught_up_after_build", lambda _d, _k: True)
        self.patch_no_marks.start()
        self.addCleanup(self.patch_no_marks.stop)
        v = A.judge(DAY, [self.fiber], state=state, visual=_clean_visual,
                    tableau=tab, verbose=False)[self.fiber]
        self.assertEqual(v.fixable, [A.TABLEAU_CAUGHT_UP])
        state["tableau_rebuilt"] = [self.fiber]
        v = A.judge(DAY, [self.fiber], state=state, visual=_clean_visual,
                    tableau=tab, verbose=False)[self.fiber]
        self.assertTrue(v.send)

    def test_tracker_caught_up_before_the_build_does_not_rebuild(self):
        # 12/1: building at 08:30, Tableau is usually already current — the
        # draft has the new numbers, so no second build
        import os, time
        from automations.tableau_screenshots import freshness as fr
        _write_eml(self.tmp, self.fiber)
        mark = Path(self.tmp) / "_caught_up_today.json"
        mark.write_text("{}")
        old = time.time() - 3600
        os.utime(mark, (old, old))
        tab = lambda _t: ({}, {"tableau:tracker_att": "fresh"}, [])
        with mock.patch.object(fr, "CAUGHT_UP_FILE", mark),                 mock.patch.object(fr, "VERDICT_FILE", Path(self.tmp) / "nope.json"):
            v = A.judge(DAY, [self.fiber], state={}, visual=_clean_visual,
                        tableau=tab, verbose=False)[self.fiber]
        self.assertNotIn(A.TABLEAU_CAUGHT_UP, v.fixable)
        self.assertTrue(v.send)

    def test_tracker_caught_up_after_the_build_still_rebuilds(self):
        import os, time
        from automations.tableau_screenshots import freshness as fr
        eml = _write_eml(self.tmp, self.fiber)
        mark = Path(self.tmp) / "_caught_up_today.json"
        mark.write_text("{}")
        old = time.time() - 3600
        for p in Path(self.tmp).glob("captainship_draft_*.eml"):
            os.utime(p, (old, old))
        tab = lambda _t: ({}, {"tableau:tracker_att": "fresh"}, [])
        with mock.patch.object(fr, "CAUGHT_UP_FILE", mark),                 mock.patch.object(fr, "VERDICT_FILE", Path(self.tmp) / "nope.json"):
            v = A.judge(DAY, [self.fiber], state={}, visual=_clean_visual,
                        tableau=tab, verbose=False)[self.fiber]
        self.assertEqual(v.fixable, [A.TABLEAU_CAUGHT_UP])

    def test_frozen_source_hit_by_captainship_holds(self):
        _write_eml(self.tmp, self.b2b)
        tab = lambda _t: ({}, {}, ["OrderLog → Sheet (data only through 10/2)"])
        with _at(9):
            v = A.judge(DAY, [self.b2b], state={}, visual=_clean_visual,
                        tableau=tab, verbose=False)[self.b2b]
        self.assertFalse(v.send)
        self.assertEqual(v.blocked, [])
        self.assertIn("OrderLog", v.waiting[0])

    def test_visual_blocker_rebuilds_then_holds(self):
        _write_eml(self.tmp, self.b2b)
        asked = []

        def bad(_t, _k, prior=()):
            asked.append(list(prior))
            return {"ok": False, "issues": [
                {"image": 3, "section": "Luke's box", "problem": "different font",
                 "severity": "blocker"}]}
        state = {}
        v = A.judge(DAY, [self.b2b], state=state, visual=bad,
                    tableau=_no_tableau, verbose=False)[self.b2b]
        self.assertEqual(v.fixable, ["Luke's box: different font"])
        state["rebuilds"][self.b2b] = 1
        state["visual"] = {}
        v = A.judge(DAY, [self.b2b], state=state, visual=bad,
                    tableau=_no_tableau, verbose=False)[self.b2b]
        self.assertEqual(v.blocked, ["Luke's box: different font"])
        # La segunda mirada sabe qué buscar (10/6: sin eso salió Wayne).
        self.assertEqual(asked, [[], ["Luke's box: different font"]])

    def test_rebuilt_draft_is_rechecked_for_what_was_found_before(self):
        _write_eml(self.tmp, self.b2b)
        state = {"visual_flagged": {self.b2b: ["5. NI churn: copies Wireless"]}}
        asked = []

        def look(_t, _k, prior=()):
            asked.append(list(prior))
            return {"ok": True, "issues": []}
        A.judge(DAY, [self.b2b], state=state, visual=look,
                tableau=_no_tableau, verbose=False)
        self.assertEqual(asked, [["5. NI churn: copies Wireless"]])

    def test_prior_blockers_go_into_the_prompt(self):
        _write_eml(self.tmp, self.b2b)
        sent = {}
        client = mock.Mock()

        def create(**kw):
            sent.update(kw)
            r = mock.Mock(stop_reason="end_turn")
            r.content = [mock.Mock(type="text", text='{"ok": true, "issues": []}')]
            return r
        client.messages.create.side_effect = create
        A.visual_review(DAY, self.b2b, client=client,
                        prior=["NI churn copies Wireless"])
        texts = [c["text"] for c in sent["messages"][0]["content"]
                 if c["type"] == "text"]
        self.assertTrue(any("NI churn copies Wireless" in t for t in texts))

    def test_minor_issue_still_sends(self):
        _write_eml(self.tmp, self.b2b)
        minor = lambda _t, _k: {"ok": True, "issues": [
            {"image": 1, "section": "x", "problem": "y", "severity": "minor"}]}
        v = A.judge(DAY, [self.b2b], state={}, visual=minor,
                    tableau=_no_tableau, verbose=False)[self.b2b]
        self.assertTrue(v.send)

    def test_visual_failure_fails_closed(self):
        _write_eml(self.tmp, self.b2b)

        def boom(_t, _k):
            raise RuntimeError("Missing API key")
        v = A.judge(DAY, [self.b2b], state={}, visual=boom,
                    tableau=_no_tableau, verbose=False)[self.b2b]
        self.assertFalse(v.send)
        self.assertIn("could not run the visual check", v.blocked[0])

    def test_visual_is_cached_by_draft_hash(self):
        _write_eml(self.tmp, self.b2b)
        calls = []

        def vis(_t, k):
            calls.append(k)
            return {"ok": True, "issues": []}
        state = {}
        for _ in range(3):
            A.judge(DAY, [self.b2b], state=state, visual=vis,
                    tableau=_no_tableau, verbose=False)
        self.assertEqual(calls, [self.b2b])
        _write_eml(self.tmp, self.b2b)      # a rebuild = new bytes = new look
        A.judge(DAY, [self.b2b], state=state, visual=vis,
                tableau=_no_tableau, verbose=False)
        self.assertEqual(calls, [self.b2b, self.b2b])


class TestEnlargeSmall(unittest.TestCase):
    @staticmethod
    def _png(w, h):
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (w, h), "white").save(buf, "PNG")
        return buf.getvalue()

    @staticmethod
    def _size(data):
        import io
        from PIL import Image
        return Image.open(io.BytesIO(data)).size

    def test_churn_box_is_tripled(self):
        ctype, out = A._enlarge_small("image/png", self._png(444, 448))
        self.assertEqual(ctype, "image/png")
        self.assertEqual(self._size(out), (1332, 1344))

    def test_tall_box_stays_under_the_cap(self):
        _, out = A._enlarge_small("image/png", self._png(444, 830))
        self.assertEqual(self._size(out), (888, 1660))

    def test_wide_image_and_logo_are_untouched(self):
        for w, h in ((1800, 734), (200, 200)):
            data = self._png(w, h)
            self.assertEqual(A._enlarge_small("image/png", data),
                             ("image/png", data))

    def test_a_light_but_too_long_capture_is_shrunk(self):
        """12/28 Pat: la API rechazo una imagen y el reporte quedo frenado."""
        for w, h in ((1400, 9000), (3400, 700)):
            ctype, out = A._shrink("image/png", self._png(w, h))
            self.assertEqual(ctype, "image/png")
            self.assertEqual(max(self._size(out)), A.MAX_SIDE_PX)

    def test_what_already_fits_is_not_touched(self):
        data = self._png(1800, 2500)
        self.assertEqual(A._shrink("image/png", data), ("image/png", data))
        self.assertEqual(A._shrink("image/png", b"nope"), ("image/png", b"nope"))

    def test_unreadable_bytes_go_as_they_are(self):
        self.assertEqual(A._enlarge_small("image/png", b"nope"),
                         ("image/png", b"nope"))


class TestSwitch(unittest.TestCase):
    def test_starts_tomorrow(self):
        self.assertFalse(A.is_on(dt.date(2026, 10, 5)))
        self.assertTrue(A.is_on(dt.date(2026, 10, 6)))
        self.assertFalse(A.is_on(dt.date(2026, 10, 6), enabled=False))

    def test_one_corrections_thread_per_day(self):
        self.assertEqual(A.incident_key(DAY), "captainship-autosend-2026-10-06")


class TestGateFlow(Base):
    """review_gate.auto_day: todo bien = sale SIN postear; lo arreglado sale con
    su link; lo frenado deja link + nota + un aviso a corrections."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(A, "STATE_DIR", self.tmp / "state")
        p.start()
        self.addCleanup(p.stop)
        from automations.captainship_drafts import review_gate as rg
        self.rg = rg
        self.posted = []          # every Slack message text
        self.links = []           # block keys whose link was posted
        self.sent = []            # captains mailed
        self.parent = None
        client = mock.Mock()
        client.chat_postMessage.side_effect = \
            lambda **kw: self.posted.append(kw["text"]) or {"ts": "1"}

        def ensure_parent(*_a, **_k):
            self.parent = {"ts": "p"}
            return self.parent

        def post_block(_link, _t, block, *_a, **_k):
            self.links.append(block.key)
            self.posted.append(f"{rg.BLOCK_MARKER} {DAY} {block.key}")

        def send_reviewed(_t, only=None, **_k):
            go = [k for k in only if k not in self.fail_send]
            self.sent.extend(go)
            return len(only) - len(go), go
        self.fail_send = set()
        for name, val in (
                ("_client", lambda: client),
                ("_find_post", lambda *_a, **_k: self.parent),
                ("replies", lambda *_a, **_k: [{"text": t} for t in self.posted]),
                ("block_posts", lambda *_a, **_k: {k: {"text": "", "ts": "1"}
                                                   for k in self.links}),
                ("scope_today", lambda *_a, **_k: (set(), "ok")),
                ("_channel", lambda c=None: "C"),
                ("ensure_parent", ensure_parent),
                ("post_block", post_block),
                ("build_pdf", lambda *_a, **_k: "x.pdf"),
                ("upload_pdf", lambda *_a, **_k: "http://link"),
                ("eml_digest", lambda *_a, **_k: "d"),
                ("preview_htmls", lambda *_a, **_k: [("x", "y")]),
                # Reads the REAL New Owners Log and can apply ✅ lines to the
                # real board — never from a test.
                ("newcomer_check", lambda *_a, **_k: ({}, {})),
                ("send_reviewed", send_reviewed)):
            p = mock.patch.object(rg, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.alerts = []
        p = mock.patch.object(A, "alert_corrections",
                              lambda today, held, **k: self.alerts.append(held))
        p.start()
        self.addCleanup(p.stop)

    def _blocks(self, *keys):
        return [config.block_of(k) for k in keys]

    def _run(self, keys, tab=_no_tableau, rebuild=lambda *a, **kw: 0, act=True,
             ticks=1, building_since=None, visual=_clean_visual):
        with mock.patch.object(A, "rebuild", rebuild), \
                mock.patch.dict(A.judge.__kwdefaults__,
                                {"visual": visual, "tableau": tab}):
            for _ in range(ticks):
                rc = self.rg.auto_day(DAY, self._blocks(*keys), act=act,
                                      building_since=building_since)
        return rc

    def test_clean_day_sends_and_posts_nothing(self):
        _write_eml(self.tmp, self.fiber)
        _write_eml(self.tmp, self.b2b)
        rc = self._run([self.fiber, self.b2b], ticks=3)
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(self.sent), sorted([self.fiber, self.b2b]))
        self.assertEqual(self.posted, [])        # no link, no thread
        self.assertIsNone(self.parent)
        self.assertEqual(self.alerts, [])
        self.assertEqual(A.local_sent(DAY), {self.fiber, self.b2b})

    def test_rebuilt_one_goes_out_with_its_link(self):
        _write_eml(self.tmp, self.fiber, pending="Fiber Activations PNG")
        _write_eml(self.tmp, self.b2b)

        def fake_rebuild(_t, keys, **_kw):
            for k in keys:
                _write_eml(self.tmp, k)
            return 0
        self._run([self.fiber, self.b2b], rebuild=fake_rebuild)
        self.assertEqual(sorted(self.sent), sorted([self.fiber, self.b2b]))
        self.assertEqual(self.links, [config.block_of(self.fiber).key])
        self.assertTrue(any("rebuilt automatically" in t for t in self.posted))
        self.assertEqual(self.alerts, [])

    def test_rebuild_that_stops_short_waits_instead_of_holding(self):
        # 2026-12-01: the rebuild died partway, the re-check read the OLD
        # drafts and the channel was told "Already rebuilt, still the same".
        _write_eml(self.tmp, self.fiber, pending="Fiber Activations PNG")
        _write_eml(self.tmp, self.b2b, pending="Fiber Activations PNG")

        def dies_after_first(_t, keys, **_kw):
            _write_eml(self.tmp, self.fiber)      # never gets to b2b
            return 1
        rc = self._run([self.fiber, self.b2b], rebuild=dies_after_first)
        self.assertEqual(rc, 1)
        self.assertEqual(self.sent, [self.fiber])
        self.assertEqual(self.alerts, [])          # b2b waits, not held
        self.assertFalse(any(A.HELD_MARKER in t for t in self.posted))
        self.assertEqual(A.load_state(DAY)["rebuild_misses"], {self.b2b: 1})

    def test_rebuild_that_keeps_stopping_short_holds_and_says_so(self):
        _write_eml(self.tmp, self.b2b, pending="Fiber Activations PNG")
        rc = self._run([self.b2b], rebuild=lambda *a, **kw: 1,
                       ticks=self.rg.REBUILD_MISS_LIMIT)
        self.assertEqual(rc, 1)
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.alerts), 1)
        notes = [t for t in self.posted if A.HELD_MARKER in t]
        self.assertEqual(len(notes), 1)
        self.assertIn("stopped before reaching", notes[0])
        self.assertNotIn("Already rebuilt", notes[0])

    def test_missing_knocks_board_rebuilds_with_fresh_pull(self):
        # 2026-10-11: the reuse manifest kept the morning's failed knocks
        # capture, so a plain rebuild shipped the same hole all day.
        _write_eml(self.tmp, self.fiber,
                   pending="Colten Wright's Daily Knocks board")
        calls = []
        self._run([self.fiber],
                  rebuild=lambda t, k, **kw: calls.append(kw) or 0)
        self.assertEqual(calls, [{"fresh_knocks": True}])

    def test_other_missing_section_rebuilds_without_fresh_pull(self):
        _write_eml(self.tmp, self.fiber, pending="Fiber Activations PNG")
        calls = []
        self._run([self.fiber],
                  rebuild=lambda t, k, **kw: calls.append(kw) or 0)
        self.assertEqual(calls, [{"fresh_knocks": False}])

    def test_held_gets_link_note_and_one_alert(self):
        _write_eml(self.tmp, self.fiber)
        _write_eml(self.tmp, self.b2b)
        vis = lambda t, k, prior=(): (_cant_look(t, k) if k == self.fiber
                                      else _clean_visual(t, k))
        rc = self._run([self.fiber, self.b2b], visual=vis, ticks=2)
        self.assertEqual(rc, 1)
        self.assertEqual(self.sent, [self.b2b])
        self.assertEqual(self.links, [config.block_of(self.fiber).key])
        self.assertEqual(len([t for t in self.posted if A.HELD_MARKER in t]), 1)
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(list(self.alerts[0]), [self.fiber])

    def test_same_reason_is_one_note_naming_everyone(self):
        # 2026-10-12: five B2B captains held on the same tracker = five copies
        # of the same note. Now: a link each (the ✅ is per captain), ONE note.
        b2bs = [c.key for c in config.CAPTAINS if c.flavor == "b2b"][:3]
        for k in b2bs:
            _write_eml(self.tmp, k)
        self._run(b2bs, visual=_cant_look, ticks=2)
        self.assertEqual(sorted(self.links),
                         sorted(config.block_of(k).key for k in b2bs))
        notes = [t for t in self.posted if A.HELD_MARKER in t]
        self.assertEqual(len(notes), 1)
        self.assertIn(f"{len(b2bs)} NOT sent", notes[0])
        for k in b2bs:
            self.assertIn(f"{A.HELD_MARKER} {k}:", notes[0])
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(sorted(self.alerts[0]), sorted(b2bs))

    def test_tableau_behind_waits_quietly_then_goes_when_it_catches_up(self):
        """Eve 2026-10-21: nada de link, @ ni ✅ por un tracker atrasado."""
        _write_eml(self.tmp, self.fiber)
        behind = lambda _t: ({"tableau:tracker_att": "behind"}, {}, [])
        with _at(9, 30):
            rc = self._run([self.fiber], tab=behind, ticks=2)
        self.assertEqual(rc, 1)                       # sigue mirando
        self.assertEqual((self.sent, self.posted, self.alerts), ([], [], []))
        rebuilt = []
        caught = lambda _t: ({}, {"tableau:tracker_att": "fresh"}, [])
        with _at(10, 45):
            rc = self._run([self.fiber], tab=caught,
                           rebuild=lambda t, k, **kw: rebuilt.append(list(k))
                           or [_write_eml(self.tmp, x) for x in k] and 0)
        self.assertEqual(rc, 0)
        self.assertEqual(rebuilt, [[self.fiber]])
        self.assertEqual(self.sent, [self.fiber])
        self.assertEqual(self.alerts, [])
        self.assertEqual(A.load_state(DAY).get("rebuilds", {}), {})

    def test_tableau_never_caught_up_goes_at_noon_with_the_latest(self):
        _write_eml(self.tmp, self.fiber)
        behind = lambda _t: ({"tableau:tracker_att": "behind"}, {}, [])
        rebuilt = []
        with _at(12, 0):
            rc = self._run([self.fiber], tab=behind, ticks=2,
                           rebuild=lambda t, k, **kw: rebuilt.append(list(k))
                           or [_write_eml(self.tmp, x) for x in k] and 0)
        self.assertEqual(rc, 0)
        self.assertEqual(rebuilt, [[self.fiber]])     # una sola vez
        self.assertEqual(self.sent, [self.fiber])
        self.assertEqual(self.alerts, [])
        self.assertFalse(any(A.HELD_MARKER in t for t in self.posted))

    def test_upstream_reason_reaches_slack_in_english(self):
        _write_eml(self.tmp, self.fiber)
        with mock.patch.object(self.rg, "scope_today",
                               lambda *_a, **_k: ({self.fiber},
                                                  "fallo sin decir que parte")), \
                mock.patch.object(self.rg.wr, "blocking_reports",
                                  lambda *_a, **_k: ["captainship_knocks"]):
            self._run([self.fiber])
        reason = self.alerts[0][self.fiber][1][0]
        self.assertIn("captainship_knocks", reason)
        self.assertNotIn("fallo", reason)

    def test_failed_send_is_held_not_locked(self):
        _write_eml(self.tmp, self.b2b)
        self.fail_send = {self.b2b}
        rc = self._run([self.b2b])
        self.assertEqual(rc, 1)
        self.assertEqual(A.local_sent(DAY), set())
        self.assertEqual(list(self.alerts[0]), [self.b2b])

    def test_dry_mode_posts_sends_and_rebuilds_nothing(self):
        _write_eml(self.tmp, self.fiber, pending="Fiber Activations PNG")
        rebuilt = []
        self._run([self.fiber], rebuild=lambda t, k, **kw: rebuilt.append(k),
                  act=False)
        self.assertEqual((rebuilt, self.posted, self.sent), ([], [], []))


def _age(out: Path, key: str, seconds_ago: float):
    p = out / f"captainship_draft_{key}_{DAY:%Y%m%d}.eml"
    t = time.time() - seconds_ago
    os.utime(p, (t, t))


class TestWhileBuilding(TestGateFlow):
    """Eve 2026-10-06: "que vayan saliendo a medida que se va cerrando cada
    capitania". Con un armado corriendo sale el que ese armado ya cerro; el que
    falta, el viejo o el recien escrito esperan; nada se re-arma ni se frena."""

    def setUp(self):
        super().setUp()
        self.since = time.time() - 3600          # el armado arranco hace 1 h

    def test_finished_one_goes_the_rest_waits(self):
        _write_eml(self.tmp, self.fiber)
        _age(self.tmp, self.fiber, 600)          # lo cerro hace 10 min
        rc = self._run([self.fiber, self.b2b], building_since=self.since)
        self.assertEqual(rc, 1)                  # b2b sigue esperando
        self.assertEqual(self.sent, [self.fiber])
        self.assertEqual((self.posted, self.alerts), ([], []))

    def test_missing_draft_is_not_a_failure_after_ten(self):
        late = mock.Mock(wraps=dt.datetime)
        late.now = lambda: dt.datetime(2026, 10, 6, 11)
        with mock.patch.object(self.rg.dt, "datetime", late):
            rc = self._run([self.b2b], building_since=self.since)
        self.assertEqual(rc, 1)
        self.assertEqual((self.sent, self.posted, self.alerts), ([], [], []))

    def test_draft_from_before_this_build_waits(self):
        _write_eml(self.tmp, self.fiber)
        _age(self.tmp, self.fiber, 7200)         # de antes que arrancara
        self._run([self.fiber], building_since=self.since)
        self.assertEqual(self.sent, [])

    def test_draft_still_being_written_waits(self):
        _write_eml(self.tmp, self.fiber)         # mtime = ahora
        self._run([self.fiber], building_since=self.since)
        self.assertEqual(self.sent, [])

    def test_needs_rebuild_waits_without_rebuilding_or_holding(self):
        _write_eml(self.tmp, self.fiber, pending="Fiber Activations PNG")
        _age(self.tmp, self.fiber, 600)
        rebuilt = []
        rc = self._run([self.fiber], building_since=self.since,
                       rebuild=lambda t, k, **kw: rebuilt.append(k))
        self.assertEqual(rc, 1)
        self.assertEqual((rebuilt, self.sent, self.posted, self.alerts),
                         ([], [], [], []))

    def test_tableau_behind_waits_without_a_note(self):
        _write_eml(self.tmp, self.fiber)
        _age(self.tmp, self.fiber, 600)
        tab = lambda _t: ({"tableau:tracker_att": "behind"}, {}, [])
        with _at(9):
            rc = self._run([self.fiber], tab=tab, building_since=self.since)
        self.assertEqual(rc, 1)
        self.assertEqual((self.sent, self.posted, self.alerts), ([], [], []))


class TestBuildStarted(unittest.TestCase):
    PS = ("  101  01:12:30 python -m automations.captainship_drafts.review_gate"
          " --ensure-posted\n"
          "  102     05:10 python -m automations.captainship_drafts.run"
          " --dry-run --block luke\n"
          "  103     00:02 python -m automations.captainship_drafts.review_gate"
          " --check --send --building\n"
          "  104  1-00:00:00 /usr/sbin/cron\n")

    def test_oldest_build_process_wins(self):
        got = A.build_started(self.PS)
        self.assertAlmostEqual(time.time() - got, 4350, delta=5)

    def test_the_check_itself_is_not_a_build(self):
        ps = ("  103  00:02 python -m automations.captainship_drafts.review_gate"
              " --check --building\n")
        self.assertIsNone(A.build_started(ps))

    def test_etime_shapes(self):
        self.assertEqual(A._etime_seconds("05:10"), 310)
        self.assertEqual(A._etime_seconds("01:12:30"), 4350)
        self.assertEqual(A._etime_seconds("2-01:00:00"), 176400)



class TestGroupedCorrections(unittest.TestCase):
    """alert_corrections: one bullet per REASON with who it hit (Eve 10/13)."""

    def test_one_bullet_per_reason(self):
        got = {}
        fake = mock.Mock()
        fake.open_or_followup.side_effect = lambda **kw: got.update(kw)
        b2b = "Tableau not updated: the `tracker_b2b` tracker is still behind (x)"
        nds = "Tableau not updated: the `tracker_nds` tracker is still behind (y)"
        held = {"carlos": ("B2B — Carlos", [b2b], True),
                "luis": ("B2B — Luis", [b2b], True),
                "khalil": ("NDS — Khalil", [nds], True)}
        with mock.patch.dict(sys.modules,
                             {"automations.shared.incident_thread": fake}), \
                mock.patch("automations.shared.incident_thread", fake,
                           create=True), \
                mock.patch.object(A, "_mark_alerted", lambda _t: None):
            A.alert_corrections(DAY, held)
        body = "\n".join(got["body"])
        self.assertEqual(body.count(b2b), 1)
        self.assertEqual(body.count(nds), 1)
        self.assertIn("B2B: Carlos, Luis", body)
        self.assertIn("NDS: Khalil", body)
        self.assertIn("Nothing to re-run", body)
        self.assertNotIn("lucy rerun", body)


class TableauStatusCaughtUpTest(unittest.TestCase):
    """2026-10-18: the stability extracts (att/nds/b2b) never write READY, so a
    B2B tracker held at 06:36 stayed "still behind" all day even after the
    catch-up re-measured it settled and posted the boards. The catch-up's
    caught-up record has to count as recovered."""

    def setUp(self):
        from automations.tableau_screenshots import freshness as fr
        self.fr = fr
        tmp = Path(tempfile.mkdtemp())
        for name in ("HELD_FILE", "VERDICT_FILE", "CAUGHT_UP_FILE"):
            p = mock.patch.object(fr, name, tmp / (name.lower() + ".json"))
            p.start()
            self.addCleanup(p.stop)
        fr.write_held(DAY, {"b2b_att_country": "first sample of the day"})

    def test_held_and_never_remeasured_is_stale(self):
        stale, recovered, _ = A.tableau_status(DAY)
        self.assertIn("tableau:tracker_b2b", stale)
        self.assertNotIn("tableau:tracker_b2b", recovered)

    def test_catch_up_remeasured_fresh_is_recovered(self):
        self.fr.record_caught_up(DAY, "tableau:tracker_b2b",
                                 "FRESH — 2026-10-05 = 283, unchanged for 84m")
        stale, recovered, _ = A.tableau_status(DAY)
        self.assertNotIn("tableau:tracker_b2b", stale)
        self.assertIn("tableau:tracker_b2b", recovered)

    def test_yesterdays_caught_up_does_not_count(self):
        self.fr.record_caught_up(DAY - dt.timedelta(days=1),
                                 "tableau:tracker_b2b", "FRESH")
        stale, _r, _ = A.tableau_status(DAY)
        self.assertIn("tableau:tracker_b2b", stale)


class CloseOlderDays(unittest.TestCase):
    """A full send closes earlier days' held threads too (Megan 2026-10-19)."""

    def test_closes_today_and_older_not_newer(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from automations.shared import incident_thread as it
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for day in ("2026-10-15", "2026-10-19", "2026-10-20"):
                (root / f"{day}.alerted").write_text("")
            closed = []
            with mock.patch.object(A, "STATE_DIR", root), \
                    mock.patch.object(it, "ensure_closed",
                                      side_effect=lambda k, **kw: closed.append(k) or True):
                A.close_incident(dt.date(2026, 10, 19))
            self.assertEqual(closed, ["captainship-autosend-2026-10-15",
                                      "captainship-autosend-2026-10-19"])
            self.assertEqual([p.name for p in root.iterdir()],
                             ["2026-10-20.alerted"])


if __name__ == "__main__":
    unittest.main()


class TestIncompleteNumbers(Base):
    """Eve 2026-12-08: numbers still half-loaded = it never goes out by itself."""
    HALF = ["ATT Fiber Team looks half-loaded: 40 on Monday vs 220 the "
            "Monday before"]

    def _judge(self, state, short, hour):
        with _at(hour):
            return A.judge(DAY, [self.fiber, self.b2b], state=state,
                           visual=_clean_visual, tableau=_no_tableau,
                           short=lambda _t: short, verbose=False)

    def test_tells_right_away_only_that_flavor(self):
        _write_eml(self.tmp, self.fiber)
        _write_eml(self.tmp, self.b2b)
        out = self._judge({}, self.HALF, 9)
        v = out[self.fiber]
        self.assertFalse(v.send)
        self.assertEqual(v.waiting, [])
        self.assertIn("numbers incomplete", v.blocked[0])
        self.assertNotIn("12:00", v.blocked[0])
        self.assertTrue(out[self.b2b].send)

    def test_noon_is_a_second_notice_not_a_send(self):
        _write_eml(self.tmp, self.fiber)
        morning = self._judge({}, self.HALF, 9)[self.fiber].blocked[0]
        v = self._judge({}, self.HALF, 13)[self.fiber]
        self.assertFalse(v.send)
        self.assertIn("12:00 CT", v.blocked[0])
        self.assertNotEqual(v.blocked[0], morning)   # new text = new notice

    def test_numbers_moving_does_not_notify_again(self):
        _write_eml(self.tmp, self.fiber)
        a = self._judge({}, self.HALF, 9)[self.fiber].blocked
        more = ["ATT Fiber Team looks half-loaded: 90 on Monday vs 220 the "
                "Monday before"]
        b = self._judge({}, more, 10)[self.fiber].blocked
        self.assertEqual(a, b)

    def test_complete_later_rebuilds_once_then_sends(self):
        _write_eml(self.tmp, self.fiber)
        state = {}
        self._judge(state, self.HALF, 13)
        v = self._judge(state, [], 14)[self.fiber]
        self.assertEqual(v.fixable, [A.BOARD_CAUGHT_UP])
        self.assertIn(A.BOARD_CAUGHT_UP, A.TABLEAU_REBUILDS)
        v = self._judge(state, [], 14)[self.fiber]
        self.assertTrue(v.send)

    def test_other_sections_short_do_not_hold(self):
        _write_eml(self.tmp, self.fiber)
        v = self._judge({}, ["Retail NL looks half-loaded: 8 on Monday vs 69 "
                             "the Monday before"], 13)[self.fiber]
        self.assertTrue(v.send)


class TestHoliday(unittest.TestCase):
    """Eve 2026-12-26: Christmas sold almost nothing; Tableau was complete."""

    def _short(self, today):
        from automations.board_emails import auto_send as BA
        half = TestIncompleteNumbers.HALF
        with mock.patch.object(BA, "_org_grid", lambda: []), \
                mock.patch.object(BA, "short_sections",
                                  lambda *_a, **_k: list(half)):
            return A.board_shortfalls(today)

    def test_only_the_holiday_is_excused(self):
        self.assertEqual(self._short(dt.date(2026, 12, 26)), [])
        for day in (dt.date(2026, 12, 25), dt.date(2026, 12, 27)):
            self.assertEqual(self._short(day), TestIncompleteNumbers.HALF)

    def test_held_draft_is_rebuilt_once(self):
        today = dt.date(2026, 12, 26)
        key = next(c.key for c in config.CAPTAINS if c.flavor == "b2b")
        state = {"short_held": [key]}
        v = A.judge(today, [key], state=state, visual=_clean_visual,
                    tableau=_no_tableau, short=lambda _t: [], verbose=False)
        self.assertEqual(v[key].blocked, [])
        self.assertIn(A.HOLIDAY_REBUILD, v[key].fixable)
        self.assertIn(A.HOLIDAY_REBUILD, A.TABLEAU_REBUILDS)
        self.assertEqual(state["short_held"], [])
