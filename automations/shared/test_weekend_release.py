"""Pins WHAT stops a weekend auto-send (Eve 2026-08-21).

Her rule, verbatim: "esos tres reportes se tienen que enviar solos, a no ser que
presenten una falla en la corrida directamente (por ej que algun reporte de los
captainship drafts no se haya completado o no se vea en el correo)".

So there are exactly three reasons to hold, and everything else must send:

  1. a REAL failure anywhere in the chain (FAILED / INCOMPLETE / a fired alert)
  2. UPSTREAM content that never arrived - a metric module short of DONE is a
     section missing from the email
  3. the DELIVERABLE itself incomplete, which each gate answers for itself
     through `verify` (captainship: the .eml previews)

And the case that made this change: MISSED_NOT_READY / PENDING on the report's
OWN leg is NOT a failure. On Sat 2026-08-15 `captainship_drafts` read
MISSED_NOT_READY with every preview built (the 07:15 post agent builds them when
the morning chain has not), and the send was held over bookkeeping while the
finished reports sat on disk.

Run:  python -m automations.shared.test_weekend_release
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.day_orchestrator import registry as reg
from automations.shared import run_manifest as rm
from automations.shared import weekend_release as wr

SAT = dt.date(2026, 8, 15)          # a real Saturday
MON = dt.date(2026, 8, 17)
FRI_OFF = dt.date(2026, 9, 4)   # Eve's day off — in wr.NO_REVIEW_DAYS
OWN = ["captainship_drafts_review", "captainship_drafts"]


def GOOD():
    return True, "los borradores estan completos"


def BAD():
    return False, "faltan 3 de 13 borradores"


class Base(unittest.TestCase):
    def setUp(self):
        self._state = wr._state
        self._closure = wr.dependency_closure
        self._due = wr._scheduled_today

    def tearDown(self):
        wr._state = self._state
        wr.dependency_closure = self._closure
        wr._scheduled_today = self._due

    def clean(self, reports, *, alerts=(), verify=GOOD, day=SAT, due=None,
              chain=None):
        wr._state = lambda today: {"reports": reports,
                                   "failure_alerts_sent": list(alerts)}
        wr.dependency_closure = lambda ids: list(chain or reports)
        wr._scheduled_today = lambda today: set(
            due if due is not None else reports)
        return wr.day_is_clean(["captainship_drafts_review"], day,
                               own_ids=OWN, verify=verify)


class HoldsOnARealFailure(Base):
    def test_failed_upstream_holds(self):
        """Sat 2026-08-15 as it really happened: cancel_rate FAILED."""
        ok, why = self.clean({
            "captainship_cancel_rate": {"status": "FAILED"},
            "captainship_drafts": {"status": "MISSED_NOT_READY"},
            "captainship_drafts_review": {"status": "MISSED_NOT_READY"},
        })
        self.assertFalse(ok)
        self.assertIn("captainship_cancel_rate", why)

    def test_incomplete_is_a_failure_too(self):
        """exit 0 with blanks IS 'no se ve en el correo'."""
        ok, why = self.clean({
            "captainship_cancel_rate": {"status": "INCOMPLETE"},
            "captainship_drafts": {"status": "DONE"},
            "captainship_drafts_review": {"status": "DONE"},
        })
        self.assertFalse(ok)
        self.assertIn("INCOMPLETE", why)

    def test_a_fired_alert_holds(self):
        ok, why = self.clean({
            "captainship_cancel_rate": {"status": "DONE"},
            "captainship_drafts": {"status": "DONE"},
            "captainship_drafts_review": {"status": "DONE"},
        }, alerts=["captainship_cancel_rate"])
        self.assertFalse(ok)
        self.assertIn("alerta", why)


class ACleanRerunClearsTheFailure(Base):
    """Sun 2026-11-01: org_sales_board FAILED at 06:44, re-ran clean at 09:40."""
    MORNING = {"org_sales_board": {"status": "FAILED",
                                   "last_attempt_ts": "2026-11-01T06:00:00"}}

    def setUp(self):
        super().setUp()
        self._read = rm.read_manifest
        self._cfg = reg.load_config
        self._resolve = reg.resolve_report
        reg.load_config = lambda: None
        reg.resolve_report = lambda cfg, rid: mock.Mock(
            verify={"type": "manifest", "report_id": "org-sales-board"})

    def tearDown(self):
        rm.read_manifest = self._read
        reg.load_config = self._cfg
        reg.resolve_report = self._resolve
        super().tearDown()

    def manifest(self, **m):
        rm.read_manifest = lambda rid: m if rid == "org-sales-board" else None

    def test_a_clean_later_run_releases(self):
        self.manifest(ok=True, failed=[], run_ts="2026-11-01T09:40:00")
        ok, why = self.clean(dict(self.MORNING), alerts=["org_sales_board"])
        self.assertTrue(ok, why)

    def test_a_clean_file_from_before_the_failure_still_holds(self):
        self.manifest(ok=True, failed=[], run_ts="2026-11-01T05:00:00")
        self.assertFalse(self.clean(dict(self.MORNING))[0])

    def test_a_later_run_with_failed_parts_still_holds(self):
        self.manifest(ok=False, failed=["b2b"], run_ts="2026-11-01T09:40:00")
        self.assertFalse(self.clean(dict(self.MORNING))[0])

    def test_no_manifest_still_holds(self):
        rm.read_manifest = lambda rid: None
        self.assertFalse(self.clean(dict(self.MORNING))[0])

    def test_a_person_stopping_it_still_holds(self):
        self.manifest(ok=True, failed=[], run_ts="2026-11-01T09:40:00")
        self.assertFalse(self.clean({"org_sales_board": {
            "status": "HALTED_FOR_FIX",
            "last_attempt_ts": "2026-11-01T06:00:00"}})[0])


class ARecoveredReportDropsItsOldAlert(Base):
    """Sat 2027-01-02: country_sales_board failed 07:31, was clean at 07:49,
    and the email stayed held by the 07:31 alert."""

    def held(self, **row):
        ok, _ = self.clean({"country_sales_board": row},
                           alerts=["country_sales_board"])
        return not ok

    def test_verified_done_releases(self):
        self.assertFalse(self.held(status="DONE", last_reason="1 check ok"))

    def test_unverified_done_still_holds(self):
        self.assertTrue(self.held(status="DONE",
                                  last_reason="ran; verify not configured"))

    def test_done_with_no_reason_still_holds(self):
        self.assertTrue(self.held(status="DONE"))

    def test_hand_rerun_releases_through_heal_manifest(self):
        row = dict(status="FAILED", last_attempt_ts="2027-01-02T07:25:00")
        m = {"ok": True, "failed": [], "run_ts": "2027-01-02T07:49:00"}
        # The REAL schedule entry: proves the config names the manifest.
        with mock.patch.object(rm, "read_manifest", side_effect=lambda rid:
                               m if rid == "country_sales_board" else None):
            self.assertFalse(self.held(**row))
            m.update(ok=False, failed=["country board fill"])
            self.assertTrue(self.held(**row))


class HoldsOnMissingContent(Base):
    def test_upstream_that_never_arrived_holds(self):
        """Not a failure, but the email is missing that section."""
        ok, why = self.clean({
            "captainship_cancel_rate": {"status": "MISSED_NOT_READY"},
            "captainship_drafts": {"status": "DONE"},
            "captainship_drafts_review": {"status": "DONE"},
        })
        self.assertFalse(ok)
        self.assertIn("falta contenido", why)

    def test_upstream_due_but_unrecorded_holds(self):
        """It was on today's list and the state never mentions it."""
        ok, why = self.clean({
            "captainship_drafts": {"status": "DONE"},
            "captainship_drafts_review": {"status": "DONE"},
        }, chain=["captainship_cancel_rate", "captainship_drafts",
                 "captainship_drafts_review"],
           due=["captainship_cancel_rate"])
        self.assertFalse(ok)
        self.assertIn("captainship_cancel_rate", why)

    def test_upstream_not_due_today_does_not_dirty_the_day(self):
        """all_campaigns_board does not run daily; its absence is not dirt."""
        ok, _ = self.clean({
            "captainship_drafts": {"status": "DONE"},
            "captainship_drafts_review": {"status": "DONE"},
        }, due=[])
        self.assertTrue(ok)

    def test_skipped_upstream_is_fine(self):
        ok, _ = self.clean({
            "all_campaigns_board": {"status": "SKIPPED"},
            "captainship_drafts": {"status": "DONE"},
            "captainship_drafts_review": {"status": "DONE"},
        })
        self.assertTrue(ok)


class TheOwnLegIsJudgedByTheDeliverable(Base):
    def test_missed_on_the_own_leg_no_longer_holds(self):
        """THE FIX. Bookkeeping said 'never ran'; the previews were all there."""
        ok, why = self.clean({
            "captainship_cancel_rate": {"status": "DONE"},
            "captainship_drafts": {"status": "MISSED_NOT_READY"},
            "captainship_drafts_review": {"status": "PENDING"},
        })
        self.assertTrue(ok, why)

    def test_an_incomplete_deliverable_still_holds(self):
        ok, why = self.clean({
            "captainship_cancel_rate": {"status": "DONE"},
            "captainship_drafts": {"status": "MISSED_NOT_READY"},
            "captainship_drafts_review": {"status": "PENDING"},
        }, verify=BAD)
        self.assertFalse(ok)
        self.assertIn("borradores", why)

    def test_a_failure_on_the_own_leg_still_holds(self):
        """`verify` relaxes 'never ran', never 'ran and broke'."""
        ok, why = self.clean({
            "captainship_cancel_rate": {"status": "DONE"},
            "captainship_drafts": {"status": "FAILED"},
            "captainship_drafts_review": {"status": "PENDING"},
        })
        self.assertFalse(ok)
        self.assertIn("FAILED", why)

    def test_without_verify_the_own_leg_still_needs_done(self):
        """A gate that cannot inspect its deliverable does not get relaxed."""
        wr._state = lambda today: {
            "reports": {"captainship_drafts": {"status": "MISSED_NOT_READY"},
                        "captainship_drafts_review": {"status": "PENDING"}},
            "failure_alerts_sent": []}
        wr.dependency_closure = lambda ids: ["captainship_drafts",
                                             "captainship_drafts_review"]
        wr._scheduled_today = lambda today: set()
        ok, why = wr.day_is_clean(["captainship_drafts_review"], SAT,
                                  own_ids=OWN)
        self.assertFalse(ok)
        self.assertIn("DONE", why)


class FailsClosedWithoutState(Base):
    def test_no_day_state_holds(self):
        wr._state = lambda today: None
        ok, why = wr.day_is_clean(["captainship_drafts_review"], SAT,
                                  own_ids=OWN, verify=GOOD)
        self.assertFalse(ok)
        self.assertIn("no hay estado", why)


class OnlyOnWeekends(Base):
    def test_a_weekday_never_auto_releases(self):
        wr._state = lambda today: {"reports": {}, "failure_alerts_sent": []}
        ok, why = wr.auto_release(["captainship_drafts_review"], MON,
                                  own_ids=OWN, verify=GOOD)
        self.assertFalse(ok)
        self.assertIn("monday", why.lower())

    def test_no_auto_flag_wins(self):
        ok, why = wr.auto_release(["captainship_drafts_review"], SAT,
                                  enabled=False, own_ids=OWN, verify=GOOD)
        self.assertFalse(ok)
        self.assertIn("--no-auto", why)


class NamesWhatBlocksTheDay(Base):
    """`blocking_reports` = los MISMOS motivos, pero como lista de ids.

    Es lo que lee el envio parcial (Eve 2026-08-22) para preguntar a que
    destinatarios toca cada falla en vez de frenar el dia entero."""

    def ids(self, reports, *, alerts=(), day=SAT, due=None, chain=None):
        wr._state = lambda today: {"reports": reports,
                                   "failure_alerts_sent": list(alerts)}
        wr.dependency_closure = lambda i: list(chain or reports)
        wr._scheduled_today = lambda today: set(
            due if due is not None else reports)
        return wr.blocking_reports(["captainship_drafts_review"], day,
                                   own_ids=OWN)

    def test_the_real_saturday(self):
        """8/22: owners_metrics_churn INCOMPLETE, todo lo demas DONE."""
        self.assertEqual(self.ids({
            "owners_metrics_churn": {"status": "INCOMPLETE"},
            "captainship_cancel_rate": {"status": "DONE"},
            "captainship_drafts": {"status": "DONE"},
            "captainship_drafts_review": {"status": "DONE"},
        }), ["owners_metrics_churn"])

    def test_a_clean_day_blocks_nothing(self):
        self.assertEqual(self.ids({
            "owners_metrics_churn": {"status": "DONE"},
            "captainship_drafts": {"status": "DONE"},
            "captainship_drafts_review": {"status": "DONE"},
        }), [])

    def test_own_leg_is_not_a_blocker(self):
        """MISSED_NOT_READY en la pierna propia no es falla — lo dice el
        entregable (`verify`), no la contabilidad."""
        self.assertEqual(self.ids({
            "captainship_drafts": {"status": "MISSED_NOT_READY"},
            "captainship_drafts_review": {"status": "PENDING"},
        }), [])

    def test_an_id_that_falls_twice_is_listed_once(self):
        self.assertEqual(self.ids({
            "captainship_cancel_rate": {"status": "FAILED"},
            "captainship_drafts_review": {"status": "DONE"},
        }, alerts=["captainship_cancel_rate"]), ["captainship_cancel_rate"])

    def test_no_day_state_cannot_be_scoped(self):
        wr._state = lambda today: None
        self.assertIsNone(wr.blocking_reports(["captainship_drafts_review"],
                                              SAT, own_ids=OWN))


class AOneOffDayOffBehavesLikeASaturday(Base):
    """Eve 2026-09-03: "manana viernes 9/4 tengo dia libre, solo por ese
    viernes los tres se envian sin gate, misma regla que sabados y domingos".

    So the date opens the SAME door a Saturday does — and nothing else. The
    cleanliness rule is untouched: a failure still holds, and every other
    weekday still needs the checkmark."""

    def test_the_listed_friday_auto_releases_a_clean_day(self):
        self.clean({"captainship_drafts_review": {"status": "DONE"}}, day=FRI_OFF)
        ok, why = wr.auto_release(["captainship_drafts_review"], FRI_OFF,
                                  own_ids=OWN, verify=GOOD)
        self.assertTrue(ok, why)
        self.assertIn("sin revisores", why)

    def test_a_failure_still_holds_on_that_friday(self):
        """The day off relaxes WHO approves, never WHETHER it is sendable."""
        self.clean({"captainship_drafts_review": {"status": "DONE"},
                    "captainship_cancel_rate": {"status": "FAILED"}},
                   day=FRI_OFF)
        ok, why = wr.auto_release(["captainship_drafts_review"], FRI_OFF,
                                  own_ids=OWN, verify=GOOD)
        self.assertFalse(ok)
        self.assertIn("captainship_cancel_rate", why)

    def test_an_incomplete_deliverable_still_holds_on_that_friday(self):
        self.clean({"captainship_drafts_review": {"status": "DONE"}}, day=FRI_OFF)
        ok, why = wr.auto_release(["captainship_drafts_review"], FRI_OFF,
                                  own_ids=OWN, verify=BAD)
        self.assertFalse(ok)
        self.assertIn("borradores", why)

    def test_any_other_friday_still_needs_the_checkmark(self):
        """The knob is a set of EXACT dates, not a weekday rule. The Friday a
        week later is an ordinary working day again."""
        other = FRI_OFF + dt.timedelta(days=7)
        self.assertNotIn(other, wr.NO_REVIEW_DAYS)
        self.clean({"captainship_drafts_review": {"status": "DONE"}}, day=other)
        ok, why = wr.auto_release(["captainship_drafts_review"], other,
                                  own_ids=OWN, verify=GOOD)
        self.assertFalse(ok)
        self.assertIn("friday", why.lower())

    def test_the_three_gates_ask_the_policy_not_the_calendar(self):
        """`is_auto_send_day` is what the gates call; `is_weekend` stays
        literal so the thread text can still tell the two apart."""
        self.assertTrue(wr.is_auto_send_day(FRI_OFF))
        self.assertFalse(wr.is_weekend(FRI_OFF))
        self.assertTrue(wr.is_auto_send_day(SAT))
        self.assertFalse(wr.is_auto_send_day(MON))

    def test_the_thread_does_not_call_a_friday_a_weekend(self):
        self.assertIn("fin de semana", wr.auto_who(SAT))
        self.assertNotIn("fin de semana", wr.auto_who(FRI_OFF))
        self.assertIn(FRI_OFF.isoformat(), wr.auto_who(FRI_OFF))
        self.assertNotIn("fin de semana",
                         wr.held_note("algo fallo", "el correo", FRI_OFF))
        self.assertIn("fin de semana",
                      wr.held_note("algo fallo", "el correo", SAT))

    def test_the_no_auto_flag_still_wins_on_that_friday(self):
        ok, why = wr.auto_release(["captainship_drafts_review"], FRI_OFF,
                                  enabled=False, own_ids=OWN, verify=GOOD)
        self.assertFalse(ok)
        self.assertIn("--no-auto", why)


class TheHeldNoteSaysTheDayOnce(Base):
    """Los tres gates le pasan a `held_note` el `why` de `auto_release`, que ya
    viene con el día adelante. El domingo 2026-09-20 la nota salió diciendo
    «hoy es fin de semana y X se habría enviado solo, pero fin de semana sin
    revisores, pero el reporte no está completo…»."""

    def test_the_reason_from_auto_release_is_not_repeated(self):
        self.clean({"captainship_drafts_review": {"status": "DONE"}}, day=SAT)
        ok, why = wr.auto_release(["captainship_drafts_review"], SAT,
                                  own_ids=OWN, verify=BAD)
        self.assertFalse(ok)
        note = wr.held_note(why, "los reportes de Fiber 1", SAT)
        self.assertEqual(note.count("fin de semana"), 1)
        self.assertIn("borradores", note)

    def test_the_same_on_a_day_off(self):
        self.clean({"captainship_drafts_review": {"status": "DONE"}},
                   day=FRI_OFF)
        ok, why = wr.auto_release(["captainship_drafts_review"], FRI_OFF,
                                  own_ids=OWN, verify=BAD)
        self.assertFalse(ok)
        note = wr.held_note(why, "los reportes de Fiber 1", FRI_OFF)
        self.assertEqual(note.count("no hay revisores"), 1)
        self.assertNotIn("día sin revisores", note)

    def test_a_hand_written_reason_is_left_alone(self):
        note = wr.held_note("la sesión de AppStream se murió", "el correo", SAT)
        self.assertIn("pero la sesión de AppStream se murió", note)


class ASoftStepNeverHoldsTheGate(unittest.TestCase):
    """Wed 2026-10-21: captainship_board_topoff failed on Lucy 3 and Rafael +
    Wayne were held ("could not verify this morning's report chain"). The
    top-off only raises late sales; without it the mail carries the 05:20
    numbers. It leaves no manifest, so the gate could not scope it to anyone
    and froze everyone still unsent. `gate_soft` takes it out of the chain."""

    RAW = {"reports": {
        "captainship_drafts_review": {"after": ["captainship_drafts"]},
        "captainship_drafts": {"after": ["captainship_knocks",
                                         "captainship_board_topoff"]},
        "captainship_board_topoff": {"gate_soft": True,
                                     "after": ["captainship_knocks"]},
        "captainship_knocks": {},
    }}

    def setUp(self):
        from automations.day_orchestrator import registry as reg
        self.reg, self._load = reg, reg.load_config
        reg.load_config = lambda: type("C", (), {"raw": self.RAW})()
        self._state, self._due = wr._state, wr._scheduled_today

    def tearDown(self):
        self.reg.load_config = self._load
        wr._state, wr._scheduled_today = self._state, self._due

    def test_the_soft_step_is_not_in_the_chain(self):
        chain = wr.dependency_closure(["captainship_drafts_review"])
        self.assertNotIn("captainship_board_topoff", chain)
        self.assertIn("captainship_knocks", chain)

    def test_a_failed_topoff_blocks_nobody(self):
        wr._state = lambda today: {"reports": {
            "captainship_drafts_review": {"status": "DONE"},
            "captainship_drafts": {"status": "DONE"},
            "captainship_knocks": {"status": "DONE"},
            "captainship_board_topoff": {"status": "FAILED"},
        }, "failure_alerts_sent": ["captainship_board_topoff"]}
        wr._scheduled_today = lambda today: {"captainship_board_topoff"}
        self.assertEqual(wr.blocking_reports(
            ["captainship_drafts_review"], MON, own_ids=OWN), [])

    def test_asked_by_name_it_still_counts(self):
        """Only the gates are relaxed: a job asking about itself is judged."""
        self.assertIn("captainship_board_topoff",
                      wr.dependency_closure(["captainship_board_topoff"]))

    def test_the_real_config_marks_the_topoff_soft(self):
        self.reg.load_config = self._load
        raw = self._load().raw["reports"]["captainship_board_topoff"]
        self.assertTrue(raw.get("gate_soft"))


class AnOrderOnlyAfterNeverHoldsTheGate(unittest.TestCase):
    """Fri 2026-12-11: Retail JE blank in Tableau left org_sales_board
    INCOMPLETE, and the COUNTRY email was held for it. country_sales_board
    only runs after the Org board (same workbook); it reads its own Tableau.
    `after_order_only` keeps the run order but drops it from the gate chain."""

    RAW = {"reports": {
        "country_sales_board_email": {"depends_on": ["country_sales_board"]},
        "country_sales_board": {"after": ["org_sales_board"],
                                "after_order_only": ["org_sales_board"]},
        "org_sales_board": {"depends_on": ["org_upstream"]},
        "org_upstream": {},
        "captainship_drafts": {"after": ["captainship_knocks"]},
        "captainship_knocks": {},
    }}

    def setUp(self):
        from automations.day_orchestrator import registry as reg
        self.reg, self._load = reg, reg.load_config
        reg.load_config = lambda: type("C", (), {"raw": self.RAW})()

    def tearDown(self):
        self.reg.load_config = self._load

    def test_the_org_board_is_not_in_the_country_chain(self):
        chain = wr.dependency_closure(["country_sales_board_email"])
        self.assertIn("country_sales_board", chain)
        self.assertNotIn("org_sales_board", chain)
        self.assertNotIn("org_upstream", chain)

    def test_a_plain_after_still_counts(self):
        self.assertIn("captainship_knocks",
                      wr.dependency_closure(["captainship_drafts"]))

    def test_the_real_config_marks_it(self):
        self.reg.load_config = self._load
        raw = self._load().raw["reports"]
        self.assertIn("org_sales_board", raw["country_sales_board"]["after"])
        self.assertIn("org_sales_board",
                      raw["country_sales_board"].get("after_order_only") or [])
        self.assertNotIn("org_sales_board", wr.dependency_closure(
            ["country_sales_board_email"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
