"""Whose Line Up gets the zip penetration columns.

Raf 2026-11-20 (Loom "Station tab on our sales board, zip code penetration
additions"): once a day, copy Tableau's Fiber Lead Performance by-zip numbers
into the zip table on his Line Up tab, then do the same on every fiber owner's
tab "so they can easily look at it and know what to hit".

PREVIEW FIRST: only Raf is on the list until Eve says "looks good, roll out".
Add an owner = one line here, with the Tableau spelling of their name.
"""
from __future__ import annotations

from typing import Dict, List
from urllib.parse import quote

_BASE_VIEW_URL = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                  "ATTTRACKER2_1-D2D/FiberLeadPerformance?:iid=1")

# Raf 2026-11-23 (Slack, Eve asked "Office level, right?"): "SCI level".
# The view defaults to 'Penetration Type = Office Level'; this repo's Int WoW
# report keeps that default -- ONLY this Line Up pull switches to SCI Level.
PENETRATION_TYPE_FIELD = "Penetration Type"
PENETRATION_TYPE = "SCI Level"
VIEW_URL = "%s&%s=%s" % (_BASE_VIEW_URL, quote(PENETRATION_TYPE_FIELD),
                         quote(PENETRATION_TYPE))
# Only the Zip Code Tracker's 'Office Level' row reads this one (2nd download).
OFFICE_VIEW_URL = "%s&%s=%s" % (_BASE_VIEW_URL, quote(PENETRATION_TYPE_FIELD),
                                quote("Office Level"))

# owner (Tableau 'Account_Owner_Name__c' spelling) -> spreadsheet id.
# The tab is found by name ('Line Up WE <m>.<d>'), the columns by header label.
# ROLL OUT (Eve 2026-11-23: "los dueños que hagan fiber que sean de nuestra org").
# Who: the 'ATT Fiber Team' section of the Alphalete ORG Sales Board. Their
# Line Ups have no zip table, so Lucy adds her own block to the right of
# everything (block.py). Names = Tableau spelling. 'tab' = the Line Up;
# 'tab_regex' = weekly Line Ups, the LEFTMOST visible match wins (newest);
# 'create_tab' = owner has no Line Up -> Lucy copies the 'Line Up ' tab of our
#   molde (Fiber All In One - Template) into their All-in-One, so every owner
#   has the same Line Up format (Eve 2026-11-23). Kash/Aya/Rashad = their
#   ALL-IN-ONE books (office_expenses_fixer/books.json), not their sales boards.
# Omar Mohamad (ORG Fiber Team) has no rows in the by-zip crosstab -> not here.
# 'new_owner' = a brand-new office with no fiber rows in Tableau YET: missing
#   from the crosstab is a skip, not a failure (it failed the run 3 days in a
#   row for Hasan, 11/30-12/02). It fills by itself the day it shows up.
BLOCKS: List[Dict] = [
    {"owner": "Haytham Nagi", "sheet": "1le2wVPAeYsclQyP212IY9K92a9BAfoUWGd7n1DgIj8Y",
     "tab": "Territory Line Up"},
    {"owner": "Haytham Nagi", "sheet": "1_WgfQzrq3k76OJ8Xf90xjYdsy8L7CjpRsDQzPjCFpdk",
     "tab": "Line Up "},                               # Sales Board - Haytham Nagi (Raf 11/30)
    {"owner": "Hasan Salame", "sheet": "1RAP45UzEUeU51qJIT4a3GyBzrylQ0gFfbSDs0WUMfjA",
     "tab": "Line Up ", "new_owner": True},            # Sales Board - Hasan Salame (Raf 11/30)
    {"owner": "Cyrus Wade", "sheet": "1v7UeU6PyIuSbPe89jMgKf0eKLREw3meFSQrDdZQvpJY",
     "tab": "Line Up "},                               # Sales Board - Cyrus Wade (new template, 12/2)
    {"owner": "Joseph Logan", "sheet": "1QQIXPu0ywOe1o0quKZpti7rtVYTCzM4NUs5K9ZtMnVw",
     "tab": "Line Up "},                               # Sales Board - Joseph Logan (Eve 12/11)
    {"owner": "Kash Rai", "sheet": "1deXnrN1uHmiSD_P31qjCuS60-kKRlZ7vv7-SOlvyYk8",
     "tab": "Territory Line Up"},                      # All In One - Kash
    {"owner": "Aya Al-Khafaji", "sheet": "1t8dCKc5NX6zkBPzRFzD5hWFL3d8ll27XoMgY2PoRALE",
     "tab": "Line Up ", "create_tab": True},           # All In One - Aya (had none)
    {"owner": "Hammad Haque", "sheet": "1HywODqAFpXP_Vn2uRAenie8nnvRPx90yBB6-KqJqq7U",
     "tab": "Line Up "},
    {"owner": "Salik Mallick", "sheet": "1HywODqAFpXP_Vn2uRAenie8nnvRPx90yBB6-KqJqq7U",
     "tab": "Line Up "},
    {"owner": "Rashad Reed", "sheet": "1uaR15Qf_Q1SzA6hStnczkMba2NQmkbvR4VvR-g_3zpw",
     "tab": "Line Up "},                               # All In One - Rashad Reed
    # Raf (Slack 11/29): Stations + Line Up copied onto Rashad's SALES BOARD
    # book too, zip block on its Stations tab (and kept fresh on the Line Up copy).
    {"owner": "Rashad Reed", "sheet": "1MitP5ZgVlCQhH5tzjZ0ltfaqSW_l9zholzTz0AUSUl0",
     "tab": "Stations"},                               # Rashad Reed - Sales Boards
    {"owner": "Rashad Reed", "sheet": "1MitP5ZgVlCQhH5tzjZ0ltfaqSW_l9zholzTz0AUSUl0",
     "tab": "Line Up "},
    {"owner": "Jacob Dover", "sheet": "10ISMTZxmg4fp96tehPGmAIm_VheFhDa_D4yc0Ojnbcs",
     "tab": "Line Up "},
    {"owner": "Cody Cannon", "sheet": "1Emdb7DfQ40Xd262gVDZwAB1LAIi1rPicsr7nYmCnNRk",
     "tab": "Line Up"},
]

# The molde every owner's All-in-One comes from; its 'Line Up ' tab is what a
# missing Line Up gets copied from (create_tab).
TEMPLATE_SHEET = "1D7WTd-rAJuxcorIPHqQFNoH7lDD33ZJqPosxNtg1TLo"   # Fiber All In One - Template
TEMPLATE_LINEUP_TAB = "Line Up "

OWNERS: List[Dict[str, str]] = [
    {"owner": "Rafael Hidalgo",
     "sheet": "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc"},  # Alphalete SALES BOARD 2025
]

# Raf Loom 2026-11-28: daily history of his zips on the tab he built
# (tracker.py). Same book as his Line Up; doors come from that Line Up.
TRACKERS: List[Dict[str, str]] = [
    {"owner": "Rafael Hidalgo",
     "sheet": "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc",
     "tab": "Zip Code Tracker"},
]
