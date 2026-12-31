"""Vantura Sales Board fill — counts BOX, AT&T and Verizon sales from Slack.

Base RETIRED 2026-08-30 (Carlos) — the campaign ended; nothing looks for it.
Verizon ADDED 2026-10-08 (Carlos: "update this board based off what they post
on Slack"): same passes, same raise-only writes, same tally reconciliation and
the same unknown-rep reporting, on the "Verizon Sales Board" tab. Which posts
are Verizon, and how they count, is parse.py's business.

Three of the four campaigns on Carlos's Sales Board are reported nowhere but
#alphalete-gp-sales, so the VA opens the channel every morning, sorts the reps
alphabetically and hand-counts yesterday (Loom 2026-07-22; Carlos confirmed
2026-07-23 that all of it comes from the channel). This replaces that pass.
Parsing rules, the two counting modes and the traps live in parse.py.

THE FILL ONLY EVER RAISES A NUMBER (Megan 2026-07-23). Some sales reach the
board by a route that is not this channel, and those stand — a rep is written
only when they post a HIGHER count than the board already has. So the day
climbs through the evening passes and can never regress, and re-running an old
day is safe by construction.

Reconciliation is built in, because the hand-count has been wrong both ways:
  * the office posts its own running tally through the day — "A&T - 21/16 /
    Box - 6/8" — and the last one is an independent check;
  * every rep's current board cell is shown next to ours before any write.
Both are REPORTED, never silently corrected.

  python -m automations.vantura_slack_sales.run                 # yesterday
  python -m automations.vantura_slack_sales.run --date 2026-07-22
  python -m automations.vantura_slack_sales.run --week          # Mon..yesterday
  python -m automations.vantura_slack_sales.run --fill          # plan the write
  python -m automations.vantura_slack_sales.run --fill --yes    # actually write
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import ssl
import sys
from pathlib import Path

from automations.vantura_slack_sales import parse as P
from automations.vantura_slack_sales.parse import TZ
from automations.vantura_boards import (MAIN_CAMPAIGN, MAIN_TAB, board_on,
                                        SUBTOTAL_LABELS, board_ws,
                                        canon_campaign, is_stat_label, tab_for)

CHANNEL = ("#alphalete-gp-sales", "C07J46MQNUX")
SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"
# THREE BOARD TABS (2026-10-02): each campaign's reps live on their own tab
# with identical geometry — "NDS Sales Board" (the AT&T program, NDS on the
# sheet since 2026-10-03; this module's campaign key is still "B2B" and
# tab_for maps it), "BOX Sales Board", "Verizon Sales Board". Reads and
# writes go to vantura_boards.board_ws(campaign); TAB is the main one.
TAB = MAIN_TAB

# Before this hour a run is closing out YESTERDAY, not filling today — the
# office lines up ~10:45am and nobody sells before it.
OFFICE_DAY_START = 10

NAME_COL, CAMPAIGN_COL = 2, 12        # col B, col L

# BOX stays on Slack for the live intraday numbers (Carlos 2026-08-30
# evening, reversing the morning's cutover plan): its order-log extract only
# refreshes ~7am, so Slack is the only same-evening source. The order log
# CONFIRMS AND CORRECTS the day mid-morning — vantura_orderlog_sales' 08:45
# pass is authoritative for BOX (it may lower a Slack overcount) and
# re-posts the BOX board images when it changed anything.
DAY_HEADER_ROW = 4                    # row carrying Monday..Sunday
FIRST_DAY_COL, LAST_DAY_COL = 5, 11   # cols E..K

# WHY THIS TABLE EXISTS: the reporting token has no `users:read` scope, so
# users.info can't resolve a poster (verified 2026-07-23: missing_scope). The
# obvious workaround — harvesting Slack's own "<@U123|Display Name>" mention
# syntax out of the shout-out lists — does NOT work either: conversations.history
# returns mentions bare, as "<@U123>", with no name. So ids are mapped here.
# That is also the sturdier key: a rep renaming themselves in Slack can't break
# the match. A poster who isn't listed is REPORTED as unknown, never silently
# dropped — add them here, or get the scope added and this becomes a cache.
MENTION_RE = re.compile(r"<@(U[A-Z0-9]+)\|([^>]+)>")

KNOWN_USERS = {
    # Base (residential energy)
    "U0B4HKKSMQA": "Miguel Vargas",
    "U0ACMJ0HHPE": "Miguel Vargas",        # second account, same rep
    "U0AU0LFR8Q5": "Christian Villarreal Sr.",
    "U0A80F907N3": "Edgar Camunez",
    "U08S5388YKS": "Will Mills",
    "U0BDV1BV9A4": "ADRIAN ALONSO LEOS",
    "U0B3741MVQU": "Anthony Castro",
    "U0B958DGNHX": "Christopher Rivera",
    "U0AU21DH8RL": "Emmanuel Nieto",
    "U0AQN5YHV4G": "Ibukunoluwa Ogunlola",
    "U0BAM3S005T": "Ibukunoluwa Ogunlola",  # second account (Eve 2026-07-31);
    # his 7/13 Base sale landed on no row. The thread only calls him "EL TWIN",
    # which is why the id sat unnamed — he and Obade Ogunlola are brothers.
    "U0BGA938M5E": "Juan Miranda",
    "U0BD56X1H40": "Charley Perez",
    "U0A64Q4KZM0": "Pablo Deleon",
    "U0ACBJS4WTD": "Eduardo Alvarez",
    "U0BC4HKP2QK": "Gabriel Rivera",
    "U0B8C7B4YRW": "Ivan Benitez",
    "U0ABP13LU91": "Richard Bautista",
    "U05UF0LQ22Y": "Obade Ogunlola",
    "U0BFHS9F3LH": "Josephe F",
    # BOX (business energy)
    "U0AU21B9DTQ": "Rebeca Juarez",
    "U0A0MPGHJ0G": "Jayden Willingham",  # board row renamed from "Jayden
    # Luna" 2026-09-03 to match the BOX order log (car_rides already knew:
    # Jayden Luna = Jayden Willingham). Board and log must agree on first+last.
    "U09U865JPDL": "Olivia Dittmer",
    "U0BC5NV6ENT": "Priscilla Maria Diaz",
    "U0BGWFQLVD3": "Amy Rodriguez",
    "U0BA8MEJMP1": "Arleth Rodriguez",
    "U0BASAE7LJD": "Citlaly Ramos",
    "U04GRP800Q4": "Cinthya Reyes",
    "U0BDTMHAZQV": "Joelle V. Barajas",
    "U0A9L3ZA6FQ": "Juliett Ortega",
    "U0BGWG9V1V3": "Kailany Solis",
    "U0BFJG4J8LB": "Nathaly Benitez",
    "U0BGJEEABK9": "Paloma Aquino",
    "U0BH1NR6933": "Valerie Salazar",
    "U0BGZS3BRPU": "Wendy Flores",
    "U09P15V7WUC": "Monica",
    "U0B8VSF1RBM": "Monica",               # second account, same rep — and the
    # one she actually posts from. Her sales read as an unnamed id and landed
    # on no row at all: 7/28 BOX 1 and 7/30 BOX 2, which Jolie caught by hand
    # (2026-07-31). Teammates tag EITHER id in the shout-out list, never both
    # in one post, which is the tell that they are one person; the thread on
    # each of those posts is "MONICA MONICA MONICA".
    "U0B4FJABKPF": "Esmeralda Gonzalez",            # BOX; thread hype "ESMEEEEEE"
    # BOX through 7/14, then nothing. She has NO row on the board — not even a
    # 'T' one, though every other terminated rep keeps theirs — and Roll Call
    # carries her as Terminated (wk 4.26 BOX, and a 4.12 B2B row stamped
    # "T Sat Jun 20 2026"). That conflicts with her still training new starts in
    # weeks 7.19 and 7.26 and selling on 7/10 and 7/14, so the record is stale
    # somewhere. Mapped anyway: if she posts again the log says her NAME.
    "U0ATA7VUVE0": "Melanie Hernandez",
    "U047D64M0RW": "Nico Murrugarra",
    # BOX new starts, added 2026-08-08. Every one of these posted real sales all
    # week that landed in the day TOTAL but on NO rep's row — 12 BOX sales in
    # five days, which is most of what Carlos means by "Box is off almost every
    # day". Named the way the file's own note says to: the thread replies on
    # their sale posts shout the rep's name, and each id's per-day counts then
    # match exactly one board row that the VA had been fixing up by hand.
    "U072BR0J0E5": "Sandy Samaniego",      # threads: "SANDYYYY", "Sandy !!"
    "U0BL53A3V1Q": "Samantha Rodriguez",   # thread: "ITS HER FIRST TIMEEEE SAMMMM"
    "U0BM813NQTZ": "Tara Lynn Ecklof",     # threads: "TARA ENERGY", "SHEEESHHH TARAAA"
    "U0BL716KWJV": "Kandice Michelle Flores",   # thread: "KANDICEEE"
    # The one id whose thread never says a name — the hype is "COLOMBIAA" /
    # "W CAR RIDE". Placed by its numbers instead: 1 on 8/5 and 2 on 8/6, and
    # Kyara's row is the only BOX row carrying exactly that pair on those two
    # days. Worth a second pair of eyes if her row ever looks off.
    "U0BMMCG2494": "Kyara Nayibe Mancilla Hurtado",
    # Added 2026-08-19. Both had been selling into the day TOTAL and onto no
    # row. Names confirmed off Slack's own "<@id|Display Name>" rendering in
    # teammates' shout-out lists, and the threads agree ("RUBBBYYYY",
    # "It's her first timeee !!!!" on her first sale, 8/17).
    "U0BMT31A54L": "Ruby Flores",
    # B2B (AT&T lines and fiber)
    "U0ATXM9KYPM": "Jacob Ortega",
    "U07PU3WCN7P": "Nicholas Smedra",
    "U07R8Q3FTLM": "William Bautista",
    "U08TR2HSQV6": "Ndifreke Ikotidem",
    "U0BHVBG1J2U": "Andrew Munoz",
    "U0BHUUPD0TS": "Gregory Gonzalez",
    "U0B5WLHQ752": "Luis Adan Valenciano",
    "U0BBVDYCFB9": "Giovanni Monreal",
    "U0BGUBQ7G0K": "Emmanuel Mata",
    "U0BDY78FZ7C": "Jonathan Gonzalez Cortez",
    "U0A3XUYSB1U": "Eric Forsythe",
    "U0BC8RU30MC": "Aaron Tovar",
    "U0AUH09AHHP": "Diego Borres",
    "U0B35CK1U8Z": "Josue Lozoya",
    "U0BJFCN6FM3": "Rafael Zapiain",   # posts as "falzapiain"; on the B2B board
    # B2B new starts, added 2026-08-08 — same story as the BOX block above.
    "U0BL7DT90FN": "Caleb Gregory Deleon",      # threads: "LETS GOOO CALEB"
    "U0BKXFE2SDR": "Francisco Javier Jimenez",  # threads: "FRANNNNNN", "Francisco !!!!"
    "U0BMX3TRTNK": "Emmanuel Nieto",            # thread: "El eman el og"
    # Added 2026-08-19 — same story, B2B side. Rodolfo posts under his own
    # name but the office only ever shouts "RUDYYYYYYYY"; Adabella posts as
    # "Adabella Amaya", two thirds of her board name, so first+last can't
    # bridge it on its own (hence the NAME_ALIASES line below).
    "U0BQ3GB6RA4": "Rodolfo Bazan",
    "U0BP752M3V4": "Adabella Amaya Gallegos",   # thread: "Bella!!!!"
    # Added 2026-09-08 after Monday 9/7 read three ids as unknown: 12 of
    # the day's 31 sales were in the total but on no row, and only landed
    # because somebody had already typed them on the board by hand. The
    # board's Monday column names them one for one — Gary 1 (BOX), 8 for
    # Fernando, 3 for Fran — and the threads agree.
    "U0BUMUYQAGZ": "Gary Van Whitaker",     # BOX then, Verizon since the
    "U0C3CG64482": "Alexa Marie Munoz",    # BOX; posted 10/6-10/7 under an id the fill could not name
    "U0BTFSN2BU7": "Annett Michell Climaco", # BOX; 5 sales on 10/6 landed in TOTAL but on no row
    # 10/2 board split; posts as "Gary Vanwhitaker"; thread: "DAMNNN GARY"
    "U0BRWL2DW9L": "Fernando Salazar",      # thread: "YES FERNANDOOOO"
    "U0BSBNSK9L2": "Francisco Escamilla",   # thread: "FRAN FRAN FRAN".
    # NOT Francisco Javier Jimenez, whose threads also shout "FRANNNNNN":
    # Jimenez has no row on the board and Escamilla's row carried the 3.
    # Verizon (door to door) — joined the Slack fill 2026-10-08. Ids read off
    # Slack's own "<@id|Display Name>" rendering in the Verizon crew's
    # shout-out lists (Jayden 10/6, Gary and Yariel 10/7), and the per-day
    # counts land on the Verizon board row for row (10/6: Diego 6, Thais 1;
    # 10/7: Yariel 2). Will, Giovanni, Luis, Edgar, Richard, Jayden, Gary,
    # Kyara, Nico and Eric are already above — same ids, new board.
    "U0A6XE8S36E": "Diego Chacon",
    "U0C2KSMN7Q8": "Yariel Martin Caban",       # posts as "Yariel caban"
    "U0BAYDXHXB7": "Thais Alvarez Aragon",      # posts as "Thais"
    "U09EA9XL9NZ": "Hamid Asim",
    "U0C5XCVMMS4": "Angel Rivera",
    "U0C3DJBDRMG": "Gavin Dimitri Natividad",   # Slack spells him "gavin natividaf"
    # NOT on the board (yet): Giovanni's 10/7 post says he went "ON THE BOARD
    # ON HIS FIRST DAY". Named so a sale of his own reads "NOT A Verizon REP
    # ON THE BOARD: Alexis Alejo" instead of a bare id.
    "U0C6YL2U9UH": "Alexis Alejo",
    # "U0AQPH8BBUH" posts as just "Jose" — probably the Verizon row "Jose
    # Manuel Rojas", but the NDS board has a "Jose Manuel Pimentel Lugo" too
    # (U0C1K970J1H, "Jose Pimentel"). Left out on purpose: a sale of his
    # surfaces as an unknown id with thread hints, which is the safe failure.
    # Not reps, but they post here — named so a mis-parse points at a person.
    "U0BCG8F9B5Z": "Lucy Reporting",
    "U046G04P5LG": "Carlos Hidalgo",
    "U05LLCCSB2Q": "Sebastian Avellaneda",
    "U0919G4HW15": "Alphalete GP",
    "USLACKBOT": "Slackbot",
}

# Slack display name -> board REP name, where normalising can't bridge the two.
# Keep this list as short as it can be; everything else matches on name.
NAME_ALIASES = {
    # "edgar camunez" -> "Edgar" RETIRED 2026-10-08: that was his Base row, and
    # it hid him on the Verizon board, where the row carries his full name.
    "ibukunoluwa ogunlola": "IBK",
    "adrian alonso leos": "Adrian Leos",
    "juan miranda": "Juan Jose Miranda",
    "nicholas smedra": "Nick Smedra",
    "william bautista": "Will Bautista",
    "luis adan valenciano": "Luis Valenciano",
    "ndifreke ikotidem": "Didi",
    "jonathan gonzalez cortez": "Jonathan Gonzalez",
    "joelle v barajas": "Joelle Barajas",
    "monica": "Monica Hernandez",
    "josephe f": "Josephe Alessandro Figueredo",
    # Slack's OWN display names for two of the new BOX reps don't reach their
    # board row on their own: match_rep needs first+last, and Slack drops the
    # first name entirely for one of them. Harmless today (KNOWN_USERS already
    # carries the board spelling and wins), but these are what a live
    # users.info lookup returns, so they matter the moment the scope lands.
    "michelle flores": "Kandice Michelle Flores",
    "kyara": "Kyara Nayibe Mancilla Hurtado",
    "caleb deleon": "Caleb Gregory Deleon",
    "tara ecklof": "Tara Lynn Ecklof",
    "francisco jimenez": "Francisco Javier Jimenez",
    "adabella amaya": "Adabella Amaya Gallegos",
    # Office ROSTER names (Carlos 2026-11-08) -> Verizon board rows. The room
    # posts first names, last names and nicknames; these are the ones a bare
    # token cannot resolve. Board rows carry the Credico (legal) names since
    # 11/8. "bautista": every 'BAUTISTA' line this far matched William's
    # Credico lines (Thu 11/5 = 6), Richard has none -- flagged to Carlos.
    "samantha": "Brandy Ahumada Ruiz",
    "samantha ruiz": "Brandy Ahumada Ruiz",
    "brandy": "Brandy Ahumada Ruiz",
    "gio": "Giovanni Monreal",
    "nick": "Nicholas Esmerado Macias",
    "bautista": "Will Bautista",
    # 11/10 the room wrote "William" (Tue: 4 drops) and a bare token only
    # resolves on a row's first/last word -- his row says "Will" -- so the 4
    # landed nowhere (Carlos 11/11). Same for the Credico spelling below.
    "william": "Will Bautista",
    # Verizon (2026-10-08) — Slack's display names vs the Verizon board rows.
    # KNOWN_USERS carries the board spelling today, so these only matter once
    # users.info works; "Will Bautista", "Luis Valenciano" and "Kyara" are
    # already covered above.
    "yariel caban": "Yariel Martin Caban",
    "gary vanwhitaker": "Gary Van Whitaker",
    "thais": "Thais Alvarez Aragon",
    "gavin natividaf": "Gavin Dimitri Natividad",
    "jayden luna": "Jayden Willingham",     # his Slack name; the board row was
    # renamed Willingham 2026-09-03 (KNOWN_USERS already says so for his id)
    # "Rob" (Wed 12/30: 5 lines) -- a bare token resolves only on a row's
    # first/last word and his row says "Robert", so the text's week block
    # read "Unassigned: 6" and the board fill left his Wednesday blank
    # (Carlos 2026-12-30: "who are the other 5 unassigned sales from").
    "rob": "Robert Lee Nichols",
    "rob nichols": "Robert Lee Nichols",
}

# The office's own running tally, e.g. "A&T - 21/16", "Box - 6/8", "Base -12/20",
# "Verizon - 16/15".
TALLY_RE = {
    "BOX": re.compile(r"box\s*-?\s*(\d+)\s*/\s*\d+", re.I),
    "B2B": re.compile(r"a\s*&?\s*t\s*-?\s*(\d+)\s*/\s*\d+", re.I),
    "Verizon": re.compile(r"verizon\s*-?\s*(\d+)\s*/\s*\d+", re.I),
}


def _log(msg: str) -> None:
    print(f"[{dt.datetime.now().replace(microsecond=0).isoformat()}] {msg}",
          flush=True)


def _md(d: dt.date) -> str:
    """'Wednesday 7/22' — built by hand because %-m is glibc-only and every
    report has to run on Windows too."""
    return f"{d.strftime('%A')} {d.month}/{d.day}"


def _norm(name: str) -> str:
    """Lowercase, drop punctuation and the Sr/Jr suffix — 'Christian
    Villarreal Sr.' and 'Christian Villarreal Sr' are one person."""
    n = re.sub(r"[^a-z ]", " ", str(name).lower())
    n = re.sub(r"\b(sr|jr|iii|ii)\b", " ", n)
    return " ".join(n.split())


# --------------------------------------------------------------- slack ---
# Resolved ids are remembered here so one successful lookup covers every later
# run, and so a rep keeps their name on a pass where Slack is unreachable.
# Per-machine, under the git-ignored config area (Windows-safe via Path.home()).
NAME_CACHE = Path.home() / ".config" / "recruiting-report" / "vantura-slack-users.json"

# What a human has to click if the token still can't read the directory. Printed
# once per run, and carried into the corrections alert.
SCOPE_FIX = (
    "Slack app config -> OAuth & Permissions -> User Token Scopes -> add "
    "`users:read` -> Reinstall to Workspace, then re-save the token on Lucy 2. "
    "Until that happens every NEW rep has to be added to KNOWN_USERS by hand."
)


def _load_cache() -> dict:
    try:
        return json.loads(NAME_CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — no cache yet is the normal first run
        return {}


def _save_cache(cache: dict) -> None:
    try:
        NAME_CACHE.parent.mkdir(parents=True, exist_ok=True)
        NAME_CACHE.write_text(json.dumps(cache, indent=1, sort_keys=True),
                              encoding="utf-8")
    except Exception as e:  # noqa: BLE001 — bookkeeping must never fail a run
        _log(f"  (couldn't write the name cache: {type(e).__name__})")


def resolve_names(client, ids, log=_log) -> tuple[dict, bool]:
    """Ask Slack who these posters are. Returns ({id: name}, scope_ok).

    KNOWN_USERS is hand-kept only because the reporting token has no
    `users:read` (verified 2026-07-23, re-verified 2026-08-08 — still
    missing_scope). The moment that scope is added this starts working and the
    table degrades into a cache: a new rep is named on their first sale instead
    of landing on no row until someone notices. Nothing else has to change.

    A missing scope is NOT an error — it's the status quo. It logs the fix once
    and hands back what it has.
    """
    ids = [u for u in ids if u]
    if not ids:
        return {}, True
    cache = _load_cache()
    found = {u: cache[u] for u in ids if u in cache}
    todo = [u for u in ids if u not in cache]
    if not todo:
        return found, True
    scope_ok = True
    for uid in todo:
        try:
            u = client.users_info(user=uid)["user"]
        except Exception as e:  # noqa: BLE001 — Slack errors must not kill a fill
            err = getattr(getattr(e, "response", None), "data", {}) or {}
            if err.get("error") == "missing_scope":
                scope_ok = False
                break               # every other id would fail the same way
            log(f"  users.info({uid}) failed: {type(e).__name__} — skipped")
            continue
        name = (u.get("real_name")
                or u.get("profile", {}).get("real_name")
                or u.get("profile", {}).get("display_name") or "").strip()
        if name:
            found[uid] = cache[uid] = name
            log(f"  resolved {uid} -> {name} (from Slack)")
    if found:
        _save_cache(cache)
    if not scope_ok:
        log(f"  NOTE: the token still has no `users:read`. {SCOPE_FIX}")
    return found, scope_ok


def _client():
    import certifi
    from slack_sdk import WebClient
    from automations.shared.slack_metrics_post import _load_token

    return WebClient(token=_load_token(),
                     ssl=ssl.create_default_context(cafile=certifi.where()))


# Hype that names nobody — every thread is full of it, and a reply made only of
# these is noise. Kept deliberately small: the point is to drop the obvious
# filler, not to guess which replies contain a name.
_HYPE_ONLY = re.compile(
    r"^(?:[\W\d_]|:[a-z0-9_+-]+:|lets?\s*go+|vamos+|sheesh+|damn+|w+|yes+|"
    r"fire|dawg|goat|queen|king|big|money|congrats?|welcome|more|first|"
    r"time|her|his|it'?s|the|a|to|and|for|of|my|son|beast|animal|shesh+)*$",
    re.I)


def thread_hints(client, unknown_posts, per_id: int = 6, log=_log) -> dict:
    """Candidate NAMES for posters Slack won't name for us: {id: [reply, …]}.

    Without `users:read` an unnamed id is a dead end in code — but never in the
    channel. Teammates reply to a rep's sale post shouting their name:
    "SANDYYYY", "ITS HER FIRST TIMEEEE SAMMMM", "LETS GOOO CALEB", "KANDICEEE",
    "El eman el og". That is how all eight unnamed reps were identified by hand
    on 2026-08-08, and it needs no scope beyond the channel history we already
    read. So the alert carries the evidence instead of just an opaque `U0B…`,
    and naming a rep becomes a five-second read rather than a hunt.

    Best-effort by design: a thread that won't load costs nothing.
    """
    hints: dict[str, list[str]] = {}
    for uid, tss in unknown_posts.items():
        got: list[str] = []
        for ts in tss[:2]:                    # two threads is plenty
            try:
                msgs = client.conversations_replies(
                    channel=CHANNEL[1], ts=ts, limit=40)["messages"]
            except Exception as e:  # noqa: BLE001 — evidence is a bonus, never a failure
                log(f"  (couldn't read the thread on {ts}: {type(e).__name__})")
                continue
            for m in msgs[1:]:                # [0] is the sale post itself
                txt = " ".join(html.unescape(m.get("text", "")).split())
                if not txt or "<@" in txt or _HYPE_ONLY.match(txt):
                    continue
                if txt not in got:
                    got.append(txt[:70])
            if len(got) >= per_id:
                break
        if got:
            hints[uid] = got[:per_id]
    return hints


def fetch_posts(oldest: dt.datetime, latest: dt.datetime):
    """Every top-level message in the window, parsed, plus the user directory.

    Top-level only, on purpose: thread replies in this channel are hype
    ("SHEEESHHH", emoji) — checked across a full week, no sale has ever been
    reported in a reply. (They ARE read, separately, when a poster has no name:
    see thread_hints.)
    """
    client = _client()
    raw, cursor = [], None
    while True:
        resp = client.conversations_history(
            channel=CHANNEL[1], oldest=str(oldest.timestamp()),
            latest=str(latest.timestamp()), limit=200, cursor=cursor)
        raw.extend(resp["messages"])
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break

    directory = dict(KNOWN_USERS)
    for m in raw:
        for uid, name in MENTION_RE.findall(m.get("text", "")):
            directory.setdefault(uid, name.strip())

    # Anyone still unnamed gets one shot at the Slack directory before their
    # sales go looking for a board row.
    unknown = {m.get("user") for m in raw if m.get("user")} - set(directory)
    resolved, scope_ok = resolve_names(client, sorted(unknown))
    directory.update(resolved)

    posts = []
    for m in raw:
        uid = m.get("user") or m.get("bot_id") or ""
        author = directory.get(uid) or m.get("username") or uid
        when = dt.datetime.fromtimestamp(float(m["ts"]), tz=dt.timezone.utc)
        # Slack escapes &, < and > in message text, so the office's own
        # "A&T - 21/16" tally arrives as "A&amp;T" and silently stops matching.
        posts.append(P.read_post(m["ts"], when, author, uid,
                                 html.unescape(m.get("text", "")),
                                 files=len(m.get("files") or [])))
    posts.sort(key=lambda p: float(p.ts))
    return posts, directory, scope_ok


def office_tally(posts, day: dt.date, campaign: str):
    """The last '<campaign> - N/goal' the office posted that day."""
    rx = TALLY_RE[campaign]
    best = None
    for p in posts:
        if p.author in P.BOT_AUTHORS or p.sales_day != day:
            continue
        m = rx.search(p.text)
        if m:
            best = (int(m.group(1)), p.when.astimezone(TZ).strftime("%H:%M"))
    return best


# --------------------------------------------------------------- sheet ---
def board_grid(campaign: str = "B2B"):
    """(worksheet, grid) of the campaign's own board tab (B2B -> the NDS
    board; a board not yet renamed is found under its old title). A1:P200 —
    wide enough for any roster; everything below the rep block is cut off by
    totals_row, never by the read."""
    from automations.recruiting_report.fill import open_by_key, _retry
    ws = board_ws(open_by_key(SHEET_ID), campaign)
    return ws, _retry(ws.get, "A1:P200")


def _cell(g, r, c):
    return g[r - 1][c - 1] if r - 1 < len(g) and c - 1 < len(g[r - 1]) else ""


# The per-campaign TOTAL row at the bottom of the rep list carries the SAME
# campaign label in col L as the reps do, so it has to be cut off by the start
# of the totals block — the tab's subtotal label ("AT&T NDS" / "BOX" /
# "Verizon"; the pre-rename "AT&T (B2B)" still counts), same anchor
# sales_boards/render.py uses.
TOTALS_TOP = SUBTOTAL_LABELS[MAIN_CAMPAIGN]


def totals_row(g) -> int:
    for r in range(DAY_HEADER_ROW + 1, len(g) + 1):
        if is_stat_label(_cell(g, r, NAME_COL)):
            return r
    raise SystemExit("totals block (%s … TOTAL) not found on the tab"
                     % " / ".join(SUBTOTAL_LABELS.values()))


def ensure_board_shape(sh, g, tab: str = TAB, log=_log) -> None:
    """Heal what goes stale when a human appends a rep row (Carlos 2026-09-03:
    rows 43-46 sat outside the VA's basic filter with no grid borders, so
    filtering by campaign silently skipped them). Per board tab: `g` is that
    tab's grid.

    * basic filter: header row 4 through the LAST rep row, cols B:Q — reset
      ONLY when the range is wrong, because a reset drops the active criteria.
    * borders: the rep block's solid grid, repainted every pass (idempotent).
    """
    from automations.recruiting_report.fill import _retry
    last_rep = totals_row(g) - 1
    meta = sh.fetch_sheet_metadata(
        {"fields": "sheets(properties(title,sheetId),basicFilter)"})
    sheet = next((s for s in meta["sheets"]
                  if s["properties"]["title"] == tab), None)
    if not sheet:
        return
    sid = sheet["properties"]["sheetId"]
    want = {"sheetId": sid, "startRowIndex": DAY_HEADER_ROW - 1,
            "endRowIndex": last_rep, "startColumnIndex": 1,
            "endColumnIndex": 17}
    have = sheet.get("basicFilter", {}).get("range", {})
    reqs = []
    if {k: have.get(k) for k in want} != want:
        reqs.append({"setBasicFilter": {"filter": {"range": want}}})
        log(f"board shape ({tab}): filter was rows "
            f"{have.get('startRowIndex', 0) + 1}-{have.get('endRowIndex', '?')}"
            f" — reset to {DAY_HEADER_ROW}-{last_rep} (criteria cleared)")
    side = {"style": "SOLID", "width": 1}
    reqs.append({"updateBorders": {
        "range": {"sheetId": sid, "startRowIndex": DAY_HEADER_ROW,
                  "endRowIndex": last_rep, "startColumnIndex": 0,
                  "endColumnIndex": 17},
        "top": side, "bottom": side, "left": side, "right": side,
        "innerHorizontal": side, "innerVertical": side}})
    # Sorts/inserts drag the campaign dropdown's validation below the rep
    # block, and the analytics tables' values then wear the red invalid-data
    # corner (L51-L60, Carlos 2026-09-03). Totals rows keep their campaign
    # labels; everything below TOTAL loses validation.
    reqs.append({"setDataValidation": {
        "range": {"sheetId": sid, "startRowIndex": last_rep + 3,
                  "endRowIndex": last_rep + 17,
                  "startColumnIndex": CAMPAIGN_COL - 1,
                  "endColumnIndex": CAMPAIGN_COL}}})
    _retry(sh.batch_update, {"requests": reqs})


def campaign_rows(g, campaign: str) -> dict[str, int]:
    """{normalised rep name: row} for one campaign, off THAT campaign's board
    grid (board_grid(campaign)).

    Found by the campaign label in col L, never by row number — reps are added
    and removed weekly and the tab is sorted. Stops at the totals block, whose
    rows are formula-driven and must never be written. The label check is
    kept on a single-campaign tab on purpose: a rep mis-filed onto the wrong
    board is left alone rather than written under the wrong campaign. Labels
    compare through vantura_boards.canon_campaign, so campaign "B2B" finds
    the rows that say "NDS" (today) and "B2B" (before 2026-10-03) alike.
    """
    want = canon_campaign(campaign)
    out = {}
    for r in range(DAY_HEADER_ROW + 1, totals_row(g)):
        name = _cell(g, r, NAME_COL).strip()
        if name and canon_campaign(_cell(g, r, CAMPAIGN_COL)) == want:
            out[_norm(name)] = r
    return out


def week_ok(g, day: dt.date):
    """(ok, shown, want) — is the board showing the week that CONTAINS `day`?
    `g` is the MAIN board's grid: the gold cell is typed on "NDS Sales Board"
    only (the other boards' B2 mirror it by formula).

    The board holds ONE week at a time, chosen by the gold WE cell (B2). The
    day columns are just Monday..Sunday, so nothing in them says which week
    they belong to: writing while the selector is on another week would land
    today's sales on last week's Monday, on top of real numbers.

    This matters every Monday. The 5:00am pass is closing out SUNDAY, so it
    wants the week that just ended and the board is still correct; by the 4:00pm
    pass the target is Monday itself, which needs the NEW week — so the board
    has to have rolled in between. Same rule covers both: the WE cell must be
    the Sunday of the target day's week.

    Reuses sales_boards' expected_we so this and the 5:10am post can never
    disagree about which week is current — they gate on the same cell.
    We deliberately do NOT roll the board ourselves: only some day cells are
    formulas keyed on B2, the rest are hand-typed, so flipping the selector
    would repopulate a few and leave the others stale (see sales_boards.check_we).
    """
    from automations.sales_boards.run import WE_CELL, expected_we, we_matches
    r, c = WE_CELL
    shown = str(_cell(g, r, c)).strip()
    _, want = expected_we(day)
    # we_matches, not ==: the dropdown stores 8.30 as the number 8.3.
    return we_matches(shown, want), shown, want


def day_column(g, day: dt.date):
    """Column for a weekday, found by its header text (Monday..Sunday)."""
    want = day.strftime("%A").lower()
    for c in range(FIRST_DAY_COL, LAST_DAY_COL + 1):
        if _cell(g, DAY_HEADER_ROW, c).strip().lower() == want:
            return c
    return None


def match_rep(author: str, rows: dict[str, int]):
    """Slack author -> board row key. Alias, then exact, then first+last.

    The alias is tried FIRST and the raw name AFTER it, so an alias that
    points at a row this board does not have cannot hide a rep whose own name
    is on it: "Edgar Camunez" was aliased to his old Base row "Edgar" until
    2026-10-08 and matched nothing on the Verizon board, where the row says
    "Edgar Camunez". Boards that have the alias's row behave as before.
    """
    key = _norm(author)
    cands = [key]
    if key in NAME_ALIASES:
        cands.insert(0, _norm(NAME_ALIASES[key]))
    for cand in cands:
        if cand in rows:
            return cand
        parts = cand.split()
        if len(parts) >= 2:
            for row in rows:
                rp = row.split()
                if rp and rp[0] == parts[0] and rp[-1] == parts[-1]:
                    return row
    # ONE word (the office roster: "CHACON", "SAMANTHA", "Will" -- Carlos
    # 2026-11-07 "either their first name or their last name"): the one row
    # whose first OR last name is that word. Two rows sharing it = no match,
    # reported, never guessed.
    for cand in cands:
        parts = cand.split()
        if len(parts) == 1:
            tok = parts[0]
            hits = [row for row in rows
                    if row.split() and (row.split()[0] == tok or row.split()[-1] == tok)]
            if len(hits) == 1:
                return hits[0]
            if not hits:
                # the go-by name can be a MIDDLE name on the legal-name row
                # ("JACOB" -> "Jaime Jacob Castillo", Carlos 2026-11-08)
                mid = [row for row in rows if tok in row.split()[1:-1]]
                if len(mid) == 1:
                    return mid[0]
    return None


# --------------------------------------------------------------- report --
def run_campaign(posts, g, day: dt.date, campaign: str, log=_log) -> dict:
    rows = campaign_rows(g, campaign)
    counts = P.tally(posts, day, campaign)
    col = day_column(g, day)

    matched, unmatched = {}, []
    for author, rec in sorted(counts.items()):
        key = match_rep(author, rows)
        if key:
            matched[key] = {"author": author, **rec}
        else:
            unmatched.append((author, rec))

    log("")
    log(f"--- {campaign} — {_md(day)} ---")
    if not counts:
        log("  no posts")
    agree = 0
    for key, rec in sorted(matched.items(), key=lambda kv: -kv[1]["count"]):
        row = rows[key]
        on_board = str(_cell(g, row, col)).strip() if col else ""
        same = on_board == str(rec["count"])
        agree += same
        if same:
            delta = ""
        elif on_board.isdigit() and rec["count"] <= int(on_board):
            # The board is ahead of what was posted — kept, never lowered.
            delta = f"   <- board has {on_board}, KEPT (we only raise)"
        else:
            delta = f"   <- board has {on_board or '(blank)'}"
        log(f"  {_cell(g, row, NAME_COL):<28} {rec['count']:>2}"
            f"  ({len(rec['posts'])} post(s){', roster' if rec.get('roster') else ''}){delta}")
        for f in dict.fromkeys(rec["flags"]):
            log(f"      ! {f}")
    for author, rec in unmatched:
        # Two very different problems, and telling them apart matters. A NAME
        # we can't place on the board is a board question. A raw "U0B8VSF1RBM"
        # is a hole in KNOWN_USERS — the rep is real, sold, and their row reads
        # 0. That is exactly how Monica Hernandez lost 7/28 and 7/30: the line
        # below said "NOT A BOX REP: U0B8VSF1RBM" and nobody can read an id.
        if any(p.author == p.author_id for p in rec["posts"]):
            log(f"  !! UNKNOWN SLACK USER {author} — {rec['count']} {campaign} "
                f"sale(s), IN THE TOTAL BUT ON NO REP'S ROW")
            log("      Slack gave no name for this id. Open one of the posts "
                "below in Slack: the thread replies shout the rep's name. Then "
                "add the id to KNOWN_USERS in this file.")
        else:
            log(f"  ! NOT A {campaign} REP ON THE BOARD: {author} — "
                f"{rec['count']}")
        for p in rec["posts"]:
            log(f"      {p.when.astimezone(TZ).strftime('%H:%M')}  {p.excerpt}")

    # A post with no words at all — a photo of the contract and nothing typed
    # (Edgar Camunez, Verizon, 2026-10-07 18:32: Carlos confirmed he simply
    # forgot to write the post). There is nothing to count and nothing is
    # written; the board keeps whatever the manager typed, because the fill
    # only ever raises. Said out loud so the day's numbers can be traced, and
    # only for THIS board's reps — a rep sits on one board, so the note lands
    # under their own campaign.
    for p in posts:
        if p.sales_day != day or p.text.strip() or not p.files:
            continue
        key = match_rep(p.author, rows)
        if key:
            log(f"  ! {campaign} post with no text/count from "
                f"{_cell(g, rows[key], NAME_COL)} "
                f"({p.when.astimezone(TZ).strftime('%H:%M')}, {p.files} "
                f"file(s), no words) — nothing counted; board number kept")

    total = sum(r["count"] for r in matched.values()) \
        + sum(r["count"] for _, r in unmatched)
    log(f"  {'TOTAL':<28} {total:>2}   ({agree}/{len(matched)} reps already "
        f"agree with the board)")

    # The other direction: the board credits a rep who posted nothing. Sales do
    # reach the board by routes that are not this channel (Edgar Camunez,
    # Charley Perez, Giovanni Monreal all did) — EXPECTED, and they stand
    # (Megan 2026-07-23). Listed only so the day's numbers can be traced.
    if col:
        kept = [_cell(g, row, NAME_COL) for key, row in
                sorted(rows.items(), key=lambda kv: kv[1])
                if key not in matched
                and str(_cell(g, row, col)).strip().isdigit()
                and int(str(_cell(g, row, col)).strip()) > 0]
        if kept:
            log(f"  kept as-is (on the board, didn't post): {', '.join(kept)}")

    tal = office_tally(posts, day, campaign)
    if tal:
        log(f"  office's own tally post ({tal[1]}): {tal[0]} — "
            f"{'matches' if tal[0] == total else 'DIFFERS'}")

    return {"day": day, "campaign": campaign, "col": col, "rows": rows,
            "matched": matched, "unmatched": unmatched, "total": total}


def fill_plan(g, result):
    """(rep, a1, current, new, note) for every cell that would change.

    THE FILL ONLY EVER RAISES A NUMBER (Megan 2026-07-23). Some sales reach
    the board by a route that is not this channel — Edgar Camunez, Charley
    Perez and Giovanni Monreal all carried board numbers with no matching
    post — and those stand. A rep is overwritten only when they post a HIGHER
    count than the board already has. So the day climbs through the evening
    passes and can never regress: a deleted post, a rep who reposts with a
    lower counter, or a hand-entered figure we can't see are all safe.
    """
    from gspread.utils import rowcol_to_a1
    col = result["col"]
    if not col:
        return []
    plan = []
    for key, rec in result["matched"].items():
        row = result["rows"][key]
        cur = str(_cell(g, row, col)).strip()
        new = rec["count"]
        note = ""
        if cur.isdigit():
            if new <= int(cur):
                continue                      # never lower what's there
        elif cur:
            # A non-numeric marker (X = didn't work, T = terminated). They
            # posted a sale, so the number wins — but say so, because a
            # terminated rep posting is worth a human look.
            note = f"  (replaces marker {cur!r})"
        plan.append((_cell(g, row, NAME_COL), rowcol_to_a1(row, col),
                     cur or "(blank)", str(new), note))
    return plan


# Campaigns whose board SaraPlus owns outright: the Slack posts are read and
# counted for the log, but never written. Carlos 2026-11-03: the NDS board
# said 12 for Monday 11/2, SaraPlus said 10 ("we did 10") — the two extra
# were Eduardo's "NL 1 / NL 2 BYOD" post, raised here by this fill at 9pm,
# which SaraPlus never showed and vantura_nds_sara leaves alone (a rep absent
# from Sara is LEFT as-is). So for NDS the board = SaraPlus, nothing else.
# The campaign key for the NDS board is still "B2B" (vantura_boards.tab_for).
SARA_OWNED = ("B2B",)


def slack_fill_campaigns(campaigns, log=_log):
    """`campaigns` minus the SaraPlus-owned ones, said in the log."""
    owned = [c for c in campaigns if c in SARA_OWNED]
    if owned:
        log(f"{', '.join(owned)} board is filled from SaraPlus "
            f"(vantura_nds_sara) — Slack posts counted, not written")
    return [c for c in campaigns if c not in SARA_OWNED]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", help="sales day (YYYY-MM-DD); default yesterday")
    ap.add_argument("--week", action="store_true",
                    help="every day from Monday through the target day")
    ap.add_argument("--campaign", choices=[c.name for c in P.CAMPAIGNS],
                    action="append",
                    help="limit to one campaign (repeatable); default all")
    ap.add_argument("--fill", action="store_true",
                    help="plan the board write (dry-run without --yes)")
    ap.add_argument("--yes", action="store_true", help="actually write")
    a = ap.parse_args(argv)

    campaigns = a.campaign or [c.name for c in P.CAMPAIGNS]
    off = [c for c in campaigns if not board_on(c)]
    if off:
        _log(f"{', '.join(off)} board switched off (vantura_boards.OFF_BOARDS) "
             "— not filled")
        campaigns = [c for c in campaigns if board_on(c)]
    campaigns = slack_fill_campaigns(campaigns, _log)
    now = dt.datetime.now(TZ)
    today = now.date()
    if a.date:
        end = dt.date.fromisoformat(a.date)
    else:
        # Which day the run is FOR, from the clock. The evening passes
        # (4-9pm) keep the day in progress current; the 5am pass closes out
        # the day before, sweeping up sales posted after the last evening run.
        # Reps start posting ~10:45am ("LINE UP"), so anything earlier than
        # OFFICE_DAY_START is finishing yesterday, not starting today.
        end = today if now.hour >= OFFICE_DAY_START else today - dt.timedelta(days=1)
        _log(f"no --date given; at {now.strftime('%H:%M')} that means "
             f"{_md(end)}")
    days = [end]
    if a.week:
        monday = end - dt.timedelta(days=end.weekday())
        days = [monday + dt.timedelta(days=i)
                for i in range((end - monday).days + 1)]

    # Pull a day either side so late posts and YESTERDAY tags land right.
    lo = dt.datetime.combine(days[0] - dt.timedelta(days=1), dt.time(0), tzinfo=TZ)
    hi = dt.datetime.combine(days[-1] + dt.timedelta(days=1), dt.time(12), tzinfo=TZ)
    _log(f"reading {CHANNEL[0]} {lo.date()} .. {hi.date()}")
    posts, directory, scope_ok = fetch_posts(lo, hi)
    by_camp = {c: sum(1 for p in posts if p.campaign == c) for c in campaigns}
    _log(f"{len(posts)} messages, {directory and len(directory)} known users, "
         + ", ".join(f"{k} {v}" for k, v in by_camp.items()) + " sale posts")

    # One grid per campaign — each off its own board tab. The week gate and
    # the Monday roll note read the MAIN board (the gold cell lives there).
    boards = {c: board_grid(c) for c in campaigns}          # c -> (ws, grid)
    g = boards["B2B"][1] if "B2B" in boards else board_grid("B2B")[1]
    results = [run_campaign(posts, boards[c][1], d, c)
               for d in days for c in campaigns]

    # A poster we can't name sells into the day TOTAL but onto NO rep's row, and
    # the 5:10am board post renders that hole. It used to be a log line nobody
    # reads (that is how Monica lost 7/28 and 7/30, and how five BOX reps lost a
    # whole week in August). Now it goes where every other report's problems go.
    unknown_sales = sorted({
        (author, res["campaign"], rec["count"])
        for res in results for author, rec in res["unmatched"]
        if any(p.author == p.author_id for p in rec["posts"])})
    if unknown_sales:
        # Pull the thread hype for each unnamed id so the alert can say WHO,
        # not just which id. Done here (not in the alert) because it needs the
        # Slack client and the posts, and so the log carries it too.
        unknown_posts = {}
        for res in results:
            for author, rec in res["unmatched"]:
                for p in rec["posts"]:
                    if p.author == p.author_id:
                        unknown_posts.setdefault(author, []).append(p.ts)
        hints = thread_hints(_client(), unknown_posts)
        for uid, lines in hints.items():
            _log(f"  thread on {uid}'s post says: " + " | ".join(lines))
        if a.fill and a.yes:
            from automations.vantura_slack_sales import alert
            alert.alert_unknown_posters(unknown_sales, scope_ok, hints=hints)
    elif a.fill and a.yes:
        # Every sale landed on a rep's row — close the unknown-poster thread if
        # one is open. It is closed HERE, not on the run's exit code: a run can
        # finish clean and still have an unnamed poster, so the two conditions
        # can't share a signal (Eve 2026-08-14).
        from automations.vantura_slack_sales import alert
        alert.resolve_unknown()

    skipped = [p for p in posts if p.skipped and p.sales_day in days]
    if skipped:
        _log("")
        _log("not counted (looked like a sale, read as chatter):")
        for p in skipped:
            _log(f"  {p.author} {p.when.astimezone(TZ).strftime('%m/%d %H:%M')}"
                 f" — {p.excerpt}")

    if not a.fill:
        return 0

    from automations.recruiting_report.fill import _retry
    _log("")
    held, held_days = False, set()
    for res in results:
        # GATE: never write into a week the board isn't showing.
        ok, shown, want = week_ok(g, res["day"])
        if not ok:
            held = True
            held_days.add(res["day"])
            _log(f"{res['campaign']} {_md(res['day'])}: WRONG WEEK — holding. "
                 f"The gold WE cell reads {shown!r} but {_md(res['day'])}'s "
                 f"sales belong to week {want!r}. Roll the board (set B2 to "
                 f"{want}) and re-run; writing now would overwrite the "
                 f"previous week's column.")
            continue
        if res["col"] is None:
            _log(f"{res['campaign']} {res['day']}: no column for that weekday "
                 "on the tab — nothing written")
            continue
        ws, cg = boards[res["campaign"]]
        plan = fill_plan(cg, res)
        _log(f"{res['campaign']} {_md(res['day'])} — {len(plan)} cell(s) "
             f"would change on {ws.title!r}:")
        for rep, a1, cur, new, note in plan:
            _log(f"  {a1}  {rep:<28} {cur} -> {new}{note}")
        if not a.yes:
            continue
        if plan:
            _retry(ws.batch_update,
                   [{"range": a1, "values": [[int(new)]]}
                    for _rep, a1, _cur, new, _note in plan])
            _log(f"  wrote {len(plan)} cell(s)")
    if a.yes:
        for ws, cg in boards.values():
            ensure_board_shape(ws.spreadsheet, cg, ws.title)
    if not a.yes:
        _log("DRY RUN — re-run with --yes to write")

    # A held day that is ALREADY PAST is not self-healing, and the alert used to
    # promise the opposite ("the next hourly pass picks it up on its own"). The
    # 4-9pm passes only ever fill the day IN PROGRESS, and the 5:00am pass only
    # closes out the day before it — so nothing ever comes back for Tuesday once
    # Wednesday has started. Tue 8/18 was filled two days late for exactly this
    # reason (Eve 2026-08-19). Machine-readable so alert.py can carry it into
    # the Slack post.
    if held_days:
        _log("")
        for d in sorted(held_days):
            _log(f"HELD DAY: {d.isoformat()}")
        stale = [d for d in sorted(held_days) if d < today]
        if stale:
            _log("NOT SELF-HEALING — no later pass returns to a day that is "
                 "already past. Once the board is rolled, each of these needs "
                 "its own run:")
            for d in stale:
                _log(f"  lucy rerun vantura_slack_sales --date {d.isoformat()}"
                     f' --machine "Lucy 2"')

    # Monday, log only. The 5:00am pass runs on LAST week's board on purpose (it
    # is closing out Sunday); the roll to the new week is com.alphalete.vantura-
    # week-roll-mon on Lucy 2, which fires 05:15 and rolls once the 05:10 post
    # delivers (08:20 at the latest). This pass ALWAYS runs before that, so a
    # Slack reminder here fired every Monday for a board that was about to roll
    # itself — and it told people to pick B2 from the dropdown, the exact hand
    # roll that broke 2026-08-17 and 08-24 (Eve 2026-09-21). If the roll really
    # fails, the 4:00pm pass holds and the HOLD alert names the fix.
    if not a.date and today.weekday() == 0 and now.hour < OFFICE_DAY_START:
        from automations.sales_boards.run import WE_CELL, expected_we
        shown = str(_cell(g, *WE_CELL)).strip()
        _, new_we = expected_we(today)      # Sunday of the week starting today
        if shown != new_we:
            _log("")
            _log(f"ROLL PENDING: the board reads WE {shown!r} — right for this "
                 f"pass, which is closing out Sunday. The Monday week_roll "
                 f"(Lucy 2) moves it to {new_we!r} before the 4:00pm pass "
                 f"fills {_md(today)}.")

    # The afternoon wrote into a rolled board: close any ROLL DUE thread left
    # from before the reminder was retired. No-op when nothing is open.
    if a.fill and a.yes and not held and now.hour >= OFFICE_DAY_START:
        from automations.vantura_slack_sales import alert
        alert.resolve_roll()
    # 75 = EX_TEMPFAIL, the same hold code sales_boards uses for a wrong-week
    # board. The next pass retries; nothing was written.
    return 75 if held else 0


if __name__ == "__main__":
    sys.exit(main())
