"""Destination-tab helpers for the Owners Metrics Report churn fills.

Layout per tab is identical to the existing Captainship tabs (CHURN
TIERS header at rows 1-3 + captain name at row 7 + sections from row 8
on the Fiber variant), so we re-export the shared fill operations from
`new_internet_churn.fill`. Only the sheet ID + tab names change.
"""
from __future__ import annotations

from automations.new_internet_churn import fill as _shared

# "Owners Metrics Report" Google Sheet (converted from xlsx 2026-05-29).
SHEET_ID = "1uFrT0EkkGT0QqlYTxw_uevZD3ObKxaVjWsvZAUDxK6c"

# ----- Fiber tabs (Phase 1) ------------------------------------------
TAB_FIBER_WAYNE = "Churn - Wayne (ATT Fiber)"
TAB_FIBER_STARR = "Churn - Starr Rodenhurst (ATT Fiber)"
TAB_FIBER_ARON  = "Churn - Aron Corral (ATT Fiber)"
TAB_FIBER_CHAN  = "Churn - Chan Park (ATT Fiber)"
TAB_FIBER_TONY  = "Churn - Tony Chavez (ATT Fiber)"
TAB_FIBER_SAHIL = "Churn - Sahil Multani (ATT Fiber)"
# Pat y Jess, 2026-09-03: sus vistas de Tableau ya existen (ver pull.py).
TAB_FIBER_PAT   = "Churn - Pat Thompson (ATT Fiber)"
TAB_FIBER_JESS  = "Churn - Jess Lieberman (ATT Fiber)"


def open_ws_fiber_wayne():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_FIBER_WAYNE)


def open_ws_fiber_starr():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_FIBER_STARR)


def open_ws_fiber_aron():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_FIBER_ARON)


def open_ws_fiber_chan():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_FIBER_CHAN)


def open_ws_fiber_tony():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_FIBER_TONY)


def open_ws_fiber_sahil():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_FIBER_SAHIL)


def open_ws_fiber_pat():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_FIBER_PAT)


def open_ws_fiber_jess():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_FIBER_JESS)


# ----- Fiber WIRELESS tabs (2026-07-28) ------------------------------
# Same captains, same workbook, second set of tabs. Structurally identical to
# the New Internet fiber tabs except (a) the section headers read
# 'WIRELESS CHURN … DAYS' and (b) there is no CHURN TIERS reference block at
# the top, so the first section starts at row 2 instead of row 8 —
# find_sections handles both (it matches on 'CHURN' + 'DAY', never on a row
# number) and insert_two_cols_at_b auto-detects the preserved top rows.
TAB_WL_WAYNE = "Wireless Churn - Wayne (ATT Fiber)"
TAB_WL_STARR = "Wireless Churn - Starr Rodenhurst (ATT Fiber)"
TAB_WL_CHAN  = "Wireless Churn - Chan Park (ATT Fiber)"
TAB_WL_TONY  = "Wireless Churn - Tony Chavez (ATT Fiber)"
TAB_WL_SAHIL = "Wireless Churn - Sahil Multani (ATT Fiber)"
# Pat y Jess (2026-09-02). Va SOLO el wireless: los cinco comparten un unico
# pull org-wide que se corta por Captain's Bonus Teams, asi que sumar una
# capitania es una linea. El de NEW INTERNET no — ese lee una vista custom de
# Tableau POR CAPITAN (FIBER_<X>_URL) y esas dos vistas todavia no existen.
TAB_WL_PAT   = "Wireless Churn - Pat Thompson (ATT Fiber)"
TAB_WL_JESS  = "Wireless Churn - Jess Lieberman (ATT Fiber)"


def open_ws_wl_wayne():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_WL_WAYNE)


def open_ws_wl_starr():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_WL_STARR)


def open_ws_wl_chan():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_WL_CHAN)


def open_ws_wl_tony():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_WL_TONY)


def open_ws_wl_sahil():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_WL_SAHIL)


def open_ws_wl_pat():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_WL_PAT)


def open_ws_wl_jess():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_WL_JESS)


# ----- B2B tabs (Phase 2) --------------------------------------------
TAB_B2B_CARLOS = "Churn - Carlos Hidalgo (B2B)"
TAB_B2B_EVELIZ = "Churn - Eveliz Wright (B2B)"
TAB_B2B_LUIS   = "Churn - Luis Salazar (B2B)"   # renamed to match the others 2026-05-30
# Atef's captainship split off Carlos' on 2026-08-18 (Atef + Sabrina Alicea +
# Dhey Patel). The tab was created as a copy of Carlos' and then cut down to
# those three. It filled off the ALL-TEAMS view sliced to that roster until
# 2026-09-03, when he finally got his own Tableau view (B2B_ATEF_URL) and
# started reading it like the other three captainships.
TAB_B2B_ATEF   = "Churn - Atef Choudhury (B2B)"
# Luke Baldwin's captainship, 2026-10-01 (Carlos asked). Copy of Atef's tab cut
# down to Luke's own row; the rest of his owners are inserted by the daily run
# from the board block (pull.make_b2b_board_roster_parser).
TAB_B2B_LUKE   = "Churn - Luke Baldwin (B2B)"
TAB_B2B_BLAKE  = "Churn - Blake Welle (B2B)"
TAB_B2B_JAMIS  = "Churn - Jamis Garay (B2B)"


def open_ws_b2b_carlos():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_B2B_CARLOS)


def open_ws_b2b_eveliz():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_B2B_EVELIZ)


def open_ws_b2b_luis():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_B2B_LUIS)


def open_ws_b2b_atef():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_B2B_ATEF)


def open_ws_b2b_luke():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_B2B_LUKE)


def open_ws_b2b_blake():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_B2B_BLAKE)


def open_ws_b2b_jamis():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_B2B_JAMIS)


# ----- NDS tabs (Phase 3) --------------------------------------------
TAB_NDS_KHALIL = "Churn - Khalil Mansour (NDS)"
TAB_NDS_COLTEN = "Churn - Colten Wright (NDS)"
TAB_NDS_JAIRO  = "Churn - Jairo Ruiz (NDS)"
# Atef's captainship moved to NDS 2026-10-19 (Eve). Copy of Khalil's tab cut
# down to Atef's own row; the rest of his board block is inserted by the daily
# run as Tableau moves them (pull.make_nds_board_roster_parser). His B2B tab
# stays as it was.
TAB_NDS_ATEF   = "Churn - Atef Choudhury (NDS)"
# Dana Iverson, 2026-12-08 (Rafael/Eve): new NDS captainship. Tab made from
# Atef's NDS one (same four sections), owners land via insert_missing_reps.
TAB_NDS_DANA   = "Churn - Dana Iverson (NDS)"


def open_ws_nds_khalil():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_NDS_KHALIL)


def open_ws_nds_colten():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_NDS_COLTEN)


def open_ws_nds_jairo():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_NDS_JAIRO)


def open_ws_nds_dana():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_NDS_DANA)


def open_ws_nds_atef():
    return _shared.open_by_key(SHEET_ID).worksheet(TAB_NDS_ATEF)


# Re-export shared fill operations under their canonical names so the
# runner can call them by the same names used elsewhere.
find_sections                = _shared.find_sections
# Added with the duplicate-row guard; getattr so this module still imports
# against a checkout that predates it.
warn_duplicate_rep_rows      = getattr(_shared, "warn_duplicate_rep_rows", None)
# Same getattr guard as above — added with the nameless-row (ghost) guard.
warn_nameless_data_rows      = getattr(_shared, "warn_nameless_data_rows", None)
detect_nameless_data_rows    = getattr(_shared, "detect_nameless_data_rows", None)
insert_missing_reps          = _shared.insert_missing_reps
insert_two_cols_at_b         = _shared.insert_two_cols_at_b
today_already_filled         = _shared.today_already_filled
_merge_section_headers       = _shared._merge_section_headers
write_today                  = _shared.write_today
detect_went_dark             = _shared.detect_went_dark
# Added with the reversed-alias guard; getattr so this module still imports
# against a checkout that predates it.
reconcile_parsed_to_roster   = getattr(_shared, "reconcile_parsed_to_roster", None)
recent_active                = _shared.recent_active
sort_sections_via_sortrange  = _shared.sort_sections_via_sortrange
unhide_all_rep_rows          = _shared.unhide_all_rep_rows
apply_pct_direct_colors      = _shared.apply_pct_direct_colors
apply_units_white_override   = _shared.apply_units_white_override
hide_blanks_today            = _shared.hide_blanks_today
clear_empty_cell_backgrounds = _shared.clear_empty_cell_backgrounds
apply_rep_row_borders        = _shared.apply_rep_row_borders
hide_after_5_zero_pulls      = _shared.hide_after_5_zero_pulls
apply_filters                = _shared.apply_filters
_date_label                  = _shared._date_label
