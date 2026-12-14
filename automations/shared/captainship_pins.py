"""Reps Tableau still files under a captain they do NOT belong to.

Tableau's `Captain's Bonus Teams` filter is the only roster every captainship
report has. When SmartCircle re-files a rep — or never files them in the first
place — that filter keeps handing us a name that has no business in the
captain's numbers, EVERY DAY:

  * the metrics pulls (cancel rate, activation rate, ABP, 6+ days, churn) read
    the team block and write one row per owner, appending a row for anyone the
    tab doesn't carry yet — so a deleted row grows straight back tomorrow;
  * `new_owners/captain_gate` sees a Tableau team member with no Org Sales
    Board row and offers them to Evelyn for a ✅, every morning, until someone
    absent-mindedly ticks it.

Deleting the rows is therefore only half the job. This list is the other half:
the name is dropped from the pull BEFORE anything is written or proposed, so it
stays gone until Tableau is corrected.

Keyed BY CAPTAIN, because the same name is legitimate elsewhere — a rep pinned
out of Raf's team may be perfectly real on their own.

WHAT THIS LIST IS NOT. It is not the two-week-zero rule
(`captain_gate.EXCLUDE`), which takes a rep who DID belong off a campaign's
boxes after two closed weeks at 0 and leaves their history in place. This list
says the person was never on that team at all, so their numbers must not reach
the report in the first place.

WHAT IT CANNOT FIX. The "Captainship Avg" / "Grand Total" row on every one of
those tabs is Tableau's OWN per-team total, not a mean of the owner rows (an
activation rate is not the average of its owners' rates — see
captainship_activation_rate.pull.parse). A pinned rep is still inside that
total until SmartCircle drops him from the filter. We do not recompute it,
because recomputing a rate over the wrong denominator would be a worse number
than a slightly stale one. The per-owner rows — everything the reader actually
reads names off — are clean.

Remove a name here the day Tableau is corrected: a name that no longer comes
back under that captain is harmless, just dead weight.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, Optional

# captain -> reps Tableau files under them who are NOT on that captainship.
#
# 2026-08-20 (Eve): Steve McElwee is not in Rafael's captainship, whatever
# Tableau says. SmartCircle has not taken him out of the Raf's Team filter, so
# every daily pull would keep calling him. His rows came off the Org Sales
# Board's two Raf captainship blocks + both delta boxes and off the six tabs of
# Rafael's own metrics workbook the same day.
#
# 2026-08-21 (Eve): Milan Godbolt comes off Colten's captainship. Tableau's
# NDS Captain Teams filter still files him under "Colten's Team", so the daily
# roster scan would offer him back to Evelyn every morning and the churn pull
# would re-insert his row. His three rows (leaderboard, daily block and the
# COLTEN CAPTAINSHIP delta box) came off the Org Sales Board the same day, and
# his address left the "Colten's Captainship" distro. He stays an NDS ICD
# everywhere else — this pin is scoped to Colten, which is the whole point of
# the key.
#
# 2026-08-24 (Eve): Lizette Ruiz comes off Eveliz Wright's captainship — only
# the captainship. She stays a B2B ICD of the org everywhere else (office
# 22109, her rows in the board's own 'B2B' section and the 'Alphalete Org
# Owners' distro are untouched), which is exactly what keying the pin by
# captain buys. BOTH spellings are pinned because this name is split across
# sources: the board and the Focus Report tab say "Lizette Ruiz", AppStream and
# Tableau say "Lizette Ruiz-Conejo" (the churn tab fills under the Tableau
# spelling, and drop_reps runs AFTER the alias rename in owners_metrics_churn).
#
# 2026-08-27 (Eve): Marcos Barbosa comes off Colten's captainship as well —
# same day he came out from under Colten's org in the bulletins (his 'Lucy Org
# Tree' podium row and his 'Org Tree' node). His three board rows (leaderboard,
# daily block, COLTEN CAPTAINSHIP delta box) went the same day and his address
# left the "Colten's Captainship" distro. Like Milan, Tableau's NDS Captain
# Teams filter still files him under "Colten's Team", so without this pin the
# daily roster scan offers him back to Evelyn every morning.
#
# 2026-08-31 (Eve): Fernando Munoz comes off Colten's captainship — the third
# of the same shape (Milan, Marcos, him). Tableau's NDS Captain Teams filter
# still files him under "Colten's Team", so without this pin the churn pull
# re-appends his rows and the roster scan offers him back to Evelyn every
# morning. His board rows and his address on "Colten's Captainship" went the
# same day. He stays an NDS ICD everywhere else (office 22604, SD Premier
# Consulting) — the pin is scoped to Colten on purpose.
# 2026-09-07 (Eve): Angel Arias y Mary Maya salen de la capitania de JESS,
# Jesus Hawthorne de la de PAT — "de todos lados donde aparezcan". Los tres
# entraron el 2026-09-02 con el armado de los dos bloques nuevos y cerraron sus
# dos semanas en 0 (0 / 0 en las cuatro cajas de delta del Org Sales Board), asi
# que ninguna columna historica se mueve al sacarlos. Sus filas salieron ese dia
# del board (18: leaderboard + diaria + caja de delta, en NEW INTERNET y en
# ALL UNITS) y de las 7 tabs de metricas de los dos capitanes (29).
#
# Van aca y no solo en `captain_gate.EXCLUDE` porque las dos listas frenan cosas
# distintas y hacen falta las dos: el gate deja de OFRECERLOS a Evelyn, y este
# pin los saca del PULL — sin el, cancel rate / activation rate / ABP / 6+ days
# / churn les vuelven a escribir la fila manana, que es exactamente lo que Eve
# pidio que no pasara. Es el mismo caso de Milan Godbolt y Marcos Barbosa bajo
# Colten: la persona SI estuvo en el equipo, y Tableau (`Captain's Bonus Teams
# v2`) la sigue filando ahi despues de la baja.
#
# Jesus Hawthorne ya estaba fuera de TODAS las listas de distribucion desde el
# 2026-08-24 y del Country Sales Board desde el 2026-09-01; Mary Maya tambien
# salio del Country board ese dia. Esto cierra la mitad de capitania que quedaba
# abierta en los dos casos.
#
# 2026-09-18: Jeremiah Minor, fuera de la capitania de SAHIL desde el
# 2026-08-21 (regla de dos semanas en 0; ya estaba en captain_gate.EXCLUDE y
# fuera del board). Las vistas de churn lo siguieron trayendo hasta el 9/17 y
# el 9/18 lo soltaron — las dos tabs de churn de Sahil (NI y Wireless) lo
# marcaban "went dark" y frenaban el reporte. Con el pin, si Tableau lo vuelve
# a filar bajo Sahil no se re-escribe su fila, y su fila vieja deja de contar
# como ausencia (ver drop_expected_absent).
#
# 2026-10-06: mismo caso, tres en la capitania de PAT. Roberto Luconi (fuera
# desde 2026-09-08, regla de dos semanas; ultima venta 8/19) y William
# Sassenberg (fuera de la de Starr desde 2026-08-25; ultima venta 8/09) — Order
# Log ALLREPS 8/02-10/01, sin ventas despues. Romeo Hise: 0 ventas en 60 dias,
# desactivado de Slack el 2026-10-01 (Terminated Reps de Raf). Las vistas NI de
# Pat los soltaron el 10/6 y la tab los marcaba "went dark".
#
# 2026-10-07 (Colten, por mail): Kyle Campas sale de la capitania de Colten —
# misma forma que Milan / Marcos / Fernando. Tableau lo sigue filando bajo
# "Colten's Team", asi que sin el pin el pull de churn le rearma las filas y el
# gate lo vuelve a ofrecer. Sigue siendo ICD NDS del org (oficina 23230, Palm
# City Management, tab 'Kyle Campas - NDS') — el pin es solo de Colten.
#
# 2026-11-05 (Starr, respondiendo su Captainship Report 11/4: "remove Juan and
# add Miguel"): Juan Botero Berrio sale de la capitania de Starr — misma forma
# que Kyle Campas. Tableau lo sigue filando bajo "Starr's Team" hasta que
# SmartCircle lo mueva; sin el pin las tabs de metricas le rearman la fila y el
# gate lo vuelve a ofrecer. Sus 6 filas de Starr en el Org Sales Board salieron
# el mismo dia. Sigue siendo ICD ATT fiber (oficina 23703) — pin solo de Starr.
# Las dos grafias: board/Focus "Juan Botero Berrio", AppStream/Tableau con guion.
NOT_ON_TEAM: Dict[str, tuple] = {
    "Starr": ("Juan Botero Berrio", "Juan Botero-Berrio"),
    "Raf": ("Steve McElwee",),
    "Sahil": ("Jeremiah Minor",),
    "Pat": ("Jesus Hawthorne", "Roberto Luconi", "William Sassenberg",
            "Romeo Hise",
            "Alex Touati"),     # 2026-11-30: vuelve a Tony (ADOPTED["Tony"])
    # 2026-11-30 (Tony, por mail): "Jay Turnage is out doing Spectrum now".
    # Sale de la capitania fiber de Tony; sigue siendo ICD (oficina 21959).
    "Tony": ("Jay Turnage",),
    "Jess": ("Angel Arias", "Mary Maya"),
    "Colten": ("Milan Godbolt", "Marcos Barbosa", "Fernando Munoz",
               "Fernando Muñoz", "Kyle Campas"),
    "Eveliz": ("Lizette Ruiz", "Lizette Ruiz-Conejo"),
    # 2026-10-01 (Eve): Cruz Venegas paso a la capitania de Luke Baldwin. La
    # vista de churn de Luis (B2BLuis_Churn) lo sigue trayendo mientras
    # SmartCircle no lo mueva; sin el pin su fila vuelve a la tab de Luis.
    "Luis": ("Cruz Venegas",),
    # 2026-11-24 (Blake, por mail): Alex Roberts sale de su capitania. Sin el
    # pin, si Tableau lo sigue filando en "Blake's Team", el gate lo reofrece.
    # 2026-12-14 (Eve): Jamis Garay y Ben Krownbell pasan a la capitania nueva
    # de Jamis; Tableau los sigue filando en "Blake's Team".
    "Blake": ("Alex Roberts", "Jamis Garay", "Ben Krownbell"),
    # 2026-11-25 (Jairo, por mail): Isaac Amissah sale de su capitania.
    "Jairo": ("Isaac Amissah",),
    # 2026-12-09 (Eve): Kyle Campas cerro su oficina (23230) — sale de la
    # capitania de Dana. Tableau lo sigue filando en "Dana's Team".
    "Dana": ("Kyle Campas",),
    # 2026-12-10 (Sahil por mail "sam park was added to my captainship"; Eve:
    # "si, sacalo" de Chan): Sam Park (oficina 21805) pasa de Chan a Sahil.
    # Si Tableau lo sigue filando en "Chan's Team", sus numeros no van a Chan.
    "Chan": ("Sam Park",),
}


def _k(s) -> str:
    return " ".join(str(s or "").lower().split())


_TEAM_SUFFIX = re.compile(r"['’]?s?\s+team$", re.I)


def captain_key(captain_or_team: str) -> str:
    """Normalize either spelling to one key.

    The reports say "Raf's Team" (the Tableau filter value), the gate says
    "Raf" (the captain). Both have to hit the same entry, so the `'s Team`
    suffix is stripped and the rest lower-cased.
    """
    return _k(_TEAM_SUFFIX.sub("", str(captain_or_team or "").strip()))


def names_for(captain_or_team: str) -> tuple:
    """The pinned names under one captain (empty tuple when there are none)."""
    key = captain_key(captain_or_team)
    for capt, names in NOT_ON_TEAM.items():
        if captain_key(capt) == key:
            return tuple(names)
    return ()


def is_pinned(captain_or_team: str, name: str) -> bool:
    """Is this rep pinned OUT of this captainship, whatever Tableau says?"""
    return _k(name) in {_k(n) for n in names_for(captain_or_team)}


def drop_reps(reps: dict, captain_or_team: str, logfn=None,
              where: str = "") -> dict:
    """Return `reps` without the names pinned out of this captainship.

    `reps` is the {owner name: …} map every metrics pull returns. Matching is
    case/space-insensitive, so the Tableau spelling of the day ('Steve Mcelwee'
    vs 'Steve McElwee') can't slip past.

    Says so in the log when it drops someone: a row that silently stops
    appearing is exactly the kind of change this codebase wants named.
    """
    pinned = {_k(n) for n in names_for(captain_or_team)}
    if not pinned or not reps:
        return reps
    kept = {n: v for n, v in reps.items() if _k(n) not in pinned}
    dropped = [n for n in reps if _k(n) in pinned]
    if dropped and logfn:
        logfn(f"  – pinned out of {captain_or_team}: {', '.join(dropped)} "
              f"— not on this captainship{' (' + where + ')' if where else ''} "
              f"(shared/captainship_pins.NOT_ON_TEAM)")
    return kept


def drop_names(names: Iterable[str], captain_or_team: str,
               logfn=None) -> list:
    """Same, for a plain list of names (the ✅ gate's shape)."""
    pinned = {_k(n) for n in names_for(captain_or_team)}
    out, dropped = [], []
    for n in names or []:
        (dropped if _k(n) in pinned else out).append(n)
    if dropped and logfn:
        logfn(f"  – pinned out of {captain_or_team}: {', '.join(dropped)}")
    return out


# ---------------------------------------------------------------------------
# Reps who legitimately DO NOT APPEAR in one source, though they are really on
# the captainship.
# ---------------------------------------------------------------------------
#
# NOT the same thing as NOT_ON_TEAM above, and the difference matters:
#
#   NOT_ON_TEAM   the person is not on that captainship at all → their numbers
#                 must never reach the report. Applied to the PULL, so every
#                 tab of that captain loses them.
#   NOT_IN_SOURCE the person IS on the captainship and fills normally on their
#                 other tabs — they simply sell nothing that this particular
#                 source measures, so their rows on THIS tab are correctly
#                 blank. Applied only to the WENT-DARK check, so the blanks
#                 stay and the run stops calling them a failure.
#
# Keyed by the report SLUG, not by captain: the whole point is that one of a
# captain's tabs is expected to be blank while their others are not, so the
# fiber-wireless '-wl' suffix must NOT be stripped here.
#
# Why it exists: `detect_went_dark` flags a rep who has recent history on the
# tab but is absent from today's pull. That heuristic is right for a rep
# dropped from a Tableau filter or renamed past their alias, and wrong for a
# rep who genuinely stopped having anything to report. Left alone, the wrong
# case re-fires every morning for as long as the rep's last numbers sit in the
# tab's ~6-day recent window, holding the report INCOMPLETE and — since
# 2026-08-22 — holding that captain's draft back from the send.
#
# 2026-08-23 (Eve): Kobe Cireus and Melik El Jaiez, off Tony Chavez's NEW
# INTERNET churn tab only. Confirmed 2026-08-22 against the ORG-WIDE fiber
# churn view (ATTTRACKER2_1-D2D/CHURN, worksheet 'ICD Churn', all teams,
# pull.FIBER_ALLTEAM_URL): 90 reps, neither of them present under any
# spelling — so it is not a rename (an alias would fix that) and not Tony's
# saved-view filter (they are on nobody's). Both still fill normally on
# 'Wireless Churn - Tony Chavez (ATT Fiber)' under his team: they sell
# wireless only. The blank New Internet rows match the source and are correct.
# Take them out the day either one sells fiber.
NOT_IN_SOURCE: Dict[str, tuple] = {
    "tony": ("Kobe Cireus", "Melik El Jaiez"),
    # 2026-09-24 (Eve): Dhey Patel ("Dhyey" in Tableau) vanished from Atef's
    # B2B churn view AND the org-wide backfill in all five periods, the day
    # after ~100 units. Probably unlinked from the team, not confirmed yet.
    # Eve: leave his rows blank, delete nothing until someone confirms. This
    # only silences the went-dark check — if Tableau brings him back he fills
    # normally. Take it out once his status is confirmed.
    "atef": ("Dhey Patel", "Dhyey Patel"),
    # GARY WHITAKER II WAS REMOVED 2026-09-04 — the evidence he was pinned on
    # was false. Eve pinned him 2026-09-03 because he was "absent from Carlos's
    # B2B churn view AND from the org-wide B2B pull that the went-dark backfill
    # falls back on, so he is in this source under no captain at all".
    #
    # That org-wide pull was reading a DEAD custom view. `allteam_guid_probe`
    # loaded it as Raf on 2026-09-04: the GUID pull.py used returned ONE owner
    # out of 93, with Tableau's own "re-create the custom view" banner on it.
    # Everyone was absent from it. Megan then opened the live ALLTEAMWireless
    # and found GARY WHITAKER II [masters of our reality solutions, inc.] right
    # there in the Owner & Office list. The view was repointed in 38aec0a.
    #
    # So "absent from the fallback" proved nothing that day, and this pin was
    # silencing a real bug rather than describing a real absence. Removing it
    # lets the went-dark check speak for him again — and now that the backfill
    # reads the live view, it can actually rescue him.
    #
    # THE LESSON, because this pin looked perfectly reasonable when it was made:
    # a NOT_IN_SOURCE entry rests entirely on the org-wide fallback being
    # healthy. Before adding one, confirm the fallback itself returns a sane
    # owner count — a fallback that returns ~1 owner makes EVERY rep look
    # expected-absent. `lucy rerun allteam_guid_probe` answers it in two
    # minutes. [[reference-b2b-churn-wireless-only]]
}


def absent_ok(slug: str) -> tuple:
    """Reps whose absence from THIS report's source is expected (not a fault)."""
    key = _k(slug)
    for s, names in NOT_IN_SOURCE.items():
        if _k(s) == key:
            return tuple(names)
    return ()


def drop_expected_absent(went_dark: dict, slug: str, logfn=None) -> dict:
    """Strip the expected-absent reps out of a {period: [name, ...]} went-dark
    map. A period left with nobody in it is dropped, so a map that empties out
    returns {} — i.e. the run reads CLEAN rather than INCOMPLETE.

    Says so in the log: a suppressed finding nobody can see is how a real
    outage later gets mistaken for this one.
    """
    # A rep pinned OUT of this captainship (NOT_ON_TEAM) is removed from the
    # pull by drop_reps, so his leftover row can never fill — his absence is
    # expected too, not a Tableau fault. The '-wl' suffix is stripped for this
    # half only: NOT_ON_TEAM is keyed by captain and covers both his tabs.
    expected = ({_k(n) for n in absent_ok(slug)}
                | {_k(n) for n in names_for(str(slug or "").split("-")[0])})
    if not expected or not went_dark:
        return went_dark
    out, hushed = {}, []
    for period, names in went_dark.items():
        keep = [n for n in names if _k(n) not in expected]
        hushed.extend(n for n in names if _k(n) in expected)
        if keep:
            out[period] = keep
    if hushed and logfn:
        logfn(f"  – expected absence, not went-dark: "
              f"{', '.join(sorted(set(hushed)))} — pinned out of this captainship "
              f"or sell nothing this source measures "
              f"(shared/captainship_pins.NOT_ON_TEAM / NOT_IN_SOURCE)")
    return out


# --------------------------------------------------------------------------
# THE MIRROR CASE: a rep Tableau files under captain A whose numbers have to
# be READ ON captain B's report, because the move already happened in real
# life and SmartCircle has not re-filed the `Captain's Bonus Teams` value yet.
#
# NOT_ON_TEAM above solves "Tableau gives us someone who isn't ours". This
# solves "the person is ours and Tableau still hands them to someone else" —
# without it the ICD simply has no metrics anywhere on their real captain's
# report, and there is nothing on the tab to notice that.
#
# 2026-09-01 (Eve): Jay ("Ja") Mosley joined CHAN's captainship. Tableau's
# `Captain's Bonus Teams v2` still files him under "Pat's Team", and Pat's is a
# COUNTRY captainship with no Org Sales Board block and no daily draft
# ([[project_pat-thompson-captainship-not-on-org-board]]), so nothing loses him
# by routing: Eve, "empezá a tomar sus métricas desde la capitanía de Pat hasta
# que lo transfieran a Chan". Delete the entry the day SmartCircle moves him.
#
# 2026-10-09: SmartCircle took him OFF Pat's Team, but not onto Chan's: the
# Metrics view now files him under "Unassigned" (13.6% 0-30, same number as
# 10/8). Every one of his Chan rows went blank that morning on Cancel AND
# Activation. Source re-pointed to "Unassigned"; the rest still holds.
#
# 2026-10-23 (Eve): his office 23882 CLOSED — entry removed. Off the board
# (captain_gate.EXCLUDE["Chan"]) and in captainship_cancel_rate INACTIVE_ICDS.
#
# WHAT THIS CANNOT FIX — the same limit NOT_ON_TEAM has, in reverse: the
# "Captainship Avg" / office-total row on each tab is Tableau's OWN per-team
# roll-up, so it still EXCLUDES an adopted rep (and still includes him in his
# old captain's). The per-owner rows — the ones the reader names people off —
# are right. We do not recompute a rate over a denominator we don't have.
#
# Only the pulls that slice an ORG-WIDE crosstab in Python can honour this
# (cancel rate, activation rate, ABP / 6+ days, fiber WIRELESS churn). The
# per-captain NEW INTERNET churn views filter server-side, so an adopted rep
# reaches those tabs through the existing went-dark backfill instead
# (owners_metrics_churn.run._backfill_moved_owners) — which needs the row to
# already exist on the tab.
#
# 2026-09-10 (Eve): Alex Touati — el espejo exacto del caso Mosley, en la otra
# direccion. Tableau lo tenia en "Pat's Team" el 2026-09-01
# (`output/opt_captains_pat.csv`, 17 ICDs) y lo re-filo a "Tony's Team" el
# 2026-09-02/03 — eso es lo que lo hizo aparecer en los bloques de Tony del Org
# Sales Board ese dia. El 2026-09-03 Eve resolvio por ANTIGUEDAD que QUEDA CON
# PAT ([[project_alex-touati-pat-to-tony]]): sus filas salieron de los bloques
# de Tony y quedo pineado en captain_gate.EXCLUDE["Tony"], y sigue en
# RECIPIENTS["pat"] recibiendo el correo diario de Pat.
#
# Esa decision nunca habia bajado a los reportes de metricas, que leen Tableau
# directo: hasta hoy sus cinco filas se llenaban en las pestanas de TONY —
# cancel rate, activation rate, ABP/6+ dias, churn New Internet y churn
# wireless — y en las de Pat no existia. Eve, 2026-09-10: "move la info de
# touati de tony a pat (...) y que a partir de ahora lo sumes en los reportes
# de metricas de pat".
#
# El historico ya se movio a mano (`output/touati_move_tony_to_pat_2026-09-10.py`,
# 182 celdas, backup en `output/touati-move-backup-2026-09-10.json`); esta
# entrada es la que lo mantiene del lado de Pat en cada corrida diaria.
# Borrarla el dia que SmartCircle lo pase a "Pat's Team".
# 2026-11-30: REVERTIDO. Tony pregunto por mail por Alex; Eve: es de Tony.
# Ahora ADOPTED["Tony"] lo trae de cualquier equipo y NOT_ON_TEAM["Pat"] lo
# saca de Pat.
#
# 2026-11-05 (Starr, respondiendo su Captainship Report 11/4: "add Miguel"):
# Miguel Zaragoza (oficina 24145, Nobilis; ex rep de Starr) entra a la
# capitania de Starr. Ya vende como dueno (WE 11/1: 29 NI, 47 apps) pero
# Tableau no lo tiene en "Starr's Team" — y no se sabia en que equipo lo tiene
# (desde Windows no se abre Tableau). Por eso la fuente es ANY_TEAM: sus filas
# se toman donde sea que Tableau lo file (otro equipo, "Unassigned"...). Eve:
# "lo podemos buscar de forma individual hasta que lo integren en ese filtro".
# Borrar la entrada el dia que Chris Williford lo pase a "Starr's Team" (igual
# es inofensiva: desde ahi route_team no cambia nada). Las dos grafias porque
# como rep figuraba "Miguel Zaragoza Carranza".
#
# ANY_TEAM = take the rep from whatever team Tableau files them under.
ANY_TEAM = "*"

# team the report is BUILDING -> {rep: the team Tableau currently files them under}
ADOPTED: Dict[str, Dict[str, str]] = {
    # 2026-11-30 (Tony/Eve): Alex Touati vuelve a TONY. ANY_TEAM porque no se
    # sabe si SmartCircle ya lo paso a "Pat's Team"; desde cualquiera, a Tony.
    "Tony": {"Alex Touati": ANY_TEAM},
    "Starr": {"Miguel Zaragoza": ANY_TEAM,
              "Miguel Zaragoza Carranza": ANY_TEAM},
    # 2026-12-10 (Sahil por mail; Eve: "agregalo en sahil y empeza a
    # completarlo aunque tableau todavia no lo haya movido"): Sam Park
    # (21805) pasa de Chan a Sahil. Sus filas de las 6 pestanas de metricas
    # se movieron con historia ese dia
    # (output/move_sam_park_chan_to_sahil_metrics_2026-12-10.py). ANY_TEAM:
    # cuando SmartCircle lo pase a "Sahil's Team" esto ya no cambia nada.
    "Sahil": {"Sam Park": ANY_TEAM},
}


def adopted_from(captain_or_team: str, name: str) -> Optional[str]:
    """The team Tableau files `name` under, if this captain has adopted them."""
    key = captain_key(captain_or_team)
    for capt, reps in ADOPTED.items():
        if captain_key(capt) != key:
            continue
        for rep, src in reps.items():
            if _k(rep) == _k(name):
                return src
    return None


def route_team(team: str, owner: str) -> str:
    """The team `owner`'s row should be FILED under, given Tableau says `team`.

    Call it wherever a pull reads the `Captain's Bonus Teams` cell, right after
    the owner name — it is a no-op for every row that is not adopted, and the
    team's own 'Total' row never moves (it is keyed by owner name, and no
    Total row carries a rep's name).
    """
    for capt, reps in ADOPTED.items():
        for rep, src in reps.items():
            if _k(rep) == _k(owner) and (
                    src == ANY_TEAM or captain_key(src) == captain_key(team)):
                return f"{capt}'s Team"
    return team
