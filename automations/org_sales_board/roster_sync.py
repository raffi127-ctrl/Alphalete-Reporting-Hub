"""RETIRED — the VA-board self-heal. Kept only as the record of who was pinned out.

WHAT THIS DID. `auto_insert_missing` gave a copy-tab row to every rep on the VA's
real board who had none, and `missing_va_reps` was the read-only gate that
flagged the same difference so a missing rep could never be a silent undercount
(Blue Mendoza / Starr, 2026-07-15: a captainship reading 83/104 instead of
89/117, the whole gap one rep with no row).

WHY IT IS GONE. It learned the shape of a rep's rows by cloning them from the
VA's board, and the VA's board stopped being maintained (Eve, 2026-08-10) and is
now out of circulation entirely (Eve, 2026-08-19). A self-heal reading a frozen
tab does not heal anything — it re-creates rows from a roster nobody updates and
reports differences that will never be resolved. `new_owners/cap_insert.py`
replaced it, building the same rows from the COPY TAB ITSELF, and every caller
moved across; these functions had none left by the time they were deleted.

WHAT GUARDS A DELETION NOW. Not this file. A rep removed from the board is still
on their captain's Tableau team, so the daily captainship reports propose them
through `new_owners/captain_gate.py` — and `captain_gate.EXCLUDE`, keyed BY
CAPTAIN, is the list that stops it. Put new pins there.

EXCLUDE below is inert. It is left in place because `roster_remove` and
`zero_streak` read it as the written record of who was taken off the board and
why — not because it prevents anything.
[[project_two-week-zero-rule]] [[project_org-board-roster-selfheal-resurrects-deletions]]
"""
from __future__ import annotations



# THE RECORD of who was taken off the copy board on purpose, and why. Inert
# since the self-heal above was retired — nothing here blocks an insert any
# more; `new_owners/captain_gate.EXCLUDE` does that job, keyed by captain.
# `roster_remove` and `zero_streak` still read this list to mark a name as
# already-decided so it isn't re-proposed for removal every week.
#
# Ethan McKendree (2026-08-10) is the case that created it: Eve removed him from
# Carlos' captainship, the next run read him off the VA roster, saw no copy row,
# and put him straight back — every run, forever.
#
# The 2026-08-19 batch is the first application of the TWO-WEEK ZERO RULE (Eve):
# two consecutive closed weeks at a literal 0 and the rep comes off that
# campaign's boxes. Every name below was at 0 in EVERY campaign it appeared in,
# which is the only reason a board-wide list can hold them. A rep who goes cold
# on ONE campaign while selling another belongs in captain_gate.EXCLUDE under
# that captain alone — never here.
EXCLUDE = (
    "Ethan McKendree",      # Eve, 2026-08-10 — Carlos' captainship
    # 2026-08-31 (Eveliz, confirmado por Eve): ya no es parte de la org. Las
    # dos escrituras porque las fuentes se parten: el board dice "Lizette
    # Ruiz", AppStream/Tableau "Lizette Ruiz-Conejo".
    "Lizette Ruiz",
    "Lizette Ruiz-Conejo",
    # --- two-week zero rule, 2026-08-19 ---
    "Ronald Dawson",        # Retail NL + Retail Internet
    "Cinthya Reyes",        # Retail JE
    "David Martinez",       # Retail JE
    "Selena Powers",        # ATT NDS Team + Colten's captainship
    "Kevin Driggs",         # B2B + Carlos' captainship + Raf Special Team
    "Benjamin Burden",      # BOX — 34 weeks at 0
    "Edgar Muniz II",       # Raf's captainship (both boxes) + Trang's Org
    "Ryan Kabbes",          # Carlos' captainship
    "Mason Davis",          # Wayne's captainship (both boxes)
    "Jason Strid",          # Starr's captainship (both boxes)
    "Melik El Jaiez",       # Tony's captainship (both boxes)
    "Aden Berhane",         # Tony's captainship (both boxes)
    "Jimmy Bonilla",        # Khalil's captainship
    "Ayleen Gonzalez",      # Khalil's captainship
    "Javeon Lara",          # Colten's captainship
    # --- two-week zero rule, 2026-08-25 ---
    "William Sassenberg",   # Starr's captainship (both boxes)
    # --- two-week zero rule, 2026-09-08. Sólo estos dos: quedaron con CERO
    # filas en el board. Ana Griffin salió flaggeada la misma mañana y NO entra
    # — vende Retail NL (27 en WE 08.23, 2 en WE 08.30) bajo el mismo banner que
    # el cuadro frío, y Eve zanjó que en ese caso no sale de ninguno: "tiene que
    # estar en ambos retail aunque venda uno solo". Ver el comentario de
    # `--owner` en roster_remove.py.
    "Gary Whitaker II",     # Carlos' captainship — B2B - All Units
    "Roberto Luconi",       # Pat's captainship (both fiber boxes)
    # --- two-week zero rule, 2026-09-15. Ana Griffin SÍ sale esta vez: cero en
    # WE 09.13 y WE 09.06 en los DOS cuadros retail de su banner (Internet y NL),
    # así que la regla del banner del 2026-09-08 ya no la retiene.
    "Ana Griffin",          # ALPHALETE ORG — Retail Internet + Retail NL
    "Max Powell",           # Luis' captainship — B2B - All Units
    # --- two-week zero rule, 2026-09-29 (Eve). Oficina 23576 cerrada el 9/9;
    # cero en WE 09.27 y WE 09.20, ult. venta WE 09.13.
    "Kimberly Rodriguez",   # Chan's captainship — Fiber New Internet + All Units
    # --- two-week zero rule, 2026-10-06 (Eve). Cero en WE 10.04 y WE 09.27.
    "Brandon Stallkamp",    # ALPHALETE ORG — Retail JE
    # --- oficina cerrada, 2026-10-23 (Eve). Oficina 23882; cero en WE 10.18 y
    # WE 10.11, ult. venta WE 10.04.
    "Ja Mosley",            # Chan's captainship — Fiber New Internet + All Units
    # --- oficina cerrada, 2026-10-29 (Raf). Oficina 23082 (Sky Nova); Marcellus
    # Butler toma su gente.
    "Brian Tran",           # Sahil's captainship
    # --- oficina cerrada, 2026-12-09 (Eve). Oficina 22041 (Kaizen Solutions).
    "Andre Burton",         # Sahil's captainship
    # --- two-week zero rule, 2026-11-03 (Eve). Cero en WE 11.01 y WE 10.25.
    "Eric Martinez",        # Chan's captainship — Fiber New Internet + All Units
    "Roberto Rodriguez",    # Luis' captainship — B2B - All Units
    # --- two-week zero rule, 2026-11-10 (Eve). Country Sales Board; cero en
    # WE 11.08, 11.01 y 10.25, ult. venta WE 10.18.
    "Ece Buyukozer",        # Country board — ALPHALETE ORG / Fiber - All Units
    # --- two-week zero rule, 2026-12-07 (Maud pidió, Eve OK) ---
    "Salik Mallick",        # ATT Fiber Team + Raf's captainship (both boxes)
    "Alex Nicholas",        # Retail JE
    "Mark Anthony Ergino",  # Pat's captainship (both boxes)
    # --- two-week zero rule, 2026-12-08 (Eve OK). Cero WE 11.29 + 12.06, ult. venta WE 11.22.
    "Steven Rogers",        # Pat's captainship (both boxes)
    "Steven Sykes",         # Wayne's captainship (both boxes)
    # --- two-week zero rule, 2026-12-16 (Eve). Cero en WE 12.13 y WE 12.06,
    # ult. venta WE 11.29.
    "Derrick Marble",       # Blake's captainship — B2B - All Units
    "Francisco Castillo",   # Pat's captainship — Fiber New Internet + All Units
    # --- two-week zero rule, 2026-12-22 (Eve). Cero en WE 12.20 y WE 12.13,
    # ult. venta WE 12.06.
    "Adrian Sarabia",       # Luke's captainship — B2B - All Units
    "Lj Brown",             # Colten's captainship — ATT NDS - All Units
    # --- two-week zero rule, 2026-12-29 (Eve). Cero en WE 12.27 y WE 12.20.
    "JC Pascual",           # Starr's captainship — Fiber New Internet + All Units
    "JC Gerard Pascual",    # same person, Tableau spelling
    "Nigel Gilbert",        # Pat's captainship — Fiber New Internet + All Units
)

