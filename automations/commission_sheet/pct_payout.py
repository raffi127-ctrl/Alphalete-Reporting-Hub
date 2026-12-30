"""Raf's %-commission workbook (Raf Loom 2026-11-23; Maud owns the build).

Raf pays his local-office reps a % of the revenue they bring in. From the ORG
DD Detail crosstab this builds an .xlsx with:

  Edited    the columns Raf keeps, sorted by rep. Rule notes (Sunday internet,
            carried-over new-start sales) go in Description Detail. cl.Category WEARABLES /
            TABLET copied into the empty cl.Product cell.
  Reps Name & Commission Payout
            A Rep | B % (yellow, editable) | C Revenue | D Total Payout |
            E Level / Note (+ lost-leadership reason) | F Lost Leadership
            Pay checkbox, Level 1-3 only (ticked = 35%) |
            G Sunday Owner's Pay | H Commission | I Guarantee |
            J Base Pay | K Bonus | L Gas Bonus.   D = MAX(H, I) + J + K + L.
  <rep>     one tab per paid rep: the payout details that apply to them
            (nothing 0 / blank / "No"; no Level / Note), their sales, then
            their Pending / Disconnect / Cancel lines from Lucy's Order Log.
            No tab for held new starts or reps not on the last 2 boards.
  Raw       Raf's office rows untouched. ALWAYS present - require_raw()
            refuses to save a workbook without it.

THE % RULES (Maud 2026-11-24, "How You Get Paid" grid). First match wins:

  1  NEW START HELD — in the New Starts box of the DD week's own board
     (DD WE 11.22 -> 'Sales Board WE 11.22'; was 2 boards earlier until
     Maud 11/24). Paid the next week. % blank, purple. Their sales are carried onto
     NEXT week's sheet (pass the previous week's sheet as carry_from).
  2  SPECIAL DEAL — SPECIAL_PCT (Willie Henderson, Chloe Johnson, Bas El
     Hassan, Thomas Crenshaw, Algemar Kennel 70%; Amjad Malhas 85%), every week.
  3  LINKEDIN — 'Linkedin' in the board's "Add applied to" column (DY) on
     either of the last 2 boards -> 70%.
  4  BOARD LEVEL — Leadership Status on the last 2 boards (newest first):
     In Training / Entry 35%, Level 1/2/3 40%, Mastermind 70%.
     LOST LEADERSHIP PAY: a Level 1/2/3 rep who was 'Late' on the Saturday
     roll call of the DD week's board gets 35%. 'Late' 2+ times (not
     Saturday) is shown in E as 'Late Nx' but costs nothing (Maud 11/30)
     (reason in E, drop-down set to "Lose 5% + App Tier"). Every Level 1-3
     rep has the drop-down: - = level %, Lose 5% + App Tier = 35%,
     Lose 5% only = level % minus 5 (min 35%). Pink row while it's a Lose. Other levels have none.
  5  otherwise — not on the last 2 boards, or in the New Starts box with no
     level: % blank, orange.

  GUARANTEE: the board's "Guarantee" column (DZ on WE 11.29) on the last 2
  boards -> they get the higher of the guarantee or their commission, even
  with no sales. A new start with a guarantee is never held. Green row,
  except LinkedIn reps (Maud 11/24: they don't need the green).
  GAS BONUS: board "Gas Bonus" column (DX) on the last 2 boards: "$100" is
  paid as is; "$100 if 5+ apps" only with 5+ apps (= distinct customers on
  the rep's DD lines this week).
  BASE PAY + BONUS (BASE_PAY / BONUS_ROWS): Bas El Hassan $1,000 + "Bas'
  Total Bonus" + 70% commission; Algemar Kennel $1,000 + "Algemar's 5% from
  everyone else's Gross Profit" + 70% commission if any; Willie Henderson + "Willie's
  Partner Pay". Bonuses come from "RAF PNL (NEW)" (All in One - Raf),
  the column for the week before the DD week (DD WE 11/22 -> WE 11/15),
  found by row label so inserted rows don't break it.
  SUNDAY OWNER'S PAY: new-internet lines (Internet 25/300/500/1000/5000, not
  upgrades) with a Sunday sale date pay Owner Pay 70% (or the rep's % if higher).
  NO REP: DD lines with no rep get their own row named by what they are
  (e.g. 'Port Line'), % blank, grey. Captain Bonus lines are left out.

Every DD line of a rep counts (bonuses and chargebacks included). "Last 2
boards" = the two newest 'Sales Board WE m.d' tabs up to this week's Sunday.

    python -m automations.commission_sheet.pct_payout --out output/x.xlsx
    python -m automations.commission_sheet.pct_payout --dd-file dd.csv --out x.xlsx
    python -m automations.commission_sheet.pct_payout --dd-file dd.csv --out x.xlsx \\
        --carry-from <last week's RH sheet id>
    python -m automations.commission_sheet.pct_payout --restyle old.xlsx --out new.xlsx
"""
import argparse
import collections
from copy import copy
import colorsys
import datetime as dt
import json
import re
import unicodedata
from pathlib import Path

from automations.commission_sheet.sources import read_crosstab
from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

CORP_PREFIX = "Alphalete Marketing Inc"   # Raf's local office (11479)
OWNER = "Hidalgo"

EDITED_COLS = [  # (header shown, source column)  — names per Maud 2026-11-23
    ("Rep Full Name", "REP.Name"),
    ("Sale Date", "cl.Sale Date"),
    ("Activation Date", "cl.Activation Date"),
    ("Product", "cl.Product"),
    ("Description", "cl.Description"),
    ("Tier", "cl.Tier"),
    ("Description Detail", "cl.Description Detail"),
    ("Order Type", "cl.Order Type"),
    ("Customer Name", "cl.Customer Name"),
    ("Total $ to ICD", "Total $ to ICD"),
]
#: Rule notes (Sunday internet, carried over) go in this column — no separate
#: Note column (Maud 2026-11-24).
NOTE_COL = "Description Detail"
#: Old Tableau-style headers -> new ones, so --restyle can fix workbooks built
#: before the rename (e.g. the WE 11.14 sample).
OLD_HEADERS = {"REP.Full Name": "Rep Full Name", "cl.Sale Date": "Sale Date",
               "cl.Activation Date": "Activation Date", "cl.Product": "Product",
               "cl.Description": "Description", "cl.Tier": "Tier",
               "cl.Description Detail": "Description Detail",
               "cl.Order Type": "Order Type", "cl.Customer Name": "Customer Name"}
MOVE_TO_PRODUCT = {"WEARABLES", "TABLET"}

# --- the % rules ------------------------------------------------------------
LEVEL_PCT = {
    "in training": 0.35,
    "entry level": 0.35,
    "level 1": 0.40,
    "level 2": 0.40,
    "level 3": 0.40,
    "mastermind": 0.70,
}
#: Lowest to highest: when the 2 boards disagree, the higher level shows (Maud
#: 2026-12-02: "if someone got promoted on this current week sales board
#: that's the level that should show").
LEVEL_ORDER = ["in training", "entry level", "level 1", "level 2", "level 3", "mastermind"]
#: Levels that lose leadership pay (drop to LOST_LEADERSHIP_PCT).
LEADER_LEVELS = {"level 1", "level 2", "level 3"}
#: "How You Get Paid" grid: a Level 1-3 rep's % goes up with their apps that
#: week (board "Apps", DD week's board): 5+ 45%, 10+ 50%, 15+ 55%; under 5
#: = their level % (40%). Not Entry Level / Mastermind (Maud 2026-11-24).
LEADER_APP_TIERS = ((15, 0.55), (10, 0.50), (5, 0.45))
#: T in the Apps cell all week (or T and X mixed), no day worked = not paid
#: at all. X alone all week is still paid (Maud 2026-11-24).
OFF_MARKS = {"t", "x"}
LOST_LEADERSHIP_PCT = 0.35
#: Lost Leadership Pay is a drop-down on Level 1-3 rows (Maud 2026-11-27):
#:   "-" = their level % | "Lose 5% + App Tier" = 35% (loses the leadership
#:   5% AND the app bump) | "Lose 5% only" = level % minus 5 (not under 35%).
#: Late on the board -> "Lose 5% + App Tier" by default (what the old tick did).
#: Labels per Maud 2026-11-27; the first-day labels are still read (OLD_LOST).
LOST_NO, LOST_ALL, LOST_5 = "-", "Lose 5% + App Tier", "Lose 5% only"
LOST_CHOICES = (LOST_NO, LOST_5, LOST_ALL)          # drop-down order
OLD_LOST = {"no": LOST_NO, "lose 5%": LOST_5, "lose 5% + apps": LOST_ALL}
LEADERSHIP_CUT = 0.05


def lost_val(flag):
    """Built value for a leader's Lost Leadership cell — "Lose 5% only" is the
    default (Maud 2026-12-03; was "Lose 5% + App Tier")."""
    return LOST_5 if flag else LOST_NO


def lost_norm(v):
    """Any Lost Leadership cell (old TRUE/FALSE box or drop-down) -> a choice, or None."""
    if v is True or str(v).strip().upper() == "TRUE":
        return LOST_ALL
    if v is False or str(v).strip().upper() == "FALSE":
        return LOST_NO
    v = str(v or "").strip()
    return v if v in LOST_CHOICES else OLD_LOST.get(v.lower())


def is_lost(v):
    return lost_norm(v) in (LOST_5, LOST_ALL)


def lost_formula(cell, lvl):
    """Commission % for a Level 1-3 row, following its drop-down."""
    return (f'=IF({cell}="{LOST_ALL}",{LOST_LEADERSHIP_PCT},'
            f'IF({cell}="{LOST_5}",MAX({lvl}-{LEADERSHIP_CUT},{LOST_LEADERSHIP_PCT}),{lvl}))')
#: Maud's standing deals, every week. Matched on the name with any
#: (nickname) dropped, so the board's 'Amjad (MJ) Malhas' matches.
SPECIAL_PCT = {
    "Willie Henderson": 0.70,
    "Chloe Johnson": 0.70,
    "Bas El Hassan": 0.70,          # Maud: "Basil"
    "Amjad Malhas": 0.85,
    "Algemar Kennel": 0.70,         # Maud 11/24: commission too, if he has sales
    "Jay Turnage": 0.70,            # Maud 12/3: always 70% (Credico: "James")
    "Samajai Hoy": 0.70,            # Maud 12/17: "Sosa", 70% every week
}
#: A fixed % that beats every other rule (LinkedIn, special deals, levels) —
#: Maud 2026-12-09: Lance and Thomas C 35%, no 70% special deal any more.
SET_PCT = {"Lance Brogdon": 0.35, "Thomas Crenshaw": 0.35}
#: Final Pay never below this — Extra Bonus tops it up every week
#: (Maud 2026-12-09: MJ bonus to $1,000 whenever he's under it).
MIN_PAY = {"Amjad Malhas": 1000.0,
           "Jay Turnage": 600.0}          # Maud 2026-12-10: bonus to $600 every week
#: On the sheet every week, sales or not, so MIN_PAY always applies (Maud
#: 2026-12-23: "Amjad always bonus to $1,000").
ALWAYS_ON = ("Amjad Malhas",)
#: Never shown as an orange no-pay row (Maud 2026-12-23); a week with sales
#: still shows.
NEVER_ORANGE = ("Andrew Sanborn",)
#: Spectrum lines sold under Raf's own code belong to the rep named on the
#: sales board's "Spectrum Sales" form (matched by account number, else
#: customer name) — Maud 2026-12-09, every week; unmatched ones are flagged.
RAF_CODE_NAMES = ("Rafael Hidalgo",)
SPECTRUM_FORM_TAB = "Spectrum Sales"
RAF_MOVED_NOTE = "Raf's code — Spectrum Sales form: "
RAF_NO_REP = "Raf's code (no rep)"      # unclaimed -> Extra on DD
#: ...but Maud always wants to hear about them to find the rep (2026-12-17):
#: listed on that row's cell note, printed, and in the Spectrum DM.
#: One week only, not a rule (Maud 2026-12-29): Raf's own AT&T sales on RH
#: 12.27.26 are left off the sheet and the PNL completely. Spectrum's stay.
RAF_CODE_LEFT_OFF = {(dt.date(2026, 12, 27), "AT&T")}
#: No-rep DD lines left off that week's sheet and PNL completely, shared out or
#: not. Maud 2026-12-29: the Spectrum outage lump sum on RH 12.27.26 — its reps
#: are paid for it another way. (The Raw tab still shows the line.)
DD_LINES_LEFT_OFF = {(dt.date(2026, 12, 27), "Spectrum Incentives")}
RAF_UNCLAIMED = []                       # [(customer, product, sale date, $)] of the last build
#: Special deals for a set number of paychecks: rep -> (%, last DD Sunday it
#: applies to). Maud 2026-12-02: Mason Odonnell 70% for his first 2 paychecks
#: (WE 11.29 + WE 12.6). Maud 2026-12-03: Pranish 70% for WE 11.29 + WE 12.6.
SPECIAL_PCT_UNTIL = {"Mason Odonnell": (0.70, dt.date(2026, 12, 6)),
                     "Pranish Shrestha": (0.70, dt.date(2026, 12, 6))}
#: Fixed weekly base pay, on top of everything else.
BASE_PAY = {"Bas El Hassan": 1000.0, "Algemar Kennel": 1000.0}
#: Weekly bonus from RAF PNL (NEW), matched on the start of the row label.
BONUS_ROWS = {
    "Bas El Hassan": "Bas' Total Bonus",                              # row 31
    "Algemar Kennel": "Algemar's 5% from everyone else",              # row 39
    "Willie Henderson": "Willie's Partner Pay",                       # row 40
}
#: Paid base + bonus only — no % on their own sales. (Empty: Algemar now 70%.)
NO_COMMISSION: set = set()
BONUS_TAB = "RAF PNL (NEW)"
LINKEDIN_PCT = 0.70
#: Sunday new internet = Owner Pay, 70% (Maud 2026-12-08; was 85%).
#: "Owner Pay" is always 70% and only on internet lines.
OWNER_PAY_PCT = 0.70
SUNDAY_INTERNET_PCT = OWNER_PAY_PCT
SUNDAY_NOTE = "Sunday Owner's Pay 70%"
#: Sales on these dates pay this % (or the rep's own % if higher), any product
#: (Maud 2026-12-02: Thanksgiving sales are 70%). Paid by SALE date, so they
#: keep paying right whatever week they activate in.
DATE_RATES = {dt.date(2026, 11, 26): (0.70, "Thanksgiving 70%"),
              # Maud 2026-12-29: any new internet sold on Christmas = Owner Pay
              dt.date(2026, 12, 25): (0.70, "Christmas Owner's Pay 70%")}
#: Make-up Sundays: worked in place of a holiday -> {Sunday: the day off}.
#: Maud 2026-12-29 (12/20 made up for Christmas): no Sunday Owner's Pay on that
#: day's sales, except reps in week 1 of their own code, i.e. in the New Starts
#: box on that Sunday's board; and in the holiday's week the guarantee counts the Sunday's
#: roll call instead of the holiday's.
MAKEUP_SUNDAYS = {dt.date(2026, 12, 20): dt.date(2026, 12, 25)}
#: One-day internet bonus (Maud 2026-12-29, Christmas Eve): sale date -> label,
#: {source: {new internets sold that day: total $}}. Paid as they activate, i.e.
#: as the lines reach the DD, over as many weeks as it takes (day_bonuses).
DAY_BONUS = {dt.date(2026, 12, 24): ("Christmas Eve", {
    "AT&T": {2: 50.0, 3: 100.0}, "Spectrum": {3: 50.0, 4: 100.0}})}
DAY_BONUS_WEEKS = 8                      # stop looking this many weeks after
#: (rep, sale date) whose Sunday new internet is paid as regular pay, no
#: Sunday Owner's Pay (Maud 2026-12-02: Ian Rodriguez's 11/29 sale).
NO_SUNDAY_BONUS = {("Ian Rodriguez", dt.date(2026, 11, 29))}
#: Every DD / Spectrum line sold under one rep belongs to another, every week
#: (Maud 2026-12-09: "Joshua Mascorro sales are Amjad") — but only the sales NOT
#: on ATT Sales Transfers: a transfer always wins.
SALES_BELONG_TO = {"Joshua Mascorro": "Amjad Malhas"}
SOLD_UNDER_NOTE = "Sold under "
#: Left before a sale they share was paid, so they're on neither of the last 2
#: boards: a transfer form can still name them (Maud 2026-12-23: Caitlyn Lee,
#: Aric Dale's new start). Their pay is typed in by hand.
FORMER_REPS = ("Caitlyn Lee",)
#: Like DATE_RATES, for one source's lines only, over a sale-date range:
#: (source, first day, last day, %, note). Maud 2026-12-02: every Spectrum /
#: Charter sale 11/16-11/21 pays 70% (or the rep's own % if higher).
SOURCE_DATE_RATES = [("Spectrum", dt.date(2026, 11, 16), dt.date(2026, 11, 21),
                      0.70, "Spectrum 70% (11/16-11/21)")]
#: ATT Sales Transfers rows like "70% gross revenue bonus": the sale's lines
#: pay that % (or the rep's own if higher) — tag on the line.
RATE_NOTE = "{:.0%} gross revenue bonus"
#: New internet only — upgrades ('Upgrade Internet 1000') don't qualify.
NEW_INTERNET = re.compile(r"^internet \d+$", re.I)
#: DD lines with no rep that are NOT shown (Maud: Captain Bonus can't be on it).
NO_REP_SKIP = {"captain bonus", "captain's bonus"}
#: Board "Gas Bonus" column (DX): "$100" = always, "$100 if 5+ apps" = only
#: with that many apps (distinct customers on the rep's DD lines) this week.
GAS_RULE = re.compile(r"\$?\s*([\d,]+(?:\.\d+)?)(?:.*?(\d+)\s*\+?\s*apps?)?", re.I)
#: Rep tabs list their Pending / Disconnect / Cancel lines from Lucy's daily
#: Order Log (Tableau ATT Tracker 2.1 - D2D, Raf's view, last ~1 month).
#: Lines only, no $ (Maud 2026-11-24).
PENDING_BANNER = "Pending / Disconnect / Cancel"
#: label of the row under a rep tab's sales that sums Total $ to ICD
LINES_TOTAL = "Total"
#: Customer Phone (Maud 2026-12-10): AT&T Order Log only — the Spectrum log in
#: Tableau has no phone field, so Spectrum lines leave it blank.
PENDING_COLS = ["Order Date", "Customer Name", "Customer Phone", "Package", "Product Type",
                "Status", "Install Date", "Activation Date"]
BOARD_COUNT = 2                      # "the last 2 boards"
NEW_START_LAG_DAYS = 0               # New Starts box on the DD week's own board (Maud 11/24: was -14)

KIND_HELD, KIND_EXTRA, KIND_MISSING = "held", "extra", "missing"
NOTE_NOT_ON = "Not on the last 2 boards"
NOTE_HELD = "New start — held, paid next week"
NOTE_EXTRA = "No rep on this DD line"

MONEY = '"$"#,##0.00'
HEAD = Font(bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")       # editable %
MISSING_FILL = PatternFill("solid", fgColor="F8CBAD")     # orange: type a %
HELD_FILL = PatternFill("solid", fgColor="D9D2E9")        # purple: new start held
EXTRA_FILL = PatternFill("solid", fgColor="D9D9D9")       # grey: no rep
LOST_FILL = PatternFill("solid", fgColor="F4B6C2")        # pink: lost leadership
GUARANTEE_FILL = PatternFill("solid", fgColor="C6EFCE")   # green: has a guarantee
LABEL_FILL = PatternFill("solid", fgColor="DDEBF7")       # rep-tab labels, TOTAL
CENTER = Alignment(horizontal="center", vertical="center")
_EDGE = Side(style="thin", color="8EA9C8")
BORDER = Border(left=_EDGE, right=_EDGE, top=_EDGE, bottom=_EDGE)
TAB_EDITED = "Edited"
TAB_PAYOUT = "Reps Name & Commission Payout"
#: Sheets built before 11/24 spell it with a small "p" (read for carry-over).
OLD_TAB_PAYOUT = "Reps Name & Commission payout"


def _payout_ws(sh):
    try:
        return sh.worksheet(TAB_PAYOUT)
    except Exception:                                   # noqa: BLE001
        return sh.worksheet(OLD_TAB_PAYOUT)
#: Raw tabs: the untouched Tableau DD rows (ATT) and Credico's CommissionDetail
#: rows (Spectrum) — Maud 2026-12-02. Sheets made before then have "Raw".
TAB_RAW = "Raw ATT"
OLD_TAB_RAW = "Raw"
TAB_RAW_SPECTRUM = "Raw Spectrum"
TAB_EXTRA = "Extra Payouts"            # Maud types NPA / Clawback / Other here
TAB_CHECK = "Transfers to Check"
NOT_REP_TABS = (TAB_EDITED, TAB_PAYOUT, TAB_RAW, OLD_TAB_RAW, TAB_RAW_SPECTRUM,
                TAB_EXTRA, TAB_CHECK)
EXTRA_TYPES = ("NPA", "Clawback", "Given to New Start")     # "Other" dropped (Maud 2026-11-24)
#: "reduce Jay by $250" = he gives it to his new start (Maud 2026-12-17): comes
#: OFF Final Pay (unlike NPA / Clawback) and shows on his tab, negative.
GIVEN = "Given to New Start"
EXTRA_ROWS = 150
SOURCE_HEADER = "AT&T / Spectrum"
APPS_HEADER = "App Last Week"         # Maud 2026-12-03
#: blank rows between TOTAL and the level % table
REF_GAP = 2
#: "% Bonus" (Maud 2026-12-09): type a % for one week; Extra Bonus pays the
#: difference between that % and the rep's own % (which stays as is).
PCT_BONUS = "% Bonus"
#: "Profit/Loss" (right after Total Payout) like the rep PNL tabs (Maud 2026-12-09): Revenue Brought In
#: - Final Pay x 1.12, green when > 0, red when < 0 (the PNL's own fills).
PROFIT = "Profit/Loss"
PROFIT_MULT = 1.12
PROFIT_UP = PatternFill("solid", fgColor="B7E1CD")
PROFIT_DOWN = PatternFill("solid", fgColor="F4C7C3")
SUNDAY_HEADER = "Sunday Owner's Pay"   # Maud 2026-12-08 (was "Sunday Internet Revenue")
#: payout headers renamed since — old sheets are read by either name
#: ("Level / Note" was "Level / Rule" before 12/3)
#: "Bonus" (from RAF PNL) is called "Partner Bonus" since 2026-12-11 (Maud)
PARTNER_BONUS = "Partner Bonus"
PAYOUT_OLD_HEADERS = {"Level / Note": "Level / Rule", SUNDAY_HEADER: "Sunday Internet Revenue",
                      PARTNER_BONUS: "Bonus"}
#: Maud 2026-12-10: Final Pay right after Revenue Brought In (Profit/Loss next
#: to them), Total Payout after Lost Leadership Pay; everything from Total
#: Payout on is one collapsible group.
PAYOUT_HEADERS = ["Rep Name", SOURCE_HEADER, "Team", "Commission %", "Revenue Brought In",
                  "Final Pay", PROFIT,
                  APPS_HEADER, "Level / Note", "Lost Leadership Pay", "Total Payout",
                  SUNDAY_HEADER, "Commission", "Guarantee", "Base Pay", "Gas Bonus",
                  "Customer Bonus", "Training Bonus", PCT_BONUS, "Extra Bonus",
                  PARTNER_BONUS, "NPA", "Clawback"]
#: Bonus / NPA / Clawback are NOT in Final Pay: their own color (Maud 2026-12-10)
NOT_IN_FINAL = (PARTNER_BONUS, "NPA", "Clawback")
NOT_IN_FINAL_FILL = PatternFill("solid", fgColor="DDEBF7")       # light blue
NOT_IN_FINAL_HEAD = PatternFill("solid", fgColor="5B7FA6")       # blue-grey header
#: column widths by header
PAYOUT_WIDTHS = {"Rep Name": 28, SOURCE_HEADER: 16, "Team": 18, "Commission %": 14,
                 "Revenue Brought In": 20, "Final Pay": 14, PROFIT: 14, APPS_HEADER: 10,
                 "Level / Note": 40, "Lost Leadership Pay": 22, "Total Payout": 14,
                 SUNDAY_HEADER: 22, "Commission": 14, "Guarantee": 14, "Base Pay": 14,
                 "Gas Bonus": 14, "Customer Bonus": 16, "Training Bonus": 16, PCT_BONUS: 10,
                 "Extra Bonus": 14, PARTNER_BONUS: 14, "NPA": 12, "Clawback": 12}
#: AT&T / Spectrum (B): where the rep's DD lines came from — Tableau = AT&T,
#: Credico = Spectrum, both = "AT&T + Spectrum" (Maud 2026-12-03).
#: Team (C) from the sales board, right after it (Maud 2026-11-24).
#: Total Payout (E) = MAX(Commission, Guarantee) + Base + Gas + Customer +
#: Training Bonus. Final Pay (P) = Total Payout + Extra Bonus. Bonus (Q, from
#: RAF PNL), NPA and Clawback sit after Final Pay and are NOT in it (Maud
#: 2026-11-24); NPA / Clawback come from the Extra Payouts tab (no "Other"
#: any more). Training Bonus and Extra Bonus are typed straight in (yellow).
#: Hidden column T: what the build / board re-check last put in C and G, so a
#: re-check only overwrites cells nobody has typed over (Maud 2026-11-24).
#: Columns are found by header (PC / PL), never by a fixed letter.
PC = {h: i + 1 for i, h in enumerate(PAYOUT_HEADERS)}          # header -> 1-based
PL = {h: get_column_letter(i) for h, i in PC.items()}          # header -> letter
AUTO_COL, AUTO_HEADER = len(PAYOUT_HEADERS) + 1, "auto (don't edit)"
INPUT_COLS = (PC["Commission %"], PC["Training Bonus"], PC[PCT_BONUS], PC["Extra Bonus"])
FINAL_COL = PC["Final Pay"]
FINAL_FILL = PatternFill("solid", fgColor="E7E6E6")
#: Rep tab: label, payout-tab column, number format. Rows 1..len, sales below.
REP_DETAILS = [
    # right under the name (Maud 2026-12-03); typed notes show here too
    ("Level / Note", PL["Level / Note"], None),
    ("App Last Week", PL[APPS_HEADER], None),
    ("Commission %", PL["Commission %"], "0%"),
    ("Revenue Brought In", PL["Revenue Brought In"], MONEY),
    (SUNDAY_HEADER + " (70%)", PL[SUNDAY_HEADER], MONEY),
    ("Lost Leadership Pay", PL["Lost Leadership Pay"], None),
    ("Commission", PL["Commission"], MONEY),
    ("Guarantee", PL["Guarantee"], MONEY),
    # "Worked 5/6 days" when the guarantee was cut for days (Maud 2026-12-03)
    ("Lost Guarantee Pay", PL["Level / Note"], None),
    ("Base Pay", PL["Base Pay"], MONEY),
    ("Gas Bonus", PL["Gas Bonus"], MONEY),
    # (customer bonuses go here, one row per customer, from the build)
    ("Training Bonus", PL["Training Bonus"], MONEY),
    ("Total Payout", PL["Total Payout"], MONEY),
    ("Extra Bonus", PL["Extra Bonus"], MONEY),
    ("Final Pay", PL["Final Pay"], MONEY),
    # after Final Pay, not part of it (Maud 2026-11-24)
    (PARTNER_BONUS, PL[PARTNER_BONUS], MONEY),
    ("NPA", PL["NPA"], MONEY),
    ("Clawback", PL["Clawback"], MONEY),
]
#: Rep-tab top block (Maud 2026-11-24): rows back to back, only what applies;
#: one row per Extra Payouts entry right under Total Payout, its note in
#: column C (left, no border). Typed-in values appear on the next refresh
#: (refresh_rep_tabs — every 30 min Wed-Fri on the mini, or by hand).
REP_SKIP = {PL["NPA"], PL["Clawback"]}   # shown per entry instead of as totals
STD_LABELS = {lab for lab, _c, _f in REP_DETAILS} | {"Rep", "Bonus"}   # "Bonus" = old Partner Bonus
#: top-block rows whose show-flag is keyed by label, not payout column
LABEL_SHOW = {"Level / Note", "App Last Week", "Lost Guarantee Pay"}
NAME_ROW_FONT = ("FFFFFF", 14)
#: Rep tab: detail rows from row 1 down to the first blank row (only the
#: details that apply), one blank row, then the sales header.


#: Pay owed from an earlier week: typed in Extra Bonus on the payout tab, with
#: "$X owed from WE m.d" in Level / Note. The rep's own tab then calls it "Owed
#: from WE m.d", not "Extra Bonus" (Maud 2026-12-29).
OWED_LABEL = "Owed from "
OWED_NOTE = re.compile(r"\$([\d,]+(?:\.\d+)?) owed from (WE \d+\.\d+)", re.I)


def owed_for(note, extra_bonus):
    """(week owed, $) from the Level / Note, as long as Extra Bonus still
    covers it, else None."""
    m = OWED_NOTE.search(str(note or ""))
    if not m:
        return None
    amt = money(m.group(1))
    return (m.group(2), amt) if amt and money(extra_bonus) >= amt - 0.005 else None


#: Extra Payouts rows a later week's build writes in by itself, keyed by the
#: sheet's week-ending Sunday (Maud 2026-11-25: WE 11.22 clawbacks for reps
#: not on that sheet go on next week's). Edit carry_extras.json.
CARRY_EXTRAS = Path(__file__).with_name("carry_extras.json")


def _carry_extras(wx, reps, sunday):
    """Write this week's carried Extra Payouts rows (rep matched to a payout
    name: exact, else the one name containing it, else left as typed)."""
    if not sunday or not CARRY_EXTRAS.exists():
        return
    todo = json.loads(CARRY_EXTRAS.read_text()).get(sunday.isoformat(), [])
    r = 2
    for e in todo:
        want = e["rep"].strip()
        hit = [n for n in reps if _name_key(n) == _name_key(want)] or \
              [n for n in reps if want.lower() in n.lower()]
        name = hit[0] if len(hit) == 1 else want
        if len(hit) != 1:
            print(f"!! carried {e['type']} for '{want}': "
                  f"{'not on this sheet' if not hit else 'more than one match'} — check it")
        while wx.cell(r, 1).value:
            r += 1
        for c, v in enumerate((name, e["type"], e["amount"], e.get("note", "")), 1):
            wx.cell(r, c, v)
        r += 1


def _extra_row(e):
    """'Clawback - Movie': the reason right beside the type (Maud 11/24)."""
    typ, amt, note = e
    return (f"{typ} - {note}" if note else typ,
            -abs(amt) if typ in ("Clawback", GIVEN) else amt, "")


#: Left out of the note on the rep's own tab (the payout tab keeps it): their
#: LinkedIn status, pay owed and why (it has its own row above Final Pay), who
#: a bonus comes from (Maud 2026-12-30).
REP_NOTE_HIDE = (r"LinkedIn( · )?",
                 r"( · )?\$[0-9,.]+ owed from WE [0-9.]+( *\([^)]*\))?",
                 r"( · )?\$[0-9,.]+ bonus from Raf")


def rep_note(note):
    """Level / Note as the rep's own tab shows it."""
    note = str(note or "")
    for x in REP_NOTE_HIDE:
        note = re.sub(x, "", note)
    return note.strip()


def top_spec(rep, show, cb, extras):
    """The rep tab's top block as [(A, B, C)] rows, back to back.
    show = {payout column: bool}; cb = [(label, amount)] customer bonuses;
    extras = [(type, amount, note)] from Extra Payouts, one row each
    (Clawback shown negative). Order: ... Total Payout, Extra Bonus,
    Final Pay, then Bonus, NPA and Clawback (not part of Final Pay)."""
    look = f"'{TAB_PAYOUT}'!"
    rows = [("Rep", rep, "")]
    for label, col, _fmt in REP_DETAILS:
        idx = f"INDEX({look}${col}:${col},MATCH($B$1,{look}$A:$A,0))"
        owed = show.get("owed") if col == PL["Extra Bonus"] else None
        if owed:                                 # its own row; the rest stays Extra Bonus
            rows.append((OWED_LABEL + owed[0], owed[1], ""))
            if not show.get("xb_rest"):
                continue
            rows.append((show.get("xb_label") or label, f'=IFERROR({idx}-{owed[1]},"")', ""))
            continue
        if label == "Extra Bonus" and show.get("xb_label"):
            label = show["xb_label"]            # "Extra Bonus (40% this week)"
        if col == PL["Training Bonus"]:
            rows += [(cl, ca, "") for cl, ca in cb]
        # rows that share a payout column are switched on by label
        on = show.get(label) if label in LABEL_SHOW else show.get(col)
        if label == "Final Pay":                 # taken off Final Pay -> just above it
            rows += [_extra_row(e) for e in extras if e[0] == GIVEN]
        if col in REP_SKIP or not on:
            continue
        if col == PL["Lost Leadership Pay"]:
            # the Level / Note reason, not a plain "Yes" (Maud 11/24)
            lr = PL["Level / Note"]
            why = idx.replace(f"${col}:${col}", f"${lr}:${lr}")
            # just the reason ("Late Sat"), not the drop-down choice (Maud 12/3)
            rows.append((label, f'=IFERROR(IF(LEFT({idx},4)="Lose",IFERROR(REGEXEXTRACT({why},"Late Sat"),"Yes"),""),"")', ""))
        elif label == "Lost Guarantee Pay":
            # "Guarantee (5 of 6 days)" in Level / Note -> "Worked 5/6 days"
            rows.append((label, f'=IFERROR("Worked "&REGEXREPLACE(REGEXEXTRACT({idx},'
                                f'"\\d+ of \\d+ days"),"(\\d+) of (\\d+) days","$1/$2 days"),"")', ""))
        elif label == "Level / Note":
            for x in REP_NOTE_HIDE:
                idx = f'REGEXREPLACE({idx},"{x}","")'
            rows.append((label, f'=IFERROR({idx},"")', ""))
        else:
            rows.append((label, f'=IFERROR({idx},"")', ""))
    # NPA / Clawback are NOT in Final Pay (Maud 11/24) -> listed after it
    for typ in ("NPA", "Clawback"):
        rows += [_extra_row(e) for e in extras if e[0] == typ]
    return rows


def _xb_label(v):
    """'Extra Bonus (40% this week)' when a % Bonus is typed, else ''."""
    try:
        f = float(str(v).strip().rstrip("%")) / (100 if "%" in str(v) else 1)
    except (TypeError, ValueError):
        return ""
    if f > 1:
        f /= 100
    return f"Extra Bonus ({f:.0%} this week)" if f > 0 else ""


def _extra_type(label):
    """'Clawback - Movie' / 'NPA' -> the Extra Payouts type, else None."""
    label = str(label or "")
    return next((t for t in EXTRA_TYPES
                 if label == t or label.startswith(t + " - ")), None)


def raf_unclaimed_text(sep="; "):
    """'L BROWN Spectrum 1 Gig (12/3/2026) $205.00; ...' for the last build."""
    return sep.join(f"{c} {pr} ({sd}) ${a:,.2f}" for c, pr, sd, a in RAF_UNCLAIMED)


def final_pay_formula(i, none='""'):
    """Total Payout + Extra Bonus - Given to New Start (Extra Payouts).
    none = what to show when there is nothing at all."""
    X = f"'{TAB_EXTRA}'!"
    tpc, xb = PL["Total Payout"], PL["Extra Bonus"]
    given = f'SUMIFS({X}$C:$C,{X}$A:$A,$A{i},{X}$B:$B,"{GIVEN}")'
    return (f'=IF(AND({tpc}{i}="",N({xb}{i})=0,{given}=0),{none},'
            f'N({tpc}{i})+N({xb}{i})-ABS({given}))')


def _top_kind(r, label):
    if r == 1:
        return "name"
    if label == "Total Payout":
        return "total"
    if label == "Final Pay":
        return "final"
    if _extra_type(label):
        return "extra"
    return "plain"


def _top_fmt(label):
    for lab, _c, fmt in REP_DETAILS:
        if lab == label:
            return fmt
    return None if label == "Rep" else MONEY


#: kind -> (A fill, B fill, font color, size); None = no fill / default.
#: Maud's mock-up 2026-11-24: Total Payout + Final Pay cyan, extra rows grey.
TOP_LOOK = {"name": ("1F4E78", "1F4E78", "FFFFFF", 14),
            "total": ("00FFFF", "00FFFF", "000000", 13),
            "final": ("00FFFF", "00FFFF", "000000", 13),
            "extra": ("D9D9D9", "D9D9D9", None, None),
            "plain": ("DDEBF7", None, None, None)}


def money(s):
    if isinstance(s, (int, float)):
        return float(s)
    s = (s or "").replace("$", "").replace(",", "").strip()
    neg = s.startswith("(") or s.startswith("-")
    s = s.strip("()-")
    try:
        v = float(s)
    except ValueError:
        return 0.0
    return -v if neg else v


def raw_ws(sh):
    """The live sheet's ATT raw tab ("Raw ATT", or "Raw" before 12/2)."""
    titles = [w.title for w in sh.worksheets()]
    return sh.worksheet(TAB_RAW if TAB_RAW in titles else OLD_TAB_RAW)


def clean_name(s):
    return re.sub(r"\s*\(\d+\)\s*$", "", s or "").strip()


def _name_key(s):
    """'Alexis (Lexi) Justice (Wk 2)' and 'Alexis Justice' -> 'alexis justice'."""
    s = re.sub(r"\([^)]*\)", " ", str(s or "").replace("\xa0", " "))
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return " ".join(s.lower().split())


def _date(s):
    if s is None or str(s) in ("", "NaT", "nan", "None"):
        return None
    if isinstance(s, dt.datetime):
        return s.date()
    if isinstance(s, dt.date):
        return s
    try:
        m, d, y = (int(x) for x in str(s).strip().split("/"))
        return dt.date(y, m, d)
    except ValueError:
        return None


def _add_note(cur, note):
    cur = str(cur or "").strip()
    if note in cur:
        return cur
    return f"{cur} · {note}" if cur else note


def _md_date(v):
    d = _date(v)
    return f"{d.month}/{d.day}/{d.year}" if d else (v or "")


def _md(d):
    return f"{d.month}.{d.day:02d}" if d else "?"


def header(ws, labels):
    ws.append(labels)
    for c in ws[1]:
        c.font, c.fill = HEAD, HEAD_FILL
    ws.freeze_panes = "A2"


def widths(ws, w):
    for i, x in enumerate(w, 1):
        ws.column_dimensions[get_column_letter(i)].width = x


def safe_title(name, used):
    t = re.sub(r"[\[\]\*\?/\\:]", "", name)[:31].strip("'")
    base, n = t, 2
    while t.lower() in used:
        t = f"{base[:28]} {n}"
        n += 1
    used.add(t.lower())
    return t


# --- the board --------------------------------------------------------------
class Board:
    """What the rules need from Raf's sales board."""

    def __init__(self):
        self.levels = {}       # key -> (level, tab)   newest of the last 2 boards
        self.on_boards = set() # key: anywhere (roster or box) on the last 2 boards
        self.in_box = set()    # key: in a New Starts box on the last 2 boards
        self.linkedin = {}     # key -> tab
        self.late = {}         # key -> reason   (DD week's board)
        self.late_sat = set()  # key: Late on the Saturday roll call -> loses pay
        self.held = set()      # key: New Starts box on the DD week's board
        self.gas = {}          # key -> (board text, tab)  newest of the last 2 boards
        self.guarantee = {}    # key -> (amount, tab)  newest of the last 2 boards
        self.t_marked = set()  # keys with a T (terminated) on either of the last 2 boards
        self.week1 = {}        # make-up Sunday -> {keys in week 1 of their code}
        self.worked = {}       # key -> days with a roll call on the DD week's board
        self.training = {}     # key -> (Training Bonus $, why) — new starts' week 1 / 2
        self.names = {}        # key -> name as the board spells it
        self.teams = {}        # key -> board "Team"   newest of the last 2 boards
        self.campaigns = {}    # key -> board "Campaign" (AT&T / Spectrum), newest
        self.apps = {}         # key -> apps that week (DD week's board "Apps")
        self.off = {}          # key -> why: T / X every day of the DD week
        self.dd_apps = {}      # key -> distinct DD customers (set by the build)
        self.last_week_apps = {}  # key -> next board's "LAST WEEK'S TOTALS" Apps
        self.tabs = []         # titles read, for the log
        self.held_tab = None
        self.dd_sunday = None
        self.first_pay = {}    # key -> why: off all week but it's their FIRST paycheck


def _grid(sh, title):
    return sh.worksheet(title).get_values(value_render_option="UNFORMATTED_VALUE")


def _titles(BD, grid):
    return {BD._norm(v): i for i, v in enumerate(grid[0], 1) if BD._norm(v)}


def _box_rows(BD, grid, lay):
    for r in range(lay.box_first_row, len(grid) + 1):
        if str(BD._cell(grid, r, lay.box_name_col) or "").strip():
            yield r


def _roll_cols(BD, hdr, day_blocks):
    """The Roll Call column of each day. It's the day's last column; a day whose
    header was left blank still counts (WE 12.27: Saturday's "Roll Call" title
    was missing, so nobody's Saturday was counted)."""
    title = lambda c: BD._norm(hdr[c - 1]) if c - 1 < len(hdr) else ""
    out = set()
    for _wd, c1, c2 in day_blocks:
        named = {c for c in range(c1, c2 + 1) if title(c) == "roll call"}
        out |= named or ({c2} if hdr and not title(c2) else set())
    return out


def roll_call_problems(BD, grid, lay, skip=()):
    """Mon-Sat days whose Roll Call can't be trusted: title left blank, or no
    marks for anyone. skip: weekdays off (a holiday). Guarantees and late
    Saturdays depend on these, so the build says so (Maud 2026-12-29)."""
    hdr = grid[lay.header_row - 1] if lay.header_row else []
    out = []
    for wd, c1, c2 in lay.day_blocks:
        if wd == 6 or wd in skip:
            continue
        day = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat")[wd]
        rc = _roll_cols(BD, hdr, [(wd, c1, c2)])
        if not any(BD._norm(hdr[c - 1]) == "roll call" for c in rc if c - 1 < len(hdr)):
            out.append(f"{day}: no \"Roll Call\" title" + (" (used the day's last column)" if rc else ""))
        if not any(str(BD._cell(grid, r, c) or "").strip() for r in lay.roster_rows for c in rc):
            out.append(f"{day}: roll call is empty for everyone")
    return out


def _late_marks(BD, grid, lay, r):
    """Weekdays (0=Mon) this roster row's Roll Call says 'Late'."""
    hdr = grid[lay.header_row - 1] if lay.header_row else []
    out = []
    rc = _roll_cols(BD, hdr, lay.day_blocks)
    for wd, c1, c2 in lay.day_blocks:
        for c in range(c1, c2 + 1):
            if c in rc:
                if BD._norm(BD._cell(grid, r, c)).startswith("late"):
                    out.append(wd)
    return out


def _display(raw):
    """'Lance Brogdon (Wk 3)' -> 'Lance Brogdon' (tenure markers off)."""
    s = " ".join(str(raw or "").replace("\xa0", " ").split())
    return re.sub(r"(\s*\((?:wk[^)]*|nc|rt)\))+\s*$", "", s, flags=re.I).strip()


def read_bonuses(dd_sunday):
    """{rep: (amount, 'WE m/d')} from RAF PNL (NEW), week before the DD week."""
    from automations.recruiting_report.fill import open_by_key
    from automations.shared.workbooks import ALL_IN_ONE_RAF
    week = dd_sunday - dt.timedelta(days=7)
    want = f"we {week.month}/{week.day}"
    serial = (week - dt.date(1899, 12, 30)).days      # header cells are dates
    grid = open_by_key(ALL_IN_ONE_RAF).worksheet(BONUS_TAB).get_values(
        value_render_option="UNFORMATTED_VALUE")
    cols = [i for i, v in enumerate(grid[0])
            if v == serial or " ".join(str(v).lower().split()) == want]
    if not cols:
        raise RuntimeError(f"{BONUS_TAB!r} has no 'WE {week.month}/{week.day}' column")
    col, out = cols[0], {}
    for rep, label in BONUS_ROWS.items():
        rows = [r for r in grid if r and str(r[0]).strip().lower().startswith(label.lower())]
        if len(rows) != 1:
            raise RuntimeError(f"{BONUS_TAB!r}: {len(rows)} rows start with {label!r}")
        v = rows[0][col] if col < len(rows[0]) else ""
        out[rep] = (round(money(v), 2), f"WE {week.month}/{week.day}")
    return out


def paid_before(dd_sunday):
    """Name keys with any "Got Paid" before the DD week on Raf's per-rep PNL
    tabs — i.e. who has had a paycheck already."""
    from automations.commission_sheet import rep_pnl as R
    from automations.recruiting_report.fill import open_by_key
    from automations.shared.workbooks import ALL_IN_ONE_RAF
    sh = open_by_key(ALL_IN_ONE_RAF)
    cutoff = (dd_sunday - dt.date(1899, 12, 30)).days
    out = set()
    for t in R.TABS:
        v = sh.worksheet(t).get_values(value_render_option="UNFORMATTED_VALUE")
        if len(v) < 3:
            continue
        top, head = v[0], v[1]
        cols = [j + k for j, x in enumerate(top) if isinstance(x, (int, float)) and x < cutoff
                for k in range(4) if j + k < len(head) and str(head[j + k]).strip() == "Got Paid"]
        for r in v[2:]:
            r = list(r) + [""] * len(head)
            name = f"{r[4]} {r[5]}".strip()
            if name and any(isinstance(r[c], (int, float)) and r[c] > 0 for c in cols):
                out.add(_name_key(name))
                out.add(_name_key(R.ALIASES.get(_name_key(name), name)))
    return out


#: a guarantee is for a full week; fewer days = that share of it (Maud 2026-12-03)
FULL_WEEK_DAYS = 6


#: Days worked Maud corrects by hand, over the board's roll call: (rep, days,
#: DD Sunday).
DAYS_SET = [("Anushree Natesh", 3, dt.date(2026, 12, 27))]      # 2026-12-30
#: AT&T / Spectrum set by hand, whatever their DD lines say (Maud 2026-12-30).
SOURCE_SET = {"Leo Buholtz": "Spectrum"}
#: Guarantees Maud gives by hand (not on the board): (rep, weekly $, days
#: worked, DD Sunday). 2026-12-09: new starts paid 1 day like Lance.
#: 2026-12-16: same reps for WE 12.13, days from that board's attendance.
GUARANTEE_SET = [
    ("Gage Schemet", 1600.0, 1, dt.date(2026, 12, 6)),
    ("Anushree Natesh", 1000.0, 1, dt.date(2026, 12, 6)),
    ("Troy Cogdell", 1200.0, 1, dt.date(2026, 12, 6)),
    ("Brandon Allen", 1000.0, 1, dt.date(2026, 12, 6)),
    ("Gage Schemet", 1600.0, 6, dt.date(2026, 12, 13)),
    ("Anushree Natesh", 1000.0, 6, dt.date(2026, 12, 13)),
    ("Troy Cogdell", 1200.0, 6, dt.date(2026, 12, 13)),
    ("Brandon Allen", 1000.0, 5, dt.date(2026, 12, 13)),
]


#: Training Bonus for new starts (Maud's Loom 2026-12-10, from WE 12/13 on):
#: only reps on the NS list (New Starts box): week 1 = last week's board's box,
#: week 2 = the box the week before. On the DD week's board, "(Wk 2)" = their first paid week -> Total Apps +
#: Last Week's Apps; "(Wk 3)" = second week -> Total Apps only. 3+ apps = $300
#: on top of commission. Fewer = commission only. No $300 with a guarantee or a
#: T that week (commission as usual). A Training Bonus typed in wins.
TRAINING_FROM = dt.date(2026, 12, 13)
TRAINING_AMOUNT, TRAINING_APPS = 300.0, 3
#: tagged (Wk 2/3) on the board but not new starts — "they are special" (Maud 12/10)
TRAINING_SKIP = {"jay turnage", "amarea johnson", "aric dale", "kaniyah moore",
                 "khalil lofton", "mason odonnell", "nick whitehead"}
_WK_RE = re.compile(r"\(\s*wk\s*(\d+)\s*\)", re.I)


def _ns_box(sh, title):
    """Names in the New Starts boxes ("NS list") of one board."""
    from automations.terminated_reps import board as BD
    if not title:
        return set()
    grid = _grid(sh, title)
    lay = BD.find_layout(grid)
    return {_name_key(BD._cell(grid, r, lay.box_name_col)) for r in _box_rows(BD, grid, lay)}


def _training_bonus(b, sh, title, by_date, dd_sunday):
    from automations.terminated_reps import board as BD
    # Only new starts on the NS list (Maud 2026-12-16: Samajai Hoy showed "(Wk 2)"
    # but was never in a New Starts box): week 1 = the box on last week's
    # board, week 2 = the box the week before.
    ns = {1: _ns_box(sh, by_date.get(dd_sunday - dt.timedelta(days=7))),
          2: _ns_box(sh, by_date.get(dd_sunday - dt.timedelta(days=14)))}
    grid = _grid(sh, title)
    lay = BD.find_layout(grid)
    ti = _titles(BD, grid)
    c_now, c_last = ti.get("running week totals"), ti.get("last week's totals")
    if not c_now:
        print(f"!! {title}: no 'Running Week Totals' column — no Training Bonus")
        return
    for r in lay.roster_rows:
        raw = str(BD._cell(grid, r, lay.name_col) or "")
        m = _WK_RE.search(raw)
        key = _name_key(raw)
        if not m or m.group(1) not in ("2", "3") or not key or key in TRAINING_SKIP:
            continue
        week = int(m.group(1)) - 1
        if key not in ns[week]:
            continue
        apps = money(BD._cell(grid, r, c_now))
        if week == 1 and c_last:
            apps += money(BD._cell(grid, r, c_last))
        if key in b.guarantee or key in b.off or any(
                str(BD._cell(grid, r, c) or "").strip().lower() == "t"
                for c in _apps_cols(BD, grid, lay)):
            continue
        if apps >= TRAINING_APPS:
            b.training[key] = (TRAINING_AMOUNT, f"week {week}, {apps:g} apps")


def last_week_pay(sheet_id):
    """({name: Final Pay} of everyone paid, sheet title, {name: AT&T / Spectrum},
    {name: Team}) from last week's RH sheet."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    pay = _payout_ws(sh).get_values(value_render_option="UNFORMATTED_VALUE")
    c = _hcol(pay[0], "Final Pay") if pay else 0
    s = _hcol(pay[0], SOURCE_HEADER) if pay else 0
    src = {str(r[0]).strip(): str(r[s]).strip() for r in pay[1:]
           if len(r) > s and str(r[0]).strip() and str(r[s]).strip()}
    t = _hcol(pay[0], "Team") if pay else 0
    team = {str(r[0]).strip(): str(r[t]).strip() for r in pay[1:]
            if len(r) > t and str(r[0]).strip() and str(r[t]).strip()}
    return {str(r[0]).strip(): float(r[c]) for r in pay[1:]
            if len(r) > c and str(r[0]).strip() not in ("", "TOTAL")
            and isinstance(r[c], (int, float)) and r[c] > 0}, sh.title, src, team


def zero_pay_reps(board, have, last_paid):
    """{name: last week's pay or None} — reps with nothing this week that Maud
    wants to see in orange, to decide on a bonus (2026-12-23): leaders with no
    T on the board, and anyone paid last week. have: name keys already on the
    sheet. Held new starts have their own (purple) row."""
    canon = lambda k: BOARD_NICKNAMES.get(k, k)
    seen = {canon(k) for k in have} | {_name_key(n) for n in SALES_BELONG_TO}
    seen |= {canon(_name_key(n)) for n in NEVER_ORANGE}
    out = {}
    for name, amt in last_paid.items():
        k = canon(_name_key(name))
        if k not in seen and _name_key(name) not in board.held:
            seen.add(k)
            out[name] = amt
    for key, (level, _tab) in board.levels.items():
        if (level in LEADER_LEVELS or level == "mastermind") and canon(key) not in seen \
                and key not in board.t_marked and key not in board.off and key not in board.held:
            seen.add(canon(key))
            out[re.sub(r"\s*\([^)]*\)", "", board.names.get(key, key.title())).strip()] = None
    return out


def guarantee_for(key, board):
    """(amount, note) — the board's guarantee x days worked / 6, or (None, "")."""
    g = board.guarantee.get(key, (None, ""))[0]
    if not g:
        return None, ""
    days = board.worked.get(key)
    if days is None or days >= FULL_WEEK_DAYS:
        return g, ""
    return round(g * days / FULL_WEEK_DAYS, 2), f" ({days} of {FULL_WEEK_DAYS} days)"


def _apps_cols(BD, grid, lay):
    hdr = grid[lay.header_row - 1] if lay.header_row else []
    return [c for _wd, c1, c2 in lay.day_blocks for c in range(c1, c2 + 1)
            if c - 1 < len(hdr) and BD._norm(hdr[c - 1]) == "apps"]


#: DD bonus lines a rep with a T on the board never gets (Maud 2026-12-03:
#: Priscilla / Cherish Kickstart, Taryn Converged). They become no-rep lines
#: (the office keeps them -> PNL "Extra on DD").
NO_BONUS_IF_T = ("kickstart bonus", "converged bonus")
T_NOT_PAID = " (T — not paid)"
#: ... unless Maud says to pay it anyway for that DD week (rep -> DD Sunday).
T_BONUS_PAID = {"Ayodele Soneye": dt.date(2026, 12, 6)}
#: Always paid their commission (and DD bonuses), T on the board or not —
#: Maud 2026-12-17: Jordan Sullivan, every week.
ALWAYS_PAID = {"Jordan Sullivan"}


def _worked_sunday(BD, grid, lay):
    """Name keys with a roll call (not Off / X) on that board's Sunday."""
    hdr = grid[lay.header_row - 1] if lay.header_row else []
    rc = _roll_cols(BD, hdr, lay.day_blocks)
    block = next(((c1, c2) for wd, c1, c2 in lay.day_blocks if wd == 6), None)
    if not block:
        return set()
    txt = lambda r, c: str(BD._cell(grid, r, c) or "").strip().lower()
    return {_name_key(BD._cell(grid, r, lay.name_col)) for r in lay.roster_rows
            if txt(r, block[0]) not in OFF_MARKS
            and any(txt(r, c) not in ("", "off", "o-na")
                    for c in range(block[0], block[1] + 1) if c in rc)}


def _week1_names(BD, grid, lay):
    """Name keys in week 1 on this board: its New Starts box (they show as
    "(Wk 2)" on the next board), or tagged "(Wk 1)" (Maud 2026-12-29)."""
    out = {_name_key(BD._cell(grid, r, lay.box_name_col)) for r in _box_rows(BD, grid, lay)}
    for r in lay.roster_rows:
        raw = str(BD._cell(grid, r, lay.name_col) or "")
        m = _WK_RE.search(raw)
        if m and m.group(1) == "1":
            out.add(_name_key(raw))
    return out


def no_makeup_sunday(edited, board):
    """Take Sunday Owner's Pay off lines sold on a make-up Sunday, unless the
    code they're sold under was in its week 1. Run before the transfers."""
    n = 0
    for d in edited:
        day = _date(d["Sale Date"])
        if (day in MAKEUP_SUNDAYS and SUNDAY_NOTE in str(d[NOTE_COL] or "")
                and _name_key(d["Rep Full Name"]) not in board.week1.get(day, ())):
            d[NOTE_COL] = " · ".join(x for x in str(d[NOTE_COL]).split(" · ") if x != SUNDAY_NOTE)
            n += 1
    if n:
        print(f"   make-up Sunday: {n} line(s) at the rep's own %, no Sunday Owner's Pay")
    return n


def _day_counts(recs):
    """{(sale date, rep key, source): new internets} for the DAY_BONUS dates.
    Reads this week's records or an older sheet's Edited rows. Lines carried
    from last week were counted on that sheet; a 50% split counts once."""
    out = collections.Counter()
    for d in recs:
        day = _date(d["Sale Date"])
        note, prod = str(d[NOTE_COL] or ""), str(d["Product"]).strip()
        if day not in DAY_BONUS or "Carried from" in note or "New start 50% split" in note \
                or money(d["Total $ to ICD"]) <= 0:
            continue
        sp = prod.startswith("Spectrum ")
        if (d["Description"] == "ISOFee" and str(d["Order Type"]).strip().lower() == "internet"
                if sp else NEW_INTERNET.match(prod)):
            out[(day, _name_key(d["Rep Full Name"]), "Spectrum" if sp else "AT&T")] += 1
    return out


def day_bonuses(edited, earlier):
    """[(rep key, label, $)] owed this week: the bonus for every internet
    activated so far, less what the earlier sheets' count already paid.
    earlier: _day_counts of the RH sheets since that day."""
    out = []
    for k, n in sorted(_day_counts(edited).items()):
        day, rep, src = k
        label, tiers = DAY_BONUS[day]
        due = lambda c: max([v for q, v in tiers[src].items() if c >= q] or [0.0])
        total = n + earlier.get(k, 0)
        amt = due(total) - due(earlier.get(k, 0))
        if amt:
            out.append((rep, f"{label} bonus ({total} {src} internets)", amt))
    return out


def _earlier_day_counts(sunday):
    """_day_counts of every RH sheet from the bonus day's week up to last week."""
    from automations.commission_sheet import weekly_drop as W
    from automations.commission_sheet.drive_auth import service
    from automations.recruiting_report.fill import open_by_key
    out = collections.Counter()
    weeks = set()
    for day in DAY_BONUS:
        w = day + dt.timedelta(days=(6 - day.weekday()) % 7)
        if sunday <= w + dt.timedelta(days=7 * DAY_BONUS_WEEKS):
            while w < sunday:
                weeks.add(w)
                w += dt.timedelta(days=7)
    svc = service() if weeks else None
    for w in sorted(weeks):
        name = W.name_for(w)
        hits = [f for f in svc.files().list(
            q=f"name contains '{name}' and trashed=false and "
              "mimeType='application/vnd.google-apps.spreadsheet'",
            fields="files(id,name)", supportsAllDrives=True,
            includeItemsFromAllDrives=True).execute().get("files", [])
            if f["name"].strip() == name]
        if len(hits) != 1:
            raise RuntimeError(f"{len(hits)} sheets named {name!r}")
        v = open_by_key(hits[0]["id"]).worksheet(TAB_EDITED).get_values()
        out += _day_counts([dict(zip(v[0], r + [""] * len(v[0]))) for r in v[1:]])
    return out


def read_board(dd_sunday, run_date=None):
    from automations.terminated_reps import board as BD
    run_date = run_date or dt.date.today()
    this_sunday = run_date + dt.timedelta(days=(6 - run_date.weekday()) % 7)
    sh = BD.open_by_key(BD.SHEET_ID)
    tabs = BD.week_tabs(sh, run_date)
    by_date = dict(tabs)
    b = Board()

    # the last 2 boards, newest first: levels, LinkedIn, who's on them
    for d, title in [t for t in tabs if t[0] <= this_sunday][::-1][:BOARD_COUNT]:
        b.tabs.append(title)
        grid = _grid(sh, title)
        lay = BD.find_layout(grid)
        titles = _titles(BD, grid)
        lv_col, li_col = titles.get("leadership status"), titles.get("add applied to")
        g_col = titles.get("guarantee")
        gas_col = titles.get("gas bonus")
        team_col = titles.get("team")
        camp_col = titles.get("campaign")

        def _team(key, r):
            tm = str(BD._cell(grid, r, team_col) or "").strip() if team_col else ""
            if tm and key not in b.teams:
                b.teams[key] = tm
            cp = str(BD._cell(grid, r, camp_col) or "").strip() if camp_col else ""
            if cp and key not in b.campaigns:
                b.campaigns[key] = cp

        def _guarantee(key, r):
            amt = money(BD._cell(grid, r, g_col)) if g_col else 0.0
            if amt > 0 and key not in b.guarantee:
                b.guarantee[key] = (amt, title)
            gas = str(BD._cell(grid, r, gas_col) or "").strip() if gas_col else ""
            if gas and money(gas.split(" ")[0]) > 0 and key not in b.gas:
                b.gas[key] = (gas, title)
        for r in lay.roster_rows:
            key = _name_key(BD._cell(grid, r, lay.name_col))
            if not key:
                continue
            b.on_boards.add(key)
            _guarantee(key, r)
            _team(key, r)
            b.names.setdefault(key, _display(BD._cell(grid, r, lay.name_col)))
            if any(str(BD._cell(grid, r, c) or "").strip().lower() == "t"
                   for c in _apps_cols(BD, grid, lay)):
                b.t_marked.add(key)
            level = BD._norm(BD._cell(grid, r, lv_col)) if lv_col else ""
            if level and key not in b.levels:
                b.levels[key] = (level, title)
            elif (level and level in LEVEL_ORDER and b.levels[key][0] in LEVEL_ORDER
                  and LEVEL_ORDER.index(level) > LEVEL_ORDER.index(b.levels[key][0])):
                b.levels[key] = (level, title)     # higher on the other board
            if li_col and "linkedin" in BD._norm(BD._cell(grid, r, li_col)).replace(" ", ""):
                b.linkedin.setdefault(key, title)
        for r in _box_rows(BD, grid, lay):
            key = _name_key(BD._cell(grid, r, lay.box_name_col))
            b.on_boards.add(key)
            b.in_box.add(key)
            _guarantee(key, r)
            _team(key, r)
            b.names.setdefault(key, _display(BD._cell(grid, r, lay.box_name_col)))
            if li_col and "linkedin" in BD._norm(BD._cell(grid, r, li_col)).replace(" ", ""):
                b.linkedin.setdefault(key, title)

    if dd_sunday >= TRAINING_FROM and by_date.get(dd_sunday):
        _training_bonus(b, sh, by_date[dd_sunday], by_date, dd_sunday)

    # lost leadership pay: the DD week's board
    title = by_date.get(dd_sunday)
    if title:
        grid = _grid(sh, title)
        lay = BD.find_layout(grid)
        sat = dd_sunday - dt.timedelta(days=1)
        hdr = grid[lay.header_row - 1] if lay.header_row else []
        app_cols = [c for _wd, c1, c2 in lay.day_blocks for c in range(c1, c2 + 1)
                    if c - 1 < len(hdr) and BD._norm(hdr[c - 1]) == "apps"]
        rc = _roll_cols(BD, hdr, lay.day_blocks)
        # a holiday this week that was made up on an earlier Sunday
        made_up = {hol: s for s, hol in MAKEUP_SUNDAYS.items()
                   if 0 <= (dd_sunday - hol).days < 7 and by_date.get(s)}
        holidays, makeup = set(made_up), []
        for bad in roll_call_problems(BD, grid, lay, {h.weekday() for h in holidays}):
            print(f"!! {title} — {bad} — check days worked and late Saturdays")
        for s in made_up.values():
            g_ = _grid(sh, by_date[s])
            makeup.append((g_, BD.find_layout(g_)))
        for r in lay.roster_rows:
            key = _name_key(BD._cell(grid, r, lay.name_col))
            if key and app_cols:
                days = [str(BD._cell(grid, r, c) or "").strip().lower() for c in app_cols]
                b.apps[key] = int(sum(money(d) for d in days if d not in OFF_MARKS))
                # a day counts as worked if its Apps isn't T / X and anything
                # (apps, knocks, talk-to's…) is filled in for it
                worked, offs = 0, set()
                for (_wd, c1, c2), d in zip(lay.day_blocks, days):
                    if d in OFF_MARKS:
                        offs.add(d.upper())
                    elif any(str(BD._cell(grid, r, c) or "").strip()
                             for c in range(c1, c2 + 1) if c not in rc):
                        worked += 1
                # T all week, or T and X mixed = not paid; X alone is still
                # paid (Maud 2026-11-24)
                # days worked for the guarantee = days with a roll call mark
                # (Here / Late / STF…) whose Apps isn't X / T — Maud
                # 2026-12-03: Lance 5 of 6 days, Jason 3 (his X days don't count)
                b.worked[key] = sum(1 for (_wd, c1, c2), d in zip(lay.day_blocks, days)
                                    if d not in OFF_MARKS
                                    # Off / O-NA roll call: not a day worked
                                    and any(str(BD._cell(grid, r, c) or "").strip().lower()
                                            not in ("", "off", "o-na")
                                            for c in range(c1, c2 + 1) if c in rc)
                                    and dd_sunday - dt.timedelta(days=6 - _wd) not in holidays)
                b.worked[key] += sum(key in _worked_sunday(BD, g_, l_) for g_, l_ in makeup)
                if "T" in offs and not worked:
                    kinds = "/".join(sorted(offs, reverse=True))
                    b.off[key] = f"{kinds} all week — not paid"
            marks = _late_marks(BD, grid, lay, r) if key else []
            # Only Late on SATURDAY costs leadership pay; Late 2x+ is still
            # shown in Level / Note but pay stays (Maud 2026-11-30).
            if 5 in marks:
                b.late[key] = "Late Sat" + (
                    f" · Late {len(marks)}x" if len(marks) >= 2 else "")
                b.late_sat.add(key)
            elif len(marks) >= 2:
                b.late[key] = f"Late {len(marks)}x"
    else:
        print(f"!! no board tab for WE {_md(dd_sunday)} — lateness not checked")
    b.dd_sunday = dd_sunday
    for s in MAKEUP_SUNDAYS:
        if by_date.get(s) and 0 <= (dd_sunday - s).days <= 7 * DAY_BONUS_WEEKS:
            g_ = _grid(sh, by_date[s])
            b.week1[s] = _week1_names(BD, g_, BD.find_layout(g_))
    # T / X all week, but it's their FIRST paycheck: still paid (Maud 2026-12-02,
    # Priscilla) — only that one; the next week they're unpaid again.
    if b.off:
        try:
            before = paid_before(dd_sunday)
            for key in [k for k in b.off if k not in before]:
                b.first_pay[key] = b.off.pop(key)
        except Exception as e:                          # noqa: BLE001
            print(f"!! couldn't check first paychecks on the PNL ({type(e).__name__}: {e})")

    # Reps missing from the DD week's board: the NEXT board's "LAST WEEK'S
    # TOTALS" block has their Apps for the DD week (col P on WE 11.29; Maud
    # 2026-11-24: "usually the totals will be on the correct board").
    title = by_date.get(dd_sunday + dt.timedelta(days=7))
    if title:
        grid = _grid(sh, title)
        lay = BD.find_layout(grid)
        top = grid[0] if grid else []
        start = next((i for i, v in enumerate(top, 1)
                      if "last week" in BD._norm(v)), None)
        hdr = grid[lay.header_row - 1] if lay.header_row else []
        col = next((c for c in range(start or 0, len(hdr) + 1)
                    if start and BD._norm(hdr[c - 1]) == "apps"), None)
        if col:
            for r in lay.roster_rows:
                key = _name_key(BD._cell(grid, r, lay.name_col))
                v = BD._cell(grid, r, col)
                v = "" if v is None else str(v).strip()      # 0 is a real 0
                if key and v and v.lower() not in OFF_MARKS:
                    b.last_week_apps[key] = int(money(v))

    # new starts held: the New Starts box on the DD week's own board
    title = by_date.get(dd_sunday - dt.timedelta(days=NEW_START_LAG_DAYS))
    if title:
        b.held_tab = title
        grid = _grid(sh, title)
        lay = BD.find_layout(grid)
        b.held = {_name_key(BD._cell(grid, r, lay.box_name_col))
                  for r in _box_rows(BD, grid, lay)}
    else:
        print("!! no board tab for the DD week — no new starts held")
    for rep_, amt, days, week in GUARANTEE_SET:
        if week == dd_sunday:
            k = _name_key(rep_)
            b.guarantee[k] = (amt, "set by Maud")
            b.worked[k] = days
            b.held.discard(k)                     # a guarantee is never held
    for rep_, days, week in DAYS_SET:
        if week == dd_sunday:
            b.worked[_name_key(rep_)] = days
    for rep_ in ALWAYS_PAID:                      # T doesn't stop their pay
        k = _name_key(rep_)
        b.off.pop(k, None)
        b.t_marked.discard(k)
    return b


def gas_for(rep, board, apps):
    """Gas bonus $ from the board's DX text, or None. apps: {key: distinct customers}."""
    key = _name_key(rep)
    if key not in board.gas:
        return None
    m = GAS_RULE.search(board.gas[key][0])
    if not m:
        return None
    need = int(m.group(2)) if m.group(2) else 0
    return money(m.group(1)) if apps.get(key, 0) >= need else None


def read_pending(csv_path=None, log=print):
    """({rep key: [line dict]}, 'through m/d') from Lucy's Order Log — every
    line that isn't Active/Posted (Pending, Shipped, Scheduled, Cancelled,
    Disconnected…). Downloads Raf's Order Log crosstab unless a csv is given."""
    import tempfile
    from automations.uploaded import order_log as OL
    if not csv_path:
        log("   downloading Lucy's Order Log (Tableau ATT Tracker 2.1 - D2D)…")
        csv_path = OL.download_order_log_crosstab(
            Path(tempfile.mkdtemp(prefix="order_log_")) / "order_log.csv",
            verbose=False)
    df = OL._load_and_clean(Path(csv_path))
    out = collections.defaultdict(list)
    last = None
    for rec in df.to_dict("records"):
        rep_ = str(rec.get("Rep") or "").strip()
        d = _date(rec.get("Order Date"))
        if d and (last is None or d > last):
            last = d
        if not rep_ or rep_.lower() == "nan" or OL._pdc_code(rec.get("Status")) is None:
            continue
        line = {c: ("" if str(rec.get(c)) in ("nan", "NaT", "None") else rec.get(c))
                for c in PENDING_COLS}
        line["Package"] = re.sub(r"\s*-\s*nan$", "", str(line["Package"] or ""))
        line["Customer Phone"] = _phone(line["Customer Phone"])
        out[_name_key(rep_)].append(line)
    for k in out:
        # still in flight first, then Disconnected, then Cancelled
        out[k].sort(key=lambda r: ("PDC".index(OL._pdc_code(r["Status"])),
                                   OL._status_sort_key(r["Status"]),
                                   _date(r["Order Date"]) or dt.date.min))
    return dict(out), (f"through {last.month}/{last.day}" if last else "")


def _phone(v):
    """2145551234 / 2145551234.0 / (214) 555-1234 -> (214) 555-1234."""
    d = re.sub(r"\D", "", re.sub(r"\.0$", "", str(v or "").strip()))
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 else str(v or "").strip()


#: Spectrum Order Log status -> P / D / C; Installed = paid, not listed.
SPECTRUM_PDC = {"Pending": "P", "Pending Usage": "P", "Disconnect": "D", "Canceled": "C"}


def _pdc(status):
    from automations.uploaded import order_log as OL
    st = str(status or "").strip()
    return SPECTRUM_PDC.get(st) or OL._pdc_code(st)


def read_spectrum_pending(board, recs=None, log=print):
    """({rep key: [line dict]}, 'through m/d') from Lucy's Spectrum Order Log
    (Tableau Charter D2D Sales Metrics -> Order Log, Maud 2026-12-03): the
    Pending / Disconnect / Canceled lines, same columns and colors as the
    AT&T ones, Package prefixed "Spectrum ". Names matched to the board."""
    import datetime as _dt
    from automations.commission_sheet.names import match_person
    if recs is None:
        from automations.spectrum_order_log import run as S
        log("   pulling Lucy's Spectrum Order Log (Tableau Charter D2D Sales Metrics)…")
        f, rows = S.pull(_dt.date.today())
        recs = S.shape(f, rows)
    known = sorted({re.sub(r"\s*\([^)]*\)", "", n).strip() for n in board.names.values()})
    out, seen, last = collections.defaultdict(list), {}, None
    for rec in recs:
        rep_ = str(rec.get("Rep") or "").strip()
        d = _date(rec.get("Sale Date"))
        if d and (last is None or d > last):
            last = d
        st = str(rec.get("Status") or "").strip()
        if not rep_ or st not in SPECTRUM_PDC:
            continue
        if rep_ not in seen:
            seen[rep_] = match_person(rep_, known)[0] or rep_
        out[_name_key(seen[rep_])].append({
            "Order Date": rec.get("Sale Date") or "", "Customer Name": rec.get("Customer Name") or "",
            "Customer Phone": "",
            "Package": "Spectrum " + str(rec.get("Package") or "").strip(),
            "Product Type": rec.get("Product Type") or "", "Status": st,
            "Install Date": "", "Activation Date": ""})
    return dict(out), (f"through {last.month}/{last.day}" if last else "")


#: Faded versions of the Order Log's status colors (Maud 2026-11-24).
#: Spectrum's Canceled / Disconnect get the same red (Maud 2026-12-03).
PENDING_RED = {"Cancelled", "Disconnected", "Pending Valid Payment", "Porting Issue",
               "Canceled", "Disconnect"}
PENDING_ORANGE = {"Delivered"}


def _status_fill(status):
    st = str(status or "").strip()
    hexc = ("FCE4E4" if st in PENDING_RED else
            "FDEBD9" if st in PENDING_ORANGE else "FFF8DC")
    return PatternFill("solid", fgColor=hexc)


def rule_for(rep, board):
    """(pct, kind, note in E, lost-leadership reason for F, level pct if leader).

    kind: 'held' | 'missing' | 'leader' | 'set'."""
    pct, kind, note, lost, lvl = _rule_for(rep, board)
    why = getattr(board, "first_pay", {}).get(_name_key(rep))
    if why:
        note = f"{note} · First paycheck ({why.split(' — ')[0]})"
    return pct, kind, note, lost, lvl


def _rule_for(rep, board):
    key = _name_key(rep)
    if key in board.off:                         # T / X all week: nothing paid
        return None, KIND_MISSING, board.off[key], "", None
    if rep in NO_COMMISSION or key in {_name_key(n) for n in NO_COMMISSION}:
        return 0.0, "set", "Base pay + bonus (no commission)", "", None
    if key in board.held and key not in board.guarantee:
        return None, KIND_HELD, NOTE_HELD, "", None
    fixed = {_name_key(n): p for n, p in SET_PCT.items()}
    if key in fixed:
        return fixed[key], "set", f"Set {fixed[key]:.0%}", "", None
    until = {_name_key(n): v for n, v in SPECIAL_PCT_UNTIL.items()}
    dds = getattr(board, "dd_sunday", None)
    if key in until and dds and dds <= until[key][1]:
        return until[key][0], "set", f"Special deal (through WE {_md(until[key][1])})", "", None
    specials = {_name_key(n): p for n, p in SPECIAL_PCT.items()}
    if key in specials:
        return specials[key], "set", "Special deal", "", None
    if key in board.linkedin:
        return LINKEDIN_PCT, "set", "LinkedIn", "", None
    if key in board.levels:
        level, tab = board.levels[key]
        note = level.title()
        if level not in LEVEL_PCT:
            return None, KIND_MISSING, f"{level.title()} — no % for this level", "", None
        pct = LEVEL_PCT[level]
        if level in LEADER_LEVELS:
            # apps from the DD week's board; not on that board -> their DD
            # customers, marked "(DD)" (Maud 2026-11-24: every Level 1-3 shows apps)
            src = ""
            if key in board.apps:
                n = board.apps[key]
            elif key in board.last_week_apps:    # next board's last-week totals
                n = board.last_week_apps[key]
            else:
                n, src = board.dd_apps.get(key, 0), " (DD)"
            pct = next((p for need, p in LEADER_APP_TIERS if n >= need), pct)
            note += f" · {n} app{'s' if n != 1 else ''}{src}"
            late = board.late.get(key, "")
            if late and key not in board.late_sat:   # shown, but no pay lost
                return pct, "leader", f"{note} · {late}", "", pct
            return pct, "leader", note, late, pct
        return pct, "set", note, "", None
    if key in board.in_box:
        return None, KIND_MISSING, "New Starts box — no level", "", None
    if key in {_name_key(n) for n in ALWAYS_PAID}:
        # off the last 2 boards but sales still coming in (Maud 2026-12-17:
        # Jordan Sullivan gets his commission "even next weeks") -> Entry Level %
        return LEVEL_PCT["entry level"], "set", "Entry Level (off the board, always paid)", "", None
    return None, KIND_MISSING, NOTE_NOT_ON, "", None


_APPS_RE = re.compile(r" · (\d+) apps?( \(DD\))?")


def split_apps(note, key, board):
    """(Apps cell, Level / Note without the app count) — the count is its own
    column before Level / Note (Maud 2026-12-03). Level 1-3: the count their %
    used ("6", or "6 (DD)" when counted from their DD customers); everyone
    else: the DD week's board Apps, blank when not on that board."""
    m = _APPS_RE.search(note or "")
    if m:
        n = int(m.group(1))
        return (f"{n} (DD)" if m.group(2) else n), (note[:m.start()] + note[m.end():])
    return board.apps.get(key), note


#: board spellings of owners' names (the board says "Bas", "MJ"…)
BOARD_NICKNAMES = {"bas el hassan": "bas", "basil elhassan": "bas", "amjad malhas": "mj",
                   "algemar kennel": "algemar"}


def campaign_for(board, name):
    """AT&T / Spectrum from the board's "Campaign" column, for a rep with no
    DD lines (Maud 2026-12-09: Jayden Reeves is Spectrum). '' if not found."""
    key = _name_key(name)
    v = getattr(board, "campaigns", {}).get(key) or getattr(board, "campaigns", {}).get(
        BOARD_NICKNAMES.get(key, ""), "")
    low = v.lower()
    if "spectrum" in low or "charter" in low:
        return "Spectrum"
    if "at" in low.replace("&", "") or "fiber" in low:
        return "AT&T"
    return v


def team_for(board, name):
    """Sales-board Team for a payout-tab name ('' if not found)."""
    key = _name_key(name)
    if key in board.teams:
        return board.teams[key]
    nick = BOARD_NICKNAMES.get(key)
    if nick and nick in board.teams:
        return board.teams[nick]
    try:
        from automations.commission_sheet.names import match_person
        m = match_person(name, [board.names[k] for k in board.teams if k in board.names])[0]
    except Exception:                             # noqa: BLE001
        m = None
    return board.teams.get(_name_key(m), "") if m else ""


# --- carry-over -------------------------------------------------------------
def _hcol(head, h):
    """0-based column of header h on a payout tab — sheets made before the
    Team column (11/24) have everything one column to the left."""
    hs = [str(x).strip() for x in head]
    for name in (h, PAYOUT_OLD_HEADERS.get(h)):
        if name and name in hs:
            return hs.index(name)
    return PAYOUT_HEADERS.index(h) - sum(1 for x in (SOURCE_HEADER, "Team", APPS_HEADER)
                                             if x not in hs and PAYOUT_HEADERS.index(x) < PAYOUT_HEADERS.index(h))


def carried_lines(sheet_id):
    """Last week's held new starts' sales, from last week's RH sheet."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    pay = _payout_ws(sh).get_values(value_render_option="UNFORMATTED_VALUE")
    e = _hcol(pay[0], "Level / Note") if pay else 4
    held = {r[0] for r in pay[1:] if len(r) > e and str(r[e]).startswith("New start")}
    if not held:
        return [], sh.title
    m = re.search(r"RH (\d+)\.(\d+)", sh.title)
    label = f"Carried from WE {m.group(1)}.{m.group(2)}" if m else "Carried from last week"
    out = []
    for r in sh.worksheet(TAB_EDITED).get_values(value_render_option="FORMATTED_VALUE")[1:]:
        if r and r[0] in held:
            r = list(r) + [""] * (len(EDITED_COLS) - len(r))
            rec = {lbl: r[i] for i, (lbl, _) in enumerate(EDITED_COLS)}
            rec["Total $ to ICD"] = money(rec["Total $ to ICD"])
            rec[NOTE_COL] = _add_note(rec[NOTE_COL], label)
            out.append(rec)
    return out, sh.title


def carried_customer_bonus(sheet_id):
    """{rep: $} — held new starts' Customer Bonus on last week's sheet, paid
    with their carried sales this week."""
    from automations.recruiting_report.fill import open_by_key
    pay = _payout_ws(open_by_key(sheet_id)).get_values(
        value_render_option="UNFORMATTED_VALUE")
    if not pay or "Customer Bonus" not in pay[0]:
        return {}
    c = pay[0].index("Customer Bonus")
    e = _hcol(pay[0], "Level / Note")
    out = {}
    for r in pay[1:]:
        if len(r) > c and str(r[e]).startswith("New start") and money(r[c]):
            out[r[0]] = money(r[c])
    return out


# --- styling ----------------------------------------------------------------
def product_fills(products):
    """One blue per product: hues spread from teal-blue to periwinkle, light and
    mid tints alternating so neighbouring products read as different. Black
    text stays readable on every shade."""
    from automations.commission_sheet.credico import PRODUCT_PREFIX
    every = sorted({(p or "").strip() for p in products}, key=str.lower)
    fills = {}
    # ATT: blues (teal to periwinkle); Spectrum: purples (Maud 2026-12-02)
    for names, lo, span in (([x for x in every if not x.startswith(PRODUCT_PREFIX)], 190, 40),
                            ([x for x in every if x.startswith(PRODUCT_PREFIX)], 268, 34)):
        n = max(len(names) - 1, 1)
        for i, name in enumerate(names):
            hue = (lo + span * i / n) / 360
            light = (0.93, 0.85, 0.78)[i % 3]
            r, g, b = colorsys.hls_to_rgb(hue, light, 0.62)
            fills[name] = PatternFill("solid", fgColor="%02X%02X%02X" % (
                round(r * 255), round(g * 255), round(b * 255)))
    return fills


def _box(ws, r1, r2, c1, c2):
    """Center + border every cell in the block."""
    for row in ws.iter_rows(min_row=r1, max_row=r2, min_col=c1, max_col=c2):
        for c in row:
            c.alignment, c.border = CENTER, BORDER


def _header_row(ws, row, c1, c2):
    for c in next(ws.iter_rows(min_row=row, max_row=row, min_col=c1, max_col=c2)):
        c.font, c.fill = HEAD, HEAD_FILL


def _fill_by_product(ws, r1, r2, ncols, product_col, fills):
    for row in ws.iter_rows(min_row=r1, max_row=r2, min_col=1, max_col=ncols):
        f = fills.get((row[product_col - 1].value or "").strip())
        if f:
            for c in row:
                c.fill = f


#: the whole workbook's text size (Maud 2026-12-03); rows already bigger
#: (rep name 14, Total Payout / Final Pay 13) keep their size
BASE_FONT = 12


def base_font(wb, size=BASE_FONT):
    """Every cell with text smaller than `size` (or no size) -> `size`."""
    for ws in wb.worksheets:
        # empty cells too, so what's typed in later is 12 as well; the Extra
        # Payouts entry rows go further down than anything written there
        last = max(ws.max_row, EXTRA_ROWS + 1 if ws.title == TAB_EXTRA else 0)
        for row in ws.iter_rows(min_row=1, max_row=last, max_col=ws.max_column):
            for c in row:
                f = c.font
                if f is None or not f.sz or f.sz < size:
                    nf = copy(f)
                    nf.sz = size
                    c.font = nf


def style_workbook(wb):
    """Centered text, borders on every table, navy headers, rows shaded by
    product; payout rows colored by rule. Works on a fresh build or on an
    existing workbook of this shape."""
    ed = wb[TAB_EDITED]
    ncol = sum(1 for c in ed[1] if c.value not in (None, ""))
    fills = product_fills(ed.cell(r, 4).value for r in range(2, ed.max_row + 1))
    _header_row(ed, 1, 1, ncol)
    _fill_by_product(ed, 2, ed.max_row, ncol, 4, fills)
    _box(ed, 1, ed.max_row, 1, ncol)

    wr = wb[TAB_PAYOUT]
    last = wr.max_row
    while last > 1 and wr.cell(last, 1).value in (None, ""):
        last -= 1
    pcols = 5                                   # every titled column in row 1
    while wr.cell(1, pcols + 1).value not in (None, "") and pcols < len(PAYOUT_HEADERS):
        pcols += 1
    _header_row(wr, 1, 1, pcols)
    for r in range(2, last + 1):
        e = str(wr.cell(r, PC["Level / Note"]).value or "") if pcols >= PC["Level / Note"] else ""
        row_fill = None
        if str(wr.cell(r, 1).value).strip().upper() == "TOTAL":
            row_fill = LABEL_FILL
        elif e.startswith("New start"):
            row_fill = HELD_FILL
        elif e == NOTE_EXTRA:
            row_fill = EXTRA_FILL
        elif (pcols >= PC["Guarantee"] and wr.cell(1, PC["Guarantee"]).value == "Guarantee"
              and wr.cell(r, PC["Guarantee"]).value not in (None, "", 0)
              and not e.startswith("LinkedIn")):
            row_fill = GUARANTEE_FILL           # has a guarantee (even with no %, Troy 12/10)
        elif pcols < PC["Level / Note"] and wr.cell(r, PC["Commission %"]).value in (None, ""):
            row_fill = MISSING_FILL             # no % yet (orange is a rule below)
        if row_fill:
            for c in range(1, pcols + 1):
                wr.cell(r, c).fill = row_fill
        is_total = str(wr.cell(r, 1).value).strip().upper() == "TOTAL"
        # A colored row (purple / orange / green / grey / TOTAL) keeps its color
        # all the way across; yellow and grey only on plain rows (Maud 11/24).
        if not row_fill:
            for c in INPUT_COLS:                  # typed in: light yellow
                if c <= pcols:
                    wr.cell(r, c).fill = INPUT_FILL
        if pcols >= FINAL_COL and wr.cell(1, FINAL_COL).value == "Final Pay":
            fc = wr.cell(r, FINAL_COL)            # Final Pay stands out
            fc.font = Font(bold=True)
            if not row_fill:
                fc.fill = FINAL_FILL
        if not row_fill or is_total:              # not in Final Pay: own color
            for hd in NOT_IN_FINAL:
                if pcols >= PC[hd] and wr.cell(1, PC[hd]).value == hd:
                    wr.cell(r, PC[hd]).fill = NOT_IN_FINAL_FILL
    for hd in NOT_IN_FINAL:
        if pcols >= PC[hd] and wr.cell(1, PC[hd]).value == hd:
            wr.cell(1, PC[hd]).fill = NOT_IN_FINAL_HEAD
    _box(wr, 1, last, 1, pcols)
    if pcols >= PC[PROFIT] and wr.cell(1, PC[PROFIT]).value == PROFIT:
        rng = f"{PL[PROFIT]}2:{PL[PROFIT]}{last}"         # before the pink row rule
        wr.conditional_formatting.add(rng, CellIsRule(operator="greaterThan", formula=["0"],
                                                      fill=PROFIT_UP, stopIfTrue=True))
        wr.conditional_formatting.add(rng, CellIsRule(operator="lessThan", formula=["0"],
                                                      fill=PROFIT_DOWN, stopIfTrue=True))
    if pcols >= PC["Level / Note"]:
        # Orange = nothing paid this week AND off the last 2 boards or X / T all
        # week; clears by itself once a % or a bonus is typed in. Leaders and
        # reps paid last week who get $0 stay white (Maud 2026-12-30).
        nt = f'${PL["Level / Note"]}2'
        wr.conditional_formatting.add(
            f"A2:{get_column_letter(pcols)}{last}",
            FormulaRule(formula=[f'AND($A2<>"",$A2<>"TOTAL",N(${PL["Final Pay"]}2)=0,'
                                 f'OR(LEFT({nt},{len(NOTE_NOT_ON)})="{NOTE_NOT_ON}",'
                                 f'LEFT({nt},10)="T all week",LEFT({nt},10)="X all week",'
                                 f'LEFT({nt},12)="X/T all week"))'],
                        fill=MISSING_FILL, stopIfTrue=True))
    if pcols >= PC["Lost Leadership Pay"]:
        # Lost leadership pay — auto-filled or typed in — turns the row pink.
        wr.conditional_formatting.add(
            f"A2:{get_column_letter(pcols)}{last}",
            FormulaRule(formula=[f'AND(LEFT(${PL["Lost Leadership Pay"]}2,4)="Lose",$A2<>"TOTAL")'],
                        fill=LOST_FILL,
                        stopIfTrue=True))

    for name in (TAB_EXTRA, TAB_CHECK):
        if name in wb.sheetnames:
            x = wb[name]
            w = sum(1 for c in x[1] if c.value not in (None, ""))
            _header_row(x, 1, 1, w)
            _box(x, 1, x.max_row, 1, w)
            if name == TAB_EXTRA:
                for row in x.iter_rows(min_row=2, max_row=x.max_row, max_col=w):
                    for c in row:
                        c.fill = INPUT_FILL

    for ws in wb.worksheets:
        if ws.title in NOT_REP_TABS:
            continue
        top = 1
        while ws.cell(top + 1, 1).value not in (None, ""):
            top += 1
        hdr = top + 2
        for r in range(1, top + 1):               # the top block, back to back
            label = str(ws.cell(r, 1).value or "")
            kind = _top_kind(r, label)
            fa, fb, color, size = TOP_LOOK[kind]
            for c, fill in ((1, fa), (2, fb)):
                cell = ws.cell(r, c)
                cell.alignment = CENTER
                cell.border = BORDER
                if fill:
                    cell.fill = PatternFill("solid", fgColor=fill)
                cell.font = Font(bold=(c == 1 or kind != "plain" and kind != "extra"),
                                 size=size, color=color)
            fmt = _top_fmt(label)
            if fmt and r > 1:
                ws.cell(r, 2).number_format = fmt
        ws.row_dimensions[1].height = 24
        pend = next((r for r in range(hdr, ws.max_row + 1)
                     if str(ws.cell(r, 1).value or "").startswith(PENDING_BANNER)), None)
        end = (pend - 2) if pend else ws.max_row
        tot = end if end > hdr and ws.cell(end, 8).value == LINES_TOTAL else None
        if tot:
            end -= 1
        if end >= hdr:                            # sales header, then sales
            _header_row(ws, hdr, 1, ncol - 1)
            _fill_by_product(ws, hdr + 1, end, ncol - 1, 3, fills)
            _box(ws, hdr, end, 1, ncol - 1)
        if tot:                                   # the Total row, bold
            for c in (8, 9):
                ws.cell(tot, c).font = Font(bold=True)
                ws.cell(tot, c).fill = FINAL_FILL
                ws.cell(tot, c).border = BORDER
                ws.cell(tot, c).alignment = CENTER
        if pend:                                  # Order Log pendings
            n = len(PENDING_COLS)
            ws.merge_cells(start_row=pend, start_column=1, end_row=pend, end_column=n)
            b = ws.cell(pend, 1)
            b.fill = PatternFill("solid", fgColor="FF000000")
            b.font = Font(bold=True, color="FFFFFF")
            b.alignment = CENTER
            if ws.max_row > pend:
                for c in range(1, n + 1):
                    hc = ws.cell(pend + 1, c)
                    hc.fill = PatternFill("solid", fgColor="BFBFBF")
                    hc.font = Font(bold=True)
                si = PENDING_COLS.index("Status") + 1
                for r in range(pend + 2, ws.max_row + 1):
                    f = _status_fill(ws.cell(r, si).value)
                    for c in range(1, n + 1):
                        ws.cell(r, c).fill = f
                        ws.cell(r, c).alignment = CENTER
            _box(ws, pend, ws.max_row, 1, n)

    for name in (TAB_RAW, OLD_TAB_RAW, TAB_RAW_SPECTRUM):
        if name in wb.sheetnames:
            raw = wb[name]
            _header_row(raw, 1, 1, raw.max_column)
            _box(raw, 1, raw.max_row, 1, raw.max_column)


def require_raw(wb, expected_rows=None):
    """Every workbook this makes keeps a Raw tab with the untouched Tableau
    rows (Maud 2026-11-23: "always keep a tab with the Raw data"). Refuse to
    save without it."""
    name = TAB_RAW if TAB_RAW in wb.sheetnames else OLD_TAB_RAW
    if name not in wb.sheetnames:
        raise RuntimeError("no Raw tab - refusing to save without the raw data")
    have = wb[name].max_row - 1
    if have < 1 or (expected_rows is not None and have != expected_rows):
        raise RuntimeError(f"Raw tab has {have} data rows, expected "
                           f"{expected_rows if expected_rows is not None else '1+'}")


def restyle(src, out):
    """Apply the new header names + styling to an already-built workbook,
    keeping every value, formula and typed % as it is."""
    wb = load_workbook(src)
    for ws in wb.worksheets:
        if ws.title in (TAB_RAW, OLD_TAB_RAW, TAB_RAW_SPECTRUM):
            continue
        for row in (1, 6):
            for c in ws[row]:
                if isinstance(c.value, str) and c.value.strip() in OLD_HEADERS:
                    c.value = OLD_HEADERS[c.value.strip()]
    style_workbook(wb)
    require_raw(wb)
    wb.save(out)
    print(f"restyled -> {out}")


# --- build ------------------------------------------------------------------
def dd_sunday(raw, ix):
    """Week-ending Sunday of the DD rows (DD week is the Saturday)."""
    c = collections.Counter(r[ix["cl.DD Week"]] for r in raw if r[ix["cl.DD Week"]])
    if not c:
        return None
    week = _date(c.most_common(1)[0][0])
    return week + dt.timedelta(days=(6 - week.weekday()) % 7)


def _is_new_start(name, board):
    k = _name_key(name)
    lvl = (board.levels.get(k) or ("",))[0]
    return k in board.held or k in board.in_box or lvl in ("in training", "entry level")


#: 50% splits where the other rep has no % (left): the "Your Name" rep still
#: gets half, at their OWN %; the other half stays unpaid (orange) under the
#: rep who left. (rep who left, DD Sunday) — only when Maud says so (2026-12-22).
SPLIT_HALF_OWN_PCT = {("elizabeth palacios", dt.date(2026, 12, 20))}


#: reps who left but still get their half of a 50% split, at the other rep's %
#: (Maud 2026-12-23: Nchima, on the sales shared with Pranish).
SPLIT_LEFT_STILL_PAID = {"nchima chanda"}


def _apply_ns_splits(ns_splits, edited, board, cust_bonus, checks):
    """50% split with a new start (Maud 2026-11-30): each DD line is cut in
    half — the leader keeps one half (paid at their % as usual), the new start
    gets the other half as Revenue Brought In, tagged so it's left out of their
    Commission, and is paid the LEADER's % on it as a customer-bonus line.
    Returns the new start's half-lines to add to Edited."""
    from automations.commission_sheet import pct_transfers as T
    out = []
    for hits, a, dd_rep, nsm, row in ns_splits:
        pair = [a, dd_rep]
        if nsm and _name_key(nsm) in {_name_key(x) for x in pair}:
            ns = nsm
        elif _is_new_start(dd_rep, board) and not _is_new_start(a, board):
            ns = dd_rep
        else:
            ns = a                                 # "Your Name" = the new start
        leader = dd_rep if ns == a else a
        if _name_key(leader) in SPLIT_LEFT_STILL_PAID:
            ns, leader = leader, ns
        pct, kind, _n, lost, _l = rule_for(leader, board)
        lp = LOST_LEADERSHIP_PCT if lost else pct
        own = lp is None and (_name_key(leader),
                              getattr(board, "dd_sunday", None)) in SPLIT_HALF_OWN_PCT
        if lp is None and not own:
            checks.append(row + [f"50% split: {leader} has no % on the board — "
                                 "split not applied, do it by hand"])
            continue
        half_total = 0.0
        for i in hits:
            d = edited[i]
            amt = float(d["Total $ to ICD"] or 0)
            half = round(amt / 2, 2)
            rec = dict(d)
            d["Total $ to ICD"] = round(amt - half, 2)
            d["Rep Full Name"] = leader
            d[NOTE_COL] = _add_note(d[NOTE_COL], f"{T.LEADER_SPLIT_TAG} with {ns}")
            rec["Total $ to ICD"] = half
            rec["Rep Full Name"] = ns
            # own %: not tagged NS_SPLIT_TAG, so it counts in their Commission
            rec[NOTE_COL] = _add_note(rec[NOTE_COL], (
                f"50% split with {leader} — paid at own %" if own
                else f"{T.NS_SPLIT_TAG} with {leader} — paid at {lp:.0%}"))
            out.append(rec)
            half_total += half
        cust = str(row[4]).title()
        if own:
            print(f"   transfer 50% split {cust}: {ns} gets ${half_total:,.2f} revenue at "
                  f"their own %; {leader}'s half stays unpaid")
            continue
        pay = round(half_total * lp, 2)
        cust_bonus[_name_key(ns)].append((f"{cust} 50% split w/ {leader} ({lp:.0%})", pay))
        print(f"   transfer 50% split {cust}: {leader} + {ns}, each ${half_total:,.2f} "
              f"revenue, {ns} paid ${pay:,.2f} at {lp:.0%}")
    return out


def _b_value(kind, pct, lvl, i, paid):
    """What the build puts in Commission % (B) on payout row i."""
    if paid and kind == "leader":
        return lost_formula(f"{PL['Lost Leadership Pay']}{i}", lvl)
    return pct if pct is not None else ""


def typed_note(cell, auto_e):
    """What's typed into Level / Note on top of the system's note (`auto_e`,
    from the hidden auto column): ("extra", text) when text was added after
    it, ("all", text) when the note was typed over, (None, "") when nothing
    was typed (Maud 2026-12-03: an extra note stays, and shows on the tab)."""
    cell = str(cell or "")
    if auto_e is None or cell == auto_e:
        return None, ""
    if auto_e and cell.startswith(auto_e):
        return "extra", cell[len(auto_e):]
    return "all", cell


def with_typed(note, kind, text):
    return note + text if kind == "extra" else (text if kind == "all" else note)


def _auto_json(rep, lead, pct, f, manual=False, e=None):
    """Hidden auto column: what the system put in Commission % / Lost Leadership for THIS rep — no row
    numbers in it, so a sort can't make it point at the wrong row.
    manual = the row was added by hand (add_rep), so a re-make re-adds it."""
    import json
    d = {"rep": rep, "lead": bool(lead), "pct": pct, "f": f}
    if e is not None:
        d["e"] = e                     # the Level / Note the system wrote
    if manual:
        d["manual"] = True
    return json.dumps(d)


def _auto_load(cell, rep):
    """The auto record for this row, or {} if missing / for another rep."""
    import json
    try:
        was = json.loads(cell) if cell else {}
    except ValueError:
        return {}
    return was if was.get("rep") == rep else {}


def _auto_b(was, i):
    """What B on row i would hold if nobody had typed over it."""
    if not was:
        return None
    if was.get("lead"):
        return lost_formula(f"{PL['Lost Leadership Pay']}{i}", was["pct"])
    return was["pct"] if was.get("pct") is not None else ""


def _same_cell(cur, want):
    if want in (None, ""):
        return cur in (None, "")
    if isinstance(want, (int, float)) and not isinstance(want, bool):
        try:
            return abs(float(cur) - want) < 1e-9
        except (TypeError, ValueError):
            return False
    return str(cur) == str(want)


def is_sunday_internet(rec):
    d = _date(rec["Sale Date"])
    if (d and any(_name_key(r) == _name_key(rec.get("Rep Full Name", "")) and d == sd
                  for r, sd in NO_SUNDAY_BONUS)):
        return False
    return bool(d and d.weekday() == 6 and (rec.get("_new_internet")
                                             or NEW_INTERNET.match(str(rec["Product"]).strip())))


def read_spectrum_form():
    """[(account, customer, rep)] from the sales board's "Spectrum Sales" form tab."""
    from automations.terminated_reps import board as BD
    v = BD.open_by_key(BD.SHEET_ID).worksheet(SPECTRUM_FORM_TAB).get_values()
    h = [str(x).lower() for x in v[0]]
    c_rep = next(i for i, x in enumerate(h) if "should this sale go to" in x)
    c_cust = next(i for i, x in enumerate(h) if x.startswith("customer"))
    c_acct = next(i for i, x in enumerate(h) if x.startswith("account"))
    out = []
    for r in v[1:]:
        r = r + [""] * len(h)
        if r[c_rep].strip():
            out.append((re.sub(r"\D", "", r[c_acct]), r[c_cust].strip(), " ".join(r[c_rep].split())))
    return out


def raf_owner(rec, form):
    """The rep the Spectrum Sales form gives a line sold under Raf's code:
    same account number first, else same last name + first initial."""
    acct = re.sub(r"\D", "", str(rec.get("_acct") or ""))
    if acct:
        hits = {rep.lower(): rep for a, _c, rep in form if a == acct}
        if len(hits) == 1:
            return hits.popitem()[1]
    cust = str(rec.get("Customer Name") or "").lower().split()
    if len(cust) >= 2:
        hits = {rep.lower(): rep for _a, c, rep in form
                if c.lower().split()[-1:] == cust[-1:] and c.lower()[:1] == cust[0][:1]}
        if len(hits) == 1:
            return hits.popitem()[1]
    return None


def raf_left_off(edited, sunday):
    """The lines without Raf's-code ones Maud wants off this week's sheet."""
    raf = {_name_key(n) for n in RAF_CODE_NAMES}
    out = []
    for d in edited:
        if (_name_key(d["Rep Full Name"]) in raf
                and (sunday, d.get("_src") or "AT&T") in RAF_CODE_LEFT_OFF):
            print(f"   left off this week (Maud): Raf's code {d['Product']} "
                  f"{d['Sale Date']} ${d['Total $ to ICD']:,.2f}")
        else:
            out.append(d)
    return out


def dd_lines_left_off(edited, sunday):
    """The lines without the no-rep ones Maud wants off this week's sheet
    (DD_LINES_LEFT_OFF), or any lines shared out of them."""
    out = edited
    for wk, prod in DD_LINES_LEFT_OFF:
        if wk != sunday:
            continue
        off = [d for d in out if d["Rep Full Name"] == prod
               or f"{SHARED_NOTE}{prod}" in str(d[NOTE_COL] or "")]
        if off:
            print(f"   left off this week (Maud): {prod} "
                  f"${sum(d['Total $ to ICD'] for d in off):,.2f}")
        out = [d for d in out if not any(d is x for x in off)]
    return out


def is_internet(rec):
    """A new-internet line (same test as the Sunday rule)."""
    return bool(rec.get("_new_internet") or NEW_INTERNET.match(str(rec["Product"]).strip()))


def date_rate(rec):
    """(%, note) when the sale date has its own rate (DATE_RATES), else None.
    Owner Pay (70%) days / ranges pay on internet lines only (Maud 2026-12-08)."""
    if not is_internet(rec):
        return None
    d = _date(rec["Sale Date"])
    if d in DATE_RATES:
        return DATE_RATES[d]
    for src, lo, hi, pct, note in SOURCE_DATE_RATES:
        if rec.get("_src") == src and d and lo <= d <= hi:
            return pct, note
    return None


def rate_tags(edited):
    """[(%, note)] of every special-rate tag on this week's lines."""
    tags = {v for v in DATE_RATES.values()} | {(x[3], x[4]) for x in SOURCE_DATE_RATES}
    tags.add((SHARED_PCT, SHARED_NOTE))
    tags |= {(float(m.group(1)) / 100, m.group(0))
             for d in edited for m in [re.search(
                 RATE_NOTE.replace("{:.0%}", r"(\d+)%"), str(d[NOTE_COL] or ""))] if m}
    return sorted(t for t in tags
                  if any(t[1] in str(d[NOTE_COL] or "") for d in edited))


#: Description Detail note on a DD line moved to another rep by hand (Maud
#: 2026-11-24: Joshua Mascorro's sale should have been a transfer to Amjad
#: Malhas). A re-make reads these back off the old sheet (hand_moves).
MOVED_NOTE = "Moved by hand from "


#: Description Detail tag on lines that share out a no-rep DD line by hand
#: (Maud 2026-12-29: Credico paid the Charter outage as one lump sum). They
#: live on the sheet's Edited tab, and a re-make reads them back off it.
SHARED_NOTE = "Shared out from "
#: ... and every rep gets this % of it, whatever their own % is (Maud 2026-12-29).
SHARED_PCT = 0.6


def shared_lines(sheet_id):
    """This sheet's own shared-out lines (not ones carried from last week)."""
    from automations.recruiting_report.fill import open_by_key
    v = open_by_key(sheet_id).worksheet(TAB_EDITED).get_values()
    out = []
    for r in v[1:]:
        rec = dict(zip(v[0], r + [""] * len(v[0])))
        note = str(rec.get(NOTE_COL) or "")
        if SHARED_NOTE in note and "Carried from" not in note:
            rec["Total $ to ICD"] = money(rec["Total $ to ICD"])
            out.append(rec)
    return out


def share_out(edited, extra_labels, lines):
    """Add shared-out lines and take their total off the no-rep line they came
    from, so the sheet still adds up to the DD. Raises if it doesn't fit."""
    for prod in sorted({str(d[NOTE_COL]).split(SHARED_NOTE)[1].split(" · ")[0] for d in lines}):
        mine = [d for d in lines if f"{SHARED_NOTE}{prod}" in str(d[NOTE_COL])]
        total = round(sum(d["Total $ to ICD"] for d in mine), 2)
        src = [d for d in edited if d["Rep Full Name"] == prod and d["Product"] == prod]
        if len(src) != 1 or total > src[0]["Total $ to ICD"] + 0.005:
            raise RuntimeError(f"{prod}: ${total:,.2f} shared out doesn't fit the DD line(s) "
                               f"{[d['Total $ to ICD'] for d in src]}")
        src[0]["Total $ to ICD"] = round(src[0]["Total $ to ICD"] - total, 2)
        if not src[0]["Total $ to ICD"]:
            edited.remove(src[0])
            extra_labels[:] = [x for x in extra_labels if x != prod]
        for d in mine:
            edited.append(dict(d, _src=src[0].get("_src")))
        print(f"   shared out: {prod} ${total:,.2f} over {len(mine)} line(s), "
              f"{len({d['Rep Full Name'] for d in mine})} rep(s)")


def main(src, out, use_board=True, carry_from=None, run_date=None,
         pending_file=None, transfers=True, write_transfers=False, moves=None,
         spectrum=None, spectrum_pending=None, shared=None):
    """moves: [{"customer", "to", optional "from" / "product" / "sale_date"}] —
    DD lines moved to another rep by hand (see MOVED_NOTE)."""
    rows = read_crosstab(Path(src))
    h = rows[0]
    ix = {n.strip(): i for i, n in enumerate(h)}
    raw = [r for r in rows[2:]
           if r[0].startswith(CORP_PREFIX) and OWNER in r[ix["cl.ICD Owner Name"]]]

    edited, extra_labels = [], []
    for r in raw:
        rep = clean_name(r[ix["REP.Name"]])
        cat = r[ix["cl.Category"]].strip()
        if not rep and cat.lower() in NO_REP_SKIP:
            continue                         # Captain Bonus — never on the sheet
        rec = {}
        for label, col in EDITED_COLS:
            rec[label] = r[ix[col]] if col else ""
        if cat.upper() in MOVE_TO_PRODUCT and not rec["Product"].strip():
            rec["Product"] = cat.upper()
        if not rep:                          # no rep: its own row, named as is
            rep = rec["Product"].strip() or cat or "No rep"
            extra_labels.append(rep)
        rec["Rep Full Name"] = rep
        rec["Total $ to ICD"] = money(rec["Total $ to ICD"])
        rec["_spe"] = r[ix["cl.Production Lookup"]].strip()     # one per line
        rec["_ctype"] = r[ix["cl.Commission Type"]].strip()
        if is_sunday_internet(rec):
            rec[NOTE_COL] = _add_note(rec[NOTE_COL], SUNDAY_NOTE)
        elif date_rate(rec):
            rec[NOTE_COL] = _add_note(rec[NOTE_COL], date_rate(rec)[1])
        edited.append(rec)

    # Spectrum: Credico's Commissions file, same rules (Maud 2026-12-02)
    sp_head, sp_raw = [], []
    if spectrum:
        from automations.commission_sheet import credico as CR
        sp_head, sp_raw = CR.read(spectrum)
        for rec in CR.records(sp_head, sp_raw, names=CR.customer_names(spectrum)):
            if not rec["Rep Full Name"]:          # office line: its own row
                rec["Rep Full Name"] = rec["Product"]
                extra_labels.append(rec["Product"])
            if is_sunday_internet(rec):
                rec[NOTE_COL] = _add_note(rec[NOTE_COL], SUNDAY_NOTE)
            elif date_rate(rec):
                rec[NOTE_COL] = _add_note(rec[NOTE_COL], date_rate(rec)[1])
            edited.append(rec)
        print(f"   Spectrum: {len(sp_raw)} Credico line(s), "
              f"${sum(r['Total $ to ICD'] for r in edited if r.get('_src') == CR.SOURCE):,.2f} "
              f"({CR.week_saturday(sp_raw, sp_head):%m/%d/%Y} report)")

    if shared:
        share_out(edited, extra_labels, shared)

    carried, carried_from, carried_bonus = [], None, {}
    if carry_from:
        carried, carried_from = carried_lines(carry_from)
        carried_bonus = carried_customer_bonus(carry_from)
        edited += carried
    sunday = dd_sunday(raw, ix)
    edited = dd_lines_left_off(edited, sunday)
    extras = sorted(set(extra_labels) - {p for w, p in DD_LINES_LEFT_OFF if w == sunday},
                    key=str.lower)
    board = Board()
    if use_board and sunday:
        try:
            board = read_board(sunday, run_date)
        except Exception as e:                          # noqa: BLE001
            print(f"!! could not read Raf's board ({type(e).__name__}: {e}) — "
                  "every % left blank")
    if sp_raw:                  # Credico's legal names -> the board / ATT spelling
        from automations.commission_sheet.names import match_person
        known = {re.sub(r"\s*\([^)]*\)", "", n).strip() for n in board.names.values()}
        known |= {d["Rep Full Name"] for d in edited if not d.get("_src")
                  and d["Rep Full Name"] not in extra_labels}
        known |= set(BASE_PAY) | set(SPECIAL_PCT)
        seen = {}
        for d in edited:
            nm = d["Rep Full Name"]
            if d.get("_src") and nm not in extra_labels:
                if nm not in seen:
                    seen[nm] = match_person(nm, sorted(known))[0] or nm
                    if seen[nm] == nm and nm not in known:
                        print(f"!! Spectrum rep {nm!r}: not on the board / ATT sheet — check the name")
                d["Rep Full Name"] = seen[nm]
        if sunday and CR.week_saturday(sp_raw, sp_head) != sunday + dt.timedelta(days=6):
            print(f"!! Credico report is {CR.week_saturday(sp_raw, sp_head)}, this sheet "
                  f"wants {sunday + dt.timedelta(days=6)} — check it's the right week")

    no_makeup_sunday(edited, board)
    # ATT Sales Transfers: move transferred sales, customer bonuses, splits.
    cust_bonus = collections.defaultdict(list)          # rep key -> [(label, $)]
    for rep_, amt in carried_bonus.items():
        cust_bonus[_name_key(rep_)].append((f"Customer bonus ({carried_from})", amt))
    checks = []
    if transfers and sunday:
        from automations.commission_sheet import pct_transfers as T
        try:
            # one spelling per person — the DD's wins over the board's "(DJ)" form
            by_key = {}
            for nm in (list(board.names.values()) + list(BASE_PAY) + list(SPECIAL_PCT)
                       + list(FORMER_REPS) + [d["Rep Full Name"] for d in edited
                          if d["Rep Full Name"] not in extra_labels]):
                by_key[_name_key(nm)] = re.sub(r"\s*\([^)]*\)", "", nm).strip()
            roster = sorted(by_key.values())
            tws, tvals = T.load()
            tp = T.plan(tvals, edited, roster, f"WE {_md(sunday)}",
                        run_date or dt.date.today())
            for i, dst, why in tp.moves:
                edited[i]["Rep Full Name"] = dst
                edited[i][NOTE_COL] = _add_note(edited[i][NOTE_COL], why)
            for i in tp.split:
                edited[i][NOTE_COL] = _add_note(edited[i][NOTE_COL], T.SPLIT_NOTE)
            for rep_, label, amt in tp.bonuses:
                cust_bonus[_name_key(rep_)].append((label, amt))
            for idxs, pct_, earner in tp.rate_lines:      # "70% gross revenue bonus"
                for j in idxs:
                    d = edited[j]
                    if _name_key(d["Rep Full Name"]) != _name_key(earner):
                        d[NOTE_COL] = _add_note(d[NOTE_COL], f"Transferred from {d['Rep Full Name']}")
                        d["Rep Full Name"] = earner
                    have = [r for r, t in rate_tags([d]) if t in str(d[NOTE_COL] or "")]
                    if SUNDAY_NOTE not in str(d[NOTE_COL] or "") and not any(r >= pct_ for r in have):
                        d[NOTE_COL] = _add_note(d[NOTE_COL], RATE_NOTE.format(pct_))
            checks = tp.checks
            edited += _apply_ns_splits(tp.ns_splits, edited, board, cust_bonus, checks)
            for line in tp.applied:
                print("   transfer " + line)
            print(f"   transfers: {len(tp.moves)} line(s) moved, {len(tp.bonuses)} "
                  f"customer bonus(es), {len(checks)} to check, "
                  f"{len(tp.updates)} status update(s)")
            if write_transfers:
                print(f"   wrote {T.write(tws, tvals, tp.updates)} status(es) to "
                      f"{T.C.TAB_TRANSFERS!r}")
        except Exception as e:                          # noqa: BLE001
            print(f"!! could not read ATT Sales Transfers ({type(e).__name__}: {e})")
    raf = {_name_key(n) for n in RAF_CODE_NAMES}
    raf_lines = [d for d in edited if _name_key(d["Rep Full Name"]) in raf]
    if raf_lines:
        from automations.commission_sheet.names import match_person
        known = sorted({re.sub(r"\s*\([^)]*\)", "", n).strip() for n in board.names.values()}
                       | {d["Rep Full Name"] for d in edited if d["Rep Full Name"] not in extra_labels}
                       - set(RAF_CODE_NAMES))
        form = read_spectrum_form() if use_board else []
        for d in raf_lines:
            who = raf_owner(d, form)
            to = match_person(who, known)[0] if who else None
            if to:
                d[NOTE_COL] = _add_note(d[NOTE_COL], RAF_MOVED_NOTE + who)
                d["Rep Full Name"] = to
                print(f"   Raf's code: {d['Customer Name']} {d['Product']} -> {to}")
            else:
                print(f"!! Raf's code: {d['Customer Name']} {d['Product']} "
                      f"${d['Total $ to ICD']:,.2f} — not on the Spectrum Sales form"
                      + (f" ({who!r} not a rep)" if who else "") + " — ASK MAUD")
    # AFTER the transfers: a sale on ATT Sales Transfers goes where the form
    # says; only the rest follow SALES_BELONG_TO (Maud 2026-12-09)
    belong = {_name_key(a): b for a, b in SALES_BELONG_TO.items()}
    for rec in edited:
        to = belong.get(_name_key(rec["Rep Full Name"]))
        if to:
            rec[NOTE_COL] = _add_note(rec[NOTE_COL], SOLD_UNDER_NOTE + rec["Rep Full Name"])
            rec["Rep Full Name"] = to
            print(f"   {SOLD_UNDER_NOTE}{rec[NOTE_COL].split(SOLD_UNDER_NOTE)[-1]}: "
                  f"{rec['Customer Name']} -> {to}")

    for mv in moves or []:                       # moved by hand (after transfers)
        hit = 0
        for d in edited:
            if str(d.get("Customer Name") or "").strip().lower() != mv["customer"].strip().lower():
                continue
            if mv.get("from") and _name_key(d["Rep Full Name"]) != _name_key(mv["from"]):
                continue
            if mv.get("product") and str(d["Product"]).strip().lower() != mv["product"].strip().lower():
                continue
            if mv.get("sale_date") and _date(d["Sale Date"]) != _date(mv["sale_date"]):
                continue
            if d["Rep Full Name"] == mv["to"]:
                continue
            d[NOTE_COL] = _add_note(d[NOTE_COL], MOVED_NOTE + d["Rep Full Name"])
            d["Rep Full Name"] = mv["to"]
            hit += 1
        print(f"   moved by hand: {mv['customer']} -> {mv['to']} ({hit} line(s))"
              + ("" if hit else "  !! no DD line matched"))
    # Raf's-code lines nobody claimed (after the hand moves): no rep -> the
    # office keeps them, PNL "Extra on DD" (Maud 2026-12-17: L Brown)
    raf_keys = {_name_key(n) for n in RAF_CODE_NAMES}
    edited = raf_left_off(edited, sunday)
    del RAF_UNCLAIMED[:]
    for d in edited:
        if _name_key(d["Rep Full Name"]) in raf_keys:
            RAF_UNCLAIMED.append((str(d["Customer Name"]), str(d["Product"]),
                                  str(d["Sale Date"]), float(d["Total $ to ICD"] or 0)))
            d[NOTE_COL] = _add_note(d[NOTE_COL], f"{d['Rep Full Name']}'s code — no rep")
            d["Rep Full Name"] = RAF_NO_REP
            if RAF_NO_REP not in extra_labels:
                extra_labels.append(RAF_NO_REP)
    for d in edited:                             # T on the board: no Kickstart / Converged
        if (_name_key(d["Rep Full Name"]) in board.t_marked
                and {_name_key(n): w for n, w in T_BONUS_PAID.items()}.get(
                    _name_key(d["Rep Full Name"])) != sunday
                and any(k in str(d["Product"]).lower() for k in NO_BONUS_IF_T)):
            label = f"{d['Product']}{T_NOT_PAID}"
            d[NOTE_COL] = _add_note(d[NOTE_COL], f"{d['Rep Full Name']} is T — not paid")
            d["Rep Full Name"] = label
            if label not in extra_labels:
                extra_labels.append(label)
    extras = sorted(set(extra_labels), key=str.lower)
    edited.sort(key=lambda d: (d["Rep Full Name"].lower(), d["Product"].lower()))
    names_by_key = {_name_key(n): n for n in
                    list(board.names.values()) + [d["Rep Full Name"] for d in edited]}
    bonuses = {}
    if use_board and sunday:
        try:
            bonuses = read_bonuses(sunday)
        except Exception as e:                          # noqa: BLE001
            print(f"!! could not read bonuses ({type(e).__name__}: {e}) — Bonus left blank")

    pending, pending_label = {}, ""
    if use_board or pending_file:
        try:
            pending, pending_label = read_pending(pending_file)
        except Exception as e:                          # noqa: BLE001
            print(f"!! could not read the Order Log ({type(e).__name__}: {e}) "
                  "— no Pending section on the rep tabs")
    # order-log lines follow SALES_BELONG_TO too (Joshua Mascorro -> Amjad)
    belong_k = {_name_key(a): _name_key(b) for a, b in SALES_BELONG_TO.items()}
    for k in [k for k in pending if k in belong_k]:
        pending.setdefault(belong_k[k], []).extend(pending.pop(k))
    if use_board or spectrum_pending is not None:
        try:
            sp_pend, sp_label = read_spectrum_pending(board, recs=spectrum_pending)
            for k, lines in sp_pend.items():
                pending.setdefault(belong_k.get(k, k), []).extend(lines)
            if sp_label:
                pending_label = " · ".join(x for x in (
                    pending_label, f"Spectrum Order Log {sp_label}") if x)
            from automations.uploaded import order_log as OL
            for k in pending:     # still in flight first, then Disconnect, then Cancel
                pending[k].sort(key=lambda r: ("PDC".index(_pdc(r["Status"]) or "P"),
                                               OL._status_sort_key(r["Status"]),
                                               _date(r["Order Date"]) or dt.date.min))
            print(f"   Spectrum Order Log: {sum(len(v) for v in sp_pend.values())} "
                  f"pending / disconnect / cancel line(s), {sp_label}")
        except Exception as e:                          # noqa: BLE001
            print(f"!! could not read the Spectrum Order Log ({type(e).__name__}: {e}) "
                  "— no Spectrum lines in the Pending sections")

    if sunday:                                    # Christmas Eve bonus, on activation
        try:
            for k_, label_, amt_ in day_bonuses(edited, _earlier_day_counts(sunday)):
                cust_bonus[k_].append((label_, amt_))
                print(f"   {names_by_key.get(k_, k_)}: {label_} ${amt_:,.0f}")
        except Exception as e:                          # noqa: BLE001
            print(f"!! could not work out the one-day internet bonus ({type(e).__name__}: {e})")

    # Everyone with sales, plus anyone paid without sales: base pay, a bonus,
    # or a guarantee ("if they don't have commission they still get it").
    names = {d["Rep Full Name"] for d in edited} - set(extras)
    have = {_name_key(n) for n in names}
    for n in list(BASE_PAY) + list(BONUS_ROWS) + (list(ALWAYS_ON) if use_board else []):
        if _name_key(n) not in have:
            names.add(n)
            have.add(_name_key(n))
    # Gas bonus: apps = distinct customers on the rep's DD lines this week.
    custs = collections.defaultdict(set)
    for d in edited:
        if d.get("Customer Name"):
            custs[_name_key(d["Rep Full Name"])].add(str(d["Customer Name"]).strip().lower())
    apps = {k: len(v) for k, v in custs.items()}
    board.dd_apps = apps
    # a new start's Training Bonus counts too (sales may not be on the DD yet)
    for key in list(cust_bonus) + list(board.guarantee) + list(board.training) + [k for k in board.gas
                                         if gas_for(board.names.get(k, k), board, apps)]:
        if key not in have:
            names.add(names_by_key.get(key) or key.title())
            have.add(key)
    zero = {}                                     # nothing this week: orange rows
    if use_board and board.levels:
        last_paid, last_title = {}, ""
        if carry_from:
            try:
                last_paid, last_title, last_src, last_team = last_week_pay(carry_from)
                # off the boards with no DD line: still say AT&T or Spectrum
                # (Maud 2026-12-29), from last week's sheet
                for n_, s_ in last_src.items():
                    board.campaigns.setdefault(_name_key(n_), s_)
                # ... and their Team, so they show in their team's list
                for n_, t_ in last_team.items():
                    board.teams.setdefault(_name_key(n_), t_)
            except Exception as e:                  # noqa: BLE001
                print(f"!! could not read last week's pay ({type(e).__name__}: {e})")
        zero = zero_pay_reps(board, have, last_paid)
        names |= set(zero)
        print(f"   no pay this week, shown in orange {len(zero)}: {sorted(zero)}")
    reps = sorted(names, key=str.lower)
    base_by_key = {_name_key(n): v for n, v in BASE_PAY.items()}
    bonus_by_key = {_name_key(n): v for n, v in bonuses.items()}
    no_comm = {_name_key(n) for n in NO_COMMISSION}

    wb = Workbook()
    # --- Edited ------------------------------------------------------------
    ws = wb.active
    ws.title = TAB_EDITED
    header(ws, [c for c, _ in EDITED_COLS])
    for d in edited:
        ws.append([d[c] for c, _ in EDITED_COLS])
    for (c,) in ws.iter_rows(min_row=2, min_col=10, max_col=10):
        c.number_format = MONEY
    ws.auto_filter.ref = ws.dimensions
    widths(ws, [24, 12, 14, 30, 16, 9, 26, 16, 26, 14])
    last = ws.max_row
    A, J, K = (f"Edited!${c}$2:${c}${last}" for c in "AJG")   # K = note column
    SPLIT = "Split sale"
    NS_TAG = "New start 50% split"                # = pct_transfers.NS_SPLIT_TAG

    # --- Reps Name & Commission Payout ------------------------------------
    wr = wb.create_sheet(TAB_PAYOUT)
    header(wr, PAYOUT_HEADERS)
    results, tabbed = {}, []
    lpct = LOST_LEADERSHIP_PCT
    tags = rate_tags(edited)
    _apps_by_rep = {}                             # rep -> App Last Week cell
    srcs = {}                                     # rep -> {"AT&T", "Spectrum"}
    for d in edited:
        srcs.setdefault(_name_key(d["Rep Full Name"]), set()).add(
            "Spectrum" if d.get("_src") == "Spectrum" else "AT&T")
    if RAF_UNCLAIMED:
        print("!! Raf's code — FIND WHO these belong to (Extra on DD until then): "
              + raf_unclaimed_text())
    for i, name in enumerate(reps + extras, 2):
        key = _name_key(name)
        if name == RAF_NO_REP and RAF_UNCLAIMED:
            from openpyxl.comments import Comment
            wr.cell(i, 1).comment = Comment("Find who these belong to:\n" + raf_unclaimed_text("\n"), "Lucy")
        if zero.get(name):
            from openpyxl.comments import Comment
            wr.cell(i, 1).comment = Comment(f"Paid ${zero[name]:,.2f} last week ({last_title})", "Lucy")
        if name in extras:
            pct, kind, note, lost, lvl = None, KIND_EXTRA, NOTE_EXTRA, "", None
        else:
            pct, kind, note, lost, lvl = rule_for(name, board)
        off = key in board.off                    # T / X all week: nothing at all
        pay = name not in extras and not off
        g_amt, g_days = guarantee_for(key, board) if pay else (None, "")
        base = base_by_key.get(key) if pay else None
        bonus = bonus_by_key.get(key) if pay else None
        if g_amt:
            note += " · Guarantee" + g_days
        # orange (no level / not on the boards): no bonus either (Maud 2026-12-02)
        bonus_ok = pay and kind != KIND_MISSING
        tb = board.training.get(key) if bonus_ok and kind != KIND_HELD else None
        if tb:
            note += f" · Training Bonus ({tb[1]})"
        gas = gas_for(name, board, apps) if bonus_ok else None
        if lost:
            note += f" · {lost}"
        L_ = {hd: f"{c}{i}" for hd, c in PL.items()}   # this row's cells by header
        wr.cell(i, 1, name)
        wr.cell(i, PC["Team"], team_for(board, name) or None)
        wr.cell(i, PC[SOURCE_HEADER], {_name_key(k): v for k, v in SOURCE_SET.items()}.get(key)
                or " + ".join(sorted(srcs.get(key, ())))
                or campaign_for(board, name) or None)
        paid = pct is not None and key not in no_comm
        leader = paid and kind == "leader"
        if leader:
            # Level 1-3: drop-down - / Lose 5% + App Tier / Lose 5% only (Maud 2026-11-27)
            p = wr.cell(i, PC["Commission %"], lost_formula(L_["Lost Leadership Pay"], lvl))
        else:
            p = wr.cell(i, PC["Commission %"], pct)
        p.number_format = "0%"
        # split sales are paid as customer bonuses, not commission
        wr.cell(i, PC["Revenue Brought In"],
                f'=SUMIF({A},A{i},{J})-SUMIFS({J},{A},A{i},{K},"*{SPLIT}*")'
                ).number_format = MONEY
        rvc, fpc = L_["Revenue Brought In"], L_["Final Pay"]
        wr.cell(i, PC[PROFIT], f'=IF(AND(N({rvc})=0,N({fpc})=0),"",'
                f'N({rvc})-N({fpc})*{PROFIT_MULT})').number_format = MONEY
        if kind != KIND_HELD:
            # Bonus (RAF PNL) is NOT in Total Payout (Maud 2026-11-24)
            hi, ji, ki, li, mi, oi = (L_[h] for h in (
                "Commission", "Guarantee", "Base Pay", "Gas Bonus",
                "Customer Bonus", "Training Bonus"))
            wr.cell(i, PC["Total Payout"],
                    f'=IF(COUNT({hi}:{oi})=0,"",MAX(N({hi}),N({ji}))'
                    f'+N({ki})+N({li})+N({mi})+N({oi}))').number_format = MONEY
        apps_v, note = split_apps(note, key, board)
        _apps_by_rep[name] = apps_v
        wr.cell(i, PC[APPS_HEADER], apps_v)
        wr.cell(i, PC["Level / Note"], note)
        wr.cell(i, PC["Lost Leadership Pay"], lost_val(lost) if leader else None)  # -> drop-down
        if name not in extras and kind != KIND_HELD:
            wr.cell(i, AUTO_COL, _auto_json(name, leader, lvl if leader else pct,
                                            lost_val(lost) if leader else None, e=note))
        # $0 -> empty (Maud 2026-11-24)
        sun = (f'SUMIFS({J},{A},A{i},{K},"*{SUNDAY_NOTE}*")'
               f'-SUMIFS({J},{A},A{i},{K},"*{SUNDAY_NOTE}*{SPLIT}*")'
               f'-SUMIFS({J},{A},A{i},{K},"*{SUNDAY_NOTE}*",{K},"*{NS_TAG}*")')
        wr.cell(i, PC[SUNDAY_HEADER], f'=IF({sun}=0,"",{sun})').number_format = MONEY
        if key not in no_comm:
            pb, rv, sg = L_["Commission %"], L_["Revenue Brought In"], L_[SUNDAY_HEADER]
            # a new start's half of a 50% split is paid at the leader's % as a
            # customer-bonus line, not here (Maud 2026-11-30)
            ns_rev = f'SUMIFS({J},{A},A{i},{K},"*{NS_TAG}*")'
            # special-rate lines (Thanksgiving 70%, "70% gross revenue bonus"):
            # paid the rep's % above, plus the top-up to that rate if it's higher
            # (shared-out lines: exactly that rate, even for a rep on a higher %)
            top = "".join(
                f'+(SUMIFS({J},{A},A{i},{K},"*{t}*")-SUMIFS({J},{A},A{i},{K},"*{t}*{SPLIT}*")'
                f'-SUMIFS({J},{A},A{i},{K},"*{t}*",{K},"*{NS_TAG}*"))*'
                + (f'({r}-{pb})' if t == SHARED_NOTE else f'MAX(0,{r}-{pb})')
                for r, t in tags)
            wr.cell(i, PC["Commission"], f'=IF({pb}="","",({rv}-N({sg})-{ns_rev})*{pb}'
                    f'+N({sg})*MAX({pb},{SUNDAY_INTERNET_PCT}){top})').number_format = MONEY
            # % Bonus typed -> Extra Bonus = the difference (Maud 2026-12-09)
            bp = L_[PCT_BONUS]
            # (shared-out lines are paid at SHARED_PCT: no % Bonus on them)
            full = (f'-SUMIFS({J},{A},A{i},{K},"*{SHARED_NOTE}*")'
                    if any(t == SHARED_NOTE for _r, t in tags) else "")
            wr.cell(i, PC["Extra Bonus"],
                    f'=IF(OR(N({bp})=0,{pb}=""),"",ROUND(MAX(0,({rv}-N({sg})-{ns_rev}{full})*(N({bp})-{pb}))'
                    f'+N({sg})*MAX(0,N({bp})-MAX({pb},{SUNDAY_INTERNET_PCT})),2))')
        cb = cust_bonus.get(key, []) if bonus_ok else []
        if cust_bonus.get(key) and not bonus_ok and pay:
            print(f"   {name}: orange — customer bonus not paid "
                  f"(${sum(a for _l, a in cust_bonus[key]):,.2f})")
        cb_amt = round(sum(a for _l, a in cb), 2) or None
        for hd, v in (("Guarantee", g_amt), ("Base Pay", base),
                      (PARTNER_BONUS, bonus[0] if bonus else None),
                      ("Gas Bonus", gas), ("Customer Bonus", cb_amt)):
            if v is not None:
                wr.cell(i, PC[hd], v).number_format = MONEY
        X = f"'{TAB_EXTRA}'!"
        for typ in ("NPA", "Clawback"):
            sf = f'SUMIFS({X}$C:$C,{X}$A:$A,$A{i},{X}$B:$B,"{typ}")'
            # Clawback always shows negative, typed + or - (Maud 2026-11-25)
            wr.cell(i, PC[typ], f"=-ABS({sf})" if typ == "Clawback" else f"={sf}"
                    ).number_format = MONEY
        if tb:                                   # "=300": a typed number wins on a re-make
            wr.cell(i, PC["Training Bonus"], f"={tb[0]:g}")
        wr.cell(i, PC["Training Bonus"]).number_format = MONEY   # typed in, $
        wr.cell(i, PC[PCT_BONUS]).number_format = "0%"          # typed in
        wr.cell(i, PC["Extra Bonus"]).number_format = MONEY      # typed in / % Bonus
        mp = {_name_key(k): v for k, v in MIN_PAY.items()}.get(key)
        if mp and name not in zero:              # (orange: Maud decides) bonus to $X, every week
            wr.cell(i, PC["Extra Bonus"],
                    f'=IF(N({L_["Total Payout"]})>={mp:g},"",{mp:g}-N({L_["Total Payout"]}))')
        # Final Pay leaves NPA / Clawback out (Maud 2026-11-24)
        tpc, xb = L_["Total Payout"], L_["Extra Bonus"]
        # not paid: $0.00, not blank, so nobody is missed (Maud 2026-12-30)
        wr.cell(i, PC["Final Pay"], final_pay_formula(
            i, '""' if name in extras or kind == KIND_HELD else "0")).number_format = MONEY
        results[name] = (pct if not lost else lpct, kind, note, lost, g_amt, base,
                         bonus[0] if bonus else None, gas, cb)
        if pay and kind != KIND_HELD and not note.startswith(NOTE_NOT_ON) and name not in zero:
            tabbed.append(name)
    n = len(reps) + len(extras) + 1
    t = n + 1
    wr.cell(t, 1, "TOTAL").font = Font(bold=True)
    for hd in ("Revenue Brought In", PROFIT, "Total Payout", SUNDAY_HEADER,
               "Commission", "Guarantee", "Base Pay", PARTNER_BONUS, "Gas Bonus",
               "Customer Bonus", "Training Bonus", "Extra Bonus",
               "Final Pay", "NPA", "Clawback"):
        col = PL[hd]
        c = wr[f"{col}{t}"]
        c.value = f"=SUM({col}2:{col}{n})"
        c.number_format, c.font = MONEY, Font(bold=True)
    wr.cell(1, AUTO_COL, AUTO_HEADER)
    wr.column_dimensions[get_column_letter(AUTO_COL)].hidden = True
    note_cell = f"{get_column_letter(AUTO_COL + 1)}1"
    wr[note_cell] = ("Yellow % can be typed over; each rep's tab follows. Level 1-3 "
                "reps have a Lost Leadership Pay drop-down: - = their level %, Lose 5% only = level % "
                "minus 5 (late reps start on that; the reason is in Level / Note), Lose 5% + App "
                "Tier = Entry Level 35%. Anything typed after the Level / Note text stays there "
                "and shows on the rep's tab. Team = sales board. "
                "Total Payout = higher of Commission or Guarantee, + Base Pay + Gas Bonus + "
                "Customer Bonus + Training Bonus. Final Pay = Total Payout + Extra Bonus. "
                "Partner Bonus (from RAF PNL), NPA and Clawback are listed after Final Pay, not in it "
                "(NPA / Clawback come from the Extra Payouts tab). "
                "Apps = board Apps that week (Level 1-3: what their % used; '(DD)' = not on that "
                "board, counted from their DD customers). Light yellow = type in. "
                "Orange = no pay this week (type a % or an Extra Bonus and it clears): not on the "
                "last 2 boards, or X / T all week. Purple = new start, paid next week. "
                "Green = guarantee (not LinkedIn). Grey = DD line with no rep. Pink = lost leadership pay.")
    wr[note_cell].font = Font(italic=True)
    # level % reference, always there (Maud 2026-12-03), from the rules above
    ref = [("Entry Lvl", LEVEL_PCT["entry level"]), ("LVL 1", LEVEL_PCT["level 1"])]
    ref += [(f"{n} apps", pct_) for n, pct_ in sorted(LEADER_APP_TIERS)]
    ref += [("Mastermind", LEVEL_PCT["mastermind"])]
    # under TOTAL (2 blank rows), in Team / Commission % — Maud 2026-12-09
    rc0 = PC["Team"]
    for k, (lab, pct_) in enumerate(ref, t + REF_GAP + 1):
        a_, b_ = wr.cell(k, rc0, lab), wr.cell(k, rc0 + 1, pct_)
        b_.number_format = "0%"
        for c in (a_, b_):
            c.border, c.alignment = BORDER, CENTER
    wr.auto_filter.ref = f"A1:{get_column_letter(AUTO_COL)}{n}"   # auto too: a sort must move it
    wr.freeze_panes = "B2"            # rep names (and the header) stay in view
    widths(wr, [PAYOUT_WIDTHS[h] for h in PAYOUT_HEADERS])

    # --- Extra: NPA / Clawback / Extra Bonus, typed in by hand ---------------
    from openpyxl.worksheet.datavalidation import DataValidation
    wx = wb.create_sheet(TAB_EXTRA)
    header(wx, ["Rep Name", "Type", "Amount", "Note"])
    for r in range(2, EXTRA_ROWS + 2):
        wx.cell(r, 3).number_format = MONEY
    # strict: a typed first name ("Pranish") would never be counted
    dv_rep = DataValidation(type="list", allow_blank=True, showErrorMessage=True,
                            errorStyle="stop", errorTitle="Pick a rep from the list",
                            error="Use the full name from the drop-down so it's counted.",
                            formula1=f"='{TAB_PAYOUT}'!$A$2:$A${n}")
    dv_typ = DataValidation(type="list", allow_blank=True,
                            formula1='"' + ",".join(EXTRA_TYPES) + '"')
    wx.add_data_validation(dv_rep)
    wx.add_data_validation(dv_typ)
    dv_rep.add(f"A2:A{EXTRA_ROWS + 1}")
    dv_typ.add(f"B2:B{EXTRA_ROWS + 1}")
    _carry_extras(wx, [r for r in reps if r not in zero], sunday)
    wx["F1"] = ("Pick the rep and the type (NPA or Clawback). A Clawback shows as a "
                "negative on the payout tab and rep tab, whichever sign you type. Neither "
                "is part of Final Pay or the PNL; each shows as its own line with its "
                "note on the rep's tab.")
    wx["F1"].font = Font(italic=True)
    widths(wx, [28, 16, 14, 40])

    # --- Transfers to Check ---------------------------------------------------
    if checks:                                    # only when there's something
        wc = wb.create_sheet(TAB_CHECK)
        header(wc, ["Row on ATT Sales Transfers", "Submitted", "Your Name",
                    "Name the Sale is Under", "Customer", "Quantity", "Notes", "Why"])
        for row in checks:
            wc.append(row)
        widths(wc, [14, 18, 22, 22, 24, 18, 36, 50])

    # --- one tab per paid rep: every detail, then their sales ---------------
    used = {t.lower() for t in NOT_REP_TABS}
    look = f"'{TAB_PAYOUT}'!"
    for rep in tabbed:
        wt = wb.create_sheet(safe_title(rep, used))
        # Only what applies to this rep — nothing that's 0, blank or "No".
        _p, _k, _n, lost, g_amt, base, bonus, gas, cb = results[rep]
        rev = sum(d["Total $ to ICD"] for d in edited if d["Rep Full Name"] == rep)
        sun = sum(d["Total $ to ICD"] for d in edited if d["Rep Full Name"] == rep
                  and SUNDAY_NOTE in str(d[NOTE_COL] or ""))
        # no commission -> no Commission % row either (Maud 2026-11-24)
        show = {PL["Commission %"]: bool(rev) and _p is not None,
                PL["Revenue Brought In"]: bool(rev), PL[SUNDAY_HEADER]: bool(sun),
                PL["Lost Leadership Pay"]: bool(lost),
                "Lost Guarantee Pay": bool(guarantee_for(_name_key(rep), board)[1]),
                "Level / Note": True,
                "App Last Week": _apps_by_rep.get(rep) not in (None, ""),
                PL["Commission"]: bool(rev) and _p is not None, PL["Guarantee"]: bool(g_amt),
                PL["Base Pay"]: bool(base), PL[PARTNER_BONUS]: bool(bonus), PL["Gas Bonus"]: bool(gas),
                PL["Total Payout"]: True}
        # Final Pay only when it differs from Total Payout, i.e. an Extra
        # Bonus is typed in — added by the refresh then (Maud 2026-12-03)
        show[PL["Final Pay"]] = False
        for r, (a, b, c) in enumerate(top_spec(rep, show, cb, []), 1):
            wt.cell(r, 1, a)
            wt.cell(r, 2, b)
            if c:
                wt.cell(r, 3, c)
        wt.append([])
        mine = [d for d in edited if d["Rep Full Name"] == rep]
        if mine:                                  # no sales -> no empty header
            wt.append([c for c, _ in EDITED_COLS[1:]])
        for d in mine:
            wt.append([d[c] for c, _ in EDITED_COLS[1:]])
            wt.cell(wt.max_row, 9).number_format = MONEY
        if mine:                                  # Total under Total $ to ICD (Maud 12/1)
            first, last = wt.max_row - len(mine) + 1, wt.max_row
            wt.append([""] * 7 + [LINES_TOTAL, f"=SUM(I{first}:I{last})"])
            wt.cell(wt.max_row, 9).number_format = MONEY
        lines = pending.get(_name_key(rep), [])
        if pending_label and lines:               # nothing pending -> no section
            wt.append([])
            wt.append([PENDING_BANNER])          # title stops at "Cancel" (Maud 12/3)
            wt.append(PENDING_COLS)
            for ln in lines:
                wt.append([_md_date(ln[c]) if "Date" in c else ln[c]
                           for c in PENDING_COLS])
        widths(wt, [30, 34, 30, 16, 9, 18, 16, 26, 14, 28])

    # --- reps with no pay this week but sales on the Order Log: a tab with
    # just their upcoming sales, so they can see them (Maud 2026-12-03).
    # Not for orange (no level / not on the boards), held or T-all-week reps.
    have = {_name_key(r) for r in tabbed} | {_name_key(r) for r in results if r not in zero}
    order_only = []
    for key, lines in (pending.items() if pending_label else []):
        name = board.names.get(key)
        if not lines or not name or key in have or key in board.off:
            continue
        _pct, kind, _note, _lost, _lvl = rule_for(name, board)
        if kind in (KIND_MISSING, KIND_HELD):
            continue
        order_only.append(name)
    for rep in sorted(order_only):
        wt = wb.create_sheet(safe_title(rep, used))
        wt.cell(1, 1, "Rep")
        wt.cell(1, 2, rep)
        wt.append([])
        wt.append([PENDING_BANNER])          # title stops at "Cancel" (Maud 12/3)
        wt.append(PENDING_COLS)
        for ln in pending[_name_key(rep)]:
            wt.append([_md_date(ln[c]) if "Date" in c else ln[c] for c in PENDING_COLS])
        widths(wt, [30, 34, 30, 16, 9, 18, 16, 26, 14, 28])
    if order_only:
        print(f"  Order Log only tabs {len(order_only)}: {sorted(order_only)}")
        # one A-Z run of rep tabs, Order-Log-only ones included (Maud 12/3:
        # Jordan / Mohammad sat at the end and looked missing)
        fixed = [w for w in wb._sheets if w.title in NOT_REP_TABS]
        reps_ = sorted((w for w in wb._sheets if w.title not in NOT_REP_TABS),
                       key=lambda w: w.title.lower())
        wb._sheets = fixed + reps_

    # --- Raw (Raf's office rows, untouched) -------------------------------
    wraw = wb.create_sheet(TAB_RAW)
    header(wraw, [x.strip() for x in h])
    for r in raw:
        wraw.append(r)
    if sp_head:                   # Credico CommissionDetail, untouched
        wsp = wb.create_sheet(TAB_RAW_SPECTRUM)
        header(wsp, sp_head)
        for r in sp_raw:
            wsp.append(r)

    style_workbook(wb)
    base_font(wb)
    require_raw(wb, expected_rows=len(raw))
    wb.save(out)

    # --- summary ----------------------------------------------------------
    rev = collections.Counter()
    for d in edited:
        rev[d["Rep Full Name"]] += d["Total $ to ICD"]
    print(f"raw rows {len(raw)}  edited rows {len(edited)}  reps {len(reps)}  "
          f"no-rep rows {len(extras)}  carried lines {len(carried)}"
          + (f" (from {carried_from})" if carried_from else ""))
    print(f"total revenue {sum(rev.values()):,.2f}   DD weeks: "
          f"{sorted({r[ix['cl.DD Week']] for r in raw})}   boards: {board.tabs}"
          f"   held from: {board.held_tab}")
    for kind in ("held", "missing", "leader", "set", "extra"):
        names = [r for r, v in results.items() if v[1] == kind]
        if kind in ("held", "missing", "extra"):
            print(f"  {kind:<8} {len(names):>2}: {names}")
    lost = {r: v[3] for r, v in results.items() if v[3]}
    print(f"  lost leadership {len(lost)}: {lost}")
    print(f"  guarantee: { {r: v[4] for r, v in results.items() if v[4]} }")
    print(f"  base pay: { {r: v[5] for r, v in results.items() if v[5]} }")
    print(f"  gas bonus: { {r: v[7] for r, v in results.items() if v[7]} }")
    print(f"  bonus: { {r: v[6] for r, v in results.items() if v[6] is not None} }")
    print(f"  tabs: {len(tabbed)} (no tab for held / not on the last 2 boards / no-rep)")
    return results


def copy_manual_entries(old_id, new_id):
    """After re-making a week's sheet: bring over what was typed by hand on
    the old one — Extra Payouts rows (first names resolved to the full rep
    name when there's exactly one), Lost Leadership ticks, typed Commission %
    / Training Bonus / Extra Bonus. Returns a short report."""
    from automations.commission_sheet.names import match_person
    from automations.recruiting_report.fill import open_by_key
    old, new = open_by_key(old_id), open_by_key(new_id)
    po = _payout_ws(old).get_values(value_render_option="FORMULA")
    report = []
    have = {r[0] for r in _payout_ws(new).get_values("A:A") if r}
    head_o = [str(x).strip() for x in po[0]]
    ao = head_o.index(AUTO_HEADER) if AUTO_HEADER in head_o else None   # old auto col
    for r in po[1:]:                              # reps added by hand: add again
        r = r + [""] * (len(head_o) + 1)
        if r[0] and r[0] not in have and ao is not None and _auto_load(r[ao], r[0]).get("manual"):
            add_rep(new_id, r[0], log=lambda m: None)
            report.append(f"{r[0]}: added by hand last time — added again")
    pn_ws = _payout_ws(new)
    pn = pn_ws.get_values(value_render_option="FORMULA")
    names = [r[0] for r in pn[1:] if r and r[0] and r[0] != "TOTAL"]
    row_of = {r[0]: i for i, r in enumerate(pn, 1) if r and r[0]}
    import json
    data = []
    c_pct, c_rule, c_lost = PC["Commission %"] - 1, PC["Level / Note"] - 1, PC["Lost Leadership Pay"] - 1
    zeroed = []
    for oi, r in enumerate(po[1:], 2):
        if not r or r[0] not in row_of or r[0] == "TOTAL":
            continue
        i = row_of[r[0]]
        cells = dict(zip(head_o, r))
        was = _auto_load(r[ao], r[0]) if ao is not None and len(r) > ao else {}
        f = lost_norm(cells.get("Lost Leadership Pay"))
        new_row = pn[i - 1] + [""] * AUTO_COL
        has_box = lost_norm(new_row[c_lost]) is not None   # Level 1-3 only
        f_typed = has_box and f is not None and (not was or f != lost_norm(was.get("f")))
        if f_typed:                               # changed by hand
            data.append({"range": f"{PL['Lost Leadership Pay']}{i}", "values": [[f]]})
        e_old = cells.get("Level / Note", cells.get(PAYOUT_OLD_HEADERS["Level / Note"], ""))
        t_kind, t_text = typed_note(e_old, was.get("e") if was else None)
        if t_kind:                                # a note typed in: keep it
            data.append({"range": f"{PL['Level / Note']}{i}",
                         "values": [[with_typed(str(new_row[c_rule]), t_kind, t_text)]]})
        b = cells.get("Commission %")
        m_old = (re.match(r"^=IF\([A-Z]+\d+=TRUE,[\d.]+,([\d.]+)\)$", b)
                 if isinstance(b, str) else None)
        if m_old:                                 # old tick-box formula -> drop-down one
            b = lost_formula(f"{PL['Lost Leadership Pay']}{i}", float(m_old.group(1)))
        elif isinstance(b, str) and b.startswith("=IF(") and '="Lose' in b:
            # point it at this sheet's Lost Leadership cell
            b = re.sub(r"\b[A-Z]+\d+=\"Lose", f'{PL["Lost Leadership Pay"]}{i}="Lose', b)
        blocked = (str(new_row[c_rule]).startswith("New start")
                   or "not paid" in str(new_row[c_rule]))
        if was:                                   # typed = differs from what was built
            b_typed = not _same_cell(b, _auto_b(was, i))
        else:                                     # older sheet: best guess
            b_typed = (b not in (None, "") and not str(b).startswith("=")
                       and str(new_row[c_pct]) != str(b))
        if b_typed and not blocked:
            data.append({"range": f"{PL['Commission %']}{i}", "values": [[b]]})
            report.append(f"{r[0]}: typed % {b}")
            if b in (None, ""):                   # "zero (orange)" — Maud 2026-12-10
                zeroed.append((r[0], i))
        for label in ("Training Bonus", PCT_BONUS, "Extra Bonus"):
            col = PL[label]
            v = cells.get(label)
            if v not in (None, "") and not str(v).startswith("="):   # typed, not formula
                data.append({"range": f"{col}{i}", "values": [[v]]})
    if data:
        pn_ws.batch_update(data, value_input_option="USER_ENTERED")
    if zeroed:                                    # orange row, no rep tab, like last time
        c = MISSING_FILL.fgColor.rgb[-6:]
        rgb = {k: int(c[j:j + 2], 16) / 255 for k, j in (("red", 0), ("green", 2), ("blue", 4))}
        reqs = [{"repeatCell": {"range": {"sheetId": pn_ws.id, "startRowIndex": i - 1,
                                          "endRowIndex": i, "startColumnIndex": 0,
                                          "endColumnIndex": len(PAYOUT_HEADERS)},
                                "cell": {"userEnteredFormat": {"backgroundColor": rgb}},
                                "fields": "userEnteredFormat.backgroundColor"}}
                for _n, i in zeroed]
        tabs = {w.title: w for w in new.worksheets()}
        reqs += [{"deleteSheet": {"sheetId": tabs[n].id}} for n, _i in zeroed if n in tabs]
        new.batch_update({"requests": reqs})
        report.append("zero (orange), no tab: " + ", ".join(n for n, _i in zeroed))
    ex_old = next((w for w in old.worksheets() if w.title in (TAB_EXTRA, "Extra")), None)
    rows = []
    for r in (ex_old.get_values("A2:D400") if ex_old else []):
        if not any(r):
            continue
        r = (list(r) + ["", "", "", ""])[:4]
        typ = r[1].strip()
        who = r[0].strip()
        if typ not in EXTRA_TYPES:                # "Other" is gone (Maud 11/24)
            report.append(f"Extra Payouts: {who} {typ} {r[2]} not copied — type "
                          f"{'/'.join(EXTRA_TYPES)} only")
            continue
        if who not in names:
            m, cands = match_person(who, names)
            if not m:   # "Christopher W": first name + surname initial
                t = who.split()
                hits = [n for n in names if len(t) == 2 and n.lower().startswith(t[0].lower() + " ")
                        and n.split()[-1].lower().startswith(t[1].lower().rstrip("."))]
                m = hits[0] if len(hits) == 1 else None
            if not m:   # a typo: one close spelling
                import difflib
                close = difflib.get_close_matches(who, names, n=2, cutoff=0.7) or \
                    [n for n in names if difflib.SequenceMatcher(
                        None, who.lower(), n.split()[0].lower()).ratio() >= 0.8]
                m = close[0] if len(close) == 1 else None
            if m:
                report.append(f"Extra Payouts: {who!r} -> {m}")
                who = m
            else:
                report.append(f"Extra Payouts: {who!r} is not on this sheet — not counted")
        rows.append([who, typ, r[2], r[3]])
    if ex_old:   # the old sheet's list wins over the build's carried rows
        new.worksheet(TAB_EXTRA).batch_clear([f"A2:D{EXTRA_ROWS + 1}"])
    if rows:
        ws = new.worksheet(TAB_EXTRA)
        ws.update(values=rows, range_name=f"A2:D{len(rows) + 1}",
                  value_input_option="USER_ENTERED", raw=False)
    return report


def add_rep(sheet_id, name, log=print):
    """Google Sheets: add a rep who isn't on this week's DD (e.g. someone only
    getting a Training Bonus — Maud 2026-11-24, Brian Sigman) — a payout row
    in alphabetical order with the same formulas as everyone else, the board's
    % / Level / Note, and their own tab. Type their bonus in afterwards.
    Flagged in the hidden auto record, so a re-make adds them again."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    ws = _payout_ws(sh)
    rows = ws.get_values(value_render_option="FORMULA")
    names = [str(r[0]).strip() if r else "" for r in rows]
    if name in names:
        log(f"{name} is already on the payout tab")
        return None
    raw = raw_ws(sh).get_values()
    ix = {h.strip(): i for i, h in enumerate(raw[0])}
    dds = dd_sunday(raw[1:], ix)
    board = read_board(dds, run_date=dds + dt.timedelta(days=7))
    pct, kind, note, lost, lvl = rule_for(name, board)
    if kind == KIND_HELD:                         # nothing to hold: no sales
        pct, kind, note = None, KIND_MISSING, "New start (no sales this week)"
    leader = pct is not None and kind == "leader"
    total = names.index("TOTAL") + 1
    c_rule, c_tp, c_g, c_pct = (PC[h] - 1 for h in ("Level / Note", "Total Payout",
                                                     "Guarantee", "Commission %"))
    reps = [(i, n) for i, n in enumerate(names[:total - 1], 1)
            if i > 1 and n and str((rows[i - 1] + [""] * AUTO_COL)[c_rule]) != NOTE_EXTRA]
    # a plain row of the same sort to copy formulas + look from
    def plain(i):
        r = rows[i - 1] + [""] * AUTO_COL
        return (str(r[c_tp]).startswith("=") and not r[c_g]
                and str(r[c_pct]).startswith("=IF(") == leader and r[c_pct] not in ("", None))
    ref = next((i for i, _n in reps if plain(i)), reps[0][0])
    at = next((i for i, n in reps if n.lower() > name.lower()), reps[-1][0])
    at = max(at, 3)                               # inside the TOTAL sums
    if ref >= at:
        ref += 1
    sid = ws.id
    rng = lambda r: {"sheetId": sid, "startRowIndex": r - 1, "endRowIndex": r,
                     "startColumnIndex": 0, "endColumnIndex": AUTO_COL}
    sh.batch_update({"requests": [
        {"insertDimension": {"range": {"sheetId": sid, "dimension": "ROWS",
                                       "startIndex": at - 1, "endIndex": at},
                             "inheritFromBefore": True}},
        {"copyPaste": {"source": rng(ref), "destination": rng(at),
                       "pasteType": "PASTE_NORMAL"}}]})
    i = at
    b = _b_value(kind, pct, lvl, i, pct is not None)
    vals = [{"range": f"A{i}", "values": [[name]]},
            {"range": f"{PL['Team']}{i}", "values": [[team_for(board, name)]]},
            {"range": f"{PL[SOURCE_HEADER]}{i}", "values": [[campaign_for(board, name)]]},
            {"range": f"{PL['Commission %']}{i}", "values": [[b]]},
            {"range": f"{PL['Level / Note']}{i}", "values": [[note]]},
            {"range": f"{PL['Lost Leadership Pay']}{i}", "values": [[lost_val(lost) if leader else ""]]},
            {"range": f"{PL['Guarantee']}{i}:{PL['Training Bonus']}{i}",
             "values": [[""] * (PC["Training Bonus"] - PC["Guarantee"] + 1)]},
            {"range": f"{PL['Extra Bonus']}{i}", "values": [[""]]},
            {"range": f"{PL[PARTNER_BONUS]}{i}", "values": [[""]]},
            {"range": f"{get_column_letter(AUTO_COL)}{i}",
             "values": [[_auto_json(name, leader, lvl if leader else pct,
                                    lost_val(lost) if leader else None, manual=True)]]}]
    ws.batch_update(vals, value_input_option="USER_ENTERED")
    if not leader:                                # no drop-down for non-leaders
        sh.batch_update({"requests": [{"setDataValidation": {"range": {
            "sheetId": sid, "startRowIndex": i - 1, "endRowIndex": i,
            "startColumnIndex": PC["Lost Leadership Pay"] - 1,
            "endColumnIndex": PC["Lost Leadership Pay"]}}}]})
    # their tab, in name order among the rep tabs
    tabs = sh.worksheets()
    if any(w.title.lower() == name.lower() for w in tabs):   # e.g. Order-Log tab
        refresh_rep_tabs(sheet_id, log=log)
        log(f"added {name} on row {i} ({note or 'no rule'}) — uses the tab already there")
        return i
    title = safe_title(name, {w.title.lower() for w in tabs})
    after = [w for w in tabs if w.title not in NOT_REP_TABS and w.title.lower() < title.lower()]
    index = (after[-1].index + 1) if after else len(tabs)
    wt = sh.add_worksheet(title=title, rows=60, cols=12, index=index)
    wt.update(values=[["Rep", name]], range_name="A1:B1")
    sh.batch_update({"requests": [{"updateDimensionProperties": {
        "range": {"sheetId": wt.id, "dimension": "COLUMNS", "startIndex": c,
                  "endIndex": c + 1}, "properties": {"pixelSize": w},
        "fields": "pixelSize"}} for c, w in ((0, 220), (1, 240), (2, 220))]})
    refresh_rep_tabs(sheet_id, log=log)
    log(f"added {name} on row {i} ({note or 'no rule'}) + tab {title!r}")
    return i


def hand_moves(sheet_id):
    """DD lines moved by hand on a sheet (MOVED_NOTE in Description Detail),
    as `moves` for main() — so a re-make keeps them."""
    from automations.recruiting_report.fill import open_by_key
    ed = open_by_key(sheet_id).worksheet(TAB_EDITED).get_values()
    h = {c: i for i, c in enumerate(ed[0])}
    out = []
    for r in ed[1:]:
        r = r + [""] * len(h)
        note = r[h[NOTE_COL]]
        if MOVED_NOTE in note:
            src = note.split(MOVED_NOTE, 1)[1].split(" · ")[0].strip()
            out.append({"customer": r[h["Customer Name"]], "from": src,
                        "to": r[h["Rep Full Name"]], "product": r[h["Product"]],
                        "sale_date": r[h["Sale Date"]]})
    return out


def rebuild(old_id, dd, out, name, order_log=None, carry_from=None,
            moves=(), log=print, spectrum=None, write_transfers=False, shared=None):
    """Re-make a live sheet from the DD: keeps its hand moves (plus any new
    `moves`), then remake() keeps every other hand entry."""
    mv = hand_moves(old_id) + list(moves)
    main(dd, out, carry_from=carry_from, pending_file=order_log, moves=mv,
         spectrum=spectrum, write_transfers=write_transfers,
         shared=shared or shared_lines(old_id))
    return remake(old_id, out, name, log=log)


def remake(old_id, xlsx, name, log=print):
    """Replace a live RH sheet with a new build and KEEP everything typed or
    changed by hand on the old one (Maud 2026-11-24): upload -> checkboxes ->
    copy_manual_entries -> fit -> groups -> board check -> rep tabs -> trash
    the old one (Drive trash, recoverable). Returns the new sheet id."""
    from automations.commission_sheet import weekly_drop as W
    from automations.commission_sheet.drive_auth import service
    svc = service()
    made = W.upload(svc, Path(xlsx), name)
    new = made["id"]
    log(f"uploaded {name!r}  {made.get('webViewLink', '')}")
    add_checkboxes(new)
    for line in copy_manual_entries(old_id, new):
        log(f"  kept: {line}")
    fit_columns(new)
    group_columns(new)
    sync_from_board(new, log=log)
    refresh_rep_tabs(new, log=log)
    default_font(new)
    fit_columns(new)
    fit_rows(new)
    svc.files().update(fileId=old_id, body={"trashed": True},
                       supportsAllDrives=True).execute()
    log(f"old version {old_id} moved to the Drive trash")
    return new


def fit_columns(sheet_id):
    """Google Sheets: fit every payout-tab column (A to the last header) to its
    text (Maud 2026-11-24). Done after upload — an .xlsx can't carry auto-fit."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    ws = _payout_ws(sh)
    # every tab's columns too (Maud 2026-12-03); the payout tab stops at its
    # last header so the hidden "auto" column stays as it is
    sh.batch_update({"requests": [{"autoResizeDimensions": {"dimensions": {
        "sheetId": w.id, "dimension": "COLUMNS", "startIndex": 0,
        "endIndex": len(PAYOUT_HEADERS) if w.id == ws.id else max(w.col_count, 1)}}}
        for w in sh.worksheets()]})
    return len(PAYOUT_HEADERS)


def default_font(sheet_id, size=BASE_FONT):
    """Google Sheets: the spreadsheet's default text size (empty cells, what
    gets typed in later) -> `size` (Maud 2026-12-03)."""
    from automations.recruiting_report.fill import open_by_key
    open_by_key(sheet_id).batch_update({"requests": [{"updateSpreadsheetProperties": {
        "properties": {"defaultFormat": {"textFormat": {"fontSize": size}}},
        "fields": "defaultFormat.textFormat.fontSize"}}]})


def fit_rows(sheet_id):
    """Google Sheets: every row of every tab fit to its text ("Fit to data",
    Maud 2026-12-03). Run last, after the rep tabs are re-laid."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    sh.batch_update({"requests": [{"autoResizeDimensions": {"dimensions": {
        "sheetId": w.id, "dimension": "ROWS", "startIndex": 0,
        "endIndex": max(w.row_count, 1)}}} for w in sh.worksheets()]})
    return len(sh.worksheets())


#: Collapsible column groups on the payout tab (Maud 2026-11-24): the pay
#: breakdown (Sunday Internet .. Training Bonus) and Bonus / NPA / Clawback.
#: 0-based, end exclusive.
#: Maud 2026-12-10: everything right of Lost Leadership Pay is one outer group
#: (added first), the two old groups nest inside it.
PAYOUT_GROUPS = ((PC["Total Payout"] - 1, PC["Clawback"]),
                 (PC[SUNDAY_HEADER] - 1, PC["Training Bonus"]),
                 (PC[PARTNER_BONUS] - 1, PC["Clawback"]))


def group_columns(sheet_id):
    """Google Sheets: add the payout tab's column groups (skips any that are
    already there, so a re-run doesn't nest them)."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    ws = _payout_ws(sh)
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId),columnGroups)"})
    have = set()
    for sheet in meta["sheets"]:
        if sheet["properties"]["sheetId"] == ws.id:
            have = {(g["range"]["startIndex"], g["range"]["endIndex"])
                    for g in sheet.get("columnGroups", [])}
    reqs = [{"addDimensionGroup": {"range": {
        "sheetId": ws.id, "dimension": "COLUMNS", "startIndex": a, "endIndex": b}}}
        for a, b in PAYOUT_GROUPS if (a, b) not in have]
    # The +/- sits at the START of each group, over its first column (Maud
    # 2026-11-24: "the other way" — Sheets puts it after the group by default).
    reqs.append({"updateSheetProperties": {
        "properties": {"sheetId": ws.id,
                       "gridProperties": {"columnGroupControlAfter": False}},
        "fields": "gridProperties.columnGroupControlAfter"}})
    sh.batch_update({"requests": reqs})
    return len(reqs) - 1


def add_checkboxes(sheet_id):
    """Google Sheets: put the - / Lose 5% + App Tier / Lose 5% only drop-down on every
    Level 1-3 row of the payout tab's Lost Leadership Pay column (an .xlsx
    upload can't carry one). Old TRUE/FALSE boxes are turned into the drop-down."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    ws = _payout_ws(sh)
    lc = PL["Lost Leadership Pay"]
    col = ws.get_values(f"{lc}1:{lc}400", value_render_option="UNFORMATTED_VALUE")
    rows = [(i, lost_norm(r[0])) for i, r in enumerate(col[1:], 2)
            if r and lost_norm(r[0]) is not None]
    reqs = [{"setDataValidation": {
        "range": {"sheetId": ws.id, "startRowIndex": r - 1, "endRowIndex": r,
                  "startColumnIndex": PC["Lost Leadership Pay"] - 1,
                  "endColumnIndex": PC["Lost Leadership Pay"]},
        "rule": {"condition": {"type": "ONE_OF_LIST",
                               "values": [{"userEnteredValue": c} for c in LOST_CHOICES]},
                 "strict": True, "showCustomUi": True}}}
        for r, _v in rows]
    if reqs:
        sh.batch_update({"requests": reqs})
        ws.batch_update([{"range": f"{lc}{r}", "values": [[v]]} for r, v in rows],
                        value_input_option="USER_ENTERED")
    return len(reqs)


def _rgb(hexs):
    return {"red": int(hexs[0:2], 16) / 255, "green": int(hexs[2:4], 16) / 255,
            "blue": int(hexs[4:6], 16) / 255}


def _api_cell(v, *, fmt=None, fill=None, bold=False, italic=False, size=None,
              color=None, left=False, border=True):
    """A Sheets API CellData with the same look style_workbook gives the .xlsx."""
    if v in (None, ""):
        val = None
    elif isinstance(v, bool):
        val = {"boolValue": v}
    elif isinstance(v, (int, float)):
        val = {"numberValue": v}
    elif str(v).startswith("="):
        val = {"formulaValue": str(v)}
    else:
        val = {"stringValue": str(v)}
    font = {"bold": bold, "italic": italic, "fontSize": max(size or 0, BASE_FONT)}
    if color:
        font["foregroundColor"] = _rgb(color)
    f = {"horizontalAlignment": "LEFT" if left else "CENTER",
         "verticalAlignment": "MIDDLE", "textFormat": font}
    if fill:
        f["backgroundColor"] = _rgb(fill)
    if fmt:
        f["numberFormat"] = ({"type": "PERCENT", "pattern": fmt} if "%" in fmt
                             else {"type": "CURRENCY", "pattern": fmt})
    if border:
        edge = {"style": "SOLID", "color": _rgb("8EA9C8")}
        f["borders"] = {k: edge for k in ("top", "bottom", "left", "right")}
    cell = {"userEnteredFormat": f}
    if val:
        cell["userEnteredValue"] = val
    return cell


def _api_top_row(r, a, b, c):
    kind = _top_kind(r, a)
    fa, fb, color, size = TOP_LOOK[kind]
    strong = kind in ("name", "total", "final")
    fmt = _top_fmt(a) if r > 1 else None
    cells = [_api_cell(a, fill=fa, bold=True, size=size, color=color),
             _api_cell(b, fmt=fmt, fill=fb, bold=strong, size=size, color=color)]
    cells.append({})                        # col C: {} + the fields mask = cleared
    return {"values": cells}


def _nz(v):
    try:
        return float(v or 0) != 0
    except (TypeError, ValueError):
        return False


def _same(x, y):
    try:
        return round(float(x), 2) == round(float(y), 2)
    except (TypeError, ValueError):
        return str(x if x is not None else "").strip() == str(y if y is not None else "").strip()


def sync_from_board(sheet_id, log=print):
    """Google Sheets: re-read Raf's sales board (levels, LinkedIn, apps, T/X,
    lateness, guarantee, gas bonus) and update the payout tab — Level / Note,
    Guarantee, Gas Bonus, and Commission % / Lost Leadership tick unless typed
    over by hand (Maud 2026-11-24: "always recheck the sales board"). Rows that
    would change between held / not held, or that would need a new rep tab, are
    only reported. Returns the changed rep names."""
    import json
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    ws = _payout_ws(sh)
    rows = ws.get_values(value_render_option="FORMULA")
    head = rows[0] + [""] * AUTO_COL
    if head[AUTO_COL - 1] != AUTO_HEADER:
        log("   board check: sheet has no auto column (made before 11/24) — skipped")
        return []
    raw = raw_ws(sh).get_values()
    ix = {h.strip(): i for i, h in enumerate(raw[0])}
    dds = dd_sunday(raw[1:], ix)
    board = read_board(dds, run_date=dds + dt.timedelta(days=7))
    ed = sh.worksheet(TAB_EDITED).get_values()
    eh = {h: i for i, h in enumerate(ed[0])}
    custs = collections.defaultdict(set)
    for r in ed[1:]:
        r = r + [""] * len(eh)
        if r[eh["Customer Name"]]:
            custs[_name_key(r[eh["Rep Full Name"]])].add(r[eh["Customer Name"]].strip().lower())
    apps = {k: len(v) for k, v in custs.items()}
    board.dd_apps = apps
    data, changed, notes = [], [], []
    c_rule, c_pct, c_lost = (PC[h] - 1 for h in ("Level / Note", "Commission %",
                                                  "Lost Leadership Pay"))
    for i, r in enumerate(rows[1:], 2):
        r = r + [""] * AUTO_COL
        name, e_cur, auto = str(r[0]).strip(), str(r[c_rule]), r[AUTO_COL - 1]
        if not name or name == "TOTAL" or e_cur == NOTE_EXTRA:
            continue
        key = _name_key(name)
        pct, kind, note, lost, lvl = rule_for(name, board)
        held_now = e_cur.startswith("New start")
        if held_now != (kind == KIND_HELD) or (not auto and kind != KIND_HELD):
            if held_now != (kind == KIND_HELD):
                notes.append(f"{name}: board now says {'held' if kind == KIND_HELD else 'not held'}"
                             " — re-make the sheet to change that")
            continue
        if held_now:
            continue
        off = key in board.off
        g_amt, g_days = (None, "") if off else guarantee_for(key, board)
        gas = None if off or kind == KIND_MISSING else gas_for(name, board, apps)
        if g_amt:
            note += " · Guarantee" + g_days
        if lost:
            note += f" · {lost}"
        leader = pct is not None and kind == "leader"
        want_b = _b_value(kind, pct, lvl, i, pct is not None)
        want_f = lost_val(lost) if leader else None
        was = _auto_load(auto, name)
        upd = {}
        apps_v, note = split_apps(note, key, board)
        if str(r[PC[APPS_HEADER] - 1]) != str("" if apps_v is None else apps_v):
            upd[PL[APPS_HEADER]] = "" if apps_v is None else apps_v
        t_kind, t_text = typed_note(e_cur, was.get("e") if was else None)
        if e_cur != with_typed(note, t_kind, t_text):
            upd[PL["Level / Note"]] = with_typed(note, t_kind, t_text)
        team = team_for(board, name)
        if team and str(r[PC["Team"] - 1]).strip() != team:
            upd[PL["Team"]] = team                # Team follows the board
        for h, v in (("Guarantee", g_amt), ("Gas Bonus", gas)):
            if not _same_cell(r[PC[h] - 1], v):
                upd[PL[h]] = v if v is not None else ""
        b_auto = bool(was) and _same_cell(r[c_pct], _auto_b(was, i))   # not typed over
        if b_auto and not _same_cell(r[c_pct], want_b):
            upd[PL["Commission %"]] = want_b      # follow the board
        f_cur = lost_norm(r[c_lost])
        f_auto = bool(was) and was.get("f") is not None and f_cur == lost_norm(was["f"])
        if f_auto and want_f is not None and f_cur != want_f:
            upd[PL["Lost Leadership Pay"]] = want_f
        if e_cur.startswith(NOTE_NOT_ON) and not note.startswith(NOTE_NOT_ON):
            notes.append(f"{name}: now on the board — re-make the sheet for their tab")
        if not upd:
            continue
        if was:
            new_auto = _auto_json(
                name, leader if b_auto else was["lead"],
                (lvl if leader else pct) if b_auto else was["pct"],
                want_f if f_auto and want_f is not None else was["f"],
                manual=was.get("manual", False), e=note)
            if new_auto != auto:
                upd[get_column_letter(AUTO_COL)] = new_auto
        for col, v in upd.items():
            data.append({"range": f"{col}{i}", "values": [[v]]})
        changed.append(f"{name} ({', '.join(c for c in upd if c != get_column_letter(AUTO_COL))})")
    if data:
        ws.batch_update(data, value_input_option="USER_ENTERED")
    log(f"   board check: {len(changed)} row(s) updated"
        + (f": {'; '.join(changed)}" if changed else ""))
    for n in notes:
        log(f"   !! {n}")
    return changed


def _add_paid_tabs(sh, pv, tabs, got, log=print):
    """A rep tab (with their sales) for anyone now paid who has none — an
    orange row that got a % or a bonus typed in (Maud 2026-12-23)."""
    have = {str(vr["values"][0][1]).strip().lower() for vr in got
            if vr.get("values") and len(vr["values"][0]) > 1}
    need = []
    for r in pv[1:]:
        r = list(r) + [""] * len(PAYOUT_HEADERS)
        nm, note = str(r[0]).strip(), str(r[PC["Level / Note"] - 1])
        if (nm and nm != "TOTAL" and note != NOTE_EXTRA and not note.startswith("New start")
                and _nz(r[PC["Final Pay"] - 1]) and nm.lower() not in have):
            need.append(nm)
    if not need:
        return False
    ed = sh.worksheet(TAB_EDITED).get_values(value_render_option="UNFORMATTED_VALUE",
                                             date_time_render_option="FORMATTED_STRING")
    used = {w.title.lower() for w in sh.worksheets()}
    money_fmt = {"numberFormat": {"type": "CURRENCY", "pattern": MONEY}}
    for nm in need:
        title = safe_title(nm, used)
        order = sh.worksheets()
        after = [w for w in order if w.title not in NOT_REP_TABS and w.title.lower() < title.lower()]
        first = next((w.index for w in order if w.title not in NOT_REP_TABS), len(order))
        mine = [(list(r) + [""] * len(EDITED_COLS))[1:len(EDITED_COLS)] for r in ed[1:]
                if r and str(r[0]).strip() == nm]
        wt = sh.add_worksheet(title=title, rows=max(60, len(mine) + 30), cols=12,
                              index=(after[-1].index + 1) if after else first)
        rows = [["Rep", nm]]
        if mine:
            end = 3 + len(mine)
            rows += [[], [c for c, _ in EDITED_COLS[1:]]] + mine
            rows.append([""] * 7 + [LINES_TOTAL, f"=SUM(I4:I{end})"])
        wt.update(values=rows, range_name="A1", value_input_option="USER_ENTERED", raw=False)
        if mine:
            wt.format("A3:I3", {"textFormat": {"bold": True}, "horizontalAlignment": "CENTER"})
            wt.format(f"A4:I{end + 1}", {"horizontalAlignment": "CENTER"})
            wt.format(f"H{end + 1}:I{end + 1}", {"textFormat": {"bold": True}})
            wt.format(f"I4:I{end + 1}", money_fmt)
        log(f"   new rep tab: {nm} ({len(mine)} sale line(s))")
    return True


def refresh_rep_tabs(sheet_id, log=print, force=False):
    """Google Sheets: re-lay every rep tab's top block from what's on the sheet
    now — rows back to back, only what applies, one row per Extra Payouts entry
    (NPA / Clawback / Other) with its note in column C (Maud 2026-11-24).
    Rows are inserted / deleted above the sales so nothing below moves out of
    place. A tab that already matches is left alone, so a pass with nothing
    new typed in changes nothing (force=True re-writes every tab, e.g. after
    a look change). Returns the tabs it changed."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    pv = _payout_ws(sh).get_values(value_render_option="UNFORMATTED_VALUE")
    pay = {str(r[0]).strip(): list(r) + [""] * len(PAYOUT_HEADERS)
           for r in pv[1:] if r and r[0]}
    extras = collections.defaultdict(list)
    try:
        ex = sh.worksheet(TAB_EXTRA).get_values(
            f"A2:D{EXTRA_ROWS + 1}", value_render_option="UNFORMATTED_VALUE")
    except Exception:                             # noqa: BLE001 — older sheet
        ex = []
    for r in ex:
        r = (list(r) + ["", "", "", ""])[:4]
        if str(r[0]).strip() and str(r[1]).strip() in EXTRA_TYPES and _nz(r[2]):
            extras[str(r[0]).strip()].append(
                (str(r[1]).strip(), float(r[2]), str(r[3] or "").strip()))

    skip = set(NOT_REP_TABS) | {OLD_TAB_PAYOUT, "Extra"}
    tabs = [w for w in sh.worksheets() if w.title not in skip]
    if not tabs:
        return []
    got = sh.values_batch_get([f"'{w.title}'!A1:C60" for w in tabs],
                              params={"valueRenderOption": "FORMULA"})["valueRanges"]
    if _add_paid_tabs(sh, pv, tabs, got, log):
        tabs = [w for w in sh.worksheets() if w.title not in skip]
        got = sh.values_batch_get([f"'{w.title}'!A1:C60" for w in tabs],
                                  params={"valueRenderOption": "FORMULA"})["valueRanges"]
    reqs, changed = [], []
    # Sheets made before 11/24 had label-fill conditional rules on the rep
    # tabs' top rows; they'd paint over the cyan / grey -> drop them.
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId),conditionalFormats)"})
    tab_ids = {w.id for w in tabs}
    for sheet in meta["sheets"]:
        sid = sheet["properties"]["sheetId"]
        if sid in tab_ids:
            for k in reversed(range(len(sheet.get("conditionalFormats", [])))):
                reqs.append({"deleteConditionalFormatRule": {"sheetId": sid, "index": k}})
    for w, vr in zip(tabs, got):
        cur = [(list(r) + ["", "", ""])[:3] for r in vr.get("values", [])]
        if not cur or cur[0][0] != "Rep":
            continue
        rep = str(cur[0][1]).strip()
        top = 0
        while top < len(cur) and str(cur[top][0]).strip():
            top += 1
        row = pay.get(rep)
        if row is None:
            if not any(str(c[0]).startswith(PENDING_BANNER) for c in cur[:4]):
                log(f"   refresh: {rep!r} not on the payout tab — tab left alone")
            continue
        v = {h: row[PC[h] - 1] for h in PAYOUT_HEADERS}
        show = {PL["Commission %"]: v["Commission %"] not in (None, "") and _nz(v["Commission"]),
                PL["Lost Leadership Pay"]: is_lost(v["Lost Leadership Pay"]),
                "Lost Guarantee Pay": bool(re.search(r"\d+ of \d+ days", str(v["Level / Note"]))),
                "Level / Note": rep_note(v["Level / Note"]) != "",
                "App Last Week": str(v[APPS_HEADER]).strip() != "",
                PL["Total Payout"]: True,
                **{PL[h]: _nz(v[h]) for h in (
                    "Revenue Brought In", SUNDAY_HEADER, "Commission",
                    "Guarantee", "Base Pay", PARTNER_BONUS, "Gas Bonus", "Training Bonus",
                    "Extra Bonus")},
                # Final Pay shown when something sits around it (Maud 11/24)
                # Final Pay = Total Payout + Extra Bonus: only shown when
                # it's different (Maud 2026-12-03)
                PL["Final Pay"]: _nz(v["Extra Bonus"]) or any(e[0] == GIVEN for e in extras.get(rep, [])),
                "xb_label": _xb_label(v.get(PCT_BONUS))}
        owed = owed_for(v["Level / Note"], v["Extra Bonus"])
        if owed:
            show["owed"] = owed
            show["xb_rest"] = money(v["Extra Bonus"]) - owed[1] > 0.005
        cb = [(a, b) for a, b, _c in cur[1:top]
              if str(a).strip() and str(a) not in STD_LABELS
              and not str(a).startswith(("Extra Bonus (", OWED_LABEL))
              and not _extra_type(a) and not str(a).startswith("=")]
        want = top_spec(rep, show, cb, extras.get(rep, []))
        if not force and len(want) == top and all(
                _same(x, y) for wr, cr in zip(want, cur[:top]) for x, y in zip(wr, cr)):
            continue
        sid = w.id
        if len(want) > top:
            reqs.append({"insertDimension": {"range": {
                "sheetId": sid, "dimension": "ROWS", "startIndex": top,
                "endIndex": len(want)}, "inheritFromBefore": True}})
        elif len(want) < top:
            reqs.append({"deleteDimension": {"range": {
                "sheetId": sid, "dimension": "ROWS", "startIndex": len(want),
                "endIndex": top}}})
        reqs.append({"updateCells": {
            "range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": len(want),
                      "startColumnIndex": 0, "endColumnIndex": 3},
            "rows": [_api_top_row(i, *t) for i, t in enumerate(want, 1)],
            "fields": "userEnteredValue,userEnteredFormat"}})
        changed.append(w.title)
    if reqs:
        sh.batch_update({"requests": reqs})
        try:
            fit_columns(sheet_id)               # re-laid tabs fit their text too
            fit_rows(sheet_id)
        except Exception as e:                  # noqa: BLE001
            log(f"   refresh: row fit skipped ({type(e).__name__})")
    log(f"   refresh: {len(changed)} rep tab(s) re-laid"
        + (f": {', '.join(changed)}" if changed else " (nothing new)"))
    update_rep_pnl(sheet_id, log)
    return changed


def update_rep_pnl(sheet_id, log=print):
    """Same change onto Bas / MJ / OG / Algemar PNL tabs (Brought In, Got Paid,
    new reps on their trainer's tab) — every build / re-make / refresh (Maud's
    Loom 2026-11-24). A failure here is reported, never stops the sheet work."""
    try:
        from automations.commission_sheet.rep_pnl import fill
        fill(sheet_id, write=True, log=log)
    except Exception as e:                          # noqa: BLE001
        log(f"   !! rep PNL not updated ({type(e).__name__}: {e})")


def cli(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dd-file", help="already-downloaded ORG DD Detail crosstab")
    ap.add_argument("--restyle", help="existing workbook to rename + restyle only")
    ap.add_argument("--out", help="where to save the .xlsx")
    ap.add_argument("--no-board", action="store_true",
                    help="don't read Raf's board (every %% left blank)")
    ap.add_argument("--write-transfers", action="store_true",
                    help="write PAID / PARTIALLY / CANCELLED back to ATT Sales Transfers")
    ap.add_argument("--order-log-file", help="already-downloaded Order Log crosstab "
                    "(else it's pulled from Tableau)")
    ap.add_argument("--refresh", metavar="SHEET_ID",
                    help="re-lay the rep tabs' top blocks on this Google Sheet, then stop")
    ap.add_argument("--spectrum", help="Credico '<Saturday>~Alphalete Marketing~"
                    "Commissions.xlsx' to add the Spectrum lines")
    ap.add_argument("--carry-from", help="last week's RH sheet id: carry its held "
                                         "new starts' sales onto this week")
    a = ap.parse_args(argv)
    if a.refresh:  # noqa: SIM102
        sync_from_board(a.refresh)
        refresh_rep_tabs(a.refresh)
        return
    if not a.out:
        ap.error("--out is required")
    if a.restyle:
        restyle(a.restyle, a.out)
        return
    dd = a.dd_file
    if not dd:
        from automations.commission_sheet.sources import fetch_dd
        dd = fetch_dd()
    main(dd, a.out, use_board=not a.no_board, carry_from=a.carry_from, spectrum=a.spectrum,
         pending_file=a.order_log_file, write_transfers=a.write_transfers)


if __name__ == "__main__":
    cli()
