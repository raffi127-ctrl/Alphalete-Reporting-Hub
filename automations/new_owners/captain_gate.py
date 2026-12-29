"""The ✅ between "Tableau shows a new rep" and "the board has a new row".

Eve, 2026-08-10: the campaign side adds itself (the bank row IS the decision),
but a captainship rep must be approved first — the VA board that used to be the
authority on who belongs to which captainship is no longer maintained, so the
only remaining judgement is a human's.

    detect   a captainship report pulls its captain's team from Tableau and
             finds a rep with no row -> `propose()` posts ONE gate line per rep
             in the year's captainship thread, tagging Evelyn
    approve  she reacts ✅ on that line
    apply    the next Org Sales Board captainship run calls `resolve()`, which
             reads the reactions and inserts the rep into every table of that
             captainship (`cap_insert`). A clean add says NOTHING in the thread
             — the ✅ is the confirmation (Eve, 2026-08-13) and the log tab
             records who approved it and where the rep landed. It speaks only
             when the add FAILS, so silence always means "done"

Nothing is added without a checkmark, and nothing is proposed twice: the log tab
carries one line per rep with its gate ts, so a pending rep is neither re-posted
by the next report that sees them nor re-inserted by the next run. Nothing is
proposed that is already THERE either — a rep somebody added to the boxes by
hand has no log line, so the board itself is checked before asking.

The approvers, the emoji set and the mention helper are IMPORTED from the Org
Board's own review gate rather than re-listed here — one place decides who can
approve in this channel, and a change there can't leave this gate behind.
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional

from automations.new_owners import bank, cap_insert, notify
from automations.shared import captainship_pins as _pins
from automations.new_owners.captain_watch import already_on_board, captain_name
from automations.org_sales_board.review_gate import (
    APPROVE_EMOJI,
    APPROVERS,
    _mentions,
)

PENDING = "awaiting ✅"

# Reps Tableau still files under a captain they have LEFT. The captain filter is
# this gate's only source of truth, so until someone re-files them in Tableau it
# offers the same person to Evelyn every day, and one absent-minded ✅ puts them
# straight back into a captainship they are not in any more.
#
# Keyed by captain, because the SAME name is legitimate elsewhere: Atef belongs
# in ATEF's boxes, just not in Carlos'.
#
# 2026-08-18 (Eve): Atef Choudhury took Sabrina Alicea and Dhey Patel out of
# Carlos' captainship into his own, and Joe Eckhart came off it. Tableau has no
# Atef captain filter yet, so all three still read as Carlos' team. Drop these
# entries once Tableau is corrected — a name here that no longer shows under
# that captain is harmless, just dead weight.
#
# THIS IS THE ONLY LIVE GUARD. The VA-board self-heal that used to share the job
# (org_sales_board.roster_sync) has had no callers since cap_insert replaced it —
# its EXCLUDE list is now just a record of past decisions and stops nothing.
#
# The 2026-08-19 block is the two-week zero rule (Eve): a rep at a literal 0 for
# two closed weeks comes off that campaign's boxes. They are still on their
# captain's Tableau team, so every daily captainship report sees a name with no
# board row and proposes them here — which is exactly the shape this list
# guards. Without the entry the removal would be offered back to Evelyn every
# morning until someone ticked it.
#
# Keyed by captain, and that scoping is the point: the rule is PER CAMPAIGN.
# Kevin Driggs and Selena Powers are pinned out of the captainship they went
# cold in, not out of the board — if either turns up selling another campaign,
# that campaign's half must still be able to add them.
EXCLUDE: Dict[str, tuple] = {
    "Carlos": ("Atef Choudhury", "Sabrina Alicea",
               "Joe Eckhart", "Joseph Eckhart",
               # two-week zero rule, 2026-08-19
               "Ryan Kabbes", "Kevin Driggs",
               "Gary Whitaker II"),             # 2026-09-08
    # 2026-12-07 (Eve, pedido de Maud), two-week zero rule: Salik Mallick
    # cerro WE 11.15/11.22/11.29 en 0 en las dos cajas fiber de Raf y en ATT
    # Fiber Team (ultima venta WE 11.08); no vende en ningun otro cuadro.
    "Raf":    ("Edgar Muniz II",             # 2026-08-19
               "Salik Mallick"),             # 2026-12-07
    "Wayne":  ("Mason Davis",                # 2026-08-19
               "Steven Sykes"),              # 2026-12-08 zero rule
    "Starr":  ("Jason Strid",                # 2026-08-19
               "William Sassenberg",         # 2026-08-25
               # 2026-11-05 (Starr): not a rule-of-two removal — Starr asked
               # for him off her captainship. Also pinned in captainship_pins.
               "Juan Botero Berrio", "Juan Botero-Berrio",
               # 2026-12-29 (Eve), zero rule; office 22976 closed 12/18.
               # Board spelling and Tableau spelling.
               "JC Pascual", "JC Gerard Pascual"),
    # 2026-08-21 (Eve): Jeremiah Minor. Held out of the 2026-08-19 batch because
    # WE 07.26 / 07.19 were BLANK, which read as "new owner, no history" — but
    # the blanks were only "no board row yet": his 30-60 cancel window already
    # carried 25.00% on the tabs' first day (7/28), i.e. New Internet sales from
    # ~June. Zero for WE 08.02 / 08.09 / 08.16, and on 2026-08-20 he dropped out
    # of the Metrics view entirely (confirmed live 8/21: Sahil's Team returns
    # only Andre Burton Jr., Brian Tran, Marcellus Butler, Sahil Multani).
    # 2026-10-29 (Raf): Brian Tran, oficina 23082 (Sky Nova) cerrada —
    # "He shut down! Marcellus moved to Cleveland and is taking over."
    # 2026-12-09 (Eve): Andre Burton, oficina 22041 (Kaizen Solutions) cerrada — Eve 2026-12-09: "andre burton cerro, apagalo for good".
    "Sahil":  ("Jeremiah Minor",             # 2026-08-21
               "Brian Tran",                 # 2026-10-29
               "Andre Burton"),              # 2026-12-09
    # Alex Touati, 2026-09-03: he showed up in BOTH Tony's blocks and Pat's,
    # so the live week counted him twice. Eve settled it by seniority — the
    # pre-roll snapshot of 2026-09-01 has no row for him under Tony, Pat's
    # block carries his ten weeks, and Tableau's `Captain's Bonus Teams v2`
    # has him on Pat's Team — so Tony's rows were the recent thing and came
    # off. He is NOT pinned out of Pat's, which is where he belongs.
    # 2026-09-15 (Eve): "kobe de tonys" — Kobe Cireus sale de la capitania de
    # Tony (las dos cajas fiber + las dos delta). Revierte la decision del
    # 2026-08-25 de dejarlo por vender solo wireless.
    # 2026-11-30 (Tony, por mail): "Is Alex Touati not part of the captainship
    # anymore? Also Jay Turnage is out doing Spectrum now." Eve: Alex ES de
    # Tony y Jay ya no. Se da vuelta la decision del 2026-09-03 (Alex vuelve a
    # Tony, sale de Pat) y Jay sale de las cajas fiber de Tony.
    "Tony":   ("Melik El Jaiez", "Aden Berhane",         # 2026-08-19
               "Kobe Cireus",                            # 2026-09-15
               "Jay Turnage"),                           # 2026-11-30
    "Khalil": ("Jimmy Bonilla", "Ayleen Gonzalez"),      # 2026-08-19
    # 2026-12-22 (Eve), two-week zero rule: Lj Brown, ATT NDS - All Units en 0
    # WE 12.20 y WE 12.13, ult. venta WE 12.06.
    "Colten": ("Javeon Lara", "Selena Powers",           # 2026-08-19
               "Lj Brown"),                              # 2026-12-22
    # 2026-12-22 (Eve), two-week zero rule: Adrian Sarabia, B2B - All Units en 0
    # WE 12.20 y WE 12.13, ult. venta WE 12.06.
    "Luke":   ("Adrian Sarabia",),                       # 2026-12-22
    # 2026-09-07 (Eve): "de los captainship reports hay que eliminar Angel
    # Arias y Mary Maya (Jess) / Jesus Hawthorne (Pat), de todos lados donde
    # aparezcan". Las dos capitanias se armaron el 2026-09-02 y los tres
    # entraron con el bloque; los tres cerraron sus dos semanas en 0 (0/0 en
    # las cuatro cajas de delta), asi que ninguna columna historica se mueve.
    # Sin esta entrada el gate se los vuelve a ofrecer a Evelyn cada manana,
    # porque `Captain's Bonus Teams v2` los sigue filando bajo esos equipos.
    # 2026-09-08 (Eve), two-week zero rule: Roberto Luconi cerro WE 09.06 y
    # WE 08.30 en 0 en las DOS cajas fiber de Pat (ultima venta WE 08.23) y no
    # vende en ningun otro cuadro del board.
    "Pat":    ("Jesus Hawthorne",                        # 2026-09-07
               "Roberto Luconi",                         # 2026-09-08
               "Alex Touati",                            # 2026-11-30 -> Tony
               "Mark Anthony Ergino",                    # 2026-12-07 zero rule
               "Steven Rogers",                          # 2026-12-08 zero rule
               "Francisco Castillo",                     # 2026-12-16 zero rule
               "Nigel Gilbert"),                         # 2026-12-29 zero rule
    "Jess":   ("Angel Arias", "Mary Maya"),              # 2026-09-07
    # 2026-09-15 (Eve), two-week zero rule: Max Powell cerro WE 09.13 y WE 09.06
    # en 0 en B2B - All Units de Luis (ultima venta WE 08.30) y no tiene filas
    # en ningun otro cuadro del board.
    # 2026-10-01 (Eve): Cruz Venegas pasa a la capitania nueva de LUKE BALDWIN.
    # Sale de las cajas de Luis; su historia en las columnas cerradas se queda.
    # 2026-11-03 (Eve), two-week zero rule: Roberto Rodriguez, B2B - All Units,
    # cero en WE 11.01 y WE 10.25, ult. venta WE 10.11.
    "Luis":   ("Max Powell",                             # 2026-09-15
               "Cruz Venegas",                           # 2026-10-01
               "Roberto Rodriguez"),                     # 2026-11-03
    # 2026-09-29 (Eve), two-week zero rule: oficina 23576 cerrada el 9/9,
    # cero en WE 09.27 y WE 09.20 en las dos cajas Fiber de Chan.
    # 2026-10-23 (Eve): Ja Mosley, oficina 23882 cerrada. Cero en WE 10.11,
    # WE 10.18 y la semana en curso; ese mismo dia se fue el Office Access.
    # 2026-11-03 (Eve), two-week zero rule: Eric Martinez, oficina 20721 shut
    # down 9/14; cero desde WE 10.04 en las dos cajas Fiber, ult. venta WE 09.27.
    "Chan":   ("Kimberly Rodriguez",                     # 2026-09-29
               "Ja Mosley",                              # 2026-10-23
               "Eric Martinez",                          # 2026-11-03
               # 2026-12-10 (Sahil por mail, Eve "si, sacalo"): Sam Park
               # (21805) se pasa de Chan a Sahil. Mientras Tableau lo filé
               # bajo Chan, sin esto el gate lo reofrece a Chan.
               "Sam Park"),                              # 2026-12-10
    # 2026-10-20 (Eve): Dhey Patel sale de la capitania de Atef. En Tableau ya
    # no esta bajo Atef: en B2B Captain's Teams (SFDC) figura en Blake's Team y
    # en NDS no hay "Atef's Team" ni aparece el. Las dos grafias: el board dice
    # "Dhey", Tableau "Dhyey".
    "Atef":   ("Dhey Patel", "Dhyey Patel"),             # 2026-10-20
    # 2026-11-24 (Blake, por mail): "Can Alex Roberts be removed from my
    # captainship and from these emails?" Sigue siendo ICD (oficina 17274).
    # 2026-12-14 (Eve): Jamis Garay y Ben Krownbell pasan a la capitania de Jamis.
    "Blake":  ("Alex Roberts",                           # 2026-11-24
               "Jamis Garay", "Ben Krownbell",           # 2026-12-14
               # 2026-12-16 (Eve), two-week zero rule: B2B - All Units en 0
               # WE 12.13 y WE 12.06, ult. venta WE 11.29.
               "Derrick Marble"),                        # 2026-12-16
    # 2026-11-25 (Jairo, por mail): "can we remove Isaac Amish". Oficina
    # AppStream 21190 ya en `skip` (Raf 11/23: "assume shutting down").
    "Jairo":  ("Isaac Amissah",),                        # 2026-11-25
    # 2026-12-09 (Eve): Kyle Campas cerro su oficina (23230).
    "Dana":   ("Kyle Campas",),                          # 2026-12-09
}


def _excluded(captain: str, name: str) -> bool:
    """Is this rep pinned OUT of this captainship, whatever Tableau says?

    TWO lists answer that, and they mean different things:
      * EXCLUDE below — a rep who DID belong and came off these boxes (the
        two-week zero rule, a move to another captain). Their history stays.
      * shared/captainship_pins.NOT_ON_TEAM — a rep who was never on this team
        at all. That one also drops them from the metrics PULLS, so the same
        pin covers the ✅ gate and the daily reports rather than being repeated
        in each of them.
    """
    def _k(s):
        return " ".join(str(s or "").lower().split())
    if _pins.is_pinned(captain, name):
        return True
    for capt, names in EXCLUDE.items():
        if _k(capt) == _k(captain):
            return _k(name) in {_k(n) for n in names}
    return False
ADDED = "added ✅"
# Logged instead of a gate line for a rep who is already IN this captainship's
# boxes. Deliberately NOT the PENDING prefix, so `resolve()` ignores it, and it
# still counts for `already_logged`, so no other report asks tomorrow.
ON_BOARD = "already on the board — not asked"


def _client():
    from automations.shared import slack_metrics_post as smp
    return smp._client()


def _gate_text(name: str, captain: str, source: str) -> str:
    return (f":new: *{name}* — new in the *{captain}* captainship "
            f"(Tableau, via {source}).\n"
            f"✅ and I add them to {captain}'s boxes on the Org Sales Board — "
            f"leaderboard, daily and the delta table. Nothing happens without "
            f"the checkmark.\n{_mentions()}")


def pending_rows(entries: List[dict]) -> List[dict]:
    return [e for e in entries
            if e["kind"].strip().lower() == bank.KIND_CAPTAINSHIP.lower()
            and e["action"].startswith(PENDING)]


def propose(names: List[str], *, captain: str, source: str,
            today: Optional[dt.date] = None, ss=None, dry_run: bool = False,
            logfn=print) -> List[dict]:
    """Ask for a ✅ on each rep that is new to this captainship.

    Returns the reps actually proposed. A rep already in the log — pending OR
    added — is skipped, which is what keeps five reports from asking five times
    about the same person."""
    today = today or dt.date.today()
    names = [n for n in dict.fromkeys((n or "").strip() for n in names) if n]
    if not names:
        return []
    capt = captain_name(captain)
    try:
        from automations.recruiting_report.fill import open_by_key
        from automations.org_sales_board.run import SHEET_ID
        ss = ss if ss is not None else open_by_key(SHEET_ID)
        lws = bank.open_log(ss, logfn=logfn)
        seen = bank.log_entries(lws)
    except Exception as e:  # noqa: BLE001 — never break the calling report
        logfn(f"  ⚠ captainship gate skipped ({type(e).__name__}: "
              f"{str(e)[:80]})")
        return []

    fresh = [n for n in names
             if not bank.already_logged(seen, bank.KIND_CAPTAINSHIP, n, capt)]
    # Filtered HERE, not in the callers: this is the one door every report goes
    # through, so a new report can't reintroduce a rep Eve already ruled out.
    pinned = [n for n in fresh if _excluded(capt, n)]
    for n in pinned:
        logfn(f"  – {n} ({capt}): pinned out of this captainship — not proposing "
              f"(captain_gate.EXCLUDE)")
    fresh = [n for n in fresh if n not in pinned]
    if not fresh:
        return []

    # The log is not the only record of who is in a captainship: the board is.
    # Eve, 2026-09-01 — Jeff Starr and Vincent Smith had been put in Carlos'
    # boxes BY HAND, so no log line existed and the bonus report's roster
    # reconcile read them as new and asked for a ✅ that could only ever resolve
    # to "already had a row". Asking is the whole currency of this channel, so a
    # rep who already has a row is logged (silently) instead of asked about.
    # Alias-aware: the board's 'Jeff Starr' is Tableau's 'Jeffrey Starr'.
    have = already_on_board(capt, fresh, ss=ss)
    if have:
        logfn(f"  – {', '.join(sorted(have))} ({capt}): already in this "
              f"captainship's boxes on the board — logged, not proposed")
        bank.append_log(
            lws, [[today.strftime("%m/%d/%Y"), bank.KIND_CAPTAINSHIP, n, capt,
                   ON_BOARD, f"seen by {source}"] for n in fresh if n in have],
            dry_run=dry_run, logfn=logfn)
        fresh = [n for n in fresh if n not in have]
    if not fresh:
        return []

    out: List[dict] = []
    ts_parent = None
    for n in fresh:
        text = _gate_text(n, capt, source)
        if dry_run:
            logfn(f"── DRY-RUN, would ask for a ✅ on {n} ({capt}) ──")
            logfn(text)
            out.append({"name": n, "captain": capt, "ts": None})
            continue
        try:
            ts_parent = ts_parent or notify.ensure_thread(
                lws, bank.KIND_CAPTAINSHIP, today.year, logfn=logfn)
            r = _client().chat_postMessage(
                channel=notify.CHANNEL, thread_ts=ts_parent, text=text,
                unfurl_links=False)
        except Exception as e:  # noqa: BLE001
            logfn(f"  ⚠ couldn't post the gate for {n} ({type(e).__name__}: "
                  f"{str(e)[:80]})")
            continue
        bank.append_log(lws, [[today.strftime("%m/%d/%Y"),
                               bank.KIND_CAPTAINSHIP, n, capt,
                               f"{PENDING} (via {source})", r["ts"]]],
                        logfn=logfn)
        logfn(f"  🕓 {n} ({capt}): waiting for a ✅ from Evelyn")
        out.append({"name": n, "captain": capt, "ts": r["ts"]})
    return out


def _approver_of(msg: dict):
    for rx in msg.get("reactions", []) or []:
        if rx.get("name") not in APPROVE_EMOJI:
            continue
        for uid in rx.get("users", []) or []:
            if uid in APPROVERS:
                return APPROVERS[uid]
    return None


def resolve(ws, *, today: Optional[dt.date] = None, dry_run: bool = False,
            logfn=print) -> dict:
    """Apply every approved-but-not-yet-added rep. Returns {'added', 'waiting'}.

    Reads the reactions off the year's thread in ONE call, so a long pending
    list costs the same as a short one. A rep whose gate line can't be found any
    more is left pending and named in the log rather than silently dropped."""
    today = today or dt.date.today()
    out = {"added": [], "waiting": 0, "unresolved": []}
    ss = ws.spreadsheet
    lws = bank.open_log(ss, logfn=logfn)
    entries = bank.log_entries(lws)
    waiting = pending_rows(entries)
    if not waiting:
        return out
    anchor = bank.thread_anchor(lws, notify.thread_key(bank.KIND_CAPTAINSHIP,
                                                       today.year))
    if not (anchor and anchor.get("ts")):
        logfn(f"  ⚠ {len(waiting)} rep(s) waiting for a ✅ but this year's "
              f"thread anchor is missing — can't read the reactions.")
        return out
    try:
        replies = _client().conversations_replies(
            channel=anchor.get("channel") or notify.CHANNEL,
            ts=anchor["ts"], limit=1000).get("messages", [])
    except Exception as e:  # noqa: BLE001 — advisory, never break the fill
        logfn(f"  ⚠ couldn't read the captainship thread "
              f"({type(e).__name__}: {str(e)[:80]}) — {len(waiting)} rep(s) "
              f"stay pending.")
        return out
    by_ts = {m.get("ts"): m for m in replies}

    for e in waiting:
        msg = by_ts.get(e["notes"].strip())
        if msg is None:
            out["unresolved"].append(f"{e['name']} ({e['scope']})")
            continue
        who = _approver_of(msg)
        if not who:
            out["waiting"] += 1
            continue
        logfn(f"  ✅ {e['name']} ({e['scope']}) approved by {who} — adding to "
              f"the board")
        try:
            res = cap_insert.add_rep(ws, e["scope"], e["name"],
                                     dry_run=dry_run, logfn=logfn)
        except Exception as ex:  # noqa: BLE001 — one rep must not stop the rest
            logfn(f"  ⚠ couldn't add {e['name']} to {e['scope']} "
                  f"({type(ex).__name__}: {str(ex)[:100]}) — still pending, "
                  f"the next run retries.")
            # THE ONLY thing this gate posts back: the ✅ was read and the add
            # did NOT happen (Eve, 2026-08-13 — "que solo avise si algo falla").
            # Without it a failed apply is invisible to whoever ticked: silence
            # is what a SUCCESS looks like now, so a failure has to speak.
            # In the thread, under the rep's own gate line, so it can't be read
            # as being about somebody else.
            if not dry_run:
                try:
                    _client().chat_postMessage(
                        channel=anchor.get("channel") or notify.CHANNEL,
                        thread_ts=anchor["ts"],
                        text=(f":warning: *{e['name']}* — el ✅ está leído pero "
                              f"NO pude agregarla/o a la captainship *{e['scope']}* "
                              f"en el Org Sales Board ({type(ex).__name__}: "
                              f"{str(ex)[:120]}). Queda pendiente y la próxima "
                              f"corrida reintenta sola — si vuelve a aparecer "
                              f"este aviso, hay que mirarlo."),
                        unfurl_links=False)
                except Exception:  # noqa: BLE001 — the run log already has it
                    logfn("  ⚠ (no pude postear el aviso de la falla en Slack)")
            continue
        placed = ", ".join(f"{k} row {v}" for k, v in
                           sorted(res.get("rows", {}).items()))
        note = placed or (f"already had a row ({res['already']})"
                          if res.get("already") else "")
        # NO reply on success. Eve, 2026-08-13: "no necesito ese mensaje cada
        # vez que le doy a checkmark, ya asumo que lo hace cuando reacciono con
        # ese emoji" — the ✅ is the confirmation. Silence means it landed; the
        # log tab keeps the record (who approved, which rows, when). Only the
        # FAILURE path above posts, which is what makes the silence readable.
        if not dry_run:
            # The UTC time after the date is what lets the captainship email
            # tell a draft built BEFORE this add from one built after it
            # (joins_today / review_gate.newcomer_check, Eve 2026-12-01).
            _at = dt.datetime.now(dt.timezone.utc).strftime("%H:%M")
            bank.update_log(lws, e["row"],
                            action=(f"{ADDED} {who} {today.strftime('%m/%d/%Y')}"
                                    f" {_at} UTC"),
                            notes=f"{e['notes']} · {note}"[:480], logfn=logfn)
        out["added"].append({"name": e["name"], "captain": e["scope"],
                             "approved_by": who, "rows": res.get("rows", {})})
    if out["unresolved"]:
        logfn(f"  ⚠ {len(out['unresolved'])} pending rep(s) whose gate message "
              f"couldn't be found in this year's thread: "
              f"{', '.join(out['unresolved'])}")
    if out["waiting"]:
        logfn(f"  🕓 {out['waiting']} rep(s) still waiting for a ✅")
    return out


# --------------------------------------------------------------------------
# who joined a captainship TODAY — read by the captainship email
# --------------------------------------------------------------------------
# Eve, 2026-12-01: "cuando alguien se suma a una capitania, ese mail se tiene
# que rearmar con esa persona, sino no se envia sin ella ese dia". That morning
# Vincent Dodson's gate went up at 07:42 CT (13:42 UTC) and Rafael's report
# went out at 08:06 CT without him — the draft was built at ~06:45 and the rows
# only land at the next 5am board fill. The email side
# (captainship_drafts.review_gate.newcomer_check + run.py's send guard) reads
# this to hold the report while the ✅ is missing and rebuild it once the rows
# are in.
import re as _re

_ADDED_AT = _re.compile(r"(\d{2}/\d{2}/\d{4})(?:\s+(\d{1,2}):(\d{2})\s*UTC)?")


def joins_today(captain: str, today: Optional[dt.date] = None, *,
                entries: Optional[List[dict]] = None,
                logfn=print) -> Dict[str, list]:
    """{'pending': [name, ...], 'added': [(name, utc datetime | None), ...]}
    for `captain` (a slug, 'Raf', a board title — anything captain_name reads).

    pending = gate line posted TODAY, still no ✅ applied. Only today's: a line
    nobody ticked for three days must not hold the report forever.
    added   = rows put on the board TODAY. The time is None on rows logged
    before the time stamp existed."""
    today = today or dt.date.today()
    if entries is None:
        entries = bank.log_entries(bank.open_log(
            bank.open_by_key(bank.SHEET_ID), logfn=logfn))
    want = captain_name(captain)
    stamp = today.strftime("%m/%d/%Y")
    out: Dict[str, list] = {"pending": [], "added": []}
    for e in entries:
        if e["kind"].strip().lower() != bank.KIND_CAPTAINSHIP.lower():
            continue
        if captain_name(e["scope"]) != want:
            continue
        act = e["action"]
        if act.startswith(PENDING):
            if e["date"].strip() == stamp:
                out["pending"].append(e["name"])
        elif act.startswith(ADDED):
            m = _ADDED_AT.search(act[len(ADDED):])
            if not m or m.group(1) != stamp:
                continue
            at = None
            if m.group(2):
                at = dt.datetime.strptime(
                    f"{m.group(1)} {int(m.group(2)):02d}:{m.group(3)}",
                    "%m/%d/%Y %H:%M").replace(tzinfo=dt.timezone.utc)
            out["added"].append((e["name"], at))
    return out
