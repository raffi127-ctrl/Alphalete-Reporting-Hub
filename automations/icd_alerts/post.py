"""OUR side: read what the ICD laptops relayed, decide what is new, post it.

THIS IS WHERE EVERY DECISION LIVES. The laptops report totals; nothing they do
can put a message in Slack. That is not politeness, it is the control Megan
asked for (2026-09-10, "we want to control the ecosystem"): an office is
switched off in `offices.py` or in the relay workbook's 'Relay Keys' tab, and
the next sweep it goes quiet -- with nothing to uninstall and no cooperation
needed from the ICD.

THE BASELINE RULE MOVED HERE from the laptop, and is stronger for it. 'Last
Posted JSON' lives on the relay row, so it survives a runner being re-imaged, a
laptop being restored from backup, and the same totals being relayed twice. The
worst a confused laptop can do is hand us numbers we have already seen, which
produces nothing.

  python -m automations.icd_alerts.post                 # dry run: show it
  python -m automations.icd_alerts.post --send          # actually post
  python -m automations.icd_alerts.post --office kash

DRY RUN IS THE DEFAULT and --send is the only way anything reaches Slack.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import queue
import re
import sys
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from automations.icd_alerts import offices as O
from automations.shared.credit_check_line import (credit_line, passed_line,
                                                  records_line, tablet_line)
from automations.shared.sale_hype import shape as H_SHAPE
from automations.icd_alerts import rep_names as RN

# The relay workbook: 'Lucy Access App' (Megan supplied it 2026-09-11). The
# Apps Script in resources/icd-alerts-relay.gs is bound to THIS workbook, and
# its 'Relay Keys' tab is the list of who may hand anything in at all.
# Sheet1 is Megan's and is left alone.
RELAY_SPREADSHEET_ID = "1_5YGHhZ0gCYVZzHl7TPnP-6_75xaI0kcjPinQdVTlKg"
RELAY_TAB = "ICD Relay"

CHANNELS_TAB = "Office Channels"
FAULTS_TAB = "ICD Faults"
# DAYS THE APEX SETUP LINES STAY QUIET. Offices are closed, so a "not pressed
# in 5 min" means nobody is there, not that something broke (Eve 2026-11-26,
# Thanksgiving: "podemos pausar estos avisos hoy?"). The row is still marked
# handled on the ICD Faults tab, so nothing piles up for the next day.
# Fri 11/27 - Sun 11/29 too (Eve 2026-11-27: "reactivemos estos avisos el
# lunes recien, hoy estoy off y el fin de semana tambien y no quiero
# spammear a megan"). Back on by themselves Monday 11/30.
APEX_SETUP_QUIET_DAYS = frozenset({
    dt.date(2026, 11, 26), dt.date(2026, 11, 27),
    dt.date(2026, 11, 28), dt.date(2026, 11, 29),
})
# "NOTHING WAS PRESSED" ONCE A DAY, EVERYTHING ELSE ALWAYS (Eve 2026-12-01,
# after three DMs about Jairo by 11:16: "si algo distinto le aparece en la
# pantalla quiero saberlo, lo unico que no quiero recibir es el aviso
# constante de que no presiono un boton o que no cambio nada"). An ending
# that says "not pressed" is DMed the first time today; the SAME ending again
# that day is held. A different ending -- progress, a new page, an Apex
# error, a crash, DONE -- always goes. A held row is still marked on the ICD
# Faults tab ("<stamp> held"), so it is there to read.
APEX_SETUP_HELD = "held"


def apex_setup_ending(summary: str) -> str:
    """'Apex setup 11:16: finish: X [screen: ...]' -> 'finish: X'."""
    s = str(summary or "").split(" [screen:")[0]
    return re.sub(r"^.*?Apex setup \d\d:\d\d: ", "", s).strip()


def apex_setup_dms_sent(rows, day: dt.date) -> Dict[str, set]:
    """Per office: the endings of `day`'s apex-setup rows already DMed
    (marked, not held). `rows` = the ICD Faults tab, header first."""
    sent: Dict[str, set] = {}
    for row in rows[1:]:
        if len(row) <= F_POSTED or (row[F_STAGE] or "").strip() != "apex-setup":
            continue
        if _day_key(row[F_DAY]) != day.isoformat():
            continue
        mark = (row[F_POSTED] or "").strip()
        if not mark or mark.endswith(APEX_SETUP_HELD):
            continue
        office = (row[F_OFFICE] or "").strip().lower()
        sent.setdefault(office, set()).add(apex_setup_ending(row[F_SUMMARY]))
    return sent


def apex_setup_held(f: Dict, sent: Dict[str, set]) -> bool:
    """True = a 'not pressed' ending already DMed today: hold it."""
    end = apex_setup_ending(f.get("summary"))
    return "not pressed" in end and end in sent.get(f["office"], set())


# The fault row, written by the laptop except for the last column, which
# is ours and is what stops one problem being announced twice.
F_OFFICE, F_DAY, F_STAGE, F_SUMMARY, F_DETAIL = 0, 1, 2, 3, 4
F_COUNT, F_FIRST, F_LAST, F_LOCAL, F_AGENT, F_PLATFORM = 5, 6, 7, 8, 9, 10
F_POSTED = 11
# Both halves are the same shape: what the office asked for, then what a
# human approved. A laptop writes only the asking columns.
CH_OFFICE, CH_OWNER, CH_ASKED, CH_ASKED_JSON, CH_ASKED_AT = 0, 1, 2, 3, 4
CH_APPROVED_JSON, CH_APPROVED = 5, 6
CH_KN_WANTED, CH_KN_JSON, CH_KN_HOURS = 7, 8, 9
CH_KN_APPROVED_JSON, CH_KN_APPROVED = 10, 11
CH_OV_NAME = 12
# TEXT DESTINATIONS. An office can have the same board sent to an iMessage
# group AS WELL AS its Slack channels (Megan 2026-09-15), so these sit beside
# the knocks columns rather than replacing them.
CH_TX_WANTED, CH_TX_JSON = 13, 14
CH_TX_APPROVED_JSON, CH_TX_APPROVED = 15, 16

# The prefix that makes a group chat look like a channel to the posting pass.
# Doing it this way means cadence, "is it due", the per-destination sent
# markers and the one-failure-must-not-cost-the-others handling are all the
# code that already exists, rather than a second copy that drifts.
TEXT_DEST_PREFIX = "imessage:"


def is_text_dest(channel_id: str) -> bool:
    return (channel_id or "").startswith(TEXT_DEST_PREFIX)


def text_group_of(channel_id: str) -> str:
    return (channel_id or "")[len(TEXT_DEST_PREFIX):]

COL_OFFICE, COL_DAY, COL_RECORDS = 0, 1, 2
COL_RECEIVED, COL_LOCAL_TIME, COL_AGENT = 3, 4, 5
COL_LAST_POSTED, COL_POSTED_AT = 6, 7
# APPENDED, not inserted. Sales arrived after offices were already relaying,
# and the deployed script and the sheet cannot be changed in the same instant
# -- so the new columns went on the END and every position above is untouched.
# An office still running the older agent simply leaves these blank.
COL_SALES, COL_LAST_POSTED_SALES = 8, 9
# {machine_id: {name, last}} -- merged by the relay, never overwritten, so an
# office running two computers shows both. Appended, like the sales columns,
# because the deployed script writes by POSITION.
COL_MACHINES = 10

# The knocks tab gained the same two facts, because the offices that only ever
# post knocks were the ones we knew nothing about.
KNOCKS_TAB = "ICD Knocks"
KN_AGENT, KN_MACHINES = 8, 9

# A laptop that has not checked in for this long is asleep, shut, or off wifi.
# Worth SAYING, never worth alerting the office about -- they cannot act on it
# and it is not their job to.
STALE_MINUTES = 45

# One poster at a time. Two overlapping runs would each read the same
# 'Last Posted' and each decide the same credit checks were new -- the one
# failure this design has no way to take back, because it happens in front of
# the office. launchd will not overlap a fast run, but a slow Sheets call is
# exactly when a second tick arrives.
LOCK_PATH = Path.home() / ".config" / "recruiting-report" / "icd_alerts_post.lock"
LOCK_STALE_MINUTES = 20

# When each office was last told it had gone quiet. REPEATED EVERY 30 MINUTES
# while it stays down (Megan 2026-09-12), not once a day.
#
# It was once a day, reasoning that a second message about a laptop somebody
# had already been asked to wake is nagging. That is true of a five-minute
# tick and false of a half-hour one: an office whose machine is off is losing
# its alerts the whole time, and one message at 11am that they scrolled past
# is not a fix. Half an hour is slow enough not to hector and often enough to
# be noticed.
WARNED_PATH = Path.home() / ".config" / "recruiting-report" / "icd_alerts_quiet.json"
NUDGE_REPEAT_MIN = 30
# 11am on the OFFICE'S clock. Their agent starts sweeping at 10:00 local, so
# by 11 it has had four chances to say hello -- silence then is a real problem,
# and it is early enough that a nudge still saves the day rather than reporting
# on a lost one. Nobody is helped by "they have not checked in" at 10:05.
QUIET_WARN_AFTER_HOUR = 11

# WHEN A STILL-QUIET MACHINE IS MENTIONED AGAIN (Megan 2026-10-20: "as soon
# as it goes down we should report and then every 4 hours not every 30 min").
# Every 30 minutes was fine for a channel post nobody had to answer; in a
# group DM with the owner it is nagging. The first nudge is not delayed.
NUDGE_STILL_QUIET_MIN = 240
QUIET_WARN_UNTIL_HOUR = 21
# A Saturday check-in counts as "still going after the 17:00 end" only from
# 17:15 on. The agent's own final pass lands seconds-to-minutes after 17:00.
SAT_PAST_END_GRACE_MIN = 15


def quiet_watch_open(local: dt.datetime,
                     last_local: Optional[dt.datetime] = None) -> bool:
    """Is it a time of day when a silent office computer means something?

    SATURDAY CLOSES AT THE AGENT'S OWN SATURDAY END (17:00 local), not 21:00.
    After that the agent stops reading knocks and stops its sign-in probes;
    the only thing left that can check in is a sales read, and that only
    RESUMES a SaraPlus session -- it never signs in. So every office whose
    session is not resumable (any office on the emailed-code wall, a refused
    password, or a session that simply aged out) goes silent at 16:58 on
    purpose and comes back at its midnight close-out. 2026-10-17 posted six
    "alerts computer last checked in at 16:58" threads (Cyrus, Rashad, Tre,
    Carlos B2B, Eveliz at 16:58 ET, Luke at 17:03 PT) that kept saying "still
    quiet" until 21:30 -- every one of those machines checked in again at its
    00:0x close-out. A watcher that cries wolf every Saturday is one people
    stop reading.

    UNLESS IT WAS STILL CHECKING IN AFTER THE END (Megan 2026-11-07). Cyrus
    relayed sales until 17:51 that Saturday, went silent, and nobody told him
    -- his owners-chat number sat 5 lines short all evening. A machine that
    checked in after 17:00 proves its session was still resuming, so silence
    after that is a real stop, not the 16:58 one above. `last_local` is its
    last check-in on the OFFICE'S clock; such an office keeps the weekday
    watch (to QUIET_WARN_UNTIL_HOUR).

    "AFTER" MEANS PAST A GRACE, NOT ONE SECOND PAST (2026-11-28). The agent's
    own last Saturday pass can stamp a few seconds after 17:00 -- Jamis's
    stamped 17:00:05, counted as "still resuming", and he got two "gone
    quiet" DMs that evening (restarted his computer for nothing) before it
    checked in at its 00:01 close-out as usual. SAT_PAST_END_GRACE_MIN keeps
    that final pass on the normal side of the line; Cyrus's 17:51 is still
    well past it.
    """
    from automations.icd_alerts import config as C
    if local.weekday() == 5:
        end_h, end_m = C.SATURDAY_END_HHMM
        if (local.hour, local.minute) >= (end_h, end_m):
            cutoff = local.replace(hour=end_h, minute=end_m, second=0,
                                   microsecond=0) + dt.timedelta(
                                       minutes=SAT_PAST_END_GRACE_MIN)
            past_end = (last_local is not None
                        and last_local.date() == local.date()
                        and last_local.replace(tzinfo=None)
                        >= cutoff.replace(tzinfo=None))
            if not past_end:
                return False
    return QUIET_WARN_AFTER_HOUR <= local.hour <= QUIET_WARN_UNTIL_HOUR


class RelayNotConfigured(RuntimeError):
    pass


# --- the pure part (unit-tested offline) ------------------------------------
def decide(records: Dict[str, int],
           last_posted: Optional[Dict[str, int]],
           name_for: Optional[Callable[[str], str]] = None,
           line: Callable[[str, int, int], str] = records_line
           ) -> Tuple[List[str], Dict[str, int], bool]:
    """(lines to post, what to record as posted, was this a baseline).

    BASELINE = we have never posted for this office/day. Everything the office
    has done so far reads as new, and announcing it would tell them at 3pm
    about credit checks from 9am as though they just happened. So the first
    pass records and stays silent. The AO sweep learned this by sending 42
    messages in one go on the day it shipped.

    Counts only ever move UP: a short or half-rendered grid on a laptop reads
    LOW, and taking that at face value would let the next good pass 'gain' the
    same credit checks again and ping twice about one event.
    """
    # `name_for` spells the rep the way her office does; the KEYS stay
    # SaraPlus's, because that is what 'Last Posted' is keyed by and a renamed
    # key would read as a new rep with a count of zero. See rep_names.
    show = name_for or (lambda n: n)
    records = {str(k): int(v) for k, v in (records or {}).items()}
    if last_posted is None:
        return [], records, True

    prev = {str(k): int(v) for k, v in last_posted.items()}
    merged = dict(prev)
    lines = []
    for rep, n in sorted(records.items()):
        was = prev.get(rep, 0)
        if n > was:
            lines.append(line(show(rep), n, n - was))
            merged[rep] = n
    return lines, merged, False


# The Wireless credit checks ride inside each rep's sales under these keys
# (relay._with_credit). Their "last posted" lives in the same place.
CREDIT_KEYS = ("Credit Checked", "Credit Passed")


def _credit_of(sales: Optional[Dict]) -> Dict[str, Dict[str, int]]:
    out = {}
    for rep, m in (sales or {}).items():
        if isinstance(m, dict) and any(k in m for k in CREDIT_KEYS):
            out[str(rep)] = {k: int(m.get(k, 0) or 0) for k in CREDIT_KEYS}
    return out


def decide_credit(sales: Optional[Dict], last_sales: Optional[Dict],
                  name_for: Optional[Callable[[str], str]] = None
                  ) -> Tuple[List[str], Dict[str, Dict[str, int]], bool]:
    """(credit-check + passed lines, what to record, was this a baseline).

    THE SAME TWO RULES AS EVERYTHING ELSE HERE. BASELINE: the first time an
    office's credit checks are seen today they are recorded, not announced --
    that is the first relay of the day, and it is also the sweep right after
    the office's machine updates to the agent that reads them, which would
    otherwise declare the whole morning at once. A single rep moving from
    nothing still announces: that is a genuine first check, not a backlog.
    ONLY UP: a short grid reads low, and believing it re-announces later.

    A FAILED CHECK NEVER POSTS: it is a 'Credit Checked' with no 'Credit
    Passed' after it, so it gets the second line and simply never the third.
    """
    show = name_for or (lambda n: n)
    now = _credit_of(sales)
    prev = _credit_of(last_sales)
    if last_sales is None or (not prev and len(
            [r for r, m in now.items() if any(m.values())]) > 1):
        return [], now, True
    merged = {r: dict(m) for r, m in prev.items()}
    lines = []
    for rep, m in sorted(now.items()):
        was = prev.get(rep, {k: 0 for k in CREDIT_KEYS})
        rec = merged.setdefault(rep, {k: 0 for k in CREDIT_KEYS})
        for key, line in (("Credit Checked", credit_line),
                          ("Credit Passed", passed_line)):
            n, w = m[key], was.get(key, 0)
            if n > w:
                lines.append(line(show(rep), n, n - w))
                rec[key] = n
    return lines, merged, False


def with_credit_state(merged_sales: Dict, credit: Dict[str, Dict[str, int]]) -> Dict:
    """The sales state to write back, carrying the credit counts posted so far."""
    if not credit:
        return merged_sales
    out = {k: dict(v) for k, v in (merged_sales or {}).items()}
    for rep, m in credit.items():
        out.setdefault(rep, {}).update(m)
    return out


def decide_sales(sales: Dict, last_posted: Optional[Dict],
                 campaign=None) -> Tuple[List[str], Dict, bool]:
    """(hype lines, what to record as posted, was this a baseline).

    Same two rules the credit checks follow, for the same reasons. BASELINE:
    the first sight of a day announces nothing, or an office enrolling at 3pm
    would have every sale since lunchtime declared as if it had just landed.
    ONLY UP: a short or half-rendered grid reads LOW, and believing it would
    let the next good pass re-announce a sale that is already on the board.

    One line per REP, not per metric -- a rep who puts up an Int and two lines
    in the same sweep made ONE sale, and the tier is read off their whole day
    exactly as the AO board reads it.
    """
    from automations.shared import sale_hype as H

    # THE CAMPAIGN'S OWN METRIC NAMES, not AT&T's. Comparing a Box payload
    # against ("Int", "Int Up", "DTV", "NL") read every rep as all-zero, so
    # nothing ever "moved" and the channel stayed quiet with no error.
    names = H.shape(campaign).metrics
    sales = {str(k): {m: int(v.get(m, 0) or 0) for m in names}
             for k, v in (sales or {}).items()}
    if last_posted is None:
        return [], sales, True

    # A BACKLOG ARRIVING IN ONE TICK IS NOT LIVE ACTIVITY. When an office turns
    # sales on mid-day, its first payload carries everything sold since
    # morning, and the rule above cannot see it: something already recorded an
    # empty {} as "posted", so this reads as ordinary movement and the whole
    # day is declared at once. Cyrus, 2026-09-12: five sales announced in one
    # burst at 14:18, the oldest three hours stale.
    #
    # What separates the two cases is HOW MANY REPS MOVE AT ONCE. Reps do not
    # all sell inside the same two-minute tick, so a jump from nothing to
    # several reps is a backlog being handed over, while a genuine first sale
    # of the day is exactly one rep -- and that one still announces normally.
    if not last_posted and len([r for r, m in sales.items()
                                if any(m.values())]) > 1:
        return [], sales, True

    prev = {str(k): {m: int(v.get(m, 0) or 0) for m in names}
            for k, v in last_posted.items()}
    merged = {k: dict(v) for k, v in prev.items()}
    moved = []
    for rep, now_m in sorted(sales.items()):
        was = prev.get(rep) or {m: 0 for m in names}
        if any(now_m.get(m, 0) > was.get(m, 0) for m in names):
            moved.append(rep)
        merged[rep] = {m: max(now_m.get(m, 0), was.get(m, 0)) for m in names}
    return moved, merged, False


def _nds_scoreboard(sales: Dict, fired: List[str], show=None, teams=None,
                    money=None) -> str:
    """NDS: Air / lines / upgrades as three sections, upgrades OUTSIDE the
    total (Megan, 2026-09-22: "colten should have AIR / NLs / Upgrade - 3
    sections" ... "I don't think upgrades count as a unit of sale though").

    NEW INTERNET COUNTS (Megan, 2026-12-14). NDS reps do sell it -- Tableau's
    NDS Product Sales Summary had 1 to 7 NEW INTERNET a week for every one of
    the 7 NDS offices, WE 12/13 -- and the weekly knock boards already counted
    it. "Int" is new internet only (sale_hype.metrics_for takes upgrades and
    Air out), so it goes in the rep's number and TOTALS, with its own line
    under the names on a day somebody sold one. Upgrades still don't count.

    Air comes over on its own key since agent release 2026.09.22.7; before
    that it sits inside "Int Up", so a payload without "Air" shows the whole
    bucket as upgrades until the office's machine updates.
    """
    from automations.alphalete_sales_board import notify as N
    rows = []
    for rep, m in (sales or {}).items():
        m = m or {}
        air = int(m.get("Air", 0) or 0)
        up = max(int(m.get("Int Up", 0) or 0) - air, 0)
        nl = int(m.get("NL", 0) or 0)
        net = int(m.get("Int", 0) or 0)
        if air + nl + net + up <= 0:
            continue
        rows.append((show(rep) if show else rep, air + nl + net, air, nl, up,
                     rep, net))
    if not rows:
        return ""
    rows.sort(key=lambda r: -r[1])
    flames = set(fired or [])
    lines = []
    for name, n, air, nl, up, raw, net in rows:
        parts = ["%d Air" % air] if air else []
        parts += ["%d NL" % nl] if nl else []
        parts += ["%d Int" % net] if net else []
        parts += ["%d Up" % up] if up else []
        # The rep's $ for the day (Carlos 2026-11-28, "(2NL, $800)"):
        # icd_alerts.vantura_revenue, Carlos's office only.
        amount = _money_of(money, raw, nl, air)
        if amount:
            parts.append("${:,}".format(amount))
        line = "%s %d (%s)" % (N.short_name(name), n, ", ".join(parts))
        if raw in flames or name in flames:
            line += " " + N.FIRE
        lines.append(line)
    lines.append("")
    lines.append("Air: %d" % sum(r[2] for r in rows))
    lines.append("NL's: %d" % sum(r[3] for r in rows))
    internet = sum(r[6] for r in rows)
    if internet:
        lines.append("Internet: %d" % internet)
    lines.append("Upgrades: %d" % sum(r[4] for r in rows))
    lines.append("%s TOTALS: %d" % (N.TROPHY, sum(r[1] for r in rows)))
    if teams is not None:
        # One line per team under TOTALS, like Raf's (Carlos 2026-11-19).
        # A team's number is what TOTALS counts: Air + lines + new internet,
        # no upgrades.
        lines.extend(N.team_lines([(r[0], {"NL": r[1]}) for r in rows], teams))
    return "\n".join(lines)


def _lines_scoreboard(sales: Dict, fired: List[str], show, per_rep, totals) -> str:
    """The AT&T-shaped board with only the metrics a campaign sells.

    `per_rep`: (metric, label) pairs for the breakdown in parentheses;
    `totals`: (metric, label) pairs for the block under the names. TOTALS
    is the sum of the listed metrics only.
    """
    from automations.alphalete_sales_board import notify as N
    keys = [m for m, _l in totals]
    rows = []
    for rep, m in (sales or {}).items():
        m = m or {}
        n = sum(int(m.get(k, 0) or 0) for k in keys)
        if n <= 0:
            continue
        rows.append((show(rep) if show else rep, n, m, rep))
    if not rows:
        return ""
    rows.sort(key=lambda r: -r[1])
    flames = set(fired or [])
    lines = []
    for name, n, m, raw in rows:
        parts = ["%d %s" % (int(m.get(k, 0) or 0), label)
                 for k, label in per_rep if int(m.get(k, 0) or 0)]
        line = "%s %d" % (N.short_name(name), n)
        if parts:
            line += " (%s)" % ", ".join(parts)
        if raw in flames or name in flames:
            line += " " + N.FIRE
        lines.append(line)
    lines.append("")
    for k, label in totals:
        lines.append("%s: %d" % (label, sum(int((r[2] or {}).get(k, 0) or 0) for r in rows)))
    lines.append("%s TOTALS: %d" % (N.TROPHY, sum(r[1] for r in rows)))
    return "\n".join(lines)


def _box_scoreboard(sales: Dict, fired: List[str], show=None) -> str:
    """Box: 'Name 2 (27,000 kWh)' per rep, then Contracts / kWh / TOTALS."""
    from automations.alphalete_sales_board import notify as N
    rows = []
    for rep, m in (sales or {}).items():
        n = int((m or {}).get("Sales", 0) or 0)
        if n <= 0:
            continue
        kwh = int((m or {}).get("Volume", 0) or 0)
        rows.append((show(rep) if show else rep, n, kwh, rep))
    if not rows:
        return ""
    rows.sort(key=lambda r: -r[1])          # stable: ties keep relay order
    flames = set(fired or [])
    lines = []
    for name, n, kwh, raw in rows:
        line = "%s %d" % (N.short_name(name), n)
        if kwh:
            line += " (%s kWh)" % format(kwh, ",")
        if raw in flames or name in flames:
            line += " " + N.FIRE
        lines.append(line)
    lines.append("")
    lines.append("Contracts: %d" % sum(r[1] for r in rows))
    lines.append("kWh: %s" % format(sum(r[2] for r in rows), ","))
    lines.append("%s TOTALS: %d" % (N.TROPHY, sum(r[1] for r in rows)))
    return "\n".join(lines)


def _verizon_scoreboard(sales: Dict, fired: List[str], show=None) -> str:
    """Verizon: 'Name 3' per rep, highest first, flame on who moved, then
    TOTALS -- the "countdown" Nico asked for (2026-11-06, Carlos: "I think he
    means the sales count"). LINES, one per :drop_of_blood: on the office's
    tally (Megan: "the number of emojis is the number of lines")."""
    from automations.alphalete_sales_board import notify as N
    rows = [(show(rep) if show else rep, int((m or {}).get("Lines", 0) or 0), rep)
            for rep, m in (sales or {}).items()]
    rows = [r for r in rows if r[1] > 0]
    if not rows:
        return ""
    rows.sort(key=lambda r: -r[1])
    flames = set(fired or [])
    lines = ["%s %d%s" % (N.short_name(name), n,
                          (" " + N.FIRE) if (raw in flames or name in flames) else "")
             for name, n, raw in rows]
    lines.append("")
    # "APPS" is the room's word (Carlos 2026-11-06: "Every 🩸 is an app" --
    # "his crew has 8 apps"); each one equals a Credico line that day.
    lines.append("Apps: %d" % sum(r[1] for r in rows))
    lines.append("%s TOTALS: %d" % (N.TROPHY, sum(r[1] for r in rows)))
    return "\n".join(lines)


def first_read_board(merged_sales: Dict, campaign=None, show=None) -> List[str]:
    """ONE board to Slack on the first read of a day that already carries
    sales -- the same picture the text group gets, labelled as a snapshot.

    Megan 2026-10-06, Eveliz: her first good read landed mid-afternoon, the
    text group got the standings, and #south-shore-b2b-sales got nothing,
    because a baseline announces no sales (it must not: they are hours old
    and would read as fresh). A labelled board is not an announcement, and a
    channel that gets nothing while the texts get a board reads as broken.
    No hype lines, no flames, no gif. Empty when nobody has sold yet
    (scoreboard_text returns "" then), so a 10am first read with zeros posts
    nothing -- never a blank board [[feedback_never_post_blank]].
    """
    board = scoreboard_text(merged_sales, [], campaign, show)
    return ["_Today so far:_\n" + board] if board else []


def catchup_lines(board: str) -> str:
    """The Slack half of a catch-up: ONLY the reps who sold while the machine
    was dark, one line each with their day's count -- no standings, no
    INT/Upgrades/NL's/TOTALS block.

    Megan 2026-10-21, seeing the full board land in #takeoff-b2b: "I don't
    think the scorecard is supposed to post here." Same rule as the first
    read (above): the standings are the TEXT GROUP's board; Slack gets the
    per-sale lines. Every board shape puts its rep lines first, a blank
    line, then the totals, and marks who moved with the flame -- so the trim
    is the same for AT&T, NDS and Box. Empty when the board is empty.
    """
    from automations.alphalete_sales_board import notify as N
    reps = (board or "").split("\n\n", 1)[0].splitlines()
    moved = [l for l in reps if N.FIRE in l]
    return "\n".join(moved or reps)


def sara_standings_text(records: Dict, show=None, now: Optional[dt.datetime] = None,
                        title: str = "SARA CHECKS") -> str:
    """The list Frank Matos types into his group by hand (2026-11-09):

        SARA CHECKS — 3:45 PM
        MEKHI HENRY 4
        JAMAL 3
        ...
        TOTAL: 21 IN SARA

    records = {rep: credit checks today} off the office's own relay. Reps with
    0 are left off (his list only names people who have run one); sorted by
    count, then name, names UPPERCASE the way he writes them. Empty when
    nobody has a check -- never post blank."""
    rows = [(int(v or 0), str(k)) for k, v in (records or {}).items() if int(v or 0) > 0]
    if not rows:
        return ""
    rows.sort(key=lambda t: (-t[0], t[1]))
    stamp = (now or dt.datetime.now()).strftime("%-I:%M %p") if os.name != "nt" \
        else (now or dt.datetime.now()).strftime("%I:%M %p").lstrip("0")
    lines = ["%s — %s" % (title, stamp)]
    for n, rep in rows:
        name = (show(rep) if show else rep) or rep
        lines.append("%s %d" % (str(name).upper(), n))
    lines.append("")
    lines.append("TOTAL: %d IN SARA" % sum(n for n, _ in rows))
    return "\n".join(lines)


def _sara_moved(records: Dict, last: Dict) -> bool:
    """Did any rep's credit-check count change since the last post?"""
    r = {str(k): int(v or 0) for k, v in (records or {}).items()}
    l = {str(k): int(v or 0) for k, v in (last or {}).items()}
    return any(r.get(k, 0) != l.get(k, 0) for k in set(r) | set(l))


def _money_of(money, raw, nl, air):
    """money(raw login, nl, air) -> whole dollars, or None; never raises."""
    if money is None:
        return None
    try:
        return money(raw, nl, air)
    except Exception:  # noqa: BLE001 -- the $, never the text
        return None


def scoreboard_text(sales: Dict, fired: List[str], campaign=None,
                    show=None, teams=None, money=None, spectrum=None,
                    spectrum_fired=()) -> str:
    """The day's standings for an office's TEXT GROUP -- Raf's partner-chat
    layout, off the office's own relayed sales (Megan, 2026-09-22: "for
    those enrolled in LucyECO can we build out this for their text alerts
    as well? Like we have in the partner chat for Raf?").

    One line per rep with a sale, highest first, the Int/Up/DTV/NL breakdown,
    a flame on whoever moved THIS sweep, then the INT/Upgrades/DTV/NL's/
    TOTALS block. No team lines yet: an ECO office has no live board to
    assign reps to teams (Megan: "the team breakdown will have to wait").
    No weekly figure either, for the same reason.

    BOX GETS ITS OWN LINES (Megan, 2026-09-22): contracts and kWh, no
    Big/Huge -- "we should remove the big/huge verbiage". Same shape of
    text so a Box group reads like an AT&T one: reps highest first, a
    flame on who moved, then the totals block. Any other shape returns ""
    rather than a board that says nobody sold.
    """
    from automations.shared import sale_hype as H
    names = tuple(H.shape(campaign).metrics)
    if names == ("Sales", "Volume", "Big", "Huge"):
        return _box_scoreboard(sales, fired, show)
    if str(campaign or "").strip().lower() == "nds":
        return _nds_scoreboard(sales, fired, show, teams=teams, money=money)
    if names == ("Lines", "Sales"):
        return _verizon_scoreboard(sales, fired, show)
    if names != ("Int", "Int Up", "DTV", "NL"):
        return ""
    from automations.alphalete_sales_board import notify as N
    # ONE LINE PER PERSON (Carlos 2026-11-25): a rep selling under someone
    # else's login (rep_names.SOLD_UNDER) shows as the real seller, and the
    # real seller's own login is a second row -- "Jacob Isaiah Ortega 2" and
    # "Jacob Ortega 2". Rows whose shown names are the same first + last are
    # summed under the longest spelling.
    named, alias = {}, {}
    for rep, m in (sales or {}).items():
        shown = show(rep) if show else rep
        k = _rep_key(shown) or shown
        if k in alias:
            keep = alias[k]
            if len(shown) > len(keep):
                named[shown] = named.pop(keep)
                alias[k] = keep = shown
            tot = named[keep]
            for metric, v in dict(m or {}).items():
                try:
                    tot[metric] = int(tot.get(metric, 0) or 0) + int(v or 0)
                except (TypeError, ValueError):
                    tot.setdefault(metric, v)
        else:
            alias[k] = shown
            named[shown] = dict(m or {})
    flames = [alias.get(_rep_key(f) or f, f)
              for f in ((show(r) if show else r) for r in (fired or []))]
    # A Spectrum sale alone is a board too (Raf's, spectrum_slack): an AT&T
    # zero with Spectrum on the board must not read as "nobody sold".
    spec_units = sum(int(r.get(k, 0) or 0) for r in (spectrum or ())
                     for k in ("Int", "TV", "NL"))
    if not any(N.rep_total(m) for m in named.values()) and not spec_units:
        return ""
    # `teams` = the office's own sales-board team book (Raf's, 2026-11-05:
    # "We want the team stats on there every post"); None for an office
    # with no board, which keeps the old shape.
    return N.leaderboard(named, flames, None, (), flag_missing=False,
                         teams=teams, spectrum=spectrum,
                         spectrum_fired=spectrum_fired)


def _rep_key(name: str) -> str:
    """'first last', lowered, letters only -- so OwnerVille's 'Chloe A.
    Johnson' and SaraPlus's 'CHLOE JOHNSON' are one person."""
    import unicodedata
    plain = unicodedata.normalize("NFKD", name or "").encode(
        "ascii", "ignore").decode().lower()
    parts = re.sub(r"[^a-z ]", " ", plain).split()
    return " ".join([parts[0], parts[-1]]) if parts else ""


def _same_rep(key: str, knocked) -> str:
    """The knocker `key` is, or "". Exact first, then a short first name on
    the same last name -- 'max allen' is 'maximilian allen' on OwnerVille
    (Ryan's office, 2026-10-22), and counting him twice reads as a zero."""
    if key in knocked:
        return key
    first, _, last = key.partition(" ")
    hits = [k for k in knocked if k.partition(" ")[2] == last
            and (k.startswith(first) or first.startswith(k.partition(" ")[0]))]
    return hits[0] if len(hits) == 1 else ""


def _apps(m: Dict, campaign=None) -> int:
    """What 'got on the board' counts: APPS, never an upgrade on its own
    (Raf's rule on his own board -- see icd_sales_board/site.py)."""
    m = m or {}
    names = tuple(H_SHAPE(campaign).metrics)
    if names == ("Sales", "Volume", "Big", "Huge"):
        return int(m.get("Sales", 0) or 0)
    if str(campaign or "").strip().lower() == "nds":
        return int(m.get("Air", 0) or 0) + int(m.get("NL", 0) or 0)
    if names == ("Lines", "Sales"):              # Verizon: lines, like NL
        return int(m.get("Lines", 0) or 0)
    return sum(int(m.get(k, 0) or 0) for k in ("Int", "DTV", "NL"))


def eco_headcount(sales: Dict, knock_rows: List[Dict], campaign=None,
                  show=None) -> List[Tuple[str, str]]:
    """Raf's headcount block for an ECO office, worked out from its own
    relays (Megan 2026-10-22: "Was this applied to all those on Lucy Eco as
    well?"). Raf's comes off his sales board's formulas; an ECO office has no
    such sheet, so:

      in the field  = everyone who knocked today, plus anyone who sold
      on the board  = reps with an app (an upgrade alone is not an app)
      rolled a zero = in the field minus on the board

    Same labels as Raf's sheet, so notify.headcount_lines prints both the
    same way. [] when the office relayed no knocks today -- with sellers only,
    every day would read 100% on the board.
    """
    day = _eco_field(sales, knock_rows, campaign, show)
    if not day:
        return []
    field, board, apps, ints = day
    n = len(field)
    out = [("Total Reps in the Field / Board / Zero", str(n)),
           ("Reps that got on the Board", str(len(board))),
           ("Reps that rolled a Zero", str(n - len(board))),
           ("% of Reps on the Board", "%d%%" % round(100.0 * len(board) / n))]
    if tuple(H_SHAPE(campaign).metrics) == ("Int", "Int Up", "DTV", "NL"):
        out.append(("New INT per Rep AVG", "%.1f" % (ints / n)))
    out.append(("App per Rep AVG", "%.1f" % (apps / n)))
    return out


# STANDINGS TEXT PAUSED -- logged, NOT sent; the group approval and the
# office stay as they are, so turning it back on is deleting the line.
# Raf's was paused 11/5 (two boards a minute apart) and switched ON 11/6 when
# Lucy 1 stopped texting his room (Megan: "Raf now has an ECO machine").
TEXT_PAUSED: Dict[str, str] = {}


# OFFICES WHOSE HEADCOUNT IS THEIR OWN SALES BOARD'S, not worked out from
# knocks. Raf's sheet counts the field by roll call (Raf 2026-11-01: knocks
# miss reps walking together or working apartments), and his Lucy 1 board
# copies that block as it reads. On 2026-11-05 his Eco text said 57 in the
# field off knocks while the Lucy 1 text said 46 off the sheet, one minute
# apart in the same room. Eve 2026-11-05: make the Eco one read like Lucy 1.
BOARD_HEADCOUNT = {"raf"}


def board_headcount(key: str, day: dt.date, log=print) -> Optional[List[Tuple[str, str]]]:
    """The sales board's own headcount block for an office in
    BOARD_HEADCOUNT -- the same cells Lucy 1's text copies
    (alphalete_sales_board.fill.board_stats). None = not such an office.
    A read that fails returns [] -- the block is dropped, same as Lucy 1 does,
    never swapped for the knocks count that would disagree with it."""
    return board_reads(key, day, None, log=log)[0]


def board_reads(key: str, day: dt.date, sales: Optional[Dict], log=print,
                sheet_sellers: Optional[List[str]] = None
                ) -> Tuple[Optional[List[Tuple[str, str]]], List[str]]:
    """(headcount block, reps who sold with no row on the board) for an
    office in BOARD_HEADCOUNT, off ONE read of the tab. (None, []) for any
    other office. A failed read gives ([], []) -- both bits are dropped,
    never the text.

    `sheet_sellers`, when given, is filled with the reps whose row already
    shows an app today -- off the same read -- so the Spectrum headcount
    doesn't count a rep the sheet already counts (spectrum_slack.headcount).

    The second list is Lucy 1's "X sold with no row on this week's board"
    note (Eve 2026-11-06, when Raf's text moved to his Eco): the same match
    Lucy 1 does (calc.match_name + the Sales Text Aliases tab), skipping JD
    and guest-office reps exactly like calc.calculate does."""
    if key not in BOARD_HEADCOUNT:
        return None, []
    try:
        from automations.alphalete_sales_board import fill as SB
        ws = SB.open_tab(day)
        grid = ws.get_all_values()
        stats = SB.board_stats(ws, grid, day)
        if sheet_sellers is not None:
            from automations.alphalete_sales_board import spectrum_slack as _SS
            sheet_sellers.extend(_SS.sold_on_sheet(grid, day))
    except Exception as e:  # noqa: BLE001 -- the block, never the text
        log("%-10s sales board headcount skipped: %s: %s"
            % (key, type(e).__name__, str(e)[:160]))
        return [], []
    unlisted: List[str] = []
    if sales:
        try:
            from automations.alphalete_sales_board import (
                aliases as SA, calc as SC, config as SBC, notify as N)
            from automations.total_knocks import guests as G
            names = SB.board_names(grid)
            alias_map = SA.load()
            for rep, m in sales.items():
                if not N.rep_total(m or {}):
                    continue
                raw = str(rep or "").strip()
                if raw.upper() in SBC.EXCLUDE_REPS:
                    continue
                if G.guest_for(SBC.GUEST_HOST, raw):
                    continue
                if not SC.match_name(raw, names, alias_map)[0]:
                    unlisted.append(raw)
        except Exception as e:  # noqa: BLE001 -- the note, never the text
            log("%-10s no-row check skipped: %s: %s"
                % (key, type(e).__name__, str(e)[:160]))
            unlisted = []
    return stats, unlisted


def no_row_note(unlisted: List[str]) -> List[str]:
    """Lucy 1's footer, word for word (alphalete_sales_board.notify)."""
    if not unlisted:
        return []
    from automations.alphalete_sales_board import notify as N
    who = ", ".join(N.short_name(r) for r in unlisted)
    return ["", "%s %s sold with no row on this week's board - counted "
                "above, not on the board yet." % (N.FIRE, who)]


def _eco_field(sales: Dict, knock_rows: List[Dict], campaign=None, show=None):
    """(field {rep key: name to print}, on-the-board keys, apps, new INTs), or
    None when the office relayed no knocks today. The one count behind both
    the headcount block and the zero list, so the names can't disagree with
    "Reps that rolled a Zero"."""
    from automations.total_knocks import pull as TP
    shown = show or (lambda rep: rep)

    def tidy(rep):
        rep = str(shown(rep) or rep).strip()
        return rep.title() if rep.isupper() else rep

    knocked = {}
    for r in knock_rows or []:
        rep = r.get(TP.COL_REP, "")
        if int(r.get(TP.COL_TOTAL_KNOCKS, 0) or 0) > 0 and _rep_key(rep):
            knocked.setdefault(_rep_key(rep), tidy(rep))
    if not knocked:
        return None
    field, board = dict(knocked), set()
    apps = ints = 0
    for rep, m in (sales or {}).items():
        m = m or {}
        if not any(int(v or 0) for v in m.values() if isinstance(v, (int, float))):
            continue
        keys = {_rep_key(rep), _rep_key(show(rep) if show else rep)} - {""}
        # One person, whichever spelling the knocks used.
        k = next((h for h in map(lambda k: _same_rep(k, knocked), sorted(keys))
                  if h), min(keys) if keys else "")
        if not k:
            continue
        field.setdefault(k, tidy(rep))
        a = _apps(m, campaign)
        if a:
            board.add(k)
        apps += a
        ints += int(m.get("Int", 0) or 0)
    return field, board, apps, ints


def eco_zero_lines(sales: Dict, knock_rows: List[Dict], campaign=None,
                   show=None) -> List[str]:
    """The reps on a zero BY NAME, under the headcount block (Ryan McSpadden,
    2026-11-04: "Could we have this text also include the reps that are on
    zeros??"). Same people the "rolled a Zero" line counts: knocked today, no
    app yet. [] when nobody is on a zero or no knocks came in."""
    day = _eco_field(sales, knock_rows, campaign, show)
    if not day:
        return []
    field, board = day[0], day[1]
    names = sorted((field[k] for k in field if k not in board), key=str.lower)
    return ["", "Reps on a Zero:"] + names if names else []


def _text_teams(key, office, day, log=print):
    """The team book behind an office's standings text, or None. Raf's is his
    own sales board's Team column; Carlos's is the Vantura Master's NDS Sales
    Board (vantura_teams, 2026-11-19). Never raises."""
    try:
        from automations.icd_alerts import vantura_teams as VT
        vantura = key in VT.OFFICE_KEYS
    except Exception:  # noqa: BLE001 -- a machine without the file: as before
        vantura = False
    if vantura:
        try:
            return VT.for_day(day, log=lambda m: log("%-10s %s" % (key, m)),
                              campaign=VT.campaign_for(key), office=key)
        except Exception:  # noqa: BLE001 -- a team split never costs the text
            return None
    from automations.icd_alerts import knocks_post as _KP
    return _KP._teams_for(office, day)


def _text_money(key, day, log=print):
    """money(login, nl, air) for Carlos's NDS standings text (vantura_revenue,
    Carlos 2026-11-28), else None. Never raises."""
    try:
        from automations.icd_alerts import vantura_revenue as VR
        if key not in VR.OFFICE_KEYS:
            return None
        return VR.for_day(day, log=lambda m: log("%-10s %s" % (key, m)))
    except Exception:  # noqa: BLE001 -- a machine without the file: as before
        return None


def _week_team_block(key, day, office, sales, show, teams, log=print) -> str:
    """Carlos's 8:30pm-and-after week-by-team section (vantura_teams), or ''.
    Units count the way the text's TOTALS does. Never raises."""
    try:
        from automations.icd_alerts import vantura_teams as VT
        if key not in VT.OFFICE_KEYS or teams is None or not (
                key in VT.WEEK_EVERY_POST or VT.week_due()):
            return ""
        from automations.shared import sale_hype as _SH
        nds = str(office.campaign or "").strip().lower() == "nds"
        today = []
        for rep, m in (sales or {}).items():
            m = m or {}
            # NDS: apps only (no upgrades). Any other campaign: its own
            # shape's total -- Verizon counts LINES, the text's TOTALS.
            n = (int(m.get("Air", 0) or 0) + int(m.get("NL", 0) or 0)) if nds \
                else _SH.rep_total(m, office.campaign)
            today.append(((show(rep) if show else rep), n))
        return "\n" + "\n".join(VT.week_lines(teams, today, day))
    except Exception as e:  # noqa: BLE001 -- the block, never the text
        log("%-10s week team block skipped: %s: %s" % (key, type(e).__name__, str(e)[:120]))
        return ""


def _standings_board(key, day, office, board_sales, flames, show, tab,
                     knocks_today, log=print, spectrum=None, spectrum_fired=()):
    """The whole day's standings the text group gets -- the scoreboard plus
    the headcount block, zero names and no-row note. Returns (board,
    knocks_today) so the knocks are read at most once a pass. `spectrum` =
    Raf's Spectrum rows off Slack (alphalete_sales_board.spectrum_slack)."""
    from automations.icd_alerts import config as _CFG
    from automations.icd_alerts import knocks_post as _KP
    from automations.icd_alerts import vantura_teams as _VT
    teams = _text_teams(key, office, day, log=log)
    # Carlos 2026-12-11: week block on every post, no today-team lines, no
    # headcount block (vantura_teams.WEEK_EVERY_POST).
    week_only = key in _VT.WEEK_EVERY_POST
    board = scoreboard_text(board_sales, flames, office.campaign, show,
                            teams=None if week_only else teams,
                            money=_text_money(key, day, log=log),
                            spectrum=spectrum, spectrum_fired=spectrum_fired)
    if not board:
        return board, knocks_today
    board += _week_team_block(key, day, office, board_sales, show, teams, log)
    if week_only:
        return board, knocks_today
    # RAF'S HEADCOUNT BLOCK under the totals, same as his partner chat
    # (Megan 2026-10-22). Knocks read once, on first need.
    if knocks_today is None:
        knocks_today = _knocks_today(tab.spreadsheet, day)
    from automations.alphalete_sales_board import notify as N
    on_sheet: List[str] = []
    stats, unlisted = board_reads(key, day, board_sales, log=log,
                                  sheet_sellers=on_sheet)
    if stats is None:
        stats = eco_headcount(board_sales, knocks_today.get(key),
                              office.campaign, show)
    if spectrum is not None:
        # Spectrum-only sellers are on the board too (Megan 2026-12-14). The
        # sheet behind `stats` gets them on the next 5-minute sweep
        # (spectrum_fill); `on_sheet` keeps those already there from counting
        # twice, so only the newest are added here.
        from automations.alphalete_sales_board import spectrum_slack as _SS
        stats = _SS.headcount(stats, spectrum, teams, att_on_board=[
            (show(r) if show else r) for r, m in (board_sales or {}).items()
            if _apps(m, office.campaign)], on_sheet=on_sheet)
    hc = N.headcount_lines(stats)
    if hc:
        board += "\n" + "\n".join(hc)
    if _CFG.zero_names_wanted(key):
        zeros = eco_zero_lines(board_sales, knocks_today.get(key),
                               office.campaign, show)
        if zeros:
            board += "\n" + "\n".join(zeros)
    # Last, where Lucy 1 puts it: who sold with no row on the board.
    note = no_row_note(unlisted)
    if note:
        board += "\n" + "\n".join(note)
    return board, knocks_today


SLACK_STANDINGS_PATH = (Path.home() / ".config" / "recruiting-report"
                        / "icd_slack_standings.json")


def slack_standings_due(was: Optional[int], total: int, every: int,
                        first_read: bool = False) -> Tuple[bool, int]:
    """(post now?, step to record). Posts each time TOTALS reaches the next
    multiple of `every` -- 3, 6, 9 -- once each, even if two sales land in one
    read. Nothing recorded yet today, or the day's first read: record, no post."""
    step = int(total) // int(every)
    if was is None or first_read:
        return False, step
    return step > was, max(step, was)


def _slack_standings_step(key: str, day: dt.date) -> Optional[int]:
    """Which multiple of N the office's Slack standings last went out at
    today; None = nothing recorded yet today."""
    try:
        v = json.loads(SLACK_STANDINGS_PATH.read_text()).get(
            "%s|%s" % (day.isoformat(), key))
    except (OSError, ValueError):
        return None
    return None if v is None else int(v)


def _save_slack_standings_step(key: str, day: dt.date, step: int) -> None:
    try:
        seen = json.loads(SLACK_STANDINGS_PATH.read_text())
    except (OSError, ValueError):
        seen = {}
    seen = {k: v for k, v in seen.items() if k.startswith(day.isoformat())}
    seen["%s|%s" % (day.isoformat(), key)] = int(step)
    try:
        SLACK_STANDINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SLACK_STANDINGS_PATH.write_text(json.dumps(seen, indent=2, sort_keys=True))
    except OSError:
        pass


def _knocks_today(book, day: dt.date) -> Dict[str, List[Dict]]:
    """{office key: today's relayed knock rows}, ONE read of 'ICD Knocks'
    for the whole tick. {} if the tab is missing or unreadable -- the block
    decorates the text, it never stops it."""
    from automations.icd_alerts import knocks_map as KM, knocks_post as KP
    try:
        values = book.worksheet(KP.KNOCKS_TAB).get_all_values()
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for row in values[1:]:
        row = list(row) + [""] * (KP.KN_ROWS + 1 - len(row))
        if _day_key(row[KP.KN_DAY]) != day.isoformat():
            continue
        try:
            raw = json.loads(row[KP.KN_ROWS] or "[]")
        except ValueError:
            continue
        out[(row[KP.KN_OFFICE] or "").strip().lower()] = KM.to_rows(raw)
    return out


BACKSLIDE_PATH = (Path.home() / ".config" / "recruiting-report"
                  / "icd_backslides.json")

# How far a number has to fall before it is worth saying. A contract being
# typed can wobble by a little; a third of a megawatt is not a wobble.
BACKSLIDE_MIN = {"Volume": 25000}
BACKSLIDE_DEFAULT = 1


def backslid(sales: Dict, last_posted: Optional[Dict],
             campaign=None) -> List[Dict]:
    """Reps whose CUMULATIVE numbers went DOWN since the last read.

    These metrics are a running total for the day, so they should only ever
    rise. When one falls, the source changed its mind -- and decide_sales
    cannot tell us, because its ONLY UP rule answers a fall with max(now,
    was): right for not re-announcing a sale, and it means the drop leaves no
    trace at all.

    WHY THAT MATTERS, and it is not tidiness. An alert fires on the delta the
    moment it is read. Vianey Silva read 500,000 kWh at 18:14 on 2026-09-18
    and 165,000 twenty minutes later, with her sale count going UP and her
    Big/Huge flags appearing -- a contract mid-entry, not a half-megawatt day.
    The high number is what got announced, and the high number is what the
    day keeps, because max() pinned it there.

    Megan: "keep an eye on that volume dropping thing."

    Pure and offline-testable. Returns [] when nothing fell.
    """
    from automations.shared import sale_hype as H
    names = H.shape(campaign).metrics
    if not last_posted:
        return []
    out = []
    for rep, now_m in sorted((sales or {}).items()):
        was = (last_posted or {}).get(str(rep)) or {}
        for m in names:
            before = int(was.get(m, 0) or 0)
            after = int((now_m or {}).get(m, 0) or 0)
            drop = before - after
            if drop >= BACKSLIDE_MIN.get(m, BACKSLIDE_DEFAULT) and before > 0:
                out.append({"rep": str(rep), "metric": m,
                            "from": before, "to": after, "drop": drop})
    return out


def record_backslides(office_key: str, found: List[Dict],
                      day: Optional[dt.date] = None, log=print) -> None:
    """Keep them, so a pattern is visible rather than a single odd afternoon."""
    if not found:
        return
    day = (day or dt.date.today()).isoformat()
    for f in found:
        log("BACKSLID: %s %s %s %s -> %s"
            % (office_key, f["rep"], f["metric"], f["from"], f["to"]))
    try:
        data = json.loads(BACKSLIDE_PATH.read_text())
    except (OSError, ValueError):
        data = {}
    rows = data.setdefault(day, [])
    stamp = dt.datetime.now().isoformat(timespec="seconds")
    for f in found:
        rows.append(dict(f, office=office_key, at=stamp))
    try:
        BACKSLIDE_PATH.parent.mkdir(parents=True, exist_ok=True)
        BACKSLIDE_PATH.write_text(json.dumps(data, indent=2, sort_keys=True))
    except OSError:
        pass


# THE TEXT FOLLOWS SARAPLUS DOWN, ONCE IT HAS SAID SO TWICE (Eveliz's A
# Players B2B text, 2026-10-31: "I have 2 lines on my Sara (not 3)" / "and i
# did 1 not 2"). SaraPlus showed Gian-Carlo 3 and Zachary 2 on one read and
# 2 and 1 a few minutes later; decide_sales' ONLY UP rule kept the 3 and the
# 2 on the board for the rest of the day. Same on 10/29 (Yave 10 -> 5) and
# 10/30 (Aleen 2 -> 1).
#
# The STANDINGS shown in the text now take the lower number once two
# DIFFERENT laptop reads in a row are both below it -- one low read is still
# a half-rendered grid and is ignored. What was ANNOUNCED does not move: the
# 'Last Posted Sales JSON' high-water mark stays max(), so a dip and a
# recovery never re-announce a sale. Eveliz first, then EVERY office the
# same afternoon (Eve 2026-10-31: "prendelo para todas las oficinas").
# SALES_FOLLOW_DROPS_OFF holds an office back if one ever needs it.
SALES_FOLLOW_DROPS_OFF: frozenset = frozenset()

PREV_READ_PATH = (Path.home() / ".config" / "recruiting-report"
                  / "icd_prev_sales_read.json")


def shown_sales(high: Dict, now: Dict, prev_read: Optional[Dict]) -> Dict:
    """The day's standings for the text: the high-water mark, lowered to what
    the last TWO reads both say (the higher of the two) when both are under
    it. No previous read, or an empty read now, changes nothing."""
    if not prev_read or not now:
        return {k: dict(v) for k, v in (high or {}).items()}
    out = {}
    for rep, hm in (high or {}).items():
        a = (now or {}).get(rep) or {}
        b = (prev_read or {}).get(rep) or {}
        out[rep] = {m: min(int(hv or 0),
                           max(int(a.get(m, 0) or 0), int(b.get(m, 0) or 0)))
                    for m, hv in hm.items()}
    return out


def prev_read(key: str, day: dt.date, received: str, sales: Dict,
              save: bool = True, path: Optional[Path] = None) -> Optional[Dict]:
    """The sales of the laptop read BEFORE this one (by 'Received At'), so
    two reads in a row can be compared. The poster ticks every minute and the
    laptop every ~2, so the same read is seen more than once: only a new
    'Received At' moves the window."""
    path = path or PREV_READ_PATH
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        data = {}
    slot = "%s|%s" % (day.isoformat(), key)
    got = data.get(slot) or {}
    if got.get("at") == received:
        return got.get("prev")
    before = got.get("sales")
    if save:
        data = {k: v for k, v in data.items()
                if k.split("|", 1)[0] >= (day - dt.timedelta(days=3)).isoformat()}
        data[slot] = {"at": received, "sales": sales, "prev": before}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, sort_keys=True))
        except OSError:
            pass
    return before


def is_stale(received: Optional[dt.datetime], now: Optional[dt.datetime] = None,
             minutes: int = STALE_MINUTES) -> bool:
    if not received:
        return True
    now = now or dt.datetime.now()
    return (now - received) > dt.timedelta(minutes=minutes)


# --- the sheet ---------------------------------------------------------------
class _Lock:
    """A pid lock that forgives a crash. Held for the length of one run."""

    def __enter__(self):
        LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
        if LOCK_PATH.exists():
            age = dt.datetime.now() - dt.datetime.fromtimestamp(
                LOCK_PATH.stat().st_mtime)
            if age < dt.timedelta(minutes=LOCK_STALE_MINUTES):
                self.held = False
                return self
            # Older than any real run: the holder died. Taking it is right --
            # the alternative is an office going silent until someone notices
            # a stale file.
            LOCK_PATH.unlink(missing_ok=True)
        LOCK_PATH.write_text(str(os.getpid()))
        self.held = True
        return self

    def __exit__(self, *exc):
        if getattr(self, "held", False):
            LOCK_PATH.unlink(missing_ok=True)
        return False


# A RUN THAT HUNG OR DIED, AS OPPOSED TO A COMPUTER THAT IS OFF. These are the
# fault stages a machine files when it is ON and its own run did not finish:
# every "-timeout" (sweep, run, knocks, box ...) and "crash". Sign-in faults
# are deliberately not here -- those have their own alert, and the fix for
# them really is the owner's.
def _stuck_stage(stage: str) -> bool:
    stage = (stage or "").strip().lower()
    return stage == "crash" or stage.endswith("-timeout")


def _signin_stage(stage: str) -> bool:
    stage = (stage or "").strip().lower()
    return stage.startswith("signin")


def check_ins(day: Optional[dt.date] = None, book=None) -> tuple:
    """({office: today's 'Received At' cell}, {every office that ever relayed})."""
    return life_signs(day, book=book)[:2]


def life_signs(day: Optional[dt.date] = None, book=None) -> tuple:
    """(seen, ever, data_seen, trouble) -- one read of the three tabs.

    `seen` / `ever` are what check_ins has always returned: ANY sign of life.
    The other two exist because a sign of life is not the same as working
    (Emiliano, 2026-12-03: nine "this whole run was still going after 20
    minutes" faults between 12:50 and 17:20, not one number relayed all day,
    and three messages telling him to wake a computer that was awake -- with a
    "Good to go, back online" in the middle that was only the next fault
    arriving):

      data_seen  {office: newest 'Received At' of a REAL hand-over today} --
                 a sales/credit-check relay or a knocks relay, never a fault.
      trouble    {office: {"stuck": newest hung-run fault's Last At,
                           "signin": newest sign-in fault's Last At}}
    """
    day = day or dt.date.today()
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)

    tab = book.worksheet(RELAY_TAB)
    values = tab.get_all_values()
    seen = {}
    # EVER, not just today. An office that has never relayed anything is not
    # QUIET -- it is not installed yet, and warning about it every afternoon
    # from the moment its row is added would teach us to ignore the warning
    # before the first real one arrived. It starts being watched the day its
    # laptop first says hello.
    ever = set()
    for row in values[1:]:
        if len(row) <= COL_DAY:
            continue
        key = (row[COL_OFFICE] or "").strip().lower()
        if not key:
            continue
        ever.add(key)
        if _day_key(row[COL_DAY]) == day.isoformat():
            seen[key] = (row[COL_RECEIVED] or "").strip()
    data_seen = dict(seen)
    trouble: Dict[str, Dict[str, str]] = {}

    def _newer(cell, than):
        new = _parse_received((cell or "").strip())
        old = _parse_received((than or "").strip())
        return bool(new) and (old is None or new > old)

    # ANY SIGN OF LIFE, not only a sales read. Khalil's computer relayed
    # knocks at 11:08 and reported a SaraPlus code check at 11:07 on
    # 2026-09-21, and was announced as "last checked in at 10:07, 52 min ago"
    # -- because the only clock read here was the SALES one, and a machine
    # that cannot get past a sign-in never writes it. That failure already
    # has its own alert; calling the machine quiet as well is a second,
    # wrong alert about the same thing. (Until that morning an empty relay
    # row written while a sign-in window was open had been keeping this
    # clock fresh, which is how it went unnoticed.)
    def _later(key, cell):
        cell = (cell or "").strip()
        new = _parse_received(cell) if cell else None
        if not new:
            return
        ever.add(key)
        old = _parse_received(seen[key]) if seen.get(key) else None
        if old is None or new > old:
            seen[key] = cell

    try:
        kn = book.worksheet(KNOCKS_TAB).get_all_values()
        head = [h.strip() for h in (kn[0] if kn else [])]
        at = head.index("Received At") if "Received At" in head else -1
        for row in kn[1:]:
            key = (row[0] if row else "").strip().lower()
            if (key and at >= 0 and len(row) > at
                    and _day_key(row[1]) == day.isoformat()):
                _later(key, row[at])
                if _newer(row[at], data_seen.get(key)):
                    data_seen[key] = (row[at] or "").strip()
    except Exception:  # noqa: BLE001 -- the sales clock alone still works
        pass
    try:
        for row in book.worksheet(FAULTS_TAB).get_all_values()[1:]:
            key = (row[F_OFFICE] if row else "").strip().lower()
            if (key and len(row) > F_LAST
                    and _day_key(row[F_DAY]) == day.isoformat()):
                _later(key, row[F_LAST])
                kind = ("stuck" if _stuck_stage(row[F_STAGE])
                        else "signin" if _signin_stage(row[F_STAGE]) else "")
                if kind and _newer(row[F_LAST], trouble.get(key, {}).get(kind)):
                    trouble.setdefault(key, {})[kind] = (row[F_LAST] or "").strip()
    except Exception:  # noqa: BLE001
        pass
    return seen, ever, data_seen, trouble


def quiet_offices(day: Optional[dt.date] = None, minutes: int = STALE_MINUTES,
                  book=None) -> List[Dict]:
    """Enrolled offices whose laptop has not checked in lately, or at all.

    THE FAILURE THIS CATCHES IS SILENCE, and silence is the one an alerting
    system cannot see from the inside: a closed laptop and a quiet sales day
    produce exactly the same empty channel. Reported to us, never to the
    office -- they cannot act on it and it is not their job to.
    """
    seen, ever, data_seen, trouble = life_signs(day, book=book)
    from automations.icd_alerts import config as C
    out = []
    for office in O.active():
        if office.key not in ever:
            continue                      # never installed; nothing to miss
        # A PAUSED KEY SENDS NOTHING ON PURPOSE, so it is never quiet -- and
        # never stuck. Its machine's whole-run faults land on it anyway (the
        # hard stop names no office, and the relay files that against the
        # FIRST enrollment): Carlos's Box key, paused since 10/22, took his
        # AT&T B2B run's 20-minute stop at 19:47 on 2026-12-09 and he was told
        # Lucy was stuck while the same Mac relayed sales at 20:17.
        if office.key in C.PAUSED_KEYS:
            continue
        raw = seen.get(office.key)
        # ON, AND GETTING NOWHERE. The computer is filing "my run hung"
        # faults, and its last real hand-over is older than those faults (or
        # there has been none today). That is not a quiet computer and must
        # never be told to wake up -- and it is reported whether or not the
        # faults are still arriving, because a fault every half hour was
        # exactly what kept Emiliano off this list while nothing reached us
        # (2026-12-03). NOT when a sign-in fault is the newer story: that one
        # has its own alert, and it IS the owner's to fix.
        data_raw = data_seen.get(office.key)
        t = trouble.get(office.key) or {}
        stuck_at = _parse_received(t.get("stuck") or "")
        data_at = _parse_received(data_raw or "")
        signin_at = _parse_received(t.get("signin") or "")
        if (stuck_at and (data_at is None or stuck_at > data_at)
                and not (signin_at and (data_at is None or signin_at > data_at))
                and is_stale(data_at, minutes=minutes)):
            out.append({"office": office.key, "label": office.label,
                        "last": data_raw, "stuck": True,
                        "reason": ("stuck since %s" % data_raw) if data_raw
                        else "stuck: nothing sent today"})
            continue
        if raw is None:
            out.append({"office": office.key, "label": office.label,
                        "last": None, "reason": "has not checked in today"})
            continue
        when = _parse_received(raw)
        if is_stale(when, minutes=minutes):
            out.append({"office": office.key, "label": office.label,
                        "last": raw,
                        "reason": "last checked in %s" % (raw or "never")})
    return out


def _parse_when(text: str) -> Optional[dt.datetime]:
    """An ISO stamp we wrote ourselves, or None."""
    text = (text or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _parse_received(cell: str) -> Optional[dt.datetime]:
    """The 'Received At' cell, however Sheets displays it."""
    cell = (cell or "").strip()
    for fmt in ("%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S",
                "%m/%d/%Y %I:%M:%S %p", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.datetime.strptime(cell, fmt)
        except ValueError:
            continue
    return None


def _relay_tab():
    if not RELAY_SPREADSHEET_ID:
        raise RelayNotConfigured(
            "post.RELAY_SPREADSHEET_ID is not set yet -- the relay workbook "
            "does not exist. Create it, deploy resources/icd-alerts-relay.gs "
            "as a web app, then put the workbook id here.")
    from automations.recruiting_report.fill import open_by_key
    return open_by_key(RELAY_SPREADSHEET_ID).worksheet(RELAY_TAB)


def _day_key(cell: str) -> str:
    """The Day cell as 'YYYY-MM-DD', however Sheets chose to display it.

    gspread hands back the DISPLAYED text, and a Day column that Sheets has
    decided is a date displays as '1/1/2020'. Matching on the raw string then
    finds nothing and the office reads as having never relayed -- silence,
    which is the failure mode that looks exactly like a quiet day. The relay
    writes this column as text for the same reason; this is the belt to that
    pair of braces.
    """
    cell = (cell or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(cell, fmt).date().isoformat()
        except ValueError:
            continue
    return cell


def _approval_rows(book):
    """The Office Channels rows, [] header-only, or None when the tab does not
    exist yet. ANY OTHER FAILURE RAISES.

    2026-09-28 20:36: a Sheets read failed on Lucy 1 (quota, most likely --
    three sessions were reading the workbook at once), this swallowed it into
    {}, and the poster then treated EVERY office as unapproved: Kash's,
    Carlos's and Khalil's credit checks went to Megan's DM as "no Slack channel
    set yet" and were marked posted, so their teams never saw them. A read
    that fails must hold the tick -- nothing posted, the next minute retries
    -- never re-route a whole fleet's alerts. Only a genuinely missing tab is
    "nothing approved".
    """
    try:
        return book.worksheet(CHANNELS_TAB).get_all_values()
    except Exception as e:  # noqa: BLE001
        name = type(e).__name__
        if name == "WorksheetNotFound":
            return None
        raise RuntimeError("could not read the '%s' tab (%s: %s) -- holding this "
                           "tick rather than treating every office as unapproved"
                           % (CHANNELS_TAB, name, str(e)[:120])) from e


def approved_channels(book=None) -> Dict[str, List]:
    """{office_key: [Channel]} for every office a human has signed off.

    APPROVED MEANS A PERSON RESOLVED IT. The office asks through the installer
    and that lands in the asking columns; this reads only our side of the
    sheet, so a laptop cannot approve itself into a channel. A LIST, because
    an office can want the pings in more than one room.
    """
    from automations.icd_alerts.offices import Channel
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    rows = _approval_rows(book)
    if rows is None:
        return {}

    out = {}
    for row in rows[1:]:
        if len(row) <= CH_APPROVED:
            continue
        key = (row[CH_OFFICE] or "").strip().lower()
        ok = (row[CH_APPROVED] or "").strip().upper() in ("TRUE", "YES", "Y")
        if not key or not ok:
            continue
        try:
            chans = json.loads(row[CH_APPROVED_JSON] or "[]")
        except ValueError:
            continue
        good = [Channel(c["channel_id"], c.get("channel_name") or c["channel_id"])
                for c in chans if c.get("channel_id")]
        if good:
            out[key] = good
    return out


def approved_knocks(book=None) -> Dict[str, List[Dict]]:
    """{office_key: [{channel_id, channel_name, cadence_min}]}, signed off.

    Read from OUR column, never from what the office asked for. The request
    carries a channel NAME somebody typed; this carries an id a person
    resolved and approved, which are not the same fact.
    """
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    rows = _approval_rows(book)
    if rows is None:
        return {}
    out = {}
    for row in rows[1:]:
        if len(row) <= CH_KN_APPROVED:
            continue
        key = (row[CH_OFFICE] or "").strip().lower()
        ok = (row[CH_KN_APPROVED] or "").strip().upper() in ("TRUE", "YES", "Y")
        if not key or not ok:
            continue
        try:
            dests = json.loads(row[CH_KN_APPROVED_JSON] or "[]")
        except ValueError:
            continue
        good = [d for d in dests
                if d.get("channel_id") and int(d.get("cadence_min") or 0) >= 0]
        if good:
            out[key] = good
    return out


def approved_texts(book=None) -> Dict[str, List[Dict]]:
    """{office_key: [{channel_id, channel_name, group, cadence_min, ...}]},
    signed off.

    Shaped exactly like approved_knocks() so the posting pass can concatenate
    the two and treat them identically.

    THE NAME IS THE ADDRESS FOR A NAME-KEYED GROUP, AND IT STAYS THE NAME.
    text_post resolves those by name on every single send because a chat id is
    regenerated whenever the membership changes, and a stale id does not raise
    -- Messages sends into a thread nobody can see. That is how the Texas de
    Brazil texts went missing for weeks. Seven groups are addressed this way
    and none of them change here.

    A GROUP WHOSE NAME CANNOT BE USED CARRIES `require_handles` INSTEAD
    (Megan/Raf 2026-09-24, for Cyrus's managing-partners chat, which its own
    members rename several times an hour). Then:

      * the address is derived from the PARTICIPANTS, never the name, so a
        rename cannot mint a new one. That matters beyond the lookup: this
        string is the per-room cadence marker AND the key for the gap list's
        ⏰ state, so a churning address means duplicate texts and a clock
        that silently stops appearing -- see text_post.resolve_dest.
      * `chat_guid` rides along but is NEVER the address and never decides a
        lookup alone; it only breaks a tie between two chats holding the same
        people. An id that has moved is found again by its people.
    """
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    rows = _approval_rows(book)
    if rows is None:
        return {}
    out = {}
    for row in rows[1:]:
        if len(row) <= CH_TX_APPROVED:
            continue
        key = (row[CH_OFFICE] or "").strip().lower()
        ok = (row[CH_TX_APPROVED] or "").strip().upper() in ("TRUE", "YES", "Y")
        if not key or not ok:
            continue
        try:
            groups = json.loads(row[CH_TX_APPROVED_JSON] or "[]")
        except ValueError:
            continue
        good = []
        for g in groups:
            g = g if isinstance(g, dict) else {"group": str(g).strip()}
            name = (g.get("group") or "").strip()
            handles = [str(h).strip() for h in (g.get("require_handles") or [])
                       if str(h).strip()]
            # A NAME IS STILL REQUIRED even when it is not the address: it is
            # what the logs and the failure alerts call the room, and a
            # destination nobody can name is one nobody can find in a log.
            if not name:
                continue
            good.append({"channel_id": text_dest_address(name, handles),
                         "channel_name": name,
                         "group": name,
                         "chat_guid": str(g.get("chat_guid") or "").strip(),
                         "require_handles": handles,
                         "cadence_min": int(g.get("cadence_min") or 0),
                         # SCOREBOARD TEXTS ONLY (Drew Tepper, 2026-09-28 via
                         # Megan): no knock board and no gap list to this
                         # group. The standings text below is unaffected;
                         # knocks_post.boards_for_texts skips it.
                         "standings_only": bool(g.get("standings_only")),
                         # SARA STANDINGS (Frank Matos, 2026-11-09 via Megan:
                         # "he's posting these Sara numbers - he doesn't want
                         # the knock boards"): the per-rep credit-check list
                         # with the office total, texted whenever a count
                         # moves. Like standings_only, no board and no gap
                         # list ride to this group. See sara_standings_text.
                         "sara_standings": bool(g.get("sara_standings")),
                         # THE BOARD LESS OFTEN THAN THE LIST (Maxamad Aden,
                         # 2026-09-28: "knock boards every 30 min in slack
                         # and text, the gap text every 15"). cadence_min is
                         # how often the group hears from us at all; board_min
                         # is how often the picture rides along. 0 = every
                         # time, which is what every group had before.
                         "board_min": int(g.get("board_min") or 0)})
        if good:
            out[key] = good
    return out


def text_dest_address(name: str, require_handles=None) -> str:
    """The stable address for a text destination.

    Derived from the PARTICIPANTS when the destination is pinned to them, so
    it survives every rename -- and it has to, because this string is not
    only an address: knocks_post uses it as the per-room cadence marker and as
    the gap list's ⏰ key. A churning address re-posts a board instantly on
    every rename and quietly loses the clock marks.

    Normalised to last-ten-digits and sorted, so the same three numbers
    written three ways give one address. A name-keyed destination keeps the
    name it has always had -- seven live groups depend on that marker staying
    exactly what it is today.
    """
    handles = [h for h in (require_handles or []) if str(h).strip()]
    if not handles:
        return TEXT_DEST_PREFIX + name
    from automations.b2b_dispositions.text_post import _norm_handle
    keys = sorted(set(_norm_handle(h) for h in handles if _norm_handle(h)))
    return TEXT_DEST_PREFIX + "handles:" + ",".join(keys)


def set_knocks_cadence(office_key: str, minutes: int, book=None) -> bool:
    """Change how often an office's board posts. OUR COLUMN ONLY.

    NEVER TOUCH "Knocks: Wanted" OR ITS JSON. Those are the OFFICE's columns:
    their machine re-sends what it was installed with on every sweep, and the
    relay treats a disagreement as "they are asking for somewhere different"
    -- which CLEARS the approval. Cyrus's cadence was changed on 2026-09-15 by
    editing both columns so the sheet would not contradict itself, and the
    result was that his machine put its own number back, the relay un-approved
    him, and his board posted nothing for the rest of the day. Nothing said so.

    The poster only ever reads the approved column, so changing that one is
    both sufficient and safe. The two columns disagreeing is not a problem to
    tidy up -- it is the record of what they asked for versus what we granted.
    """
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    tab = book.worksheet(CHANNELS_TAB)
    key = office_key.strip().lower()
    for i, row in enumerate(tab.get_all_values()[1:], start=2):
        if (row[CH_OFFICE] or "").strip().lower() != key:
            continue
        try:
            dests = json.loads(row[CH_KN_APPROVED_JSON] or "[]")
        except ValueError:
            return False
        if not dests:
            return False
        for d in dests:
            d["cadence_min"] = int(minutes)
        tab.update(values=[[json.dumps(dests), "TRUE"]],
                   range_name="K%d:L%d" % (i, i))
        return True
    return False


def set_knocks_gaps(office_key: str, minutes: int, book=None,
                    channel_id: str = "") -> bool:
    """How often a Slack room's board caption carries the typed gap list.

    `minutes` is the list's own cadence -- 60 against a 30-minute board is
    "every other board" -- and 0 removes it, which is also the default for
    every room that has never been given one.

    SAME COLUMN AND SAME REASON AS set_knocks_cadence: OURS, never "Knocks:
    Wanted". A cadence written into the office's own column is put back by
    their machine on the next sweep, the relay reads the disagreement as a new
    request, and the approval CLEARS -- which is how Cyrus lost a day of
    boards on 2026-09-15.

    AND ONLY COLUMN K, not K:L. The approval flag beside it is a different
    fact: writing TRUE here would approve a room's boards as a side effect of
    turning its gap list on, and this is a setting, not a sign-off.

    A HAND-EDITED JSON CELL IS THE THING THIS EXISTS TO AVOID. It is one
    character between a working room and a silent one, and nothing would say
    which had happened.

    `channel_id` narrows it to one room for an office with several; the
    default is every approved room, which is what a one-room office wants.
    """
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    tab = book.worksheet(CHANNELS_TAB)
    key = office_key.strip().lower()
    want = (channel_id or "").strip()
    for i, row in enumerate(tab.get_all_values()[1:], start=2):
        if (row[CH_OFFICE] or "").strip().lower() != key:
            continue
        try:
            dests = json.loads(row[CH_KN_APPROVED_JSON] or "[]")
        except ValueError:
            return False
        if not dests:
            return False
        hit = False
        for d in dests:
            if want and (d.get("channel_id") or "").strip() != want:
                continue
            hit = True
            if int(minutes) > 0:
                d["gaps_min"] = int(minutes)
            else:
                # OFF IS AN ABSENT KEY, not a zero. The poster treats both the
                # same, but a room whose setting was removed should read like
                # every other room that never had one.
                d.pop("gaps_min", None)
        if not hit:
            return False
        tab.update(values=[[json.dumps(dests)]], range_name="K%d" % i)
        return True
    return False


def set_knocks_final(office_key: str, hhmm: str, book=None,
                     channel_id: str = "") -> bool:
    """The room's FINAL board of the night, Mon-Fri, on the office's clock
    ("19:00"); "" removes it. See knocks_post.FINAL_KEY.

    Same column, same reasons, same shape as set_knocks_gaps: OUR column K
    only, never the approval flag, never a hand-edited JSON cell.
    """
    hhmm = (hhmm or "").strip()
    if hhmm and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hhmm):
        raise ValueError("final time must be HH:MM, got %r" % hhmm)
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    tab = book.worksheet(CHANNELS_TAB)
    key = office_key.strip().lower()
    want = (channel_id or "").strip()
    for i, row in enumerate(tab.get_all_values()[1:], start=2):
        if (row[CH_OFFICE] or "").strip().lower() != key:
            continue
        try:
            dests = json.loads(row[CH_KN_APPROVED_JSON] or "[]")
        except ValueError:
            return False
        hit = False
        for d in dests:
            if want and (d.get("channel_id") or "").strip() != want:
                continue
            hit = True
            if hhmm:
                d["final_at"] = hhmm
            else:
                d.pop("final_at", None)
        if not hit:
            return False
        tab.update(values=[[json.dumps(dests)]], range_name="K%d" % i)
        return True
    return False


def set_text_handles(office_key: str, handles, book=None, group: str = "",
                     chat_guid: str = "", dry_run: bool = True):
    """Re-pin a participant-pinned text group to the people in it NOW.

    The pinned set is who a group is found BY. When the owner takes those
    numbers out of the chat, no chat holds them and every send refuses --
    Jenny's FIGSPIRE A-TEAM, 2026-10-08 22:26, when its creator removed three
    of the four pinned numbers and the boards stopped. Read the chat's current
    members with `lucy group_members "<name>"` on the sending box, then pin
    to them here.

    Same contract as set_text_cadence, for the same reasons: OUR COLUMN ONLY
    (P, the approved JSON -- never the office's own N/O), never the approval
    flag, DRY RUN BY DEFAULT, returns (changed, before, after). `chat_guid`
    is written alongside when given: it only ever breaks a tie, never decides.

    THE ADDRESS MOVES WITH THE PINS (text_dest_address is built from them),
    so the group's cadence marker starts fresh and its next board goes on the
    next tick. One extra board, once -- not a storm.
    """
    pins = [str(h).strip() for h in (handles or []) if str(h).strip()]
    if not pins:
        raise ValueError("set_text_handles needs at least one number -- an "
                         "empty pin would turn this into a by-NAME group")
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    tab = book.worksheet(CHANNELS_TAB)
    key = office_key.strip().lower()
    want = (group or "").strip().lower()
    for i, row in enumerate(tab.get_all_values()[1:], start=2):
        if (row[CH_OFFICE] or "").strip().lower() != key:
            continue
        before = row[CH_TX_APPROVED_JSON] or ""
        try:
            groups = json.loads(before or "[]")
        except ValueError:
            return False, before, before
        hit = False
        for g in groups:
            if not isinstance(g, dict):
                continue
            if want and (g.get("group") or "").strip().lower() != want:
                continue
            if not g.get("require_handles"):
                # A BY-NAME GROUP STAYS BY NAME. Pinning one is a decision
                # (seven live groups depend on their name-keyed marker), not
                # a side effect of a re-pin aimed at another room.
                continue
            hit = True
            g["require_handles"] = pins
            if chat_guid:
                g["chat_guid"] = chat_guid
        if not hit:
            return False, before, before
        after = json.dumps(groups)
        if not dry_run:
            tab.update(values=[[after]], range_name="P%d" % i)
        return True, before, after
    return False, "", ""


def set_text_cadence(office_key: str, minutes: int, book=None,
                     group: str = "", dry_run: bool = True):
    """How often an office's TEXT destination sends. OUR COLUMN ONLY.

    The text twin of set_knocks_cadence, and it exists for the same reason that
    one does: this cadence lives inside a JSON blob in a spreadsheet cell, and
    "A HAND-EDITED JSON CELL IS THE THING THIS EXISTS TO AVOID" -- one character
    between a working room and a silent one, with nothing to say which happened.
    Cyrus's cadence has now been changed twice in two days by hand; this is the
    named way to do it.

    NEVER TOUCH "Texts: Wanted" OR ITS JSON (columns N/O). Those are the
    OFFICE's: their machine re-sends what it was installed with on every sweep,
    and the relay reads a disagreement as "they are asking for something
    different", which CLEARS the approval. That cost Cyrus a day of boards on
    2026-09-15 and Colten his texts on 2026-09-22. The poster only ever reads
    the approved column, so changing that one is both sufficient and safe.

    AND ONLY COLUMN P, not P:Q -- the lesson set_knocks_gaps wrote down. The
    approval flag beside it is a different fact: writing TRUE here would sign a
    room off as a side effect of retiming it, and this is a setting, not a
    sign-off. An office that is not approved stays not approved.

    `group` narrows it to one room for an office with several; the default is
    every approved room, which is what a one-room office wants. DO NOT re-run
    approve to change a cadence: _write_texts_approval rebuilds the JSON from
    the office's signup record, so it would put the form's number back.

    DRY RUN BY DEFAULT. Returns (changed, before, after) where before/after are
    the cell's exact text, so a caller can show the diff and only then pass
    dry_run=False. Returns (False, before, before) when no room matched.
    """
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    tab = book.worksheet(CHANNELS_TAB)
    key = office_key.strip().lower()
    want = (group or "").strip().lower()
    for i, row in enumerate(tab.get_all_values()[1:], start=2):
        if (row[CH_OFFICE] or "").strip().lower() != key:
            continue
        before = row[CH_TX_APPROVED_JSON] or ""
        try:
            groups = json.loads(before or "[]")
        except ValueError:
            return False, before, before
        if not groups:
            return False, before, before
        hit = False
        for g in groups:
            if not isinstance(g, dict):
                continue
            if want and (g.get("group") or "").strip().lower() != want:
                continue
            hit = True
            g["cadence_min"] = int(minutes)
        if not hit:
            return False, before, before
        after = json.dumps(groups)
        if not dry_run:
            tab.update(values=[[after]], range_name="P%d" % i)
            # AND THE HUB'S COPY, the way approve already does. The card's
            # cadence line is read from output/.icd_relay_schedule.json, not
            # from this sheet -- a live read at Hub import once hung every card
            # in the app -- and nothing else refreshes it. Retiming a room
            # without this leaves the Hub telling an owner the old number
            # indefinitely. Best-effort: the sheet write is the change, and a
            # stale card must never make it look as though it failed.
            #
            # PER MACHINE, so this fixes the checkout it RUNS in. A Hub served
            # from another box needs its own refresh there.
            try:
                from automations.icd_alerts import schedule_cache
                schedule_cache.refresh(log=lambda *_a, **_k: None)
            except Exception as e:  # noqa: BLE001
                print("[set_text_cadence] cadence written; Hub cache NOT "
                      "refreshed (%s: %s) — run "
                      "`python -m automations.icd_alerts.schedule_cache "
                      "--refresh`" % (type(e).__name__, str(e)[:120]))
        return True, before, after
    return False, "", ""


def pending_texts(book=None) -> List[Dict]:
    """Offices that asked for their board as a text and are not signed off."""
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    try:
        rows = book.worksheet(CHANNELS_TAB).get_all_values()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for i, row in enumerate(rows[1:], start=2):
        row = list(row) + [""] * (CH_TX_APPROVED + 1 - len(row))
        ok = (row[CH_TX_APPROVED] or "").strip().upper() in ("TRUE", "YES", "Y")
        if ok:
            continue
        try:
            asked = json.loads(row[CH_TX_JSON] or "[]")
        except ValueError:
            asked = []
        if not asked:
            continue
        out.append({"row": i, "office": (row[CH_OFFICE] or "").strip(),
                    "groups": asked})
    return out


# SWITCHED OFF ON PURPOSE. An approval column reads TRUE (a person signed
# it off), blank (nobody has yet) -- or OFF: a person took it away and means
# it. Colten 2026-09-29 ("only sara+ alerts in his slack channel"): clearing
# his knocks approval to blank made the tab read exactly like an office still
# waiting on Megan, so the ops room got "waiting on you" AND "switched ON and
# now OFF" every pass. OFF is neither approved nor pending nor lost.
def _off(flag) -> bool:
    return (flag or "").strip().upper() in ("OFF", "DECLINED")


def off_kinds(book=None) -> Dict[str, set]:
    """{office_key: {"alerts"|"board"|"texts", ...}} a person switched off."""
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    rows = _approval_rows(book) or []
    out: Dict[str, set] = {}
    for row in rows[1:]:
        row = list(row) + [""] * (CH_TX_APPROVED + 1 - len(row))
        key = (row[CH_OFFICE] or "").strip().lower()
        if not key:
            continue
        for col, kind in ((CH_APPROVED, "alerts"), (CH_KN_APPROVED, "board"), (CH_TX_APPROVED, "texts")):
            if _off(row[col]):
                out.setdefault(key, set()).add(kind)
    return out


def _key_is_off(key: str) -> bool:
    """A sign-up that was DECLINED, or a key paused from our side. Its row on
    the channels tab still reads like a request, so without this the ops room
    was asked to approve luke-b2batt/luke2 (declined duplicates of `luke`) and
    jamis10 (paused, Box not launched) every pass (2026-11-02)."""
    key = (key or "").strip().lower()
    if not key:
        return False
    try:
        from automations.icd_alerts import config as C
        from automations.icd_alerts import offices as O
        if key in C.PAUSED_KEYS:
            return True
        o = O.sheet_offices().get(key)
        return bool(o) and not o.active
    except Exception:  # noqa: BLE001 — unsure = keep asking, never hide one
        return False


def pending_knocks(book=None) -> List[Dict]:
    """Offices that asked for a knocks board nobody has signed off yet."""
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    try:
        rows = book.worksheet(CHANNELS_TAB).get_all_values()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for i, row in enumerate(rows[1:], start=2):
        row = list(row) + [""] * (CH_KN_APPROVED + 1 - len(row))
        wanted = (row[CH_KN_WANTED] or "").strip()
        ok = (row[CH_KN_APPROVED] or "").strip().upper() in ("TRUE", "YES", "Y")
        if not wanted or wanted == "No knocks board" or ok or _off(row[CH_KN_APPROVED]):
            continue
        if _key_is_off(row[CH_OFFICE]):
            continue
        try:
            asked = json.loads(row[CH_KN_JSON] or "[]")
        except ValueError:
            asked = []
        out.append({"row": i, "office": (row[CH_OFFICE] or "").strip(),
                    "owner": (row[CH_OWNER] or "").strip(),
                    "wanted": wanted, "asked": asked,
                    "hours": (row[CH_KN_HOURS] or "").strip()})
    return out


def pending_requests(book=None) -> List[Dict]:
    """Offices that have asked for a channel nobody has approved yet."""
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    try:
        rows = book.worksheet(CHANNELS_TAB).get_all_values()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for i, row in enumerate(rows[1:], start=2):
        if len(row) <= CH_APPROVED:
            row = list(row) + [""] * (CH_APPROVED + 1 - len(row))
        approved = (row[CH_APPROVED] or "").strip().upper() in ("TRUE", "YES", "Y")
        if not (row[CH_ASKED] or "").strip() or approved or _off(row[CH_APPROVED]):
            continue
        if _key_is_off(row[CH_OFFICE]):
            continue
        try:
            asked = json.loads(row[CH_ASKED_JSON] or "[]")
        except ValueError:
            asked = []
        out.append({"row": i, "office": (row[CH_OFFICE] or "").strip(),
                    "owner": (row[CH_OWNER] or "").strip(),
                    "wanted": (row[CH_ASKED] or "").strip(),
                    "asked": asked,
                    "asked_at": (row[CH_ASKED_AT] or "").strip()})
    return out


def _rows_for(day: dt.date, tab) -> List[Tuple[int, List[str]]]:
    """(1-based row number, row) for every relay row of `day`. The row number is
    carried because writing 'Last Posted JSON' back needs it -- and looking it
    up again later would be a second read of a sheet another office is writing
    to at the same time."""
    values = tab.get_all_values()
    out = []
    for i, row in enumerate(values[1:], start=2):
        if len(row) > COL_DAY and _day_key(row[COL_DAY]) == day.isoformat():
            out.append((i, row))
    return out


def _loads(cell: str) -> Optional[Dict[str, int]]:
    cell = (cell or "").strip()
    if not cell:
        return None
    try:
        return json.loads(cell)
    except ValueError:
        # Unreadable = treat as never posted. That costs one quiet baseline
        # pass, which is the safe direction: the alternative is announcing a
        # whole day at once.
        return None


# THE GIF BUDGET LIVES IN shared/sale_hype.py, not here -- Raf's board posts
# these same lines from another machine, and a cap only one of them honours is
# not a cap.
from automations.shared.sale_hype import (  # noqa: E402
    within_budget as _within_gif_budget, record_gifs as _record_gifs,
    gifs_sent as _gifs_sent, GIF_BUDGET)


# WHEN THE POSTER LAST SAW EACH OFFICE'S RELAY, so a machine coming back from
# an outage can be told apart from one that has been relaying all along.
LAST_SEEN_PATH = (Path.home() / ".config" / "recruiting-report"
                  / "icd_alerts_last_seen.json")


def back_from_silence(key: str, day: dt.date, received: str,
                      seen: Dict, quiet_since: str = "") -> bool:
    """Is this relay the first one after a gap longer than STALE_MINUTES?

    A SHOUTOUT IS ONLY WORTH SENDING WHILE IT IS NEWS. Carlos's mini went dark
    at 11:01 on 2026-09-30 and was due back that night; every sale made in
    between would have been announced at once, hours late, the moment it
    reconnected -- and the point of a shoutout is that it lands when the sale
    does (Eve, same day). decide_sales() already holds back a backlog when
    NOTHING had been posted yet that day; this covers the other case, a
    machine that had been announcing and then went quiet.

    Updates `seen` in place. Only a gap on the SAME day counts: a new day is
    already a baseline, and an office never seen before has no gap to judge.

    `quiet_since` is the check-in an OPEN quiet notice (warn_quiet) says the
    outage started after. It stands in when this poster has no memory of the
    office today -- its first tick after a restart or a deploy, which is how
    Carlos's return on 2026-09-30 would otherwise have gone unrecognised.
    """
    was = seen.get(key) or {}
    now = _parse_received(received)
    if now is None:
        return False
    seen[key] = {"day": day.isoformat(), "received": received}
    if was.get("day") != day.isoformat():
        was = {"received": quiet_since}
    before = _parse_received(was.get("received", ""))
    if before is None:
        return False
    return (now - before) > dt.timedelta(minutes=STALE_MINUTES)


def _load_seen() -> Dict:
    try:
        return json.loads(LAST_SEEN_PATH.read_text())
    except Exception:  # noqa: BLE001 — no memory means no gap to judge
        return {}


def _save_seen(seen: Dict) -> None:
    try:
        LAST_SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        LAST_SEEN_PATH.write_text(json.dumps(seen, indent=2))
    except Exception:  # noqa: BLE001 — at worst one late shoutout, as before
        pass


# OWNERS WHO DO NOT WANT THE CREDIT-CHECK LINES. Everything else stays: sales,
# the standings to their text group, knock boards, call-outs. The checks are
# still RECORDED (Last Posted moves with them), so switching an office back on
# announces what is new from that moment rather than replaying the day --
# the same shape as the Box presale rule above it.
#   rashad  -- Rashad Reed, at enrollment (Megan 2026-10-01: "he does NOT want
#              the credit check alerts")
NO_CREDIT_CHECK_ALERTS = {"rashad"}


def credit_checks_wanted(office_key: str) -> bool:
    return str(office_key or "").strip().lower() not in NO_CREDIT_CHECK_ALERTS


# office key -> a label in front of each Slack line (Carlos 2026-10-03:
# "everything posted should have the campaign name first").
LINE_PREFIX = {"carlos": "Box — ", "carlos-b2batt": "AT&T — ",
               # Nico shares #alphalete-gp-sales with Carlos's AT&T crew
               # (Megan 2026-11-08: "Add 'VZ' in front of these").
               "nicolas": "VZ — "}


class _TextSender:
    """The pass's texts, sent BESIDE the pass instead of in front of it.

    WHY (Carlos 2026-11-19, "the sales alert text messages getting sent out
    faster"): each office's texts used to go out inline, BEFORE its Slack
    alert, so one text waiting on Messages held up that office's Slack line
    and every office after it. Lucy 1 is the fleet's only iMessage box and a
    knocks-board picture holds Messages for ~18s, so the 5:26 PM pass that
    day stalled 17-37s at a time behind the 5:21-5:27 board pictures.

    Now a text is queued and one worker thread sends the queue in order while
    the loop goes straight on to Slack. Order is kept (one worker, FIFO), so a
    group never gets the 3-sale board after the 4-sale one. While it has a
    text in hand it holds messages_lock.priority(), which makes every other
    sender on the machine -- the knocks boards, call-outs, the text lane --
    let it go next.

    finish() waits for the queue to empty, so run() still returns only once
    every text is sent or has failed: the tick is no longer than before, and
    the process never exits half-way through a send. Only the worker touches
    Messages in this process, which keeps messages_lock's in-process
    reentrancy (a plain counter) correct.
    """

    def __init__(self, *, send: bool, log=print,
                 sender: Optional[Callable] = None):
        self._send = send
        self._log = log
        self._sender = sender           # tests swap the real one out
        self._q: "queue.Queue" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self.sent = 0
        self.failed = 0

    def add(self, key: str, what: str, group: str, text: str,
            dest: Optional[Dict] = None, images: Sequence = ()) -> None:
        self._q.put((key, what, group, text, dest, tuple(images or ())))
        if self._thread is None:
            self._thread = threading.Thread(target=self._drain,
                                            name="icd-alert-texts", daemon=True)
            self._thread.start()

    def _one(self, item) -> None:
        key, what, group, text, dest, images = item
        send = self._sender
        extra = {}
        if send is None:
            from automations.b2b_dispositions import text_post as tp
            send = tp.send_text_to_group
            extra = {"sale_post": True}     # live sales: never muted
            if images:                      # a picture (car rides, 2026-12-23)
                send = lambda g, t, **kw: tp.send_to_group(g, t, images, **kw)
        elif images:
            extra = {"images": images}
        try:
            send(group, text, dry_run=not self._send, dest=dest, **extra)
            self.sent += 1
            self._log("%-10s %s -> text group %r%s"
                      % (key, what, group, "" if self._send else "  (dry run)"))
        except Exception as e:  # noqa: BLE001 -- one group must not cost the rest
            self.failed += 1
            self._log("%-10s FAILED to text %s to %r: %s: %s"
                      % (key, what, group, type(e).__name__, str(e)[:120]))

    def _drain(self) -> None:
        from automations.shared import messages_lock as ML
        while True:
            item = self._q.get()
            if item is None:
                return
            # PRIORITY ONLY WHILE A TEXT IS IN HAND, not for the whole pass:
            # a pass can run minutes after its last text, and the boards must
            # not stand aside for nothing. A dry run asks for nothing.
            with (ML.priority("icd sale alerts") if self._send
                  else _no_priority()):
                while item is not None:
                    self._one(item)
                    try:
                        item = self._q.get_nowait()
                    except queue.Empty:
                        item = None
                    else:
                        if item is None:        # finish() arrived mid-burst
                            return

    def finish(self) -> None:
        if self._thread is None:
            return
        self._q.put(None)
        self._thread.join()
        self._thread = None


class _no_priority:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def run(day: Optional[dt.date] = None, *, send: bool = False,
        only: Optional[str] = None, log=print) -> Dict:
    texts_out = _TextSender(send=send, log=log)
    try:
        return _run(day, send=send, only=only, log=log, texts_out=texts_out)
    finally:
        texts_out.finish()


def _run(day: Optional[dt.date], *, send: bool, only: Optional[str], log,
         texts_out: "_TextSender") -> Dict:
    day = day or dt.date.today()
    tab = _relay_tab()
    approved = approved_channels(tab.spreadsheet)
    # THE SCOREBOARD TEXT rides the same approval the knocks board texts do
    # (the "Texts Approved" columns) -- one group per office, approved once.
    texts = approved_texts(tab.spreadsheet)
    from automations.icd_alerts import knocks_post as _KP
    can_text = _KP._can_text() if texts else False
    # ONE read for the whole tick. Per office it would be a read per office per
    # minute against a workbook the laptops are writing to.
    name_fixes = RN.load(tab.spreadsheet)
    rows = _rows_for(day, tab)
    if not rows:
        log("no offices have relayed anything for %s yet" % day.isoformat())
        return {"offices": 0, "posted": 0}

    posted = considered = 0
    knocks_today = None
    seen = _load_seen()
    quiet_today = _warned().get(day.isoformat()) or {}
    if not isinstance(quiet_today, dict):   # the oldest once-a-day shape
        quiet_today = {}
    for rownum, row in rows:
        key = (row[COL_OFFICE] or "").strip().lower()
        if only and key != only.strip().lower():
            continue
        office = O.get(key)
        if not O.is_enrolled(key):
            # Expected, not a fault: a revoked laptop keeps relaying for a
            # while and that is exactly what being revoked looks like.
            log("%-10s relayed but is not enrolled/active -- ignored" % key)
            continue
        considered += 1
        # A dry run must not move the clock, or the real tick after it would
        # see no gap and announce the backlog anyway.
        outage = quiet_today.get(key)
        catching_up = back_from_silence(
            key, day, (row[COL_RECEIVED] or "").strip(),
            seen if send else dict(seen),
            quiet_since=(outage.get("last") or "")
            if isinstance(outage, dict) and not outage.get("back") else "")

        records = _loads(row[COL_RECORDS]) or {}
        last = _loads(row[COL_LAST_POSTED] if len(row) > COL_LAST_POSTED else "")
        show = RN.day_resolver(RN.resolver(name_fixes, key), key, day)
        # THE THREE ALERTS for the offices that opted in (Carlos 2026-10-22):
        # the Records count says "on the tablet", and the Wireless credit
        # checks riding in the sales add "got a credit check" / "got a passed
        # credit check". Everyone else keeps today's single line.
        from automations.icd_alerts import config as _CFG
        tiers = _CFG.credit_tiers_wanted(key)
        lines, merged, baseline = decide(
            records, last, show, line=tablet_line if tiers else records_line)
        credit_state = {}
        if tiers:
            c_lines, credit_state, _ = decide_credit(
                _loads(row[COL_SALES] if len(row) > COL_SALES else "") or {},
                _loads(row[COL_LAST_POSTED_SALES]
                       if len(row) > COL_LAST_POSTED_SALES else ""), show)
            lines += c_lines
        # DOES THE PRE-SALE STEP COUNT ANYTHING REAL FOR THIS CAMPAIGN? On
        # Box it does not: one deal can leave several draft contracts behind
        # it, so the number would be wrong every time (Ryan McSpadden,
        # 2026-09-16). The state is still RECORDED -- `merged` goes to the
        # sheet either way -- so turning it back on announces what is new
        # from that moment rather than replaying the day.
        if not H_SHAPE(office.campaign).presale_ping or not credit_checks_wanted(key):
            lines = []

        # Sales ride the same row and the same rules. An office still on the
        # older agent sends none, and this stays empty rather than erroring.
        sales = _loads(row[COL_SALES] if len(row) > COL_SALES else "") or {}
        last_sales = _loads(row[COL_LAST_POSTED_SALES]
                            if len(row) > COL_LAST_POSTED_SALES else "")
        sold, merged_sales, sales_baseline = decide_sales(
            sales, last_sales, office.campaign)
        # A CUMULATIVE NUMBER THAT WENT DOWN. decide_sales cannot tell us --
        # its ONLY UP rule answers a fall with max(now, was), which is right
        # for not re-announcing and leaves the fall with no trace. Recorded
        # here so a pattern is visible rather than one odd afternoon.
        record_backslides(key, backslid(sales, last_sales, office.campaign),
                          day, log=log)
        # What the TEXT shows; merged_sales stays the announced high-water.
        board_sales = merged_sales
        if key not in SALES_FOLLOW_DROPS_OFF and not sales_baseline:
            names = H_SHAPE(office.campaign).metrics
            now_norm = {str(k): {m: int((v or {}).get(m, 0) or 0) for m in names}
                        for k, v in sales.items()}
            board_sales = shown_sales(
                merged_sales, now_norm,
                prev_read(key, day, (row[COL_RECEIVED] or "").strip(),
                          now_norm, save=send))
            for rep in sorted(board_sales):
                for m, n in board_sales[rep].items():
                    if n < merged_sales[rep].get(m, 0):
                        log("%-10s %s %s shown %d (SaraPlus corrected it "
                            "from %d on 2 reads)" % (key, rep, m, n,
                                                     merged_sales[rep][m]))
        if catching_up and (lines or sold):
            # ONE MESSAGE, NOT A SHOUTOUT PER SALE (Eve 2026-09-30): what sold
            # while the machine was dark still gets said, but as the day's
            # standings with a flame on who moved, labelled as a catch-up.
            # The credit checks are dropped: an early warning hours late
            # warns nobody.
            log("%-10s back after more than %d min quiet -- %d sale(s) in "
                "one catch-up post, %d stale credit check line(s) dropped"
                % (key, STALE_MINUTES, len(sold), len(lines)))
            lines = []
        hype_lines, gifs_used = [], 0
        if sold and send and not catching_up:
            # A sale restarts the rep's gap clock (Megan 2026-12-30). Under
            # both spellings: the gap lists know a rep by OwnerVille's. Not on
            # a catch-up -- nobody knows when those were made.
            from automations.shared import gap_clock
            gap_clock.record(key, list(sold) + ([show(r) for r in sold] if show else []))
        if sold and catching_up:
            board = scoreboard_text(board_sales, sold, office.campaign, show)
            hype_lines = [
                "_Catching up — sales made while the office computer was "
                "offline:_\n" + (catchup_lines(board) or ", ".join(
                    (show(r) if show else r) for r in sold))]
        elif sold:
            from automations.shared import sale_hype as H
            # BATCHED, so no sentence repeats inside the post -- and keyed on
            # the ROOM, so it does not repeat in the next post either. Three
            # of five lines read "WHO'S NEXT" one under the other on
            # 2026-09-18, and two posts in a row both read "just put one on
            # the board" an hour later.
            # THE OFFICE'S FIRST SALE OF THE DAY (Megan 2026-10-07): nobody
            # had anything on the board before this post, so the first rep's
            # line is the first-sale line. `now` turns on back-to-back.
            office_first = not sales_baseline and all(
                H.shape(office.campaign).total(m or {}) == 0
                for m in (last_sales or {}).values())
            hype_lines = H.hype_batch(sold, sales, day, office.campaign,
                                      show=show, room=key,
                                      office_first=office_first,
                                      now=dt.datetime.now())

        # RAF'S SPECTRUM SALES (Megan 2026-12-14), counted off the reps' own
        # tally posts in #alphalete-sales -- Spectrum has no live tracking
        # yet. Read once here: it feeds the standings board below (a new
        # Spectrum line moves the board the way an AT&T sale does) AND Lucy's
        # cheer for it, which rides in the same post as the AT&T cheers
        # ("instead of reading Sara ... we would read the Slack post by the
        # rep ... so we can still hype them up"). A Slack read that fails
        # leaves spec None: no Spectrum block, no Spectrum cheer, the rest as
        # usual. A catch-up after a dark spell cheers nothing new: the board
        # it sends carries the day.
        spec, spec_moved, spec_hype = None, [], []
        from automations.alphalete_sales_board import spectrum_slack as _SS
        if key in _SS.OFFICE_KEYS and (texts.get(key) or _SS.HYPE):
            _slog = (lambda m, k=key: log("%-10s %s" % (k, m)))
            spec = _SS.read_today(day, log=_slog)
            spec_moved = _SS.moved(day, spec, save=send)
            if not catching_up:
                spec_hype = _SS.hype_lines(
                    day, spec, room=key, save=send, log=_slog,
                    att_sold_today=sum(
                        H_SHAPE(office.campaign).total(m or {})
                        for m in (board_sales or {}).values()))
                for _l in spec_hype:
                    log("%-10s spectrum cheer: %s" % (key, _l))
        hype_lines = hype_lines + spec_hype
        if hype_lines and not catching_up:
            hype_lines, gifs_used = _within_gif_budget(hype_lines, day, key)
        # NO STANDINGS BOARD TO SLACK ON A FIRST READ. Tried for one afternoon
        # (2026-10-06, Eveliz's empty channel) and pulled the same day: Megan,
        # seeing it land in #figspire -- "I don't think we are supposed to be
        # putting the scoreboard in slack". The standings are the TEXT
        # GROUP's board (Raf's partner-chat shape); Slack gets the per-sale
        # lines as they happen. first_read_board() stays for the texts path.

        if baseline:
            log("%-10s first relay of %s -- recording %d rep(s), posting nothing"
                % (key, day.isoformat(), len(records)))
        elif not lines and not hype_lines:
            log("%-10s nothing new (%d rep(s) tracked)" % (key, len(records)))
        else:
            targets, held = O.destinations(office, approved.get(key))
            log("%-10s %d new credit check line(s) -> %s%s"
                % (key, len(lines), ", ".join(t.name for t in targets),
                   "   [HELD -- no channel decided for this office]" if held else ""))
            for line in lines:
                log("    %s" % line)

        # THE STANDINGS TO THEIR TEXT GROUP, the way Raf's partners get them:
        # whenever a rep's count moves, the whole day's board with a flame on
        # who moved; a backlog baseline sends the standings once, no flames.
        # HANDED TO texts_out, NEVER SENT HERE: the text goes out beside the
        # pass while this office's Slack alert -- and every office after it --
        # carries on without waiting for Messages (Carlos 2026-11-19; see
        # _TextSender). A group that cannot be resolved must not cost the
        # channel its alert, and must not stop 'Last Posted' being written (a
        # retry would re-announce).
        #
        # RAF'S SPECTRUM SALES ride the same board: spec / spec_moved were
        # read above, with the cheers.
        if (sold or spec_moved or (sales_baseline and merged_sales)) \
                and texts.get(key) and key in TEXT_PAUSED:
            log("%-10s standings text paused -- %s" % (key, TEXT_PAUSED[key]))
        elif (sold or spec_moved or (sales_baseline and merged_sales)) \
                and texts.get(key):
            board, knocks_today = _standings_board(
                key, day, office, board_sales, [] if sales_baseline else sold,
                show, tab, knocks_today, log,
                spectrum=spec, spectrum_fired=spec_moved)
            if board and not can_text:
                log("%-10s standings text skipped -- this machine cannot "
                    "send iMessage" % key)
            elif board:
                # CAR RIDES PICTURE right after the text (Carlos 2026-12-23):
                # who's green + each car ride's sales. Drawn once a pass.
                from automations.icd_alerts import car_ride_sales as _CR
                car_png = (_CR.picture_for(key, day, board_sales, log=log)
                           if key in _CR.OFFICE_KEYS else None)
                for t in texts[key]:
                    # `dest=` so a participant-pinned group resolves by its
                    # handles; a name-keyed one is unchanged.
                    texts_out.add(key, "standings", t.get("channel_name") or "",
                                  board, t)
                    if car_png and _CR.wanted(key, t.get("channel_name") or ""):
                        texts_out.add(key, "car rides picture",
                                      t.get("channel_name") or "", "", t,
                                      images=[car_png])
        # THE SARA LIST to a group that asked for it (Frank, 2026-11-09):
        # whenever a rep's credit-check count moves, the whole day's list
        # with the office total -- what he was typing by hand. Same road as
        # the standings: handed to texts_out, never blocking Slack.
        sara_groups = [t for t in (texts.get(key) or []) if t.get("sara_standings")]
        if sara_groups and records and _sara_moved(records, last) and key not in TEXT_PAUSED:
            sara_text = sara_standings_text(records, show)
            if sara_text and not can_text:
                log("%-10s Sara standings text skipped -- this machine cannot "
                    "send iMessage" % key)
            elif sara_text:
                for t in sara_groups:
                    texts_out.add(key, "Sara standings",
                                  t.get("channel_name") or "", sara_text, t)
        # THE STANDINGS TO SLACK EVERY N SALES, for an office that asked
        # (Jairo Ruiz 2026-11-12 via Megan: "post this on slack through the
        # day as well not just iMessage" -- every 3 sales). Opt-in per office:
        # the default stays Megan's 2026-10-06 call, no scoreboard in Slack.
        # Same board the text group gets, posted each time the office's
        # TOTALS crosses the next multiple of N. A first read records where
        # the day stands and posts nothing, like every other first read.
        every = _CFG.slack_standings_every(key)
        if every and (sold or sales_baseline):
            total = sum(H_SHAPE(office.campaign).total(m or {})
                        for m in board_sales.values())
            due, step = slack_standings_due(
                _slack_standings_step(key, day), total, every, sales_baseline)
            if not due:
                if send:
                    _save_slack_standings_step(key, day, step)
            else:
                board, knocks_today = _standings_board(
                    key, day, office, board_sales, sold, show, tab,
                    knocks_today, log)
                if board:
                    targets, held = O.destinations(office, approved.get(key))
                    for channel in ([] if held else targets):
                        if not send:
                            log("%-10s standings (%d sales) -> Slack %s  (dry run)"
                                % (key, total, channel.name))
                            continue
                        try:
                            from automations.icd_alerts import office_slack as _OS
                            _slack(channel.id, board, **_OS.post_kwargs(key))
                            log("%-10s standings (%d sales) -> Slack %s"
                                % (key, total, channel.name))
                        except Exception as e:  # noqa: BLE001
                            log("%-10s FAILED to post standings to %s: %s: %s"
                                % (key, channel.name, type(e).__name__,
                                   str(e)[:120]))
                    if send:
                        _save_slack_standings_step(key, day, step)
        if not send:
            continue
        if hype_lines or lines:
            # SALES FIRST. A rep's sale is the louder news and the credit
            # checks are the early warning behind it; in one message the order
            # is the story.
            # CAMPAIGN FIRST on every line of Carlos's rooms (2026-10-03).
            _pre = LINE_PREFIX.get(key, "")
            text = "\n".join(_pre + l for l in (hype_lines + lines))
            targets, held = O.destinations(office, approved.get(key))
            if held:
                # Say whose they are and why they are here, because the person
                # reading them did not ask for them and cannot act on the
                # alerts themselves -- only on the routing.
                text = ("_%s has no Slack channel set yet, so these are coming "
                        "to you. Add their channel in "
                        "`automations/icd_alerts/offices.py` and they will go "
                        "straight there._\n\n%s" % (office.label, text))
            for channel in targets:
                # One failing room must not cost the others their alert, and
                # it must not stop 'Last Posted' being written either -- a
                # retry would re-announce everything to the rooms that DID get
                # it. Say which room failed and carry on.
                try:
                    from automations.icd_alerts import office_slack as _OS
                    _slack(channel.id, text, **_OS.post_kwargs(key))
                    posted += len(lines)
                    _record_gifs(day, key, gifs_used)
                    gifs_used = 0        # one room's worth, not one per room
                except Exception as e:  # noqa: BLE001
                    log("%-10s FAILED to post to %s: %s: %s"
                        % (key, channel.name, type(e).__name__, str(e)[:120]))
        if lines or hype_lines or baseline or sales_baseline or catching_up:
            tab.update_cell(rownum, COL_LAST_POSTED + 1, json.dumps(merged))
            tab.update_cell(rownum, COL_LAST_POSTED_SALES + 1,
                            json.dumps(with_credit_state(merged_sales,
                                                         credit_state)))
            tab.update_cell(rownum, COL_POSTED_AT + 1,
                            dt.datetime.now().isoformat(timespec="seconds"))

    if send:
        _save_seen(seen)
    if not send:
        log("\nDRY RUN -- nothing posted and nothing recorded. Re-run with "
            "--send once the above looks right.")
    return {"offices": considered, "posted": posted}


ENROLLED_PATH = (Path.home() / ".config" / "recruiting-report"
                 / "icd_alerts_enrolled.json")
# Each "An office is waiting on you" post still open: {ts: {"asks": [...],
# "at": iso}}. See _close_approved_posts.
REQUEST_POSTS_PATH = (Path.home() / ".config" / "recruiting-report"
                      / "icd_alerts_request_posts.json")


MACHINE_FACTS_PATH = (Path.home() / ".config" / "recruiting-report"
                      / "icd_machine_facts.json")
APPROVALS_PATH = (Path.home() / ".config" / "recruiting-report"
                  / "icd_last_approvals.json")


def _once_a_day(path: Path, key: str, day: dt.date) -> bool:
    """True if this exact thing has already been said today.

    Every alert in this module that fires from the poster needs this: the
    poster runs every two minutes, and a message with no memory is a flood
    rather than a message [[_said_already]].
    """
    stamp = "%s|%s" % (day.isoformat(), key)
    try:
        seen = json.loads(path.read_text())
    except (OSError, ValueError):
        seen = {}
    if seen.get(stamp):
        return True
    seen = {k: v for k, v in seen.items() if k.startswith(day.isoformat())}
    seen[stamp] = dt.datetime.now().isoformat(timespec="seconds")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(seen, indent=2, sort_keys=True))
    except OSError:
        pass
    return False


SIGNIN_WARNED_PATH = (Path.home() / ".config" / "recruiting-report"
                      / "icd_signin_asked.json")

# WHAT THE OFFICE IS TOLD, and WHERE. A DM to the owner, Megan and Eve --
# never the team channel (Megan 2026-09-15: "it should DM to the ICD, Eve, and
# I NOT the entire team channel"). A signed-out session is not the sales
# floor's business, and putting it in their channel is noise in the one room
# the boards are meant to own.
#
# IT NAMES THE MACHINE. Signing in anywhere else does nothing: Lucy keeps her
# own Chrome profile on purpose (config.py), so a session in Safari or in
# their everyday Chrome is invisible to her. They could sign in ten times and
# the sales would stay stopped -- and they would have no way to know why.
SIGNIN_ASK = (
    ":lock: *%s — Lucy cannot sign into %s.*\n"
    "%s stopped updating at %s. Nothing is lost — the numbers are still "
    "there, we just cannot see them.\n\n"
    "*This has to be done on the office computer running LucyECO* — the same "
    "one you set up.%s\n\n"
    "%s")

# INDEED'S HUMAN CHECK IS NOT A SIGN-IN (Megan 2026-08-05: "there's no indeed
# login ever"), so it gets its own words: a box to tick, not a password. Same
# six slots as SIGNIN_ASK, so ask_office_to_sign_in fills either.
INDEED_ASK = (
    # SUPER SIMPLE (Megan 2026-10-21: "that message is too long"). Two lines:
    # who, and the one thing to do. The other five slots are swallowed (%.0s)
    # so ask_office_to_sign_in can fill it like SIGNIN_ASK.
    # Says INDEED and PUSHING (Megan 2026-10-29: "this should say for indeed
    # specifically for pushing applicants") -- the same DM thread also carries
    # SaraPlus sign-in alerts, so "Lucy needs a human" alone was ambiguous.
    ":raising_hand: *%s* — Lucy needs a human on *Indeed* to keep pushing "
    "applicants.%.0s%.0s%.0s%.0s%.0s\n"
    "On the LucyECO computer: click Lucy's Chrome (it shows Indeed) and tick "
    "\u201cVerify you are human.\u201d")

# THE SARAPLUS CODE ASK LEADS WITH WHAT THEY GET (Megan 2026-11-03: "stop
# having to login yourself- just run this and let us know when done!"). Owners
# were not finishing the forward step, and they do not read. The steps, the
# code and the password all live on the page. Same six slots as SIGNIN_ASK; the
# "why" slot is swallowed (%.0s).
SARA_CODE_ASK = (
    ":lock: *%s — Lucy cannot sign into %s.*\n"
    "%s stopped updating at %s. Nothing is lost.%.0s\n\n"
    "*Stop having to log in yourself — on the office computer running "
    "LucyECO, just run this and let us know when done!*\n"
    "%s")

SIGNIN_PAGE = ("https://raffi127-ctrl.github.io/"
               "Alphalete-Reporting-Hub/signin.html")
INSTALL_PAGE = "https://raffi127-ctrl.github.io/Alphalete-Reporting-Hub/"
# The one-line finish_setup page (docs/setup.html): boot job, sleep off,
# power back on. NOT startup.html -- that one installs only the boot job.
FINISH_SETUP_PAGE = ("https://raffi127-ctrl.github.io/Alphalete-Reporting-Hub/"
                "setup.html")
# The two SaraPlus pages (2026-10-18, Megan: "we cannot keep sending ICDs
# incorrect things"). Neither needs the office code. INSTALL_PAGE does — sent
# bare it only says "This link is missing your office code" — and setup.html
# never clears the emailed-code check. Both were what these alerts sent.
SARA_SIGNIN_PAGE = ("https://raffi127-ctrl.github.io/Alphalete-Reporting-Hub/"
                    "sara-signin.html")
SARA_FORWARD_PAGE = ("https://raffi127-ctrl.github.io/Alphalete-Reporting-Hub/"
                     "sara-forward.html")
SARA_PASSWORD_PAGE = ("https://raffi127-ctrl.github.io/Alphalete-Reporting-Hub/"
                      "sara-password.html")

# THE FIX IS NOT THE SAME FOR ALL THREE, so the message must not pretend it
# is (Megan 2026-09-15: "we should build this alert message for sara+ and OV
# as well").
#
#   My Service Cloud has an authenticator. Nobody can type a code for them, so
#   a PERSON has to sign in inside Lucy's own browser -- and only there,
#   because she keeps her own Chrome profile (config.py). A session in Safari
#   is invisible to her.
#
#   SaraPlus and OwnerVille have no second factor. Lucy signs in fresh every
#   sweep with the saved password, so a failure means the PASSWORD is wrong or
#   changed -- and the fix is to run the installer again, which asks for it.
#   Sending them to sign in inside a browser would fix nothing.
# ONE LINK FOR EVERY SIGN-IN (Megan 2026-11-10: "switch the alerts to the one
# link"). Every alert below sends FINISH_SETUP_PAGE -- except the SaraPlus
# emailed-code alert, which sends the code-forward page: finish_setup checks each
# sign-in first and asks only for what is broken -- the Box authenticator
# window, the SaraPlus emailed code (sara_signin) or new password, the
# OwnerVille window, code forwarding. The single-fix pages still work for
# anyone holding an old message; they are just no longer sent.
# THE PASSWORD BOX OPENS BY ITSELF at every office (run.cmd_once), so the three
# SaraPlus password asks say that: owners do not open the link or paste the
# line (Eve 2026-12-29). The link stays for a box somebody closed.
SARA_BOX_HOW = (
    "Use that computer as normal: a box opens by itself within about an hour. "
    "Type the SaraPlus password you use today and Lucy saves it.\n"
    "_If somebody closed the box, this brings it back:_ " + FINISH_SETUP_PAGE)

SYSTEMS = {
    "servicecloud": {
        "name": "My Service Cloud",
        "what": "Sales",
        # The page itself says to have the authenticator ready, and says it
        # where it is actually needed. Repeating it here made the message
        # longer without making the ONE thing it has to convey -- which
        # computer to walk to -- any clearer.
        "why": "",
        "how": "Open this on that computer and press the button:\n" + FINISH_SETUP_PAGE,
    },
    # ONLY THE EMAILED-CODE WALL is filed as signin-saraplus (run.cmd_once).
    # A refused password stays a sweep fault and gets the password box on the
    # machine, so this must not say "the password changed": that is what had
    # Rashad retype a working password three times (2026-10-01).
    "saraplus": {
        "name": "SaraPlus",
        "what": "Credit checks and sales",
        "ask": SARA_CODE_ASK,
        "why": "",
        # THE CODE ALERT KEEPS ITS OWN PAGE (Megan 2026-11-10): the forward is
        # what stops the codes for good -- Lucy types every later one herself.
        "how": SARA_FORWARD_PAGE,
    },
    "ownerville": {
        "name": "OwnerVille",
        "what": "Your knocks board",
        "why": " The saved password is not being accepted — it has probably "
               "changed.",
        "how": "Open this on that computer and run it; it opens OwnerVille "
               "for you to sign in:\n" + FINISH_SETUP_PAGE,
    },
    # THE TWO A PERSON HAS TO FIX THAT USED TO GO TO THE CHANNEL ONLY (Eve
    # 2026-10-13: Eveliz's refused SaraPlus password and Jennifer's locked
    # OwnerVille sat in #claudecorrections, and nobody at either office was
    # told). The laptop files them as plain "sweep" / "knocks" faults, so
    # _signin_system() recognises them by their text — on the mini, with no
    # wait for every office's laptop to update. Worded so it does not insist
    # the password changed: Rashad retyped a working one three times on
    # 2026-10-01 over a message that said so.
    "saraplus_password": {
        "name": "SaraPlus",
        "what": "Credit checks and sales",
        "why": " SaraPlus says the saved email/password is not valid — "
               "usually because the password was changed.",
        "how": SARA_BOX_HOW,
    },
    # SARAPLUS FORCES A NEW PASSWORD EVERY FEW WEEKS. Until 2026-12-12 this
    # went out as the laptop's own fault text, which the relay cuts short
    # ("...then open the alerts app a") and which names an app nobody can
    # open (Megan, Raf's alert). Two steps and the one link, like the rest.
    "saraplus_new_password": {
        "name": "SaraPlus",
        "what": "Credit checks and sales",
        "why": " SaraPlus is asking this account to set a NEW password — it "
               "does that every few weeks.",
        "how": "1. Set the new password in SaraPlus, in your normal browser.\n"
               "2. " + SARA_BOX_HOW,
    },
    # LOGIN PRESSED, NOTHING HAPPENS (sara_read.LOGIN_TIMEOUT_MESSAGE). The
    # count is inside the message, so every failure was a NEW row seen once
    # and waits_for_a_repeat held all of them: Colten failed 13 sweeps on
    # 2026-12-22, and Jose ten the day before, with nobody told.
    "saraplus_stuck": {
        "name": "SaraPlus",
        "what": "Credit checks and sales",
        "why": " Lucy presses Login and SaraPlus never lets her in. This "
               "often starts after a password change.",
        "how": SARA_BOX_HOW,
    },
    # RESUME PUSHING FROM THE OFFICE'S OWN COMPUTER (Megan 2026-10-21: "set up
    # a DM to the owner/Eve/myself ... when the human check needs to be
    # done"). Filed as signin-indeed by icd_alerts/resume_push.py only after
    # several walled runs in a row -- one walled run usually clears itself
    # (Carlos's, 10/21 1:07pm, was pushing again by 1:43).
    "indeed": {
        "name": "Indeed",
        "what": "Resume pushing",
        "ask": INDEED_ASK,
        # Same three slots as the default; super simple like the ask.
        "good": ":white_check_mark: *%s* — good to go on Indeed. Lucy is "
                "pushing applicants again.%.0s%.0s",
        "why": " Lucy's Chrome is showing Indeed's \"Verify you are human\" "
               "box.",
        "how": "At that computer: click Lucy's Chrome in the Dock (the "
               "taskbar on Windows), tick the box once, then leave the "
               "window alone. Lucy carries on by herself.",
    },
    # VERIZON OPTIX (Megan 2026-11-07: "build out a DM to go to the ICD if the
    # sign in is expired"). Filed as signin-optix by the Lucy Optix Chrome
    # extension (automations/icd_alerts/optix_extension) and by optix_read. Verizon's SSO session
    # ended overnight on the first day it was tested, so this is expected
    # roughly daily -- and until somebody signs in, the knock board is empty.
    "optix": {
        "name": "Verizon Optix",
        "what": "Your knocks board and sales alerts",
        "why": " Optix signed out on that computer — Verizon ends the "
               "sign-in about once a day.",
        "how": "At that computer, in Chrome: open Optix and sign in (last "
               "name + User ID, then password and the code). Pick the "
               "Consumer profile → Dashboard → SMART LEADS → Lead Details, "
               "and leave that tab open. Lucy picks it up within 10 minutes.",
    },
    "ownerville_locked": {
        "name": "OwnerVille",
        "what": "Your knocks board",
        "why": " OwnerVille locked Lucy out after too many failed sign-ins "
               "from that computer — usually because the password was "
               "changed.",
        "how": "On that computer, a box asking for the OwnerVille password "
               "should be open: type the current password there. If "
               "OwnerVille also says the account is locked when you sign in "
               "yourself, reply here and we will get it unlocked.",
    },
    # A SIGN-IN THAT STOPPED FOR GOOD (Megan 2026-11-30: "fix this"). After
    # its 4th failed OwnerVille sign-in the office computer stops trying so
    # the account does not get locked (ov_read.OV_MAX_FAILS) -- and that
    # fault was filed as "Nothing to do, it usually fixes itself", which it
    # never does. Natalia's board was gone eleven days (11/19-11/30) and
    # nobody at her office was told. Worded so it does not insist the
    # password changed: the 11/30 stops were an OwnerVille outage.
    "ownerville_stopped": {
        "name": "OwnerVille",
        "what": "Your knocks board and gap list",
        "why": " Lucy's OwnerVille sign-in failed several times in a row, so "
               "she stopped trying to keep the account from getting locked.",
        "how": "Use that computer as normal: a box opens by itself within "
               "about an hour. Type the OwnerVille password you use today. "
               "That's it.\n_If somebody closed the box, this brings it "
               "back:_ " + FINISH_SETUP_PAGE,
    },
}


def _signin_system(fault: Dict) -> Optional[str]:
    """The SYSTEMS key whose DM this fault needs, or None for a channel post.

    A "signin-<system>" stage names it outright. Two plain faults are sign-in
    problems too and are recognised by the laptop's own wording: a refused
    SaraPlus password ("did not accept that email and password"), an
    OwnerVille LOCKED sign-in page, and an OwnerVille sign-in that has
    "stopped trying"."""
    stage = str(fault.get("stage") or "")
    if stage.startswith("signin-"):
        return stage.split("-", 1)[1]
    text = " ".join(str(fault.get(k) or "")
                    for k in ("summary", "detail")).lower()
    if stage == "sweep" and "did not accept that email and password" in text:
        return "saraplus_password"
    if stage == "sweep" and "asking for a new password" in text:
        return "saraplus_new_password"
    if stage == "sweep" and "will not finish signing in from this computer" in text:
        return "saraplus_stuck"
    if stage == "knocks" and "locked page" in text:
        return "ownerville_locked"
    # AFTER the lock: the locked message says "stopped trying" too. The
    # waits before the stop ("tries once more after ...") fix themselves and
    # stay in the calm thread.
    if stage == "knocks" and "stopped trying" in text:
        return "ownerville_stopped"
    return None


def signed_out_since(office_key: str, system: str, first: str,
                     book) -> Optional[dt.datetime]:
    """When an outage that began on an EARLIER day began, else None.

    Megan 2026-12-28: the ask goes out once a day, and each one said "stopped
    updating at" that morning's first failed read. Roshan's one sign-out of
    12/26 10:49 AM read as three -- 12/26, "12/27 2:01", "12/28 2:01".

    Same outage = no good read taken in since. The relay tabs keep the last
    good read of each day, so any failure after the newest of those is it.
    """
    from automations.icd_alerts import knocks_post as _KP
    kind = _SIGNIN_PROOF.get(system)
    now = _KP._received_at(first)
    if kind not in ("relay", "knocks") or now is None:
        return None
    tab, col = ((RELAY_TAB, COL_RECEIVED) if kind == "relay"
                else (KNOCKS_TAB, _KP.KN_RECEIVED))
    good = None
    for row in book.worksheet(tab).get_all_values()[1:]:
        if len(row) <= col or (row[0] or "").strip().lower() != office_key:
            continue
        when = _KP._received_at(row[col])
        if when and when < now and (good is None or when > good):
            good = when
    if good is None:
        return None          # never read: nothing to measure an outage from
    began = None
    for r in book.worksheet(FAULTS_TAB).get_all_values()[1:]:
        if len(r) <= F_LAST or (r[F_OFFICE] or "").strip().lower() != office_key:
            continue
        if _signin_system({"stage": r[F_STAGE], "summary": r[F_SUMMARY],
                           "detail": r[F_DETAIL]}) != system:
            continue
        a, z = _KP._received_at(r[F_FIRST]), _KP._received_at(r[F_LAST])
        if not a or not z or z <= good or a >= now:
            continue
        a = max(a, good)     # out, fixed and out again inside one day's row
        if began is None or a < began:
            began = a
    return began if began and began.date() < now.date() else None


def _still_out(text: str, spec: Dict, when: str, since: dt.datetime) -> str:
    """The same ask, saying it is the SAME sign-out and when it began."""
    return (text
            .replace("Lucy cannot sign into %s." % spec["name"],
                     "Lucy is still signed out of %s since %s %d/%d at %s."
                     % (spec["name"], since.strftime("%a"), since.month,
                        since.day, since.strftime("%I:%M %p").lstrip("0")), 1)
            .replace("%s stopped updating at %s." % (spec["what"], when),
                     "%s stopped updating then." % spec["what"], 1))


def ask_office_to_sign_in(office_key: str, when: str = "", *,
                          system: str = "servicecloud",
                          send: bool = False, book=None, log=print,
                          force: bool = False) -> bool:
    """DM the owner, Megan and Eve that Lucy cannot sign into something.

    Ryan McSpadden on how often the authenticator is needed: "It saves
    typically, but it feels random when it logs me out" (2026-09-15). So this
    is not an edge case -- it will happen, and the office will not know. Their
    sales simply stop, which looks exactly like a slow week.

    ONCE A DAY. The sweep runs every couple of minutes and a session stays
    gone until somebody walks over to that computer.
    """
    spec = SYSTEMS.get(system) or SYSTEMS["servicecloud"]
    day = dt.date.today()
    # KEYED ON THE SYSTEM TOO. An office whose OwnerVille password changed and
    # whose Service Cloud then dropped has two different problems and two
    # different fixes; one telling the other to stay quiet would leave half
    # its numbers missing with nothing said.
    # force: say it again today -- the people on the DM changed (Atef
    # 2026-10-29: Cesar and Atef added after the morning's ask went out).
    if not force and _once_a_day(SIGNIN_WARNED_PATH, "signin|%s|%s" % (office_key, system),
                   day):
        return False
    try:
        _fixed = json.loads(SIGNIN_FIXED_PATH.read_text())
        _k = "%s|signin|%s|%s" % (day.isoformat(), office_key, system)
        if _k in _fixed:
            _fixed.pop(_k, None)
            SIGNIN_FIXED_PATH.write_text(json.dumps(_fixed, indent=2, sort_keys=True))
    except (OSError, ValueError):
        pass
    office = O.get(office_key)
    label = getattr(office, "label", None) or office_key
    text = spec.get("ask", SIGNIN_ASK) % (label, spec["name"], spec["what"],
                         when or "the last check-in", spec["why"], spec["how"])
    if book is not None and when:
        try:
            since = signed_out_since(office_key, system, when, book)
            if since:
                text = _still_out(text, spec, when, since)
        except Exception as e:  # noqa: BLE001 -- the ask matters more
            log("could not tell when the sign-out began: %s" % type(e).__name__)
    log(text)
    if not send:
        return False

    # DM, NOT THE TEAM'S ROOM (Megan 2026-09-15: "it should DM to the ICD,
    # Eve, and I NOT the entire team channel"). A signed-out session is not
    # the sales floor's business, and putting it in their channel is noise in
    # the one room the boards are meant to own.
    dm_office_people(office_key, text, log=log)
    return True


def warn_machine_facts(day: Optional[dt.date] = None, *, send: bool = False,
                       book=None, log=print) -> List[str]:
    """Say what we know about the machines, once a day.

    A NEW LAPTOP, AND NOTHING ELSE. laptop_offices() was written, tested and
    wired to nothing, so an office on a laptop was something Megan noticed by
    eye -- and a laptop closes and takes its channel quiet with nothing said.
    Offices already accepted on one (LAPTOP_ACKNOWLEDGED) are left out, so
    this fires for the one she has not seen.

    ONCE A DAY, and only when there is something. A standing list that has not
    changed is noise, and noise is what buried the real alerts this afternoon.
    """
    day = day or dt.date.today()
    lines = []

    laptops = laptop_offices(day, book=book)
    if laptops:
        lines.append("*On a laptop* — their channel stops when the lid closes:")
        for m in laptops:
            lines.append("   • %s — %s" % (m["office"], m["name"]))

    # WON'T COME BACK BY ITSELF. Said BEFORE the restart or the sleep, which
    # is the only time it is cheap to fix: one line on their machine
    # (python -m automations.icd_alerts.finish_setup) does both.
    try:
        risks = restart_risks(day, book=book)
    except Exception:  # noqa: BLE001 — never lose the laptop line to this
        risks = []
    for why, head in (
            ("restart", "*Won't come back after a restart* — it stops at "
                        "the login screen until somebody logs in:"),
            ("sleep", "*Can fall asleep* — the channel stops when it does:"),
            ("power", "*Stays off after a power cut* — it has to be "
                      "switched back on by hand:")):
        hit = [r for r in risks if why in r["why"]]
        if hit:
            lines.append(head)
            for m in hit:
                lines.append("   • %s — %s" % (m["office"], m["name"]))
    if risks:
        lines.append("_One fix for all of these, once, on their computer: "
                     "%s (it asks for the Mac password)._" % FINISH_SETUP_PAGE)

    # NOT THE "too old to say what machine" LIST (Megan 2026-09-15: "We don't
    # need this"). It is true and it is not actionable: she knows which
    # offices are behind, and it fixes itself the moment they update. An alert
    # nobody can act on is the thing that teaches people to skim the channel,
    # which is how the ones that matter get missed. silent_machines() stays --
    # it is worth asking on purpose, just not worth saying every day.
    if not lines:
        return []
    for l in lines:
        log(l)
    if not send:
        return lines
    key = "machines|%s" % "|".join(
        sorted(m["office"] for m in laptops)
        + sorted("%s:%s" % (r["office"], ",".join(r["why"])) for r in risks))
    if _once_a_day(MACHINE_FACTS_PATH, key, day):
        return lines
    _slack(O.OPS_CHANNEL,
           ":computer: *Machines worth knowing about.*\n" + "\n".join(lines)
           + "\n_Said once a day, and only when it changes._")
    return lines


def _approvals_now(book=None):
    """(ok, {office: {"board"|"alerts"|"texts"}}) from ONE read of the tab.

    WHY THIS EXISTS, and it is not tidiness. Each approved_* reader answers a
    failed read with {} -- the right call for a poster, where "I could not
    check" must never post to a room nobody approved. But warn_lost_approvals
    compared that {} against yesterday's snapshot and concluded every office
    on the roster had been switched off at once, then said so in the ops room:
    "Nothing posts for them until it is put back."

    2026-09-18, 10:02. Nine offices, every approval intact, nothing stopped.
    A single unlucky read, and the loudest possible message about it.

    ONE READ, not three. The detector called three readers that each opened
    the same tab, which is three chances to be rate-limited for one question
    -- and Sheets 429s on reads here, not only on writes.

    ok=False means WE COULD NOT TELL. It is not "nothing is approved", and the
    caller must not treat it as either an empty roster or a full one.
    """
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    try:
        rows = book.worksheet(CHANNELS_TAB).get_all_values()
    except Exception:  # noqa: BLE001
        return False, {}
    out: Dict[str, set] = {}
    for row in rows[1:]:
        key = (row[CH_OFFICE] or "").strip().lower() if row else ""
        if not key:
            continue
        def _on(flag: int, blob: int) -> bool:
            if len(row) <= flag:
                return False
            if (row[flag] or "").strip().upper() not in ("TRUE", "YES", "Y"):
                return False
            try:
                return bool(json.loads(row[blob] or "[]"))
            except ValueError:
                return False
        if _on(CH_KN_APPROVED, CH_KN_APPROVED_JSON):
            out.setdefault(key, set()).add("board")
        if _on(CH_APPROVED, CH_APPROVED_JSON):
            out.setdefault(key, set()).add("alerts")
        if _on(CH_TX_APPROVED, CH_TX_APPROVED_JSON):
            out.setdefault(key, set()).add("texts")
    return True, out


def warn_lost_approvals(day: Optional[dt.date] = None, *, send: bool = False,
                        book=None, log=print) -> List[str]:
    """An office that WAS switched on and now is not.

    "no knocks destination is approved yet" reads identically for an office
    waiting on Megan and one that was approved and has since been switched
    off. That ambiguity cost Cyrus his whole board on 2026-09-15: a cadence
    change re-wrote a column his machine owns, the relay read the
    disagreement as "they are asking for somewhere different", cleared his
    approval -- and the message that followed was the same one a brand new
    office produces.

    A new office is a nudge. An office that LOST an approval is a regression,
    and it is the difference between "somebody needs to press a button" and
    "something took this away".
    """
    day = day or dt.date.today()
    ok, now = _approvals_now(book)
    if not ok:
        # COULD NOT READ IS NOT "ALL GONE". Reporting it would say every
        # office had been switched off, and writing the snapshot would make
        # the next run believe it.
        log("could not read the approvals tab -- saying nothing this pass")
        return []

    try:
        before = json.loads(APPROVALS_PATH.read_text())
    except (OSError, ValueError):
        before = {}

    try:
        off = off_kinds(book)
    except Exception:  # noqa: BLE001 -- a read failure must not invent a loss
        off = {}
    lost = []
    for key, had in sorted(before.items()):
        gone = set(had) - now.get(key, set()) - off.get(key, set())
        if gone:
            lost.append((key, sorted(gone)))

    # AND A SECOND GUARD, because ok=True only means the read RETURNED -- an
    # empty sheet, a renamed tab or a half-written row all parse fine. Every
    # office losing everything in one tick is not N independent regressions,
    # it is one thing wrong on our side.
    #
    # THREE, NOT "ALL". With one office enrolled, "all of them" and "the only
    # one" are the same sentence, and suppressing that would hide the exact
    # single-office regression this whole function was written for (Cyrus,
    # 2026-09-15). Three is small enough to catch a real sweep-wide failure
    # and large enough that it can never swallow one office going quiet.
    WHOLESALE = 3
    if (lost and before and not now
            and len(lost) == len(before) and len(lost) >= WHOLESALE):
        log("every office lost every approval at once -- that is a read "
            "problem, not %d offices being switched off" % len(lost))
        return []

    # Remember the CURRENT state either way, so a thing reported once is not
    # reported forever -- and so a restored approval quietly becomes normal.
    try:
        APPROVALS_PATH.parent.mkdir(parents=True, exist_ok=True)
        APPROVALS_PATH.write_text(json.dumps(
            {k: sorted(v) for k, v in now.items()}, indent=2, sort_keys=True))
    except OSError:
        pass

    if not lost:
        return []
    lines = ["*%s* — lost: %s" % (key, ", ".join(gone)) for key, gone in lost]
    for l in lines:
        log("LOST APPROVAL: " + l)
    if not send:
        return lines
    key = "lost|%s" % "|".join("%s:%s" % (k, ",".join(g)) for k, g in lost)
    if _once_a_day(APPROVALS_PATH.with_suffix(".warned.json"), key, day):
        return lines
    _slack(O.OPS_CHANNEL,
           ":warning: *An office was switched ON and is now switched OFF.*\n"
           + "\n".join(lines)
           + "\n_This is not an office waiting for approval — it had one and "
             "it is gone. Nothing posts for them until it is put back._")
    return lines


def _seen_requests() -> Dict:
    try:
        return json.loads(ENROLLED_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _ask(r: Dict) -> str:
    """One office's one ask: 'ryan-att:alerts' / 'ryan-att:knocks'. NOT the
    channel they wanted -- an office that changes its answer gets a new post,
    and the old one closes when the office has nothing of that kind waiting."""
    return "%s:%s" % (r.get("office", ""), "knocks" if r.get("knocks") else "alerts")


def _load_request_posts() -> Dict:
    try:
        return json.loads(REQUEST_POSTS_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _save_request_posts(posts: Dict) -> None:
    try:
        REQUEST_POSTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        REQUEST_POSTS_PATH.write_text(json.dumps(posts, indent=2, sort_keys=True))
    except OSError:
        pass


def _remember_request_post(ts: str, asks: List[str]) -> None:
    posts = _load_request_posts()
    posts[ts] = {"asks": sorted(set(asks)),
                 "at": dt.datetime.now().isoformat(timespec="seconds")}
    _save_request_posts(posts)


# A post nobody approved in this long is somebody's decision, not a forgotten
# click: stop carrying it (it stays open in the channel, where it belongs).
_REQUEST_POST_DAYS = 30


def _close_approved_posts(waiting: set, *, book=None, send: bool,
                          log=print) -> List[str]:
    """✅ every "An office is waiting on you" post whose asks were all approved.

    THE POST NEVER CLOSED (Megan 2026-12-14). Ryan McSpadden's request went
    up at 12:08, she approved both asks, and it sat on the Lucy 4 screen as
    open -- it is a plain post with no incident behind it, so only a ✅ turns
    it green and nothing ever put one there. Now the poster, which already
    reads the requests every tick, puts it there the tick the last ask in it
    is approved.

    `waiting` = the asks still pending this tick. A post is closed only when
    NONE of its asks is in it -- half-approved stays open.

    AN EMPTY READ IS NOT AN APPROVAL. pending_requests / pending_knocks turn
    a failed Sheet read into [], which would look exactly like every office
    approved at once. So before a ✅ the tab is read again, strictly, and an
    error means nothing closes this tick. That second read happens only on
    the tick something looks approved, not every minute.
    """
    posts = _load_request_posts()
    if not posts:
        return []
    now = dt.datetime.now()

    def _age(p):
        try:
            return (now - dt.datetime.fromisoformat(p.get("at") or "")).days
        except (TypeError, ValueError):
            return 0
    stale = [ts for ts, p in posts.items() if _age(p) > _REQUEST_POST_DAYS]
    done = [ts for ts, p in posts.items()
            if ts not in stale and not set(p.get("asks") or []) & waiting]
    if not done and not stale:
        return []
    if done:
        try:
            still = _strict_waiting(book)
        except Exception as e:  # noqa: BLE001 -- unsure = leave them open
            log("request posts: could not re-read the requests (%s) -- "
                "closing nothing this tick" % type(e).__name__)
            still = None
        if still is None:
            done = []
        else:
            done = [ts for ts in done
                    if not set(posts[ts].get("asks") or []) & still]
    closed = []
    for ts in done:
        log("APPROVED: %s -- closing its request post"
            % ", ".join(posts[ts].get("asks") or []))
        if not send:
            continue
        try:
            from automations.shared import slack_metrics_post as smp
            smp._client().reactions_add(channel=O.OPS_CHANNEL, timestamp=ts,
                                        name="white_check_mark")
        except Exception as e:  # noqa: BLE001
            if "already_reacted" not in str(e):
                log("could not ✅ request post %s: %s" % (ts, type(e).__name__))
                continue
        closed.append(ts)
    if closed or stale:
        for ts in closed + stale:
            posts.pop(ts, None)
        _save_request_posts(posts)
    return closed


def _strict_waiting(book=None) -> set:
    """The asks still pending, read so that a failed read RAISES instead of
    coming back empty. Same rules as pending_requests / pending_knocks."""
    if book is None:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(RELAY_SPREADSHEET_ID)
    rows = book.worksheet(CHANNELS_TAB).get_all_values()
    if not rows:
        raise ValueError("the channels tab read back empty")

    class _One:
        def worksheet(self, _name):
            return self

        def get_all_values(self):
            return rows

    alerts = [r for r in pending_requests(_One())
              if _campaign_has_alerts(r.get("office", ""))]
    knocks = [dict(r, knocks=True) for r in pending_knocks(_One())]
    return {_ask(r) for r in alerts + knocks}


def notify_pending(*, send: bool = False, book=None, log=print) -> List[Dict]:
    """Tell Megan when an office has enrolled and is waiting on her.

    THE APPROVAL WAS SOMETHING YOU HAD TO GO AND CHECK. An office installs,
    their request lands on a tab, and nothing anywhere says so -- which is
    workable for two offices on a call and useless at fifty, where the first
    sign of a forgotten approval is an owner asking why they see nothing
    (Megan 2026-09-12, having just enrolled two).

    Told ONCE per request. Keyed on what they actually asked for, so a changed
    answer is a new thing worth a second message and an unchanged one is not.
    """
    # AN ALERTS REQUEST FROM AN OFFICE WITH NO SARAPLUS IS NOT A REQUEST. Box,
    # Energy Wells and NDS have no credit checks and no sales, so the form
    # never asks them where those should post -- yet this told Megan that
    # "carlos hidalgo (carlos) asked for their credit-check alerts in Not sure
    # yet" and handed her a command that cannot do anything (2026-09-15).
    # Chasing an approval that does not exist is how the real ones get skimmed
    # past.
    alerts = [r for r in pending_requests(book)
              if _campaign_has_alerts(r.get("office", ""))]
    pending = alerts + [dict(r, knocks=True) for r in pending_knocks(book)]
    _close_approved_posts({_ask(r) for r in pending}, book=book, send=send,
                          log=log)
    if not pending:
        return []

    seen = _seen_requests()
    fresh = []
    for r in pending:
        key = "%s:%s:%s" % (r["office"], "knocks" if r.get("knocks") else "alerts",
                            r.get("wanted", ""))
        if seen.get(key):
            continue
        r["_key"] = key
        fresh.append(r)
    if not fresh:
        return []

    for r in fresh:
        log("PENDING: %-10s %s %s"
            % (r["office"], "knocks" if r.get("knocks") else "alerts",
               r.get("wanted", "")))
    if not send:
        return fresh

    lines = [":inbox_tray: *An office is waiting on you.*"]
    for r in fresh:
        what = "knocks board" if r.get("knocks") else "credit-check alerts"
        lines.append("• *%s* (%s) asked for their %s in  `%s`"
                     % (r.get("owner") or r["office"], r["office"], what,
                        r.get("wanted") or "(not sure yet)"))
        lines.append("   `python -m automations.icd_alerts.approve %s%s`"
                     % (r["office"], " --knocks" if r.get("knocks") else ""))
    lines.append("_Nothing posts to their team until you do. Their laptop is "
                 "already relaying, so the data is not being lost._")
    ts = _slack(O.OPS_CHANNEL, "\n".join(lines))
    if ts:
        _remember_request_post(ts, [_ask(r) for r in fresh])

    ENROLLED_PATH.parent.mkdir(parents=True, exist_ok=True)
    for r in fresh:
        seen[r["_key"]] = dt.datetime.now().isoformat(timespec="seconds")
    ENROLLED_PATH.write_text(json.dumps(seen, indent=2, sort_keys=True))
    return fresh


FAULT_THREADS_PATH = (Path.home() / ".config" / "recruiting-report"
                      / "icd_fault_threads.json")

FAULT_SAID_PATH = (Path.home() / ".config" / "recruiting-report"
                   / "icd_fault_said.json")


def _fault_said(day: dt.date, f: Dict) -> bool:
    """Has this exact fault line already gone into today's log? Best effort.

    THE POSTER RUNS EVERY SIXTY SECONDS AND A HELD FAULT NEVER CLOSES. A
    fault that waits for a repeat is deliberately left unposted, so it stays
    "open" all day -- and the log printed it, and its HOLDING line, on every
    single tick. Cyrus's ONE slow sweep on 2026-09-24 became 228 pairs of
    lines, which is what a crisis looks like from the outside: it was read
    (by me, writing this) as 228 slow sweeps rather than one row re-read, and
    the diagnosis started from a number that was never real.

    KEYED ON THE COUNT AS WELL AS THE STAGE, so the line that matters is not
    the one swallowed: a fault going from one occurrence to two is the moment
    it starts alerting, and it prints again the tick it changes.

    The durable record is the 'ICD Faults' tab and the Hub card, neither of
    which this touches -- the log is the only thing being quietened.
    """
    stamp = "%s|%s|%s|%s" % (day.isoformat(), f.get("office") or "?",
                             f.get("stage") or "?", f.get("count") or "?")
    try:
        try:
            said = json.loads(FAULT_SAID_PATH.read_text())
        except (OSError, ValueError):
            said = {}
        if said.get(stamp):
            return True
        # Today's keys only: the file is a day's worth of noise suppression,
        # not a record, and a fault must say itself again tomorrow.
        said = {k: v for k, v in said.items()
                if k.startswith(day.isoformat())}
        said[stamp] = True
        FAULT_SAID_PATH.parent.mkdir(parents=True, exist_ok=True)
        FAULT_SAID_PATH.write_text(json.dumps(said, indent=2, sort_keys=True))
    except Exception:  # noqa: BLE001 — failing to remember must not hide a fault
        return False
    return False

# How a stage reads in a channel. The laptop sends the short word; nobody
# reading #claudecorrections should have to know our module names.
FAULT_STAGE_LABEL = {
    # Not posted in the ops room at all -- see notify_faults. Here so a stage
    # that somehow reaches the generic path still reads as English.
    "signin-servicecloud": "signing into My Service Cloud",
    "signin-saraplus": "signing into SaraPlus",
    "signin-ownerville": "signing into OwnerVille",
    "signin-optix": "signing into Verizon Optix",
    "install": "during setup",
    "sweep": "reading SaraPlus",
    "knocks": "reading OwnerVille",
    "box": "reading My Service Cloud",
    "login": "signing in",
    # watchdog.arm_hard_ceiling: the whole run, not one read.
    "run": "its regular check",
    # keepalive: launchd is not running the sweep on that computer.
    "keepalive": "starting its regular check",
    # run.main: a crash nothing else caught -- a bug of ours, not the office's.
    "crash": "its regular check (a bug on our side)",
    # code_forward._not_today: Lucy's Gmail window stopped (Eve 2026-11-17).
    "codeforward": "setting up the SaraPlus code forward",
}


def fault_headline(label: str, stage: str) -> str:
    """The first line of a fault post, in words an owner would use.

    A slow read is not a breakage, and "something broke knocks-slow" -- what
    Kash's office got on 2026-09-21 -- said neither what happened nor that it
    was fine. The watchdog's two stages get their own sentences; everything
    else keeps the old one.
    """
    base, _, kind = (stage or "").partition("-")
    where = FAULT_STAGE_LABEL.get(base, "")
    if kind == "slow" and where:
        return (":hourglass_flowing_sand: *%s* — %s is running slowly "
                "(it still finished)." % (label, where))
    if kind == "timeout" and where:
        return (":rotating_light: *%s* — %s got stuck and was stopped so the "
                "next one could start." % (label, where))
    where = FAULT_STAGE_LABEL.get(stage, where or stage or "on the laptop")
    return ":rotating_light: *%s* — something broke %s." % (label, where)


# WHO HAS TO DO SOMETHING, said first. Eve could not tell a post she had to act
# on from one that clears itself (2026-10-06: "no se darme cuenta cuando yo
# debo hacer algo"). Matched on the summary, which is the office-facing text
# from sara_read/box_read/ov_read -- those phrases are the contract.
_OWNER_MUST_ACT = ("code it emails", "emailed code", "new password",
                   "did not accept", "octo browser")
_CLAUDE_MUST_ACT = ("this one is ours", "ours to fix", "ours to look at",
                    "without saying why")


def what_to_do(label: str, summary: str) -> str:
    """One line on top of a fault post: nothing, the office, or Claude."""
    s = (summary or "").lower()
    if any(p in s for p in _OWNER_MUST_ACT):
        return (":point_right: *Do this:* send this to %s. Only they can fix "
                "it, on their office computer." % label)
    if any(p in s for p in _CLAUDE_MUST_ACT):
        return ":wrench: *Do this:* paste it to Claude. It won't fix itself."
    return (":large_green_circle: *Nothing to do.* It usually fixes itself. "
            "No ✅ within an hour? Paste it to Claude.")


# INDEED NEWS GOES TO THE OWNER ALONE, per office (Carlos 2026-12-25: "all
# these indeed updates you send to me megan and eve, moving forward send it
# to me only"). The Octo stages are his Indeed accounts' billing holds and
# lookups; billing_holds' "back live" notes follow the same rule. Every other
# fault for his office still goes to the group DM.
OWNER_ONLY_STAGES = {"carlos": {"octo-billing", "octo-lookup"}}


def owner_only_stage(office_key: str, stage: str) -> bool:
    return str(stage or "") in OWNER_ONLY_STAGES.get(str(office_key or ""), ())


# A PICTURE INSTEAD OF THE TEXT (Carlos 2026-12-29, of the billing-down texts:
# "instead of texting me on slack just send this screenshot"). His Indeed
# billing faults are filed here and never texted: Lucy 2's ad ranking build
# DMs him the ranking page instead, down ads in light red and each account's
# card in brackets (automations.ad_ranking.run, after the 4 AM and 9 PM
# sweeps). The "back live" notes (billing_holds) are unchanged.
PICTURE_INSTEAD_STAGES = {"carlos": {"octo-billing"}}


def picture_instead(office_key: str, stage: str) -> bool:
    return str(stage or "") in PICTURE_INSTEAD_STAGES.get(str(office_key or ""), ())


def office_must_act(summary: str) -> bool:
    """True for the "send this to <office>" faults -- the ones only the
    office can fix, which go to their group DM instead of the channel."""
    return what_to_do("", summary).startswith(":point_right:")


def fixes_itself(label: str, summary: str) -> bool:
    """True for the green "Nothing to do" faults -- the ones that go in the
    day's shared thread instead of getting a post of their own."""
    return what_to_do(label, summary).startswith(":large_green_circle:")


# ONE SHARED THREAD FOR THE ONES THAT FIX THEMSELVES (Megan 2026-10-20).
# Carlos and Drew each got a full red post with a call log for an OwnerVille
# timeout that cleared by itself -- the channel filled with posts nobody had
# to act on. Now: one parent a day says "nothing to do", each office is ONE
# short line inside it. The full error is still on the 'ICD Faults' tab.
CALM_PARENT_TEXT = (":large_green_circle: *Nothing to do — small hiccups "
                    "today. They usually fix themselves.*\n"
                    "Each office is listed in the thread. No ✅ on it within "
                    "an hour? Paste it to Claude.")


def _calm_parent_key(day: dt.date) -> str:
    # Three parts, so close_recovered_faults never mistakes it for an office.
    return "%s|_calm|parent" % day.isoformat()


def short_reason(stage: str, summary: str) -> str:
    """'TimeoutError: Page.goto: Timeout 25000ms...' on knocks ->
    'OwnerVille timed out (slow internet or a slow site)'."""
    base, _, kind = (stage or "").partition("-")
    system = {"sweep": "SaraPlus", "knocks": "OwnerVille",
              "box": "My Service Cloud"}.get(base)
    s = (summary or "").lower()
    if kind == "slow":
        return "%s was slow (it still finished)" % (system or "a read")
    if kind == "timeout":
        return "%s got stuck and was restarted" % (system or "a read")
    # A socket read that timed out in a CRASH is the laptop waiting on OUR
    # relay, not on its own internet (2026-11-16/17: 42 offices in the same
    # minutes, every one inside relay._post). Calling it "slow internet" sent
    # people looking at office Wi-Fi.
    if base == "crash" and "read operation timed out" in s:
        return ("our reporting server was slow to answer (our side, not "
                "their internet)")
    if "timeout" in s or "timed out" in s:
        return "%s timed out (slow internet or a slow site)" % (
            system or "the laptop")
    if system:
        return "a hiccup reading %s" % system
    return "a hiccup %s" % stage_words(stage)


def calm_line(label: str, f: Dict) -> str:
    """The one line an office gets inside the shared thread."""
    line = ":turtle: *%s* — %s." % (label, short_reason(f.get("stage"),
                                                         f.get("summary")))
    if f.get("count") and f["count"] not in ("1", ""):
        line += " _%s times._" % f["count"]
    return line


def stage_words(stage: str) -> str:
    """'knocks-slow' -> 'reading OwnerVille (slow)'. Used for the "Also ...:"
    line when a second problem joins an office's thread."""
    base, _, kind = (stage or "").partition("-")
    if kind in ("slow", "timeout") and base in FAULT_STAGE_LABEL:
        return "%s (%s)" % (FAULT_STAGE_LABEL[base],
                            "slow" if kind == "slow" else "stuck, stopped")
    return FAULT_STAGE_LABEL.get(stage, stage or "on the laptop")


def _real_traceback(detail: str) -> str:
    """The traceback worth posting, or "". A report made with no exception in
    flight carries Python's placeholder, which is noise in a thread."""
    d = (detail or "").strip()
    return "" if d in ("", "NoneType: None", "None") else d


def _fault_threads() -> Dict:
    try:
        return json.loads(FAULT_THREADS_PATH.read_text())
    except (OSError, ValueError):
        return {}


def open_faults(day: Optional[dt.date] = None, book=None) -> List[Dict]:
    """Faults this office's laptop reported and we have not announced yet.

    ANNOUNCED ONCE, NOT WHILE IT LASTS. A broken sweep retries every couple of
    minutes and the relay counts the repeats into one row, so re-announcing on
    every recurrence would rebuild exactly the flood the threading fixed. The
    row's own Count carries "still happening"; the quiet nudge carries "this
    office is dark". This carries WHAT BROKE, once.
    """
    from automations.recruiting_report.fill import open_by_key

    day = day or dt.date.today()
    book = book or open_by_key(RELAY_SPREADSHEET_ID)
    try:
        rows = book.worksheet(FAULTS_TAB).get_all_values()
    except Exception:  # noqa: BLE001 — no tab until the first fault ever
        return []

    out = []
    for i, row in enumerate(rows[1:], start=2):
        if len(row) <= F_POSTED or not (row[F_OFFICE] or "").strip():
            continue
        if _day_key(row[F_DAY]) != day.isoformat():
            continue
        if (row[F_POSTED] or "").strip():
            continue
        out.append({
            "rownum": i,
            "office": (row[F_OFFICE] or "").strip().lower(),
            "stage": (row[F_STAGE] or "").strip(),
            "summary": (row[F_SUMMARY] or "").strip(),
            "detail": (row[F_DETAIL] or "").strip(),
            "count": (row[F_COUNT] or "").strip(),
            "first": (row[F_FIRST] or "").strip(),
            "last": (row[F_LAST] or "").strip(),
            # The office's own clock at the LATEST occurrence: the relay
            # rewrites it on every repeat (empty_read_is_a_quiet_day).
            "local": (row[F_LOCAL] or "").strip(),
            "platform": (row[F_PLATFORM] or "").strip(),
        })
    return out


# STAGES THAT RUN EVERY TICK, and so get a second chance within minutes.
PER_TICK_STAGES = ("sweep", "knocks", "box", "crash")
_UNREAD = object()   # notify_faults: knock sales not fetched yet


def waits_for_a_repeat(fault: Dict) -> bool:
    """Hold a fault back until it happens a SECOND time.

    2026-09-21, 10:00-10:01: Khalil, Aya and Ryan all posted a red "something
    broke" in the same minute -- the moment every office starts its first read
    of the day at once -- and every one of them read fine two to seven minutes
    later. The day before, Carlos did the same at 10:38. None needed anybody.
    Megan: alert only when it repeats.

    ONLY for stages that run every couple of minutes: a real failure there
    repeats on the next tick, so holding it costs at most one tick, while a
    one-off never pings anybody. It is still written to the Faults tab, so
    nothing is hidden -- only the ping waits.

    NOT for sign-in problems, which DM the person who has to walk to the
    machine, and not for one-time stages like the install, which have no
    next tick to repeat on and would otherwise never be reported at all.
    """
    stage = str(fault.get("stage") or "")
    if stage.startswith("signin-"):
        return False
    if stage.split("-", 1)[0] not in PER_TICK_STAGES:
        return False
    try:
        return int(str(fault.get("count") or "0").strip() or 0) < 2
    except ValueError:
        return False


# OWNERVILLE DROPS EVERYBODY IN THE EVENING (traced 2026-12-31). 15-19 offices
# a night lose their session between about 7:15 and 8:45 PM, sign back in
# within the hour, and each posted two to four lines on the way: the failure,
# then "the last sign-in failed; Lucy will try once more after 8:42" on every
# read until then. Half of all hiccup lines, and nobody could do anything.
# So one office = one line, and only once it has gone OV_OUT_MIN without a
# single good knocks read, which means the hourly retry failed too.
OV_OUT_MIN = 90
OV_STILL_FAILING_MIN = 30
_OV_SIGNIN_WORDS = ("last OwnerVille sign-in failed",
                    "did not open a working session",
                    "security check did not finish",
                    "Could not sign in to OwnerVille",
                    "could not sign in to OwnerVille with the saved password",
                    "let Lucy in and then dropped the session")


def ov_signin_fault(fault: Dict) -> bool:
    return (str(fault.get("stage") or "") == "knocks"
            and any(w in str(fault.get("summary") or "") for w in _OV_SIGNIN_WORDS))


def ov_out_since(office: str, faults: List[Dict], read_knocks_at,
                 now: dt.datetime) -> Optional[dt.datetime]:
    """When this office's OwnerVille went out, if that is long enough ago to
    say so; None = keep holding. `read_knocks_at()` -> {office: last good read}
    or None when the tab will not load, and is only called when the answer
    depends on it. Times nobody can read post: a broken clock hides nothing."""
    from automations.icd_alerts import knocks_post as _KP
    mine = [f for f in faults if f.get("office") == office and ov_signin_fault(f)]
    first = [_KP._received_at(str(f.get("first") or "")) for f in mine]
    last = [_KP._received_at(str(f.get("last") or "")) for f in mine]
    if not mine or None in first or None in last:
        return now
    if now - min(first) < dt.timedelta(minutes=OV_OUT_MIN):
        return None
    if now - max(last) > dt.timedelta(minutes=OV_STILL_FAILING_MIN):
        return None                       # it stopped failing
    good = [w for k, w in (read_knocks_at() or {}).items()
            if k.startswith(office) or office.startswith(k)]
    since = max([min(first)] + good)
    return since if now - since >= dt.timedelta(minutes=OV_OUT_MIN) else None


def _knocks_read_at(day: dt.date, book) -> Optional[Dict[str, dt.datetime]]:
    """{office: when its newest knocks landed today}; None = could not read."""
    from automations.icd_alerts import knocks_post as _KP
    try:
        rows = book.worksheet(KNOCKS_TAB).get_all_values()
    except Exception:  # noqa: BLE001
        return None
    best: Dict[str, dt.datetime] = {}
    for r in rows[1:]:
        if len(r) <= _KP.KN_RECEIVED or _day_key(r[1]) != day.isoformat():
            continue
        key = (r[0] or "").strip().lower()
        when = _KP._received_at(r[_KP.KN_RECEIVED])
        if key and when and (key not in best or when > best[key]):
            best[key] = when
    return best


def knock_sales_today(day: dt.date, *, book=None, rows=None) -> Optional[Dict[str, int]]:
    """Sales each office's reps logged at the door today, off 'ICD Knocks'.

    None = the tab could not be read, which a caller must not confuse with
    "nobody sold". Keyed on the office key the laptop relays under.
    """
    if rows is None:
        try:
            rows = book.worksheet(KNOCKS_TAB).get_all_values()
        except Exception:  # noqa: BLE001
            return None
    from automations.icd_alerts import knocks_post as _KP
    out: Dict[str, int] = {}
    for r in rows[1:]:
        if len(r) <= _KP.KN_ROWS or _day_key(r[_KP.KN_DAY]) != day.isoformat():
            continue
        try:
            reps = json.loads(r[_KP.KN_ROWS] or "[]")
        except ValueError:
            continue
        n = 0
        for rep in reps if isinstance(reps, list) else []:
            sale = str((rep or {}).get("sale") or "").strip()
            n += int(sale) if sale.isdigit() else 0
        key = (r[_KP.KN_OFFICE] or "").strip().lower()
        if key:
            out[key] = max(out.get(key, 0), n)
    return out


def empty_read_is_a_quiet_day(fault: Dict, sales: Optional[Dict[str, int]]) -> bool:
    """An empty credit-check list with no sale at the door is a slow day.

    2026-10-22/23: 17-18 offices a day landed in the hiccups thread as
    "a hiccup reading SaraPlus", and the grid they sent showed every past day
    and nothing for today -- they simply had not run a credit check yet. The
    "selling" in the laptop's check is the clock, not a sale (Eve: alarm only
    when the office SOLD today and the list still comes back empty).

    Held unposted, like waits_for_a_repeat: still on the Faults tab, and the
    first tick after a sale shows up posts it. Unreadable knocks = post, so
    a broken tab never silences a real empty read.

    ONLY THE SALES GRID EMPTY, credit checks in: held until the office's
    evening (SALES_ONLY_EMPTY_FROM_HOUR, its own clock at the latest empty
    read). 11/17-11/18: 26-36 offices a day posted "a hiccup reading
    SaraPlus" between 12:40 and 17:10 -- 58 of 72 were this shape: checks
    run, a sale logged at the door, and no SaraPlus order yet. The next
    hourly read found the orders (Haytham 9, Raf 8, Oren 7 the same
    afternoon), so the fault stopped repeating and its Local Time froze
    before the evening -- never posted. A grid STILL empty in the evening
    after a door sale is what this alarm exists for (Omar 2026-10-28: two
    sales posted in his room by 2pm, 0 reps on the relay), and still posts.
    """
    if str(fault.get("stage") or "") != "sweep-empty" or sales is None:
        return False
    office = str(fault.get("office") or "").strip().lower()
    # khalil / khalil-nds: the knocks key and the SaraPlus key can differ.
    # ITS OWN ROW WINS. ryan and ryan-att are two businesses: ryan's door sale
    # posted ryan-att's empty list on 12/31, a day ryan-att sold nothing.
    sold = ([sales[office]] if office in sales else
            [n for k, n in sales.items()
             if k.startswith(office) or office.startswith(k)])
    if not any(sold):
        return True
    if _sales_grid_only(fault):
        hour = _local_hour(fault.get("local"))
        return hour is not None and hour < SALES_ONLY_EMPTY_FROM_HOUR
    return False


# Office-local hour from which an empty SALES grid (credit checks fine, a door
# sale logged) is reported. Before it, the order usually just isn't in yet.
# 17 until 2027-01-01: Omar twice and Miguel once posted off a single read
# between 17:05 and 17:35, and the next hourly read had their orders. A list
# that is still empty at 18:00 posts.
SALES_ONLY_EMPTY_FROM_HOUR = 18

# DOOR SALES, AND SARAPLUS HAS SHOWN NOTHING FOR DAYS: not a hiccup, and it
# will not fix itself. Sahil posted "a hiccup reading SaraPlus" every selling
# day 12/21-12/31 with 8-41 door sales a day and a SaraPlus login that shows
# none of them; Aya the same from 12/29, when her reps' sales stopped being
# AT&T. After this many selling days in a row it is said ONCE, as what it is,
# and again only if it is still true a week later.
MISSING_SALES_DAYS = 3
MISSING_SALES_LOOKBACK = 21
MISSING_SALES_REPEAT_DAYS = 7
# NEVER SAID for these offices. Sahil (Megan, 2027-01-02): he does not answer,
# so "mark sahil as done and not flag him again". Only the post is off: his
# SaraPlus is still read, so his alerts come back by themselves if it ever
# shows the office's sales.
MISSING_SALES_QUIET = frozenset({"sahil"})


def missing_sales_days(office: str, day: dt.date, knock_rows,
                       relay_rows) -> List[tuple]:
    """[(day, door sales)] for the latest selling days SaraPlus showed none of.

    Walks back from YESTERDAY (today is not over) and stops at the first
    selling day SaraPlus had any check or sale for. [] = no such run, or
    SaraPlus was not being read: a day with no relay row at all is a sign-in
    or a dead laptop, which has its own alert, so it ends the run too.
    """
    seen: Dict[str, bool] = {}
    for r in (relay_rows or [])[1:]:
        if len(r) <= COL_RECORDS or (r[COL_OFFICE] or "").strip().lower() != office:
            continue
        got = False
        for col in (COL_RECORDS, COL_SALES):
            try:
                got = got or bool(json.loads((r[col] if len(r) > col else "") or "{}"))
            except ValueError:
                got = True      # unreadable is not proof of nothing
        k = _day_key(r[COL_DAY])
        seen[k] = seen.get(k, False) or got
    out = []
    for back in range(1, MISSING_SALES_LOOKBACK + 1):
        d = day - dt.timedelta(days=back)
        sold = (knock_sales_today(d, rows=knock_rows) or {}).get(office, 0)
        if not sold:
            continue
        if seen.get(d.isoformat(), True):
            break
        out.append((d, sold))
    return out


def missing_sales_text(label: str, days: List[tuple]) -> str:
    """The one post for it: what is wrong, and who can fix it."""
    first, last = days[-1][0], days[0][0]
    return "\n".join([
        ":large_yellow_circle: *%s — SaraPlus isn't showing this office's "
        "sales.*" % label,
        "> Their reps logged %d sales at the door on %d selling days "
        "(%d/%d to %d/%d), and the SaraPlus login Lucy uses showed none."
        % (sum(n for _, n in days), len(days), first.month, first.day,
           last.month, last.day),
        "Lucy is signing in fine, so this won't fix itself. Either the login "
        "only sees one person's orders (the owner re-enters the login that "
        "sees the whole office), or they no longer sell through SaraPlus "
        "(tell Claude to stop reading it).",
        "_Credit-check and sale alerts are blank for them until then. Said "
        "again in a week if it's still true._"])


def _missing_sales_key(office: str) -> str:
    # Two parts, so close_recovered_faults never mistakes it for a day's post.
    return "_missing-sales|%s" % office


def _say_missing_sales(day: dt.date, f: Dict, label: str, threads: Dict,
                       book, *, log=print) -> bool:
    """True when this empty read was handled here: said now, or already said
    this week. False = an ordinary one, the caller posts it as before."""
    if f["office"] in MISSING_SALES_QUIET:
        log("HOLDING %s sweep-empty -- this office is not flagged for it"
            % f["office"])
        return True
    try:
        days = missing_sales_days(
            f["office"], day, book.worksheet(KNOCKS_TAB).get_all_values(),
            book.worksheet(RELAY_TAB).get_all_values())
    except Exception as e:  # noqa: BLE001 — cannot tell = post it as before
        log("could not check %s's past days: %s" % (f["office"], type(e).__name__))
        return False
    if len(days) < MISSING_SALES_DAYS:
        return False
    key = _missing_sales_key(f["office"])
    try:
        told = dt.date.fromisoformat(str(threads.get(key) or ""))
    except ValueError:
        told = None
    if told and (day - told).days < MISSING_SALES_REPEAT_DAYS:
        log("HOLDING %s sweep-empty -- said on %s that SaraPlus isn't showing "
            "their sales" % (f["office"], told.isoformat()))
        return True
    if not _slack(O.OPS_CHANNEL, missing_sales_text(label, days)):
        raise RuntimeError("the missing-sales post did not go out")
    threads[key] = day.isoformat()
    return True


def _sales_grid_only(fault: Dict) -> bool:
    """The empty read was the SALES grid alone: the credit checks came back.

    sara_read puts "SALES grid (AT&T) parsed to 0 reps" first, and adds the
    "credit-check read for <day> parsed to 0 reps" section only when the
    credit-check grid was empty too."""
    d = str(fault.get("detail") or "")
    return (d.startswith("SALES grid (AT&T) parsed to 0 reps")
            and "credit-check read for" not in d)


def _local_hour(raw) -> Optional[int]:
    """Hour (0-23) of a Local Time cell, or None when it can't be read.

    The laptop sends isoformat ("2026-11-18T14:53:02"); Sheets may show it as
    "11/18/2026 14:53:02" or with AM/PM. None = don't hold on the clock."""
    m = None
    for m in re.finditer(r"(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp][Mm])?", str(raw or "")):
        pass
    if not m:
        return None
    h = int(m.group(1))
    ap = (m.group(3) or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    return h if 0 <= h <= 23 else None


# --- the tick after a fault clears -----------------------------------------
# A fault post used to stay red forever: the office's laptop read fine on its
# next tick and nobody said so, so Megan marked them by hand (Colten,
# 2026-09-24: two LOGIN-link timeouts at 9:10, clean reads from 9:29, a ✅ and a
# thread reply typed by a person). These posts carry no incident key, so
# incident_thread cannot close them either. This does it the way the rest of
# the channel works: the code puts the ✅ on when the report runs clean.
RECOVERY_GRACE_MIN = 5
# resume_push.STATS_STAGE, spelled out: importing resume_push here would pull
# the whole push (browser code) into every post run.
PUSH_STATS_STAGE = "probe-push-stats"

# Which relay proves a stage is reading again.
_RECOVERY_PROOF = {"sweep": "relay", "box": "relay", "knocks": "knocks",
                   # "the sales half of the SaraPlus read failed": answered the
                   # same way a sweep fault is, by the office's records arriving
                   # again. Had no proof, so the line could never get its ✅
                   # (Emiliano 2026-12-17: 2:09 fault, line open all day).
                   "sales": "relay",
                   "signin-saraplus": "relay", "signin-servicecloud": "relay",
                   "signin-ownerville": "knocks", "signin-optix": "knocks",
                   "login": "relay",
                   # A setup fault ("SaraPlus did not verify during setup")
                   # is answered by the same thing a sweep fault is: the
                   # office's records arriving. Drew Tepper 2026-09-28: the
                   # install verify failed at 14:47 and his 14:59 sweep read
                   # SaraPlus fine, and the thread sat open with nothing to
                   # close it.
                   "install": "relay",
                   # run.main's catch-all: the run reaching the relay again
                   # is the proof it no longer dies.
                   "crash": "relay",
                   # Resume pushing files no relay rows, so this had no proof
                   # at all and its hiccup line could never get a ✅ (Steve
                   # 2026-12-10: one TargetClosedError at 9:46, the next runs
                   # fine, the line open all day). Every push run that reached
                   # the queue files a quiet "probe-push-stats" row; one whose
                   # newest run says result "ok" is the proof. See _push_ok_at.
                   "resume_push": "push",
                   # watchdog.arm_hard_ceiling: a whole office run still going
                   # after 20 minutes was ended. Any later records -- credit
                   # checks OR knocks, whichever that office files -- prove the
                   # runs get through again. Had no proof, so it held an
                   # office's whole line open all day (Ryan 2026-12-10: a 3:09
                   # stop kept his tick off while knocks arrived from 10:36).
                   "run-timeout": "any",
                   # keepalive says an office's regular check is not running.
                   # Records arriving afterwards prove it is. Had no proof, so
                   # eight offices' lines sat open 12/22-12/28 while their
                   # numbers came in.
                   "keepalive": "any",
                   # The PNL lines (pnl_sheet --allow, pnl.run_week). A "not
                   # given" Allow is answered by a SAVED one or a written week;
                   # a week that did not write only by one that did. Had no
                   # proof, so Jairo's line could never get a ✅ (2026-12-10:
                   # Allow not given 14:07, SAVED 15:05, line still open).
                   # See pnl_good / _pnl_ok_at.
                   "pnl-google": "pnl_allow",
                   "pnl-week": "pnl_week"}


def _push_ok_at(frows, day: dt.date) -> Dict[str, dt.datetime]:
    """{office key: Last At of today's newest CLEAN push run}.

    The stats row upserts per (office, day, stage, summary): Count = runs
    today, Last At = the last run, Detail = that run's numbers. So Last At only
    counts when the Detail's result is "ok" -- a run that reached the queue and
    then crashed files the same row with result "crash"."""
    from automations.icd_alerts import knocks_post as _KP
    best: Dict[str, dt.datetime] = {}
    for r in frows[1:]:
        if (len(r) <= F_LAST or (r[F_STAGE] or "").strip() != PUSH_STATS_STAGE
                or _day_key(r[F_DAY]) != day.isoformat()):
            continue
        try:
            if json.loads(r[F_DETAIL] or "{}").get("result") != "ok":
                continue
        except (ValueError, AttributeError):
            continue
        key = (r[F_OFFICE] or "").strip().lower()
        when = _KP._received_at(r[F_LAST])
        if key and when and (key not in best or when > best[key]):
            best[key] = when
    return best


def pnl_good(stage, summary) -> bool:
    """Is this PNL row the thing WORKING? pnl_sheet --allow and pnl.run_week file
    their result through the fault pipe whether it worked or not -- it is the
    only road home -- so "PNL Google Allow: SAVED" and "...; written <link>"
    arrived as hiccups (Jairo 2026-12-10, 15:07: the Allow he had just given
    was posted as "a hiccup pnl-google"). A good row is news, not a fault:
    never posted, never holds a line open, and it is the proof that closes one.
    """
    s = str(stage or "").strip()
    text = str(summary or "")
    if s == "pnl-google":
        return text.rstrip().endswith("SAVED")
    if s == "pnl-week":
        return "; written " in text and "PNL not written" not in text
    return False


def _pnl_ok_at(frows, day: dt.date):
    """({office: when the Allow was last SAVED or a week written},
    {office: when a week was last written}) for `day`. A written week counts
    for the Allow too: it could not have written without one."""
    from automations.icd_alerts import knocks_post as _KP
    allow: Dict[str, dt.datetime] = {}
    week: Dict[str, dt.datetime] = {}
    for r in frows[1:]:
        if len(r) <= F_LAST or _day_key(r[F_DAY]) != day.isoformat():
            continue
        stage = (r[F_STAGE] or "").strip()
        if not pnl_good(stage, r[F_SUMMARY]):
            continue
        key = (r[F_OFFICE] or "").strip().lower()
        when = _KP._received_at(r[F_LAST])
        if not (key and when):
            continue
        for best in ((allow, week) if stage == "pnl-week" else (allow,)):
            if key not in best or when > best[key]:
                best[key] = when
    return allow, week


def recovered_stages(faults: List[Dict], proof_at: Dict[str, Optional[dt.datetime]],
                     now: Optional[dt.datetime] = None) -> Dict[str, bool]:
    """{stage: recovered?} for one office's POSTED faults of a day.

    A stage has recovered when the relay that stage feeds took a row in AFTER
    the fault's last occurrence, and the fault has not recurred for
    RECOVERY_GRACE_MIN. Pure: `proof_at` is {"relay": when, "knocks": when}.
    """
    from automations.icd_alerts import knocks_post as _KP
    now = now or dt.datetime.now()
    out = {}
    for f in faults:
        stage = str(f.get("stage") or "")
        base = stage.split("-", 1)[0] if not stage.startswith("signin-") else stage
        proof = _RECOVERY_PROOF.get(base) or _RECOVERY_PROOF.get(stage)
        last = _KP._received_at(str(f.get("last") or ""))
        when = proof_at.get(proof) if proof else None
        ok = bool(proof and last and when and when > last
                  and (now - last) >= dt.timedelta(minutes=RECOVERY_GRACE_MIN))
        out[stage] = out.get(stage, True) and ok
    return out


def _in_a_thread(stage) -> bool:
    """Is this fault row one a channel thread is about?

    PROBES AND APEX-SETUP LINES NEVER REACH THE CHANNEL, but notify_faults
    stamps their 'Last Posted At' too ("filed, not posted"). Counted here,
    they had no proof that could ever answer them, so one push-health or
    sara-trust probe kept the office's line open for good: on 12/4, 12
    offices' hiccup lines sat with no ✅ while the 5 with no probe that day
    got one -- and every one of the 12 had read fine again (Megan 2026-12-05).
    """
    s = str(stage or "").strip()
    return not s.startswith("probe-") and s != "apex-setup"


# The day's lines are also checked the next morning: an evening hiccup is
# often answered only by the 1-4 AM re-read, which lands after midnight, when
# the loop has moved on to the new day (12/4's OwnerVille wave, 19:30-20:41).
YESTERDAY_UNTIL_HOUR = 12
YESTERDAY_EVERY_MIN = 10


def recheck_yesterday(now: dt.datetime) -> bool:
    """Is this tick one that also looks at yesterday's lines? Mornings only,
    and every few minutes, not every tick: a line that never recovers costs a
    Sheets read each time it is looked at."""
    return now.hour < YESTERDAY_UNTIL_HOUR and now.minute % YESTERDAY_EVERY_MIN == 0


def close_recovered_faults(day: Optional[dt.date] = None, *, send: bool = False,
                           book=None, log=print, now: Optional[dt.datetime] = None) -> List[str]:
    """✅ every fault thread whose office has read clean since. Once per thread."""
    from automations.recruiting_report.fill import open_by_key
    from automations.icd_alerts import knocks_post as _KP
    day = day or dt.date.today()
    now = now or dt.datetime.now()
    threads = _fault_threads()
    # Two kinds of thread: an office's own post ("<day>|<office>"), and its
    # line inside the shared "fixes itself" thread ("<day>|<office>|calm").
    calm_parent = threads.get(_calm_parent_key(day))
    todo = {k: ts for k, ts in threads.items()
            if k.startswith(day.isoformat() + "|")
            and (k.count("|") == 1
                 or (k.count("|") == 2 and k.endswith("|calm")))
            and not threads.get(k + "|recovered")}
    if not todo:
        return []
    book = book or open_by_key(RELAY_SPREADSHEET_ID)
    try:
        frows = book.worksheet(FAULTS_TAB).get_all_values()
        rrows = book.worksheet(RELAY_TAB).get_all_values()
        krows = book.worksheet(KNOCKS_TAB).get_all_values()
    except Exception as e:  # noqa: BLE001
        log("could not read the relay tabs: %s" % type(e).__name__)
        return []

    def _latest(rows, col):
        best = {}
        for row in rows[1:]:
            if len(row) <= col or _day_key(row[1] if len(row) > 1 else "") != day.isoformat():
                continue
            key = (row[0] or "").strip().lower()
            when = _KP._received_at(row[col])
            if key and when and (key not in best or when > best[key]):
                best[key] = when
        return best
    relay_at = _latest(rrows, COL_RECEIVED)
    knocks_at = _latest(krows, _KP.KN_RECEIVED)
    push_at = _push_ok_at(frows, day)
    pnl_allow_at, pnl_week_at = _pnl_ok_at(frows, day)

    closed = []
    for key, parent in sorted(todo.items()):
        office_key = key.split("|")[1]
        is_calm = key.endswith("|calm")
        if is_calm and not calm_parent:
            continue
        faults = [{"stage": (r[F_STAGE] or "").strip(), "last": r[F_LAST] if len(r) > F_LAST else ""}
                  for r in frows[1:]
                  if len(r) > F_POSTED and (r[F_OFFICE] or "").strip().lower() == office_key
                  and _day_key(r[F_DAY]) == day.isoformat() and (r[F_POSTED] or "").strip()
                  and _in_a_thread(r[F_STAGE])
                  and not pnl_good(r[F_STAGE], r[F_SUMMARY] if len(r) > F_SUMMARY else "")]
        if not faults:
            continue
        # An office whose ECO keys differ from its relay key (khalil / khalil-nds)
        # still proves itself on either.
        proof = {"relay": max([w for k, w in relay_at.items() if k.startswith(office_key) or office_key.startswith(k)] or [None], key=lambda x: x or dt.datetime.min),
                 "knocks": max([w for k, w in knocks_at.items() if k.startswith(office_key) or office_key.startswith(k)] or [None], key=lambda x: x or dt.datetime.min),
                 "push": max([w for k, w in push_at.items() if k.startswith(office_key) or office_key.startswith(k)] or [None], key=lambda x: x or dt.datetime.min),
                 "pnl_allow": max([w for k, w in pnl_allow_at.items() if k.startswith(office_key) or office_key.startswith(k)] or [None], key=lambda x: x or dt.datetime.min),
                 "pnl_week": max([w for k, w in pnl_week_at.items() if k.startswith(office_key) or office_key.startswith(k)] or [None], key=lambda x: x or dt.datetime.min)}
        proof["any"] = max([w for w in (proof["relay"], proof["knocks"]) if w] or [None],
                           key=lambda x: x or dt.datetime.min)
        verdict = recovered_stages(faults, proof, now=now)
        if not verdict or not all(verdict.values()):
            continue
        since = min(w for w in proof.values() if w)
        office = O.get(office_key)
        label = office.label if office else office_key
        log("RECOVERED: %-10s %s -- reading fine since %s"
            % (office_key, ", ".join(verdict), since.strftime("%H:%M")))
        if not send:
            continue
        try:
            from automations.shared import slack_metrics_post as smp
            smp._client().reactions_add(channel=O.OPS_CHANNEL, timestamp=parent,
                                        name="white_check_mark")
        except Exception as e:  # noqa: BLE001 -- a duplicate reaction is fine
            log("could not ✅ %s: %s" % (office_key, type(e).__name__))
        clock = since.strftime("%I:%M %p").lstrip("0")   # no %-I: Windows
        try:
            if is_calm:
                # In the shared thread `parent` is the office's own line; the
                # reply goes in the thread, kept to one line like the rest.
                _slack(O.OPS_CHANNEL,
                       ":white_check_mark: *%s* is back — fine since %s."
                       % (label, clock), thread_ts=calm_parent)
            else:
                _slack(O.OPS_CHANNEL,
                       ":white_check_mark: *%s* is reading fine again — clean since %s "
                       "(their time). Nothing was changed on our side."
                       % (label, clock), thread_ts=parent)
        except Exception as e:  # noqa: BLE001
            log("could not reply in %s's thread: %s" % (office_key, type(e).__name__))
            continue
        threads[key + "|recovered"] = now.isoformat(timespec="seconds")
        closed.append(office_key)
    # EVERY OFFICE IN THE SHARED THREAD IS BACK: the parent gets its ✅ too.
    # _post_calm takes it off again if a new hiccup joins later.
    pkey = _calm_parent_key(day)
    calm_done = False
    calm_keys = [k for k in threads if k.startswith(day.isoformat() + "|")
                 and k.count("|") == 2 and k.endswith("|calm")]
    if (send and calm_parent and calm_keys and not threads.get(pkey + "|done")
            and all(threads.get(k + "|recovered") for k in calm_keys)):
        try:
            from automations.shared import slack_metrics_post as smp
            smp._client().reactions_add(channel=O.OPS_CHANNEL,
                                        timestamp=calm_parent,
                                        name="white_check_mark")
            threads[pkey + "|done"] = now.isoformat(timespec="seconds")
            calm_done = True
        except Exception as e:  # noqa: BLE001
            log("could not ✅ the shared thread: %s" % type(e).__name__)
    if closed or calm_done:
        FAULT_THREADS_PATH.parent.mkdir(parents=True, exist_ok=True)
        FAULT_THREADS_PATH.write_text(json.dumps(threads, indent=2, sort_keys=True))
    return closed


SIGNIN_FIXED_PATH = (Path.home() / ".config" / "recruiting-report"
                     / "icd_signin_fixed.json")

# Which relay proves each sign-in is working again (see _RECOVERY_PROOF).
_SIGNIN_PROOF = {"saraplus": "relay", "saraplus_password": "relay",
                 "saraplus_new_password": "relay", "saraplus_stuck": "relay",
                 "servicecloud": "relay", "ownerville": "knocks",
                 "ownerville_locked": "knocks", "optix": "knocks",
                 "ownerville_stopped": "knocks",
                 # Resume pushing files no relay rows, so the office computer
                 # files a quiet probe when a run gets past Indeed again after
                 # the alert (resume_push._note_wall). Filed, never posted.
                 "indeed": "probe-indeed-clear"}


def confirm_signins_fixed(day: Optional[dt.date] = None, *, send: bool = False,
                          book=None, log=print,
                          now: Optional[dt.datetime] = None) -> List[str]:
    """"Good to go" in the same group DM that asked them to sign back in.

    Megan 2026-10-20: "when they correct the issue Lucy should send a DM
    saying 'Good to go' ... Right now they don't know if they got it
    corrected or not". The ask went out (ask_office_to_sign_in) and then
    nothing -- the owner signed in and had no way to tell it had worked.

    PROVED, NOT ASSUMED: the system's own relay must take a row in AFTER the
    last time the sign-in failed, with RECOVERY_GRACE_MIN of quiet since --
    the same rule that ✅s a fault thread. Once per ask per day.
    """
    from automations.recruiting_report.fill import open_by_key
    from automations.icd_alerts import knocks_post as _KP
    day = day or dt.date.today()
    now = now or dt.datetime.now()
    prefix = "%s|signin|" % day.isoformat()
    try:
        asked = json.loads(SIGNIN_WARNED_PATH.read_text())
    except (OSError, ValueError):
        asked = {}
    try:
        fixed = json.loads(SIGNIN_FIXED_PATH.read_text())
    except (OSError, ValueError):
        fixed = {}
    todo = []
    for k in sorted(asked):
        if not k.startswith(prefix):
            continue
        office_key, _, system = k[len(prefix):].partition("|")
        if office_key and system in _SIGNIN_PROOF and not fixed.get(k):
            todo.append((k, office_key, system))
    if not todo:
        return []

    book = book or open_by_key(RELAY_SPREADSHEET_ID)
    try:
        frows = book.worksheet(FAULTS_TAB).get_all_values()
        rrows = book.worksheet(RELAY_TAB).get_all_values()
        krows = book.worksheet(KNOCKS_TAB).get_all_values()
    except Exception as e:  # noqa: BLE001
        log("could not read the relay tabs: %s" % type(e).__name__)
        return []

    def _latest(rows, col, office_key):
        best = None
        for row in rows[1:]:
            if len(row) <= col or _day_key(row[1] if len(row) > 1 else "") != day.isoformat():
                continue
            key = (row[0] or "").strip().lower()
            # An office whose keys differ (khalil / khalil-nds) proves itself on either.
            if not key or not (key.startswith(office_key) or office_key.startswith(key)):
                continue
            when = _KP._received_at(row[col])
            if when and (best is None or when > best):
                best = when
        return best

    done = []
    for k, office_key, system in todo:
        last = None
        for r in frows[1:]:
            if len(r) <= F_LAST or (r[F_OFFICE] or "").strip().lower() != office_key:
                continue
            if _day_key(r[F_DAY]) != day.isoformat():
                continue
            f = {"stage": r[F_STAGE], "summary": r[F_SUMMARY],
                 "detail": r[F_DETAIL] if len(r) > F_DETAIL else ""}
            if _signin_system(f) != system:
                continue
            when = _KP._received_at(r[F_LAST])
            if when and (last is None or when > last):
                last = when
        kind = _SIGNIN_PROOF[system]
        if kind.startswith("probe-"):
            proof = None
            for r in frows[1:]:
                if (len(r) <= F_LAST or r[F_STAGE] != kind
                        or (r[F_OFFICE] or "").strip().lower() != office_key
                        or _day_key(r[F_DAY]) != day.isoformat()):
                    continue
                when = _KP._received_at(r[F_LAST])
                if when and (proof is None or when > proof):
                    proof = when
        elif kind == "relay":
            proof = _latest(rrows, COL_RECEIVED, office_key)
        else:
            proof = _latest(krows, _KP.KN_RECEIVED, office_key)
        if not (last and proof and proof > last
                and (now - last) >= dt.timedelta(minutes=RECOVERY_GRACE_MIN)):
            continue
        spec = SYSTEMS.get(system) or {}
        office = O.get(office_key)
        label = getattr(office, "label", None) or office_key
        text = ((spec.get("good") or
                 ":white_check_mark: *Good to go — %s.* Lucy is signed back "
                 "into %s and your numbers are updating again (since %s). "
                 "Thanks for fixing it!")
                % (label, spec.get("name", system),
                   proof.strftime("%I:%M %p").lstrip("0")))   # no %-I: Windows
        log("SIGNED BACK IN: %-10s %s" % (office_key, system))
        if not send:
            continue
        dm_office_people(office_key, text, log=log)
        fixed[k] = now.isoformat(timespec="seconds")
        done.append(office_key)
        # THE NEXT WALL IS A NEW OUTAGE. Rashad 2026-10-29: asked at 10:01,
        # "Good to go" at 11:14, the code wall came back at 13:28 and nobody
        # was told again all day because the ask is once a day -- the last
        # thing he was sent said he was fine. Forgetting the ask once the fix
        # is confirmed lets a later wall the same day ask again.
        asked.pop(k, None)
    if done:
        fixed = {k: v for k, v in fixed.items() if k.startswith(day.isoformat())}
        SIGNIN_FIXED_PATH.parent.mkdir(parents=True, exist_ok=True)
        SIGNIN_FIXED_PATH.write_text(json.dumps(fixed, indent=2, sort_keys=True))
        try:
            SIGNIN_WARNED_PATH.write_text(json.dumps(asked, indent=2, sort_keys=True))
        except OSError:
            pass
    return done


def notify_faults(day: Optional[dt.date] = None, *, send: bool = False,
                  book=None, log=print) -> List[Dict]:
    """Put what broke on an ICD laptop in front of us, once per fault.

    Megan 2026-09-13: "build the installer failure reporting". The gap it
    closes: an office that breaks goes SILENT, and silence names neither the
    cause nor the step. Working Cyrus's outage out by elimination on 2026-09-12
    took a call; office #12 will not get a call.

    One thread per office per day, like the quiet nudge, for the same reason --
    a laptop with a broken sweep and a broken knocks read is two faults, and
    two top-level posts per office does not scale past a handful of them.
    """
    from automations.recruiting_report.fill import open_by_key

    day = day or dt.date.today()
    book = book or open_by_key(RELAY_SPREADSHEET_ID)
    faults = open_faults(day, book=book)
    if not faults:
        return []

    # ONCE A DAY IN THE LOG, not once a minute -- but only on the scheduled
    # run. A person running this by hand wants the whole picture, and a dry
    # run that printed nothing because the poller had already said it an hour
    # ago is a tool that lies about what is open.
    # ASKED ONCE PER FAULT, because _fault_said RECORDS as it answers: calling
    # it again for the HOLDING line below would suppress that line on the very
    # tick the fault first appeared.
    fresh = set()
    for f in faults:
        fkey = (f.get("office"), f.get("stage"), f.get("count"))
        if send and _fault_said(day, f):
            continue
        fresh.add(fkey)
        log("FAULT: %-10s %s -- %s" % (f["office"], f["stage"], f["summary"]))
        if send:
            log("       (still open; identical lines suppressed until it "
                "changes — see the 'ICD Faults' tab)")
    if not send:
        return faults

    threads = _fault_threads()
    key_for = lambda f: "%s|%s" % (day.isoformat(), f["office"])   # noqa: E731
    tab = book.worksheet(FAULTS_TAB)
    stamp = dt.datetime.now().isoformat(timespec="seconds")
    # Read once, and only when an empty credit-check read needs it.
    sales_today = _UNREAD
    apex_sent = None   # apex-setup DMs already sent today, read on first need
    knocks_at = []     # [newest good knocks read per office], on first need

    def _knocks_at():
        if not knocks_at:
            knocks_at.append(_knocks_read_at(day, book))
        return knocks_at[0]

    for f in faults:
        # A LOST SESSION IS NOT A LAPTOP FAULT. It is the one failure here
        # that needs a person to walk to a specific computer, and posting it
        # in the ops room puts it in front of everyone except them. The
        # laptop names the system in its stage -- "signin-servicecloud" --
        # and this sends the DM that asks the owner, Megan and Eve instead.
        #
        # ask_office_to_sign_in existed from 2026-09-15 and NOTHING CALLED
        # IT, which is the same way the laptop and silent-machine detectors
        # sat dead: written, tested, shipped, never reached. This is the call.
        # A PROBE IS NOT A FAULT. An agent answering a question we asked it
        # (box_read.probe_accounts_schema) files its answer through this pipe
        # because it is the only road home. Marked as handled, never posted:
        # the answer is read off the ICD Faults tab by whoever asked.
        # HOW AN APEX SETUP TRY ENDED (apex_2fa_setup.SETUP_STAGE): to Eve +
        # Megan only (Eve 2026-11-23). Not the owner, who was sitting there.
        if f["stage"] == "apex-setup":
            office = O.get(f["office"])
            label = office.label if office else f["office"]
            if day in APEX_SETUP_QUIET_DAYS:
                log("QUIET  %-10s apex-setup -- holiday, not sent: %s"
                    % (f["office"], f["summary"]))
                try:
                    tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
                except Exception as e:  # noqa: BLE001
                    log("could not mark the apex setup row: %s" % type(e).__name__)
                continue
            if apex_sent is None:
                apex_sent = apex_setup_dms_sent(tab.get_all_values(), day)
            if apex_setup_held(f, apex_sent):
                log("HELD   %-10s apex-setup -- nothing new, told today: %s"
                    % (f["office"], f["summary"]))
                try:
                    tab.update_cell(f["rownum"], F_POSTED + 1,
                                    "%s %s" % (stamp, APEX_SETUP_HELD))
                except Exception as e:  # noqa: BLE001
                    log("could not mark the apex setup row: %s" % type(e).__name__)
                continue
            try:
                _group_dm(list(O.APPROVERS), "%s -- %s" % (label, f["summary"]))
                apex_sent.setdefault(f["office"], set()).add(
                    apex_setup_ending(f["summary"]))
                tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
            except Exception as e:  # noqa: BLE001 -- one must not stop the rest
                log("could not DM the apex setup line: %s" % type(e).__name__)
            continue
        if pnl_good(f["stage"], f["summary"]):
            # THE PNL WORKING IS NEWS, NOT A HICCUP: filed, never posted.
            log("PNL OK %-10s %s -- filed, not posted" % (f["office"], f["stage"]))
            try:
                tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
            except Exception as e:  # noqa: BLE001
                log("could not mark the PNL row: %s" % type(e).__name__)
            continue
        if str(f["stage"] or "").startswith("probe-"):
            # A CODE REQUEST is closed by code_answer when it is answered or
            # runs out -- marking it here would hide it from the one step
            # that has to read it.
            if f["stage"] in ("probe-code-request", "probe-code-forward"):
                continue
            log("PROBE  %-10s %s -- filed, not posted" % (f["office"], f["stage"]))
            try:
                tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
            except Exception as e:  # noqa: BLE001
                log("could not mark the probe row: %s" % type(e).__name__)
            continue
        if picture_instead(f["office"], f["stage"]):
            log("PICTURE %-10s %s -- filed, not texted (Lucy 2's ad ranking picture tells him)"
                % (f["office"], f["stage"]))
            try:
                tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
            except Exception as e:  # noqa: BLE001
                log("could not mark the billing row: %s" % type(e).__name__)
            continue

        office = O.get(f["office"])
        label = office.label if office else f["office"]
        system = _signin_system(f)
        # ONE STUCK LOGIN CAN CLEAR ITSELF (Kash, Jairo 2026-12-21), so this
        # waits for a second. Counted in ROWS: each failure files its own.
        if system == "saraplus_stuck" and sum(
                1 for g in faults if g["office"] == f["office"]
                and _signin_system(g) == system) < 2:
            continue
        # ONLY THE OFFICE CAN FIX IT -> THEIR GROUP DM, NEVER THE CHANNEL
        # (Megan 2026-10-28: "this alert should be going to the ICD dm with
        # Eve and I not in the alerts channel since we can't do anything
        # about it"). Covers the "signin-" stages (DM-only since 2026-09-15),
        # the refused password / locked page -- which Eve had sent to both
        # on 2026-10-13 -- and anything else what_to_do hands to the office.
        dm_only = (str(f["stage"] or "").startswith("signin-")
                   or bool(system) or office_must_act(f["summary"]))
        if dm_only and not system:
            # No sign-in remedy to quote: send the fault itself to the DM.
            dm_office_people(f["office"], "\n".join(
                [fault_headline(label, f["stage"]), "> %s" % f["summary"],
                 "Only the office can fix this, on their office computer."]),
                log=log, owner_only=owner_only_stage(f["office"], f["stage"]))
            try:
                tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
            except Exception as e:  # noqa: BLE001
                log("DM'd the fault but could not mark it: %s"
                    % type(e).__name__)
            continue
        if system:
            try:
                ask_office_to_sign_in(f["office"], f.get("first") or "",
                                      system=system, send=True, book=book,
                                      log=log)
                if dm_only:
                    tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
            except Exception as e:  # noqa: BLE001 — one must not stop the rest
                log("could not ask %s to sign in: %s: %s"
                    % (f["office"], type(e).__name__, str(e)[:100]))
            if dm_only:
                continue

        if ov_signin_fault(f):
            okey = "%s|%s|ov-out" % (day.isoformat(), f["office"])
            since = ov_out_since(f["office"], faults, _knocks_at,
                                 dt.datetime.now())
            # One line per outage: the retries after it add nothing.
            if since is None or (threads.get(okey) or "") >= since.isoformat():
                if (f.get("office"), f.get("stage"), f.get("count")) in fresh:
                    log("HOLDING %s OwnerVille sign-in -- posting only past "
                        "%d minutes without a read" % (f["office"], OV_OUT_MIN))
                continue
            threads[okey] = dt.datetime.now().isoformat(timespec="seconds")
        elif waits_for_a_repeat(f):
            # Left UNPOSTED on purpose, so the next tick that hits it again
            # picks it up with a count of two. Said ONCE, for the same reason
            # the FAULT line above is: a held fault never closes, so this
            # printed on every tick for the rest of the day.
            if (f.get("office"), f.get("stage"), f.get("count")) in fresh:
                log("HOLDING %s %s -- once so far, posting only if it repeats"
                    % (f["office"], f["stage"]))
            continue

        if f["stage"] == "sweep-empty":
            if sales_today is _UNREAD:
                sales_today = knock_sales_today(day, book=book)
            if empty_read_is_a_quiet_day(f, sales_today):
                if (f.get("office"), f.get("stage"), f.get("count")) in fresh:
                    log("HOLDING %s sweep-empty -- no sale at the door today, "
                        "an empty list is a slow day" % f["office"])
                continue
            try:
                handled = _say_missing_sales(day, f, label, threads, book, log=log)
            except Exception as e:  # noqa: BLE001 — one fault must not stop the rest
                log("could not post missing sales for %s: %s: %s"
                    % (f["office"], type(e).__name__, str(e)[:100]))
                continue
            if handled:
                try:
                    tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
                except Exception as e:  # noqa: BLE001
                    log("could not mark the empty read: %s" % type(e).__name__)
                continue

        if fixes_itself(label, f["summary"]):
            try:
                _post_calm(day, label, f, threads, log=log)
            except Exception as e:  # noqa: BLE001 — one fault must not stop the rest
                log("could not post fault for %s: %s: %s"
                    % (f["office"], type(e).__name__, str(e)[:100]))
                continue
            try:
                tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
            except Exception as e:  # noqa: BLE001
                log("posted the fault but could not mark it: %s" % type(e).__name__)
            continue

        where = stage_words(f["stage"])
        parent = threads.get(key_for(f))
        head = (fault_headline(label, f["stage"]) if not parent else
                "*Also %s:*" % where)
        body = [what_to_do(label, f["summary"]), head,
                "> %s" % f["summary"]]
        if f["count"] and f["count"] not in ("1", ""):
            body.append("_Happened %s times, first at %s._"
                        % (f["count"], f["first"] or "?"))
        if f["platform"]:
            body.append("_%s_" % f["platform"])
        if not parent:
            body.append("_The office was not asked to send anything — their "
                        "laptop reported this by itself._")
        text = "\n".join(body)
        try:
            ts = _slack(O.OPS_CHANNEL, text, thread_ts=parent)
            if not parent and ts:
                threads[key_for(f)] = ts
                parent = ts
            if _real_traceback(f["detail"]):
                # THE TRACEBACK GOES IN THE THREAD, never the channel. It is
                # for whoever picks the ticket up, and it is the wrong size
                # for a room people are scanning.
                _slack(O.OPS_CHANNEL, "```%s```" % f["detail"][:2800],
                       thread_ts=parent or ts)
        except Exception as e:  # noqa: BLE001 — one fault must not stop the rest
            log("could not post fault for %s: %s: %s"
                % (f["office"], type(e).__name__, str(e)[:100]))
            continue
        try:
            tab.update_cell(f["rownum"], F_POSTED + 1, stamp)
        except Exception as e:  # noqa: BLE001
            # If this fails we would re-announce next tick. Say so rather than
            # letting it look like a duplicate bug later.
            log("posted the fault but could not mark it: %s" % type(e).__name__)

    FAULT_THREADS_PATH.parent.mkdir(parents=True, exist_ok=True)
    FAULT_THREADS_PATH.write_text(json.dumps(threads, indent=2, sort_keys=True))
    return faults


def _post_calm(day: dt.date, label: str, f: Dict, threads: Dict, *,
               log=print) -> None:
    """Put a fault that fixes itself in the day's shared thread.

    The office's line ts is kept under "<day>|<office>|calm", which is what
    close_recovered_faults ✅s when the office reads clean again. No
    traceback here: it is on the 'ICD Faults' tab for whoever needs it.
    """
    pkey = _calm_parent_key(day)
    parent = threads.get(pkey)
    if not parent:
        parent = _slack(O.OPS_CHANNEL, CALM_PARENT_TEXT)
        if not parent:
            raise RuntimeError("the shared thread did not post")
        threads[pkey] = parent
    elif threads.get(pkey + "|done"):
        # Every office in it had come back; a new one means it is open again.
        try:
            from automations.shared import slack_metrics_post as smp
            smp._client().reactions_remove(channel=O.OPS_CHANNEL,
                                           timestamp=parent,
                                           name="white_check_mark")
        except Exception as e:  # noqa: BLE001 — a missing reaction is fine
            log("could not clear the shared ✅: %s" % type(e).__name__)
        threads.pop(pkey + "|done", None)
    okey = "%s|%s|calm" % (day.isoformat(), f["office"])
    ts = _slack(O.OPS_CHANNEL, calm_line(label, f), thread_ts=parent)
    if ts:
        threads[okey] = ts   # the newest line is the one that gets the ✅
    # A new hiccup for an office that had come back reopens its line.
    threads.pop(okey + "|recovered", None)


SIGNUP_REPEAT_MIN = 60


def collapse_signups(fresh, seen: Dict, now: dt.datetime):
    """One announcement per person, not one per click.

    Jairo Ruiz, 2026-09-29: the form was submitted ~15 times in 20 minutes
    (jairo, jairo-nds, jairo2..jairo15 -- the form appends a number when the
    key exists) and the relay wrote a few of those rows twice. The ops room
    got eighteen "New sign-up -- Jairo Ruiz" posts. Two rules:
      * the same key + submitted_at twice in one tick is one sign-up;
      * a sign-up from a contact already announced in the last
        SIGNUP_REPEAT_MIN minutes is recorded, not announced.
    `seen` gains a `contact|<email>` stamp per announcement. Returns
    (announce, [(record, why), ...])."""
    def _contact(r):
        raw = (getattr(r, "contact", "") or "").strip().lower()
        return raw.split()[0] if raw else ""

    def _when(text):
        try:
            return dt.datetime.fromisoformat(str(text)[:19])
        except (TypeError, ValueError):
            return None

    announce, skipped, taken = [], [], set()
    for r in fresh:
        rk = "%s|%s" % (r.office_key, r.submitted_at)
        if rk in taken:
            skipped.append((r, "same sign-up twice in one tick"))
            continue
        taken.add(rk)
        c = _contact(r)
        if c:
            last = _when((seen or {}).get("contact|%s" % c))
            if last is not None and now - last < dt.timedelta(minutes=SIGNUP_REPEAT_MIN):
                skipped.append((r, "%s was announced %d min ago" % (c, int((now - last).total_seconds() // 60))))
                continue
            seen["contact|%s" % c] = now.isoformat(timespec="seconds")
        announce.append(r)
    return announce, skipped


SIGNUPS_SEEN_PATH = (Path.home() / ".config" / "recruiting-report"
                     / "icd_alerts_signups_seen.json")


def _campaign_has_alerts(office_key: str) -> bool:
    """Does this office's campaign produce credit checks or sales at all?

    SARAPLUS IS NO LONGER THE ONLY ANSWER. This was written when an office
    with no SaraPlus had no sales full stop, so asking Megan to approve their
    alerts channel was chasing an approval for something that could never
    post. Box sells through My Service Cloud (2026-09-15), so a Box office
    now has sales, has hype lines, and needs a room for them -- and this
    guard would have kept their request off the pending list forever, with
    the office having answered the question at install and simply never
    hearing back.

    Unknown counts as YES: an office we cannot place should still be chased
    rather than silently dropped off the list.
    """
    try:
        from automations.icd_signup import store as _st
        from automations.icd_signup.schema import uses_saraplus
        rec = _st.get((office_key or "").strip().lower())
        if not rec:
            return True
        campaign = str(rec.campaign or "").strip().lower()
        from automations.icd_alerts.config import SERVICECLOUD_CAMPAIGNS, OPTIX_CAMPAIGNS
        return (uses_saraplus(campaign) or campaign in SERVICECLOUD_CAMPAIGNS
                or campaign in OPTIX_CAMPAIGNS)
    except Exception:  # noqa: BLE001
        return True


def notify_new_signups(*, send: bool = False, book=None, log=print) -> List:
    """Announce offices that filled the sign-up form. FROM HERE, NOT THE FORM.

    The form posted its own ping and it never arrived. Megan's own sign-up
    landed perfectly on the tab -- row, key, setup link -- and nothing reached
    the corrections channel, so the only way to know an office had signed up
    was to go and look at a spreadsheet (2026-09-13).

    THE FORM IS THE WRONG PLACE TO POST FROM, and that is the real lesson. It
    runs on Streamlit Cloud with whatever token is in that app's secrets, in a
    Slack workspace it is otherwise a stranger to: a bot that is not in the
    channel, a scope nobody granted, a secret that expires -- three ways to be
    silent, none of them visible from here. This poster already runs every
    couple of minutes on a Lucy that holds Lucy Reporting's token and already
    posts to this exact channel. Announcing from the machine that is already
    talking removes the whole class of failure.

    Told ONCE per office, keyed on when they submitted, so a resubmission is a
    new thing worth saying and a rerun of this is not.
    """
    from automations.icd_signup import request_notify as RN
    from automations.icd_signup import store as SS

    try:
        pending = SS.pending(book)
    except Exception as e:  # noqa: BLE001 — no tab yet, or Sheets is down
        log("could not read sign-ups: %s" % type(e).__name__)
        return []
    if not pending:
        return []

    try:
        seen = json.loads(SIGNUPS_SEEN_PATH.read_text())
    except (OSError, ValueError):
        seen = {}

    fresh = [r for r in pending
             if seen.get("%s|%s" % (r.office_key, r.submitted_at)) is None]
    fresh, skipped = collapse_signups(fresh, seen, dt.datetime.now())
    for r, why in skipped:
        log("SIGN-UP: %-10s %s -- not announced (%s)" % (r.office_key, r.owner, why))
        seen["%s|%s" % (r.office_key, r.submitted_at)] = "skipped: " + why
    if not fresh:
        if skipped:
            SIGNUPS_SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
            SIGNUPS_SEEN_PATH.write_text(json.dumps(seen, indent=2, sort_keys=True))
        return []

    for r in fresh:
        log("SIGN-UP: %-10s %s" % (r.office_key, r.owner))
    if not send:
        return fresh

    stamp = dt.datetime.now().isoformat(timespec="seconds")
    for r in fresh:
        # Their link, rebuilt from the key we already gave them, so Megan can
        # re-send it without going to look the key up.
        link = ""
        try:
            keys = {row[0].strip().lower(): (row[1] or "").strip()
                    for row in (book or _book_for_keys()).worksheet(
                        "Relay Keys").get_all_values()[1:] if row and row[0]}
            if keys.get(r.office_key):
                link = SS.setup_link(keys[r.office_key])
        except Exception:  # noqa: BLE001 — the announcement matters more
            pass
        # THEIR SLACK EMAIL -> THEIR SLACK ID, here, on the machine that holds
        # Lucy's token (the form is a stranger to the workspace). None when
        # they gave no email (an older row): nothing was looked up, so
        # nothing is said about it.
        slack_id = None
        if r.slack_email:
            from automations.icd_signup import slack_lookup as SL
            slack_id = SL.id_for_email(r.slack_email, log=log)
            if slack_id:
                SS.set_slack_id(r.office_key, slack_id, book)
        head, detail = RN.lines(r, link, slack_id)
        try:
            ts = _slack(O.OPS_CHANNEL, head)
            _slack(O.OPS_CHANNEL, "\n".join(detail), thread_ts=ts)
        except Exception as e:  # noqa: BLE001 — one office must not stop the rest
            log("could not announce %s: %s: %s"
                % (r.office_key, type(e).__name__, str(e)[:120]))
            continue
        seen["%s|%s" % (r.office_key, r.submitted_at)] = stamp

    SIGNUPS_SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    SIGNUPS_SEEN_PATH.write_text(json.dumps(seen, indent=2, sort_keys=True))
    return fresh


def _book_for_keys():
    from automations.recruiting_report.fill import open_by_key
    return open_by_key(RELAY_SPREADSHEET_ID)


def run_requested_approvals(*, send: bool = False, book=None, log=print) -> List:
    """Do the approving a click asked for, and say what happened.

    THE CLICK CANNOT DO THIS ITSELF. Approving resolves Slack channels, checks
    Lucy is in each one and writes the sign-off; the form runs on Streamlit
    Cloud with a token that is a stranger to the workspace -- which is exactly
    how the sign-up ping failed. So the browser marks the row and this runs
    the real thing, on the machine that already holds the right token, with
    every check intact.

    REPORTS BACK EITHER WAY. A click that quietly did nothing is worse than a
    command that printed an error, because the person who clicked has already
    walked away believing the office is live.
    """
    from automations.icd_signup import approve as SA
    from automations.icd_signup import store as SS
    from automations.icd_signup.schema import STATUS_PENDING

    try:
        waiting = SS.approval_requested(book)
    except Exception as e:  # noqa: BLE001
        log("could not read approval requests: %s" % type(e).__name__)
        return []
    if not waiting:
        return []

    done = []
    for rec in waiting:
        log("APPROVE REQUESTED: %s (%s)" % (rec.office_key, rec.owner))
        if not send:
            done.append(rec)
            continue
        said = []
        try:
            # Put it back to pending FIRST. If this run dies halfway, the next
            # tick must not try again forever -- a person can click again,
            # and a loop that re-approves every two minutes cannot be seen.
            SS.set_status(rec.office_key, STATUS_PENDING,
                          note="approving…", book=book)
            rc = SA.approve(rec.office_key, log=said.append)
        except Exception as e:  # noqa: BLE001 — one office must not stop the rest
            rc, said = 1, said + ["%s: %s" % (type(e).__name__, str(e)[:200])]
        tail = "\n".join(str(x) for x in said[-12:]) or "(no output)"
        head = ("✅ *%s* is live — approved from the link."
                % (rec.owner or rec.office_key)
                if rc == 0 else
                ":x: *%s* could not be approved yet." % (rec.owner or rec.office_key))
        try:
            ts = _slack(O.OPS_CHANNEL, head)
            _slack(O.OPS_CHANNEL, "```%s```" % tail[:2800], thread_ts=ts)
        except Exception as e:  # noqa: BLE001
            log("approved %s but could not say so: %s"
                % (rec.office_key, type(e).__name__))
        done.append(rec)
    return done


def machines_for(row: List[str], col: Optional[int] = None) -> Dict:
    """{machine_id: {name, last}} off a relay OR knocks row. Never raises.

    The column differs between the two tabs, and both carry this now: an
    office with no SaraPlus never writes to the relay tab, so its machine was
    only ever described on the knocks hand-over.
    """
    col = COL_MACHINES if col is None else col
    try:
        out = json.loads(row[col] or "{}") if len(row) > col else {}
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def stale_machines(row: List[str], now: Optional[dt.datetime] = None,
                   minutes: int = STALE_MINUTES) -> List[Dict]:
    """The machines on this row that have stopped, when others have NOT.

    THE CASE THE OFFICE-LEVEL NUDGE CANNOT SEE. An office that installs on two
    computers keeps relaying while either one lives, so the office looks alive
    and nobody is told that half its redundancy is gone. That is precisely the
    situation somebody set up a second machine to avoid.

    Returns nothing when every machine is quiet -- that is the whole office
    being down, which warn_quiet already says, and saying it twice in two
    different shapes is how people stop reading both.
    """
    seen = machines_for(row)
    if len(seen) < 2:
        return []
    now = now or dt.datetime.now()
    out, alive = [], 0
    for mid, info in seen.items():
        when = _parse_when(str((info or {}).get("last") or "").replace("Z", "")[:19])
        if when is None:
            continue
        if (now - when) > dt.timedelta(minutes=minutes):
            out.append({"id": mid, "name": (info or {}).get("name") or mid,
                        "last": when})
        else:
            alive += 1
    return out if alive else []


MACHINES_WARNED_PATH = (Path.home() / ".config" / "recruiting-report"
                        / "icd_alerts_machines_warned.json")


def warn_stale_machines(day: Optional[dt.date] = None, *, send: bool = False,
                        now: Optional[dt.datetime] = None, book=None,
                        log=print) -> List[Dict]:
    """Say when ONE of an office's machines has stopped and another has not.

    The office-level nudge cannot see this: the office keeps relaying while
    either computer lives, so it looks alive. Somebody who set up a second
    machine as a backup has quietly lost the backup, and the first they would
    know is the day the remaining one goes down too.

    TOLD TO US, NOT TO THEM, and once per machine per day. Their numbers are
    still arriving -- nothing is broken from where they sit -- so this is a
    thing to mention, not a thing to chase somebody about.
    """
    from automations.recruiting_report.fill import open_by_key

    day = day or dt.date.today()
    now = now or dt.datetime.now()
    book = book or open_by_key(RELAY_SPREADSHEET_ID)
    try:
        rows = book.worksheet(RELAY_TAB).get_all_values()
    except Exception as e:  # noqa: BLE001
        log("could not read the relay tab: %s" % type(e).__name__)
        return []

    found = []
    for row in rows[1:]:
        if not row or not (row[COL_OFFICE] or "").strip():
            continue
        if _day_key(row[COL_DAY]) != day.isoformat():
            continue
        key = (row[COL_OFFICE] or "").strip().lower()
        for m in stale_machines(row, now):
            found.append(dict(m, office=key))
    if not found:
        return []

    try:
        warned = json.loads(MACHINES_WARNED_PATH.read_text())
    except (OSError, ValueError):
        warned = {}
    today = day.isoformat()
    fresh = [f for f in found
             if warned.get("%s|%s|%s" % (today, f["office"], f["id"])) is None]
    if not fresh:
        return []

    for f in fresh:
        log("MACHINE QUIET: %-10s %s (last %s)"
            % (f["office"], f["name"], f["last"].strftime("%H:%M")))
    if not send:
        return fresh

    stamp = now.isoformat(timespec="seconds")
    for f in fresh:
        office = O.get(f["office"])
        label = office.label if office else f["office"]
        text = (":desktop_computer: *%s* — one of their computers has stopped, "
                "the other is still going.\n"
                "> *%s* last checked in at %s.\n"
                "_Their numbers are still arriving, so nothing is missing "
                "right now — but the backup they set up is not there any "
                "more._" % (label, f["name"], f["last"].strftime("%H:%M")))
        try:
            _slack(O.OPS_CHANNEL, text)
        except Exception as e:  # noqa: BLE001
            log("could not post machine notice: %s" % type(e).__name__)
            continue
        warned["%s|%s|%s" % (today, f["office"], f["id"])] = stamp

    MACHINES_WARNED_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Yesterday's keys are noise; keep a few days so a restart does not
    # re-announce everything.
    for k in sorted(warned)[:-40]:
        warned.pop(k, None)
    MACHINES_WARNED_PATH.write_text(json.dumps(warned, indent=2, sort_keys=True))
    return fresh


# OFFICES ALLOWED TO STAY ON A LAPTOP, and who decided.
#
# Not a loophole -- the opposite. The point of finding laptops is to catch the
# NEXT one, and a detector that keeps reporting the laptop everybody already
# agreed to is one that gets ignored, taking the new laptop down with it. An
# office in here has been looked at and accepted, gaps and all.
LAPTOP_ACKNOWLEDGED = {
    "cyrus": "Megan, 2026-09-15 — the only office on a laptop; accepted "
             "knowing the lid closing takes his channel quiet.",
    "raf": "Megan, 2026-11-03 — Raf's own MacBook, allowed on purpose "
           "(dist/setup.py LAPTOP_OK lets the install through).",
}


def laptop_offices(day: Optional[dt.date] = None, book=None,
                   include_acknowledged: bool = False) -> List[Dict]:
    """Offices relaying from a machine with a battery.

    The installer turns laptops away now, but every office enrolled BEFORE
    that rule existed is still on whatever they had -- and a laptop is the
    single most likely reason a channel goes quiet. This makes them visible
    without asking anybody what is on their desk.

    AN EMPTY LIST IS NOT AN ALL-CLEAR. Only agent icd_alerts/3 and later say
    what machine they are; anything older sends no answer, and an office that
    never said is not counted here. The offices most likely to be on a laptop
    are the ones who enrolled earliest, which are exactly the ones whose agent
    is too old to admit it -- so read a zero as "nobody has told us", and use
    silent_machines() to see who still cannot answer the question.

    Offices in LAPTOP_ACKNOWLEDGED are left out unless asked for, so what
    comes back is the list worth acting on.
    """
    from automations.recruiting_report.fill import open_by_key

    day = day or dt.date.today()
    book = book or open_by_key(RELAY_SPREADSHEET_ID)
    rows = []
    for tab, col in ((RELAY_TAB, COL_MACHINES), (KNOCKS_TAB, KN_MACHINES)):
        # BOTH TABS. An office with no SaraPlus never writes to the relay tab
        # at all, so reading only that one answered "no laptops" while every
        # Box, Energy Wells and NDS office was simply unexamined.
        try:
            got = book.worksheet(tab).get_all_values()
        except Exception:  # noqa: BLE001
            continue
        for r in got[1:]:
            rows.append((r, col))
    out = []
    for row, mcol in rows:
        if not row or not (row[COL_OFFICE] or "").strip():
            continue
        for mid, info in (machines_for(row, mcol) or {}).items():
            if isinstance(info, dict) and info.get("desktop") is False:
                office = (row[COL_OFFICE] or "").strip().lower()
                if not include_acknowledged and office in LAPTOP_ACKNOWLEDGED:
                    continue
                out.append({"office": office,
                            "id": mid,
                            "name": (info or {}).get("name") or mid,
                            "day": _day_key(row[COL_DAY]),
                            "acknowledged": office in LAPTOP_ACKNOWLEDGED})
    return out


def restart_risks(day: Optional[dt.date] = None, book=None,
                  days: int = 3) -> List[Dict]:
    """Machines that will NOT recover by themselves, from what they last said.

    Three ways a desktop goes dark with nobody noticing until the quiet nudge:
      * "restart" -- after a restart (macOS update, power blip) it stops at
        the login screen, because neither the boot job nor auto-login is on.
      * "sleep"   -- it is allowed to go to sleep (or only kept awake while
        somebody is logged in).
      * "power"   -- after a power cut it stays OFF.

    Carlos's Mac went quiet at 11:01 on 2026-09-30 and stayed dark all day,
    and whether it would have come back from a restart was unknowable: the
    machine said so on every relay and nothing kept the answer. This reads
    the answer now that the relay keeps it.

    NEWEST ANSWER PER MACHINE, from the last `days` days -- an office that
    has since installed the boot job must drop off the list the next sweep,
    not sit on it because of last week's row. None (an agent too old to say)
    is never a risk; that is silent_machines()'s question, not this one.
    """
    from automations.recruiting_report.fill import open_by_key

    day = day or dt.date.today()
    book = book or open_by_key(RELAY_SPREADSHEET_ID)
    oldest = (day - dt.timedelta(days=days)).isoformat()
    active = {o.key for o in O.active()}
    latest: Dict[tuple, tuple] = {}
    for tab, col in ((RELAY_TAB, COL_MACHINES), (KNOCKS_TAB, KN_MACHINES)):
        try:
            got = book.worksheet(tab).get_all_values()
        except Exception:  # noqa: BLE001
            continue
        for row in got[1:]:
            if not row or not (row[COL_OFFICE] or "").strip():
                continue
            office = (row[COL_OFFICE] or "").strip().lower()
            d = _day_key(row[COL_DAY])
            if office not in active or not (oldest <= d <= day.isoformat()):
                continue
            for mid, info in machines_for(row, col).items():
                if not isinstance(info, dict):
                    continue
                k = (office, mid)
                prev = latest.get(k)
                # Same day: merge the two tabs' answers -- the knocks tab may
                # carry starts_itself while the relay tab carries only name.
                if prev and prev[0] == d:
                    merged = dict(prev[1])
                    merged.update({x: y for x, y in info.items()
                                   if y is not None})
                    latest[k] = (d, merged)
                elif not prev or d > prev[0]:
                    latest[k] = (d, dict(info))
    out = []
    for (office, mid), (d, info) in sorted(latest.items()):
        why = []
        if info.get("starts_itself") is False:
            why.append("restart")
        # EITHER sleep answer. never_sleeps is true while the login-only
        # helper runs; sleep_off is the setting that still holds at the
        # login screen after a restart, which is when the boot job runs.
        if ((info.get("never_sleeps") is False
                or info.get("sleep_off") is False)
                and office not in LAPTOP_ACKNOWLEDGED):
            why.append("sleep")
        if info.get("powers_back_on") is False:
            why.append("power")
        if why:
            out.append({"office": office, "id": mid,
                        "name": info.get("name") or mid, "why": why,
                        "filevault": info.get("filevault")})
    return out


def silent_machines(day: Optional[dt.date] = None, book=None) -> List[Dict]:
    """Offices whose agent is too old to say what machine it runs on.

    The blind spot behind laptop_offices(). An office here has not been
    cleared -- it simply cannot answer yet, and will start answering the
    moment it updates.
    """
    from automations.recruiting_report.fill import open_by_key

    day = day or dt.date.today()
    book = book or open_by_key(RELAY_SPREADSHEET_ID)
    try:
        rows = book.worksheet(RELAY_TAB).get_all_values()
    except Exception:  # noqa: BLE001
        return []
    # ONE ANSWER PER OFFICE, FROM ITS NEWEST ROW. The tab keeps a row per
    # office per day, so an office that has since updated still has old rows
    # sitting behind it -- reading every row reported Kash as unable to answer
    # on the strength of a row from agent 1, days after he was on agent 3.
    latest: Dict[str, Dict] = {}
    for row in rows[1:]:
        if not row or not (row[COL_OFFICE] or "").strip():
            continue
        office = (row[COL_OFFICE] or "").strip().lower()
        day_key = _day_key(row[COL_DAY])
        # Strictly older loses. On the SAME day the later row wins, because
        # rows are appended in order -- so a re-relay after an update beats
        # the morning's row instead of losing to it.
        if office in latest and day_key < latest[office]["day"]:
            continue
        machines = machines_for(row) or {}
        told = [m for m in machines.values()
                if isinstance(m, dict) and m.get("desktop") is not None]
        agent = (row[COL_AGENT] or "").strip() if len(row) > COL_AGENT else ""
        latest[office] = {"office": office,
                          "agent": agent or "unknown",
                          "day": day_key,
                          "told": bool(told)}
    return [v for v in latest.values() if not v["told"]]


def _warned() -> Dict:
    try:
        return json.loads(WARNED_PATH.read_text())
    except (OSError, ValueError):
        return {}


# TWO OPENINGS, because they are two different facts and the office knows
# which one is true. "Hasn't checked in today" sent to somebody whose machine
# ran all morning and stopped at 10:56 is wrong in a way they will notice, and
# a nudge that gets the basics wrong is one they stop reading.
NUDGE_NEVER = ("your Lucy Reports computer hasn't checked in at all today, so "
               "your office's alerts aren't running")
NUDGE_STOPPED = ("your Lucy Reports computer has gone quiet — it last checked "
                 "in at %s, so your office's alerts have stopped")

OWNER_NUDGE = (
    "Hi %s — %s.\n\n"
    "It's almost always one of these:\n"
    "  • %s\n"
    "  • %s\n"
    "  • it's off wifi\n\n"
    "Sort any of those and it picks itself up within a few minutes. Nothing is "
    "lost in the meantime. If it's none of those, reply here and Megan or Eve "
    "will help troubleshoot.")


# ON, AND STUCK. A different fact from a quiet computer, and the office can
# tell which one is true: Emiliano was told three times in one afternoon to
# wake a Mac mini that was awake (2026-12-03). Nothing here is theirs to fix,
# so it says so -- and says who has it.
STUCK_NUDGE = (
    "Hi %s — Lucy is getting stuck on your office computer, so your alerts "
    "have stopped for now.\n\n"
    "Your computer is on, so there is nothing for you to fix. Megan or Eve is "
    "looking into it and will message you here when it's working again.")
STUCK_REPEAT = "Still stuck — %s. Megan or Eve is on it."
FALSE_ALARM = (":white_check_mark: *False alarm, sorry about that!* Your "
               "computer and your alerts are working fine — nothing stopped. "
               "Nothing for you to do.")
STUCK_BACK = (":white_check_mark: *Good to go!* Lucy is sending your numbers "
              "again — back at %s%s.")


def sales_system_for(office) -> str:
    """What THIS office's numbers come from, in their own words.

    'SaraPlus is cumulative' was written into the quiet notice when every
    office was AT&T. Roshan sells Box and reads My Service Cloud; she was told
    about a system her office has never touched (2026-09-18). It is the same
    shape as every other non-AT&T bug here -- a campaign that is not att
    falling through a path written as though it were.
    """
    from automations.icd_alerts import config as C
    campaign = (getattr(office, "campaign", "") or "att").strip().lower()
    if campaign in getattr(C, "OPTIX_CAMPAIGNS", ()):
        return "Verizon Optix"
    if campaign in C.NO_SARAPLUS:
        return SYSTEMS["servicecloud"]["name"]
    return SYSTEMS["saraplus"]["name"]


def laptop_keys(book=None) -> set:
    """Offices we KNOW are on a laptop. Read once, not once per office."""
    try:
        return {d.get("office") for d in
                laptop_offices(book=book, include_acknowledged=True)
                if d.get("office")}
    except Exception:  # noqa: BLE001 — never lose a nudge to this
        return set()


def machine_words(laptop: bool = False) -> Dict[str, str]:
    """What to call this office's computer, and how it goes to sleep.

    "wake it and leave the lid open" is advice for a laptop. Roshan runs an
    iMac, and Megan's answer to the nudge was exactly the right one: "ROshan
    has an Imac so shouldn't be logged out". A nudge that gets the basics
    wrong is one people stop reading -- which the comment above NUDGE_NEVER
    already says, about a different detail.

    DEFAULTS TO THE DESKTOP WORDING, because it is the one that is never
    absurd: telling somebody with a laptop that their computer may be
    switched off is merely incomplete, while telling an iMac owner to leave
    the lid open reads as a message meant for somebody else.
    """
    if laptop:
        return {"noun": "laptop",
                "asleep": "the laptop is asleep or shut — wake it and leave "
                          "the lid open",
                "power": "it's unplugged — it has to be on power to stay awake"}
    return {"noun": "computer",
            "asleep": "the computer is asleep — wake it with the mouse or "
                      "keyboard",
            "power": "it's switched off, or lost power"}


def _nudge_text(first: str, quiet: Dict, laptop: bool = False) -> str:
    """The nudge, opening with whichever thing actually happened."""
    last = (quiet.get("last") or "").strip()
    w = machine_words(laptop)
    if quiet.get("last") and "not checked in" not in (quiet.get("reason") or ""):
        # Just the clock, not the date -- they are reading this today.
        stamp = last.split(" ")[-1] if " " in last else last
        opened = NUDGE_STOPPED % stamp
    else:
        opened = NUDGE_NEVER
    return OWNER_NUDGE % (first, opened, w["asleep"], w["power"])


def warn_quiet(day: Optional[dt.date] = None, *, send: bool = False,
               now: Optional[dt.datetime] = None, log=print) -> List[Dict]:
    """Nudge the OFFICE, and tell us. 11am on their own clock.

    I built this to warn us only, reasoning that an ICD cannot act on it. That
    was wrong for THIS failure and Megan said so (2026-09-12): a laptop that is
    asleep, shut or unplugged is the one thing only they can fix, and it is
    fixed in ten seconds. Telling the person who can act is the whole point.

    REPEATED EVERY 30 MINUTES while the machine stays down. One message they
    scrolled past is not a fix, and an office whose laptop is off is losing
    its alerts the entire time -- but a message per tick would be a dozen an
    hour, which is how a useful nudge becomes one people mute.
    """
    now = now or dt.datetime.now()
    day = day or now.date()
    if now.weekday() == 6:               # nobody is selling on Sunday
        return []

    quiet = quiet_offices(day)
    # ONCE, not once per office: which of these run a laptop decides whether
    # the advice mentions a lid. Read here so a quiet morning costs one call.
    laptops = laptop_keys()

    data = _warned()
    sent = data.get(day.isoformat()) or {}
    if isinstance(sent, list):          # the oldest once-a-day shape
        sent = {k: "" for k in sent}
    sent = dict(sent)

    def _last_at(v):
        # THREE SHAPES, because this state file outlives its own format: a
        # bare timestamp string (the every-30-minutes version) and the dict
        # that carries the thread ts as well.
        return (v or {}).get("at") if isinstance(v, dict) else (v or "")

    def _thread_of(v):
        return (v or {}).get("ts") if isinstance(v, dict) else None

    # BACK ONLINE, SAID IN THE THREAD. The parent promises updates "until it is
    # back", and a thread that simply stops reads exactly like a watcher that
    # died (Eve 2026-09-14: Cyrus quiet 17:34 -> 19:31, and nothing said so).
    # Once per outage: the "back" mark is dropped when the office goes quiet
    # again, so a second outage the same day gets its own all-clear.
    quiet_keys = {q["office"] for q in quiet}
    recovered = [k for k, v in sent.items()
                 if (_thread_of(v) or (isinstance(v, dict) and v.get("dm")))
                 and not v.get("back") and k not in quiet_keys]
    changed = False
    if recovered:
        # REAL DATA, NOT ANY SIGN OF LIFE. "Back online" used to fire on the
        # next thing the machine said at all -- and for a machine whose runs
        # are hanging, the next thing it says is another "my run hung" fault.
        # Emiliano got "Good to go! The computer is back online" at 16:58 on
        # 2026-12-03 off exactly that, with nothing relayed all day. Only a
        # sales or knocks hand-over NEWER than the outage ends one.
        _seen, _ever, data_seen, _trouble = life_signs(day)
        for key in recovered:
            raw = data_seen.get(key)
            false_alarm = False
            if not raw:
                # A PAUSED KEY never sends numbers, so a "stuck" on it was a
                # mistake, not an outage -- say so (Eve 2026-12-09: "better to
                # tell him it was a false alarm and everything works").
                raw = _sibling_data(key, data_seen)
                false_alarm = bool(raw)
            if not raw:
                continue
            went = _parse_received(sent[key].get("last") or "")
            came = _parse_received(raw)
            if went and not (came and came > went):
                continue            # nothing new has actually arrived
            # "GOOD TO GO" (Megan 2026-10-20: "Right now they don't know if
            # they got it corrected or not"). The owner fixed something on
            # the strength of the nudge; this is the answer that it worked.
            if false_alarm:
                text = FALSE_ALARM
            elif sent[key].get("stuck"):
                text = STUCK_BACK % (
                    _clock(raw),
                    " (stopped for %s)" % _span(came - went)
                    if went and came and came > went else "")
            elif went and came and came > went:
                text = (":white_check_mark: *Good to go!* The computer is back "
                        "online — checked in at %s (quiet for %s). Thanks for "
                        "fixing it." % (_clock(raw), _span(came - went)))
            else:
                text = (":white_check_mark: *Good to go!* The computer is back "
                        "online — checked in at %s. Thanks for fixing it."
                        % _clock(raw))
            log("BACK: %-10s %s" % (key, text))
            if not send:
                continue
            try:
                if sent[key].get("dm"):
                    dm_office_people(key, text, log=log)
                else:   # an outage announced in the channel before 10/20
                    _slack(O.OPS_CHANNEL, text, thread_ts=_thread_of(sent[key]))
            except Exception as e:  # noqa: BLE001 — one office must not stop the rest
                log("could not post back-online for %s: %s: %s"
                    % (key, type(e).__name__, str(e)[:100]))
                continue
            sent[key] = dict(sent[key], back=now.isoformat(timespec="seconds"))
            changed = True

    fresh = []
    for q in quiet:
        last = _parse_when(_last_at(sent.get(q["office"])))
        # AGAINST `now`, NOT THE WALL CLOCK. They are the same in production,
        # but a repeat gate that reads dt.datetime.now() cannot be tested at
        # all -- and this gate is the only thing standing between one office
        # and a message every two minutes.
        if last and (now - last) < dt.timedelta(minutes=NUDGE_REPEAT_MIN):
            continue
        office = O.get(q["office"])
        # Each office is judged on ITS OWN clock. An Eastern office is an hour
        # further into its morning than a Central one, and a single shared
        # cutoff would nag one of them early and let the other slide.
        local = O.office_now(office) if office else now
        # The check-in stamp is on our clock; shift it onto the office's.
        seen_at = _parse_received(q.get("last") or "")
        last_local = (seen_at + (local.replace(tzinfo=None) - now)
                      if seen_at else None)
        if not quiet_watch_open(local, last_local):
            continue
        prev = sent.get(q["office"])
        # ...AND THE SAME KIND OF OUTAGE. An office told "wake your computer"
        # that turns out to be on and stuck is owed the correction now, not
        # four hours from now.
        still_open = (isinstance(prev, dict) and (prev.get("dm") or prev.get("ts"))
                      and not prev.get("back")
                      and bool(prev.get("stuck")) == bool(q.get("stuck")))
        if (still_open and last and (now - last)
                < dt.timedelta(minutes=NUDGE_STILL_QUIET_MIN)):
            continue
        q["office_time"] = local.strftime("%H:%M")
        q["how_long"] = _quiet_phrase(q, now)
        fresh.append(q)

    for q in fresh:
        log("QUIET: %-10s %s" % (q["office"], q["how_long"]))
    if not send or not fresh:
        if changed:
            _save_warned(data, day, sent)
        return fresh

    # A GROUP DM, NOT THE CHANNEL (Megan 2026-10-20: "eve and i aren't in a
    # DM with Cy on this which is what should be happening - and it shouldn't
    # go in the slack alert channel"). The owner got a private DM and the
    # channel got the post, so the only people who could talk it through
    # with them were never in the same conversation. Now one group DM --
    # owner, whoever is near the machine, Megan, Eve -- carries the nudge,
    # every repeat, and the all-clear. Nothing goes to the alerts channel.
    try:
        risk_by = {}
        for r in restart_risks(day):
            risk_by.setdefault(r["office"], set()).update(r["why"])
    except Exception:  # noqa: BLE001 — never lose a quiet notice to this
        risk_by = {}

    stamp = now.isoformat(timespec="seconds")
    for q in fresh:
        # BOUND HERE, per office: a `key` left over from another loop once
        # sent one office's wording to another (Khalil, 2026-09-21).
        key = q["office"]
        office = O.get(key)
        prev = sent.get(key)
        stuck = bool(q.get("stuck"))
        repeat = (isinstance(prev, dict) and (prev.get("dm") or prev.get("ts"))
                  and not prev.get("back")
                  and bool(prev.get("stuck")) == stuck)
        first = ((office.owner or "").split()[0]
                 if office and office.owner else "there")
        if repeat:
            # TERSE: the first message already explains what to check.
            text = ((STUCK_REPEAT if stuck else "Still quiet — %s.")
                    % q["how_long"])
        elif stuck:
            # NO "WAKE IT" LIST AND NO RESTART-RISK NOTE: both are about a
            # computer that is off, and this one is on.
            parts = [STUCK_NUDGE % first]
            if not (office and office.slack_user_id):
                parts.append("_(No Slack id on file for %s — Megan/Eve, "
                             "please reach them.)_" % q["label"])
            text = "\n\n".join(parts)
        else:
            parts = [_nudge_text(first, q, key in laptops)]
            if not (office and office.slack_user_id):
                parts.append("_(No Slack id on file for %s — Megan/Eve, "
                             "please reach them.)_" % q["label"])
            if risk_by.get(key):
                parts.append(_risk_note(risk_by[key]))
            text = "\n\n".join(parts)
        try:
            dm_office_people(key, text, log=log)
        except Exception as e:  # noqa: BLE001 — one office must not stop the rest
            log("could not DM %s: %s: %s" % (key, type(e).__name__,
                                             str(e)[:100]))
            continue
        # "last" is the check-in the outage started after, so the all-clear
        # can say how long it lasted. No "back" key: this outage is open.
        sent[key] = {"at": stamp, "dm": True, "last": q.get("last")}
        if stuck:
            sent[key]["stuck"] = True

    _save_warned(data, day, sent)
    return fresh


def _sibling_data(key: str, data_seen: Dict) -> Optional[str]:
    """Newest real hand-over from the SAME OWNER's other office, for a key
    that never sends any of its own (a paused one).

    Without this an owner told "stuck" on a paused key -- before paused keys
    stopped being watched -- never hears "good to go": that key will never
    relay a number, however well the machine is running.
    """
    from automations.icd_alerts import config as C
    if key not in C.PAUSED_KEYS:
        return None
    me = O.get(key)
    if not me:
        return None
    mine = (getattr(me, "slack_user_id", "") or "", (me.owner or "").lower())
    best, best_at = None, None
    for o in O.active():
        if o.key == key or o.key in C.PAUSED_KEYS:
            continue
        theirs = (getattr(o, "slack_user_id", "") or "", (o.owner or "").lower())
        if not ((mine[0] and mine[0] == theirs[0])
                or (mine[1] and mine[1] == theirs[1])):
            continue
        raw = data_seen.get(o.key)
        at = _parse_received(raw or "")
        if at and (best_at is None or at > best_at):
            best, best_at = raw, at
    return best


def _risk_note(why) -> str:
    """One line on a quiet notice: what this machine was ALREADY known for."""
    said = {"restart": "won't come back after a restart (stops at the login "
                       "screen)",
            "sleep": "can fall asleep",
            "power": "stays off after a power cut"}
    parts = [said[w] for w in ("restart", "sleep", "power") if w in why]
    return (":rotating_light: This computer was already flagged: it %s. "
            "Someone has to go to it — then run %s once so it doesn't "
            "happen again." % ("; it ".join(parts), FINISH_SETUP_PAGE))


def _save_warned(data: Dict, day: dt.date, sent: Dict) -> None:
    WARNED_PATH.parent.mkdir(parents=True, exist_ok=True)
    data[day.isoformat()] = sent
    # Keep only the last few days; nothing older is interesting.
    for k in sorted(data)[:-5]:
        data.pop(k, None)
    WARNED_PATH.write_text(json.dumps(data, indent=2, sort_keys=True))


def _clock(raw: str) -> str:
    """'9/14/2026 17:34:21' -> '17:34'. The date is today's; it is noise."""
    when = _parse_received(raw)
    return when.strftime("%H:%M") if when else (raw or "?")


def _span(delta: dt.timedelta) -> str:
    minutes = max(0, int(delta.total_seconds() // 60))
    if minutes < 60:
        return "%d min" % minutes
    hours, rest = divmod(minutes, 60)
    return "%d h" % hours if not rest else "%d h %d min" % (hours, rest)


def _quiet_phrase(q: Dict, now: dt.datetime) -> str:
    """How long the laptop has been quiet, in words nobody has to decode.

    It used to read "last checked in 9/14/2026 17:34:21 (18:19 their time)",
    and the bracket looked like the check-in converted to their zone when it
    was really the clock NOW -- two Central times 45 minutes apart that read
    like a timezone bug. The gap is the thing worth saying, so say the gap.
    """
    when = _parse_received(q.get("last") or "")
    if q.get("stuck"):
        # The computer IS checking in -- with faults. What stopped is the
        # numbers, so that is the clock worth saying.
        if when:
            return "nothing has come through since %s, %s ago" % (
                _clock(q["last"]), _span(now - when))
        return "nothing has come through today"
    if when:
        # Against the machine clock, same as is_stale() -- the Sheet stamps
        # and the poster share a zone, which is how 'stale' was decided.
        return "last checked in at %s, %s ago" % (_clock(q["last"]),
                                                   _span(now - when))
    if q.get("last"):
        return "last checked in %s" % q["last"]
    return "has not checked in today (%s there)" % q.get("office_time", "?")


LUCY_REPORTING = "U0BCG8F9B5Z"


def assert_posting_as_lucy(log=print) -> None:
    """Refuse to send unless this machine posts as Lucy Reporting.

    THE SLACK TOKEN IS PER MACHINE. A Lucy holds Lucy's; Megan's laptop holds
    MEGAN's. A `--send` from the wrong box does not fail -- it posts credit
    checks into an ICD's channel under Megan's own name, which is both wrong
    and not something you can take back. This has happened before on another
    report (a sales_boards --post from the laptop landed in #a-players-b2b as
    Megan), so it is checked rather than remembered.
    """
    from automations.shared import slack_metrics_post as smp
    who = smp._client().auth_test()
    if who.get("user_id") != LUCY_REPORTING:
        raise SystemExit(
            "NOT SENDING. This machine's Slack token is %s / %s, not Lucy "
            "Reporting (%s) -- every alert would post under that name. Run "
            "the poster on the Lucy that holds Lucy's token, or drop --send "
            "to preview here."
            % (who.get("user_id"), who.get("user"), LUCY_REPORTING))
    log("posting as %s (%s)" % (who.get("user"), who.get("user_id")))


def _slack(channel_id: str, text: str,
           thread_ts: Optional[str] = None,
           office: Optional[str] = None) -> Optional[str]:
    """Post, optionally into a thread, and return the message ts.

    The ts is what lets the NEXT nudge for an office land under the same
    parent instead of as another top-level post [[warn_quiet]].
    """
    from automations.shared import slack_metrics_post as smp
    # NO UNFURLING. These messages carry links on purpose, and Slack pasting a
    # screenshot of the sign-up form under every one of them buried the two
    # lines somebody actually has to act on (Megan 2026-09-13).
    kw = {"channel": channel_id, "text": text,
          "unfurl_links": False, "unfurl_media": False}
    # A GIF IS SENT AS AN IMAGE, because the line above stops it unfurling --
    # Amarion's landed as a bare link on 2026-09-19.
    from automations.shared import sale_hype as _SH
    fallback, blocks = _SH.slack_blocks(text)
    if blocks:
        kw["text"], kw["blocks"] = fallback, blocks
    if thread_ts:
        kw["thread_ts"] = thread_ts
    # THE OFFICE'S OWN TOKEN when its room is in another workspace (Trang,
    # 2026-10-21); every OPS post leaves `office` unset and stays on Lucy's.
    from automations.icd_alerts import office_slack as _OS
    client = _OS.client_for(office)
    try:
        return (client.chat_postMessage(**kw) or {}).get("ts")
    except Exception:  # noqa: BLE001
        if not blocks:
            raise
        # SLACK REJECTS THE WHOLE MESSAGE if it cannot fetch the image. A gif
        # must never cost the sale it celebrates, so send the words (and the
        # link) exactly as before.
        kw.pop("blocks", None)
        kw["text"] = text
        return (client.chat_postMessage(**kw) or {}).get("ts")


_AS_LUCY: Optional[bool] = None


def _require_lucy() -> None:
    """Owner DMs go out as LUCY or not at all (2026-10-20). The 13:31 nudge to
    Khalil + Eve went out as Megan: the DM path never ran
    assert_posting_as_lucy, so a run from the laptop DM'd an owner under her
    name -- and kept its "who was nudged" state on the laptop, so the "Good to
    go" follow-up could never fire from the Lucy that later saw him check in.
    Checked once per process."""
    global _AS_LUCY
    if _AS_LUCY is None:
        assert_posting_as_lucy(log=lambda *_: None)
        _AS_LUCY = True


def _dm(user_id: str, text: str) -> None:
    """Open a DM with one person and send. Opening is idempotent -- Slack
    returns the existing conversation rather than starting a second one."""
    from automations.shared import slack_metrics_post as smp
    _require_lucy()
    client = smp._client()
    channel = client.conversations_open(users=user_id)["channel"]["id"]
    client.chat_postMessage(channel=channel, text=text)


def _group_dm(user_ids: List[str], text: str) -> None:
    """One conversation with all of these people (plus Lucy) and send.
    conversations.open with several users returns the existing group DM for
    exactly that set, so the same office's alerts keep landing in one chat."""
    from automations.shared import slack_metrics_post as smp
    _require_lucy()
    client = smp._client()
    channel = client.conversations_open(
        users=",".join(user_ids))["channel"]["id"]
    client.chat_postMessage(channel=channel, text=text,
                            unfurl_links=False, unfurl_media=False)


def dm_office_people(office_key: str, text: str, *, log=print,
                     owner_only: bool = False) -> List[str]:
    """One group DM: the office's owner, whoever walks to their machine, and
    Megan + Eve. Returns the Slack ids it was addressed to.

    THE OWNER AND THE HELPERS, then APPROVERS. Francia did every sign-in step
    on Khalil's computer for two days while the DM went to him and to us --
    the one person who could act was the only one not told.

    ONE GROUP DM, NOT A DM EACH (Megan 2026-09-30: "should have been dmd to
    Me/Roshan/Eve so that she could fix it without me"). Separate DMs meant
    Eve saw it alone, with no thread the owner was in -- so walking the owner
    through it went through Megan. Falls back to one-by-one only if Slack
    will not open the group.

    Never raises: the DM is the telling, never the work.

    owner_only: the owner alone, in their own DM (see OWNER_ONLY_STAGES).
    With no Slack id on record for the owner it falls back to the group, so
    the news still reaches someone.
    """
    office = O.get(office_key)
    owner = getattr(office, "slack_user_id", "") or ""
    if owner_only and owner:
        try:
            _dm(owner, text)
        except Exception as e:  # noqa: BLE001
            log("could not DM the owner of %s: %s" % (office_key, type(e).__name__))
        return [owner]
    people = []
    for uid in [owner] + list(O.helpers_for(office_key)) + list(O.APPROVERS):
        if uid and uid not in people:
            people.append(uid)
    try:
        _group_dm(people, text)
    except Exception as e:  # noqa: BLE001
        log("could not open the group DM (%s) — sending one by one"
            % type(e).__name__)
        for uid in people:
            try:
                _dm(uid, text)
            except Exception as e2:  # noqa: BLE001 — one failed DM must not stop
                log("could not DM %s: %s" % (uid, type(e2).__name__))
    if not owner:
        # WORTH SAYING. Without the owner's Slack id this reached us and not
        # the person who has to act. Fill slack_user_id on their ICD Signup
        # row (`python -m automations.icd_alerts.whois "<name>"`).
        log("no slack id on record for %s — only Megan and Eve were told"
            % office_key)
    return people


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Post relayed ICD credit-check alerts")
    ap.add_argument("--send", action="store_true",
                    help="actually post to Slack (default is a dry run)")
    ap.add_argument("--office", help="limit to one office key, e.g. kash")
    ap.add_argument("--day", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--watch", action="store_true",
                    help="also report offices whose laptop has gone quiet")
    args = ap.parse_args(argv)
    day = dt.date.fromisoformat(args.day) if args.day else dt.date.today()
    try:
        with _Lock() as lock:
            if not lock.held:
                # Not an error. The previous tick is still working and it owns
                # 'Last Posted'; running anyway is how the same credit checks
                # get announced twice.
                print("another poster run is already going -- skipping this tick")
                return 0
            if args.send:
                assert_posting_as_lucy()
            run(day, send=args.send, only=args.office)
            if args.watch:
                # NO MORNING RECAP HERE, AND THERE NEVER WILL BE. The metrics
                # thread ALREADY carries yesterday's knocks board:
                # rashad_metrics.knocks_run defaults to yesterday and posts
                # into today's thread. A recap posted from this side would put
                # the same board in the same thread twice (Megan spotted it
                # before it ever fired, 2026-09-15).
                #
                # A morning_recap.py sat next to this file unwired for two
                # days, kept on the note that the USEFUL version was the other
                # direction -- for an office already relaying its own knocks,
                # render the metrics board from those rows instead of
                # impersonating them in ownerville. THAT IS BUILT AND LIVE:
                # rashad_metrics.knocks_relay, since 2026-09-17, with
                # icd_alerts.closeout re-reading the finished day on the
                # office's own machine first. The module was deleted rather
                # than left looking like an unfinished feature somebody might
                # helpfully finish.
                run_requested_approvals(send=args.send)
                notify_new_signups(send=args.send)
                notify_pending(send=args.send)
                # BEFORE the faults: a Mac waiting on a SaraPlus code is
                # waiting on THIS, and every tick it waits is a tick dark.
                try:
                    from automations.icd_alerts import code_answer
                    from automations.recruiting_report.fill import open_by_key
                    # ONE OPEN FOR ALL FOUR: this runs every minute, and each
                    # open is a Sheets read of its own.
                    book = open_by_key(RELAY_SPREADSHEET_ID)
                    code_answer.answer_requests(book, send=args.send)
                    code_answer.record_forwards(book, send=args.send)
                    code_answer.confirm_forwards(book, send=args.send)
                    code_answer.publish_confirmed(book, send=args.send)
                    code_answer.publish_working(book, send=args.send)
                    code_answer.check_forward_scope(book, send=args.send)
                    # Sterling's codes (office admin page, 2026-11-03).
                    code_answer.confirm_forwards(book, send=args.send,
                                                 service=code_answer.STERLING)
                    code_answer.check_forward_scope(book, send=args.send,
                                                    service=code_answer.STERLING)
                    # Sterling RESULTS forward, into its own inbox (2026-11-08).
                    code_answer.confirm_forwards(
                        book, send=args.send, service=code_answer.STERLING_RESULTS,
                        mails=lambda: code_answer._confirmation_mails(results=True))
                    code_answer.publish_confirmed(book, send=args.send,
                                                  service=code_answer.STERLING_RESULTS)
                    # Background-check sends wait for Lucy's ApplicantStream
                    # double-check before an office computer may send them.
                    if args.send:
                        from automations.office_admin import verify_jobs
                        verify_jobs.maybe_spawn()
                except Exception as e:  # noqa: BLE001 — never cost the alerts
                    print("could not answer code requests: %s: %s"
                          % (type(e).__name__, str(e)[:100]))
                notify_faults(day, send=args.send)
                close_recovered_faults(day, send=args.send)
                if recheck_yesterday(dt.datetime.now()):
                    try:
                        close_recovered_faults(day - dt.timedelta(days=1), send=args.send)
                    except Exception as e:  # noqa: BLE001 — yesterday's ✅ never costs today
                        print("could not check yesterday's lines: %s: %s"
                              % (type(e).__name__, str(e)[:100]))
                try:
                    confirm_signins_fixed(day, send=args.send)
                except Exception as e:  # noqa: BLE001 — a "good to go" must never cost the alerts
                    print("could not check sign-ins: %s: %s"
                          % (type(e).__name__, str(e)[:100]))
                # THE RESUME-PUSH TO-DO LISTS the office computers relay
                # (probe-push-todo rows), posted into each office's own
                # recruiting channel in the noon hour and the 4pm hour --
                # the post Carlos's office lost the day its push left Lucy
                # 2 (2026-10-20, found 11/15). Reads nothing outside those
                # two hours; never costs the alerts.
                # YESTERDAY'S LATE LINES to the text group of an office that
                # reads past midnight (config.LATE_NIGHT_OFFICES, Samuel Acay
                # 2026-12-05) -- run() only reads today's rows. Every 5 min;
                # the night hours run it from icd_alerts_poster.sh. No Sheets
                # read once the day's FINAL is out.
                try:
                    from automations.icd_alerts import late_lines
                    if late_lines.due():
                        late_lines.post_late_lines(send=args.send)
                except Exception as e:  # noqa: BLE001 — late lines must never cost the alerts
                    print("could not send the late lines: %s: %s"
                          % (type(e).__name__, str(e)[:100]))
                # THE MORNING KNOCKS THREAD (yesterday + the week so far) for the
                # ECO offices whose daily metrics don't carry one (Raf via Eve,
                # 2026-12-13). 8am to noon, a few offices per pass.
                try:
                    from automations.icd_alerts import knocks_morning
                    if knocks_morning.due():
                        knocks_morning.run(send=args.send)
                except Exception as e:  # noqa: BLE001 — a morning board must never cost the alerts
                    print("could not post the morning knocks threads: %s: %s"
                          % (type(e).__name__, str(e)[:100]))
                try:
                    from automations.icd_alerts import push_todo
                    push_todo.post_push_todo(day, send=args.send)
                except Exception as e:  # noqa: BLE001 — a to-do list must never cost the alerts
                    print("could not post the push to-do lists: %s: %s"
                          % (type(e).__name__, str(e)[:100]))
                # INDEED BILLING HOLDS off the office computers' Octo checks
                # (probe-octo-lookup rows): a hold goes on the live-ads
                # sheet's 'Billing Holds' tab, and the office hears when the
                # ads are back live (Carlos 2026-11-19). Never costs the alerts.
                try:
                    from automations.icd_alerts import billing_holds
                    billing_holds.run(day, send=args.send)
                except Exception as e:  # noqa: BLE001 — a hold note must never cost the alerts
                    print("could not handle the billing holds: %s: %s"
                          % (type(e).__name__, str(e)[:100]))
                warn_quiet(day, send=args.send)
                warn_stale_machines(day, send=args.send)
                # BOTH OF THESE EXISTED AND NOTHING CALLED THEM. A machine
                # going quiet was something Megan noticed by eye, and an
                # office that lost its approval looked exactly like one that
                # had never been given it.
                warn_machine_facts(day, send=args.send)
                warn_lost_approvals(day, send=args.send)
    except RelayNotConfigured as e:
        print(e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
