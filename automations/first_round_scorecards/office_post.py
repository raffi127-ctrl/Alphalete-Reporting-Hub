"""1st Round Scorecards -- one scorecard per office, in that office's recruiting channel.

Rafael via Camila, 2026-10-07: "post a scorecard of each office in the slack
of that office with the score and the feedback of the day". Eve: the office's
recruiting channel; the sample goes first to a group DM with Rafael, Camila
and Eve.

One THREAD per office per day, after the day's audits are done: just the
title up top (Rafael, 2026-10-09: "less verbiage on the title of the thread,
and more instead of the thread"), the office's average + everyone's score as
the first reply, then one reply per interviewer (lowest score first, Eve
2026-10-08), each with that day's red flags, most
missed must-dos, 2 coaching tips (her latest interview) and a link to every
full audit. #ars-recruiting-numbers keeps the per-interview detail.

Read from the audit docs (board.scores), so the post shows exactly what the
board and the docs say, names already merged ('Same person?' tab).

    python -m automations.first_round_scorecards.office_post --date 2026-10-06            # print only
    python -m automations.first_round_scorecards.office_post --date 2026-10-06 --sample   # group DM Raf+Camila+Eve
    python -m automations.first_round_scorecards.office_post --date 2026-10-06 --post     # the office channels
    python -m automations.first_round_scorecards.office_post --date 2026-10-08 --restyle carlos  # re-format a posted thread (or: all)
    python -m automations.first_round_scorecards.office_post --date 2026-10-20 --only khalil --post  # one office's thread only (backfill)

run.py posts the day by itself once LIVE is on (after Eve's OK to the sample).
An office with no channel here is left out (printed), it still has
#ars-recruiting-numbers.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
import time
from pathlib import Path
from typing import Dict, List

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.first_round_scorecards import board, day_pdf, fathom

# run.py posts to the office channels after the day's post only while this is
# on. Rafael + Camila OK'd the sample (Eve, 2026-10-08): live for every office.
LIVE = True
SAMPLE_TO = ("U045Z8N0ZQC",       # Rafael Hidalgo
             "U07FWSYP3NV",       # Camila Hornos Kraschinsky
             "U088E2KJEV8")       # Eve (Evelyn)
# Office (the owner in Camila's ZOOMS INFO tab, as the audit doc's "Office:"
# says it) -> that office's recruiting channel. lucy_reporting (U0BCG8F9B5Z)
# must be IN the channel: they're private, a post without her = channel_not_found.
# A new office = one line here + invite Lucy.
CHANNELS: Dict[str, str] = {
    # Aya Al-Khafaji OFF 10/28 (Camila: "we dont work with Aya anymore")
    "Carlos Hidalgo": "C09L1S3MQ1E",          # #carlos-hidalgo-office-recruiting-11580
    "Colten Wright": "C0AUAPMEF37",           # #colten-wrights-office-recruiting-14733
    "Cyrus Wade": "C0AUC4PAF2A",              # #cyrus-wade-office-recruiting-22815
    "Drew Tepper": "C0C532LA6JY",             # #drew-tepper-recruiting-22583
    "Eveliz Wright": "C0C8MSC33S6",           # #18404-south-shore-consulting-group-inc-eveliz-wright (Camila 10/29)
    "Geoge Delgado": "C0CBZ93BHE0",           # #22477-skyline-elite-inc-george-delgado (Camila 12/23; was C0C81LUN0KS; ZOOMS INFO spells it Geoge)
    "George Delgado": "C0CBZ93BHE0",
    "Haytham Nagi": "C0AUUSCSEV7",            # #haytham-nagi-office-recruiting-22524
    "Isaiah Revelle": "C0AU0G0K2DD",          # #isaiah-revelle-office-recruiting-19717
    "Jacob Dover": "C0B9N1WDBB8",             # #jacob-dover-office-recruiting-23607
    "Jairo Ruiz": "C0C69Q2QWF4",              # #jairo-ruiz-recruiting-21270
    "Jamis Garay": "C0AJNRR4ZC7",             # #jamis-office
    "Max Amed": "C0AH5G7SY66",                # #maxamad-adens-office-recruiting-23066
    "Rafael Hidalgo": "C0AUAS88FGW",          # #rafs-office-recruiting-11280 (all 3 funnels)
    "Raf Hidalgo 2nd funnel": "C0AUAS88FGW",
    "Raf Hidalgo 3rd funnel": "C0AUAS88FGW",
    "Rashad Reed": "C0BEWHY5KQ9",             # #23411-elevate-specialized-acquisitions-inc-rashad-reed (Camila 12/23; was C0APEHLHDD2)
    "Roshan Ahmad": "C0AUUT7JH33",            # #roshan-amin-ahmads-office-recruiting-19833
    "Ryan McSpadden": "C0794R5TLG5",          # #ryan-mcspaddens-office-recruiting-22820
    "Salik Mallick": "C0C1VT19BEX",           # #salik-haque-office-recruiting-21328 (old C05BPNNJGE7 = "dont use", 10/28)
    "Samuel Acay": "C0C6YEBS550",             # #samuel-acay-recruiting
    # Eve, 2026-10-07 (the channels where Camila filed each script)
    "Blue Mendoza": "C0BF3GWFJ73",
    "Christopher Williams": "C0AUE5NCE90",
    "Cody Cannon": "C0ATYN2L73R",
    "David Robinson": "C0C4WPPHD99",          # Dana Iverson's office
    "Ellen Dent": "C0BFQSP25T7",
    "JC Pascual": "C0AUG01KCN6",
    "Joe Logan": "C0AT40DEA3G",
    "Juan Botero": "C0BEULL42LA",
    "Steve McElwee": "C0AUCJ65UFP",
    "Tre Mitchell": "C0AUG0B5SKC",            # Lamar (Tre) Mitchell
    "Nii Tagoe": "C0AVA8LSGLQ",               # #23275-next-horizon-group-inc-nii-tagoe (Eve, 2026-10-08)
    # Camila 2026-10-19 (ZOOM 7, Kalkan Marketing)
    # C0C6HKZ63EK (24153 room) renamed #old-omar-dont-use 2026-11-05 (Raf)
    "Omar Mohammad": "C0CEZ64FYM6",           # #24232-kalkan-marketing-inc-omar-mohamad
    # Eve 2026-10-21 (no script of their own yet -> graded on Rafael's)
    "Luke Baldwin": "C0AUUSV77TK",            # #20958-takeoff-enterprises-inc-2nd-luke-baldwin
    "Mercy Ohiokhai": "C0BLZTZKDDE",          # #23888-mercel-management-inc-mercy-ohiokhai
    "Jennifer Figueroa": "C0AU0G3M2NT",       # #23132-figspire-management-inc-jennifer-figueroa
    "Miguel Zaragoza": "C0C74FUGXP0",         # #24145-nobilis-marketing-group-inc-miguel-zaragoza
    "Joshua Ghorbani": "C0C6AMLDQBY",         # #joshua-ghorbani-office
    # Megan 2026-10-27: his Zoom was audited all along, the office post skipped
    # him for want of this line. Same channel as his applicant-push to-dos.
    "Khalil Mansour": "C0AUKHN120L",          # #11901-alphalete-management-group-inc-khalil-mansour
    # Eve 2026-10-28: audited, no office post. Same channels as their ad photo
    # threads (ad_photo_threads/config.py), so Lucy is already in them.
    "Kash Rai": "C08U6GCS7SB",                # #kash-rai-office-recruiting-22177
    "Atef Choudhury": "C0B85KRS5FU",          # #atef-choudhury-office-recruiting-23467
    "José Velazquez": "C0AU9JBCJGK",          # #jose-velasquez-office-recruiting-22434
    # Camila added Eve 10/28, Lucy invited the same day
    # Andre Burton (C0BHQJ9GB29) out 2026-12-09: office 22041 closed (Eve).
    "Frank Matos": "C0C6BT2CZT3",             # #frank-matos-recruiting
    "Nicolas Lujan": "C0C2W413YJ3",           # #nicolas-lujan-interviews
    "Hasan Salame": "C0CMLPE743G",            # #24337-ascend-elite-marketing-inc-hasan-salame (was C0CAZ17H5NF, gone 12/01; Lucy added 12/01)
    # Eve 2026-11-23: audited since 11/11-ish, never posted to their own room.
    # Same channels their ad photo threads read (Lucy already in them). Not in
    # grade.OFFICES on purpose: no script of their own yet -> Rafael's (Eve),
    # and script_watch leaves them alone until they get an OFFICES entry.
    "Algemar Kennel": "C0CPJ333UQ7",          # #24362-algemar-kennel-24362 since 12/7 (was C0CFLK9MK4H) (Se7en Summit, El Paso)
    "Vincent Dodson": "C0CGSERGH9T",          # #24332-relevant-specialized-connections-inc-vincent-dodson (was C0CDETE7Z61, gone 11/23)
}
# Several ZOOMS INFO owners, one office: one post, under this name
SAME_OFFICE = {"Raf Hidalgo 2nd funnel": "Rafael Hidalgo",
               "Raf Hidalgo 3rd funnel": "Rafael Hidalgo",
               "Rafael Hidalgo 2nd Funnel": "Rafael Hidalgo",   # RAF 2nd/3rd FUNNEL columns (10/28)
               "Geoge Delgado": "George Delgado",
               "Salik Malik": "Salik Mallick",                  # ZOOMS INFO spelling
               # as the ARS Recordings web says them (the uploads, 2026-12-21)
               "Joseph Logan": "Joe Logan",
               "Jose Velazquez": "José Velazquez",
               "Max Aden": "Max Amed",                          # Maxamad Aden, 23066
               "Nii Teiko": "Nii Tagoe",                        # Next Horizon Group, 23275
               "Omar Mohammed": "Omar Mohammad"}                # Kalkan Marketing, 24232
# Rafael via Camila, 2026-12-01: the owner tagged on the day's thread, with the
# Fathom link of every interview, so they can watch them. Office -> owner's
# Slack ID. Raf's first pick: Isaiah. A new office = one line here.
# Camila, 2026-12-01: "I prefer for Perla and I to have the scores, but not
# the interviewers". The office threads (interviewers read them) show the
# feedback with NO score, color or ranking; #ars-recruiting-numbers (the
# summary + per-interview posts) and the board keep the scores.
# Megan, 2026-12-14: "their grades should also be shown on the cards posted in
# the recruiting chats" -- scores back on in the office threads: the overview's
# averages, each reply's note, and the PDF's score ring + tab scores. Off again
# = False here (the no-score format is kept and tested).
SHOW_SCORES = True

# Megan, 2026-12-10: "These grade cards should be going into the ICD recruiting
# channels as well in this new format, so they're easier for everyone to read."
# Each interviewer's reply is her day PDF -- only this office's interviews, and
# no scores while SHOW_SCORES is off -- with their name and the Fathom links as
# its note (the owner is tagged for the recordings; links don't click inside
# Slack's PDF viewer). No PDF (the day's grades aren't on this machine, one of
# her interviews can't be matched, or it can't be drawn) = the text card.
OFFICE_PDF = True
# run.py keeps each posted grade here (run._day_rows), on the Lucy that grades
DAY_ROWS_DIR = Path(__file__).resolve().parents[2] / "output" / "first_round_scorecards" / "day_rows"
PDF_DIR = Path(__file__).resolve().parents[2] / "output" / "first_round_scorecards" / "pdf_office"
# Owners who asked not to be tagged; their thread keeps the recording links.
NO_TAG = {"Rafael Hidalgo"}          # Raf 2026-12-26: "Can I stop getting tagged"
# Eve 2026-12-02: every owner, not just Isaiah. IDs from resources/owner-slack-ids.md
# (Eve confirmed Blue, Juan, Ellen, Mercy and Dana the same day). Left out on
# purpose: Andre Burton (Eve: office probably closed, no tag).
FATHOM_LINKS: Dict[str, str] = {
    "Isaiah Revelle": "U05TRK2LV33",
    "Rafael Hidalgo": "U045Z8N0ZQC",
    "Carlos Hidalgo": "U046G04P5LG",
    "Colten Wright": "U047M3AAN0G",
    "Cyrus Wade": "U06A1QA642X",
    "Drew Tepper": "U089H518M40",
    "Eveliz Wright": "U048WU3EUFJ",
    "George Delgado": "U067396TM18",          # the account he uses in C0CBZ93BHE0 (Eve 12/23); U0C93NP6WJC isn't in it
    "Haytham Nagi": "U0740MXJFFC",
    "Jacob Dover": "U08M5S3BVMF",
    "Jairo Ruiz": "U0BVCKR63CK",
    "Jamis Garay": "U0AK99W6LR0",
    "Max Amed": "U09SDDHGWQH",
    "Rashad Reed": "U08LSELFTDW",
    "Roshan Ahmad": "U066B1ZUT4J",
    "Ryan McSpadden": "U046QJGBT99",
    "Salik Mallick": "U048NEC1S3Y",
    "Samuel Acay": "U0BV4FKFZ25",
    "Christopher Williams": "U0BH0UFLKJ5",
    "Cody Cannon": "U06JC024Y2U",
    "JC Pascual": "U0BQ1AZNUNB",
    "Joe Logan": "U0B5PM6MR5E",
    "Steve McElwee": "U07UML6M3EY",
    "Tre Mitchell": "U07TYS3V32A",
    "Nii Tagoe": "U0B7063T771",
    "Omar Mohammad": "U0C144X8SBD",
    "Luke Baldwin": "U0B7HR6TVEE",
    "Jennifer Figueroa": "U08390TSW02",
    "Miguel Zaragoza": "U0BQLCVB2BW",
    "Joshua Ghorbani": "U0C5X9CR9T9",
    "Khalil Mansour": "U045F9JCPJT",
    "Kash Rai": "U046XBPN0G2",
    "Atef Choudhury": "U06E0GV0RNH",
    "José Velazquez": "U07K1FNKRLY",
    "Frank Matos": "U089GE0HG1H",
    "Nicolas Lujan": "U0C3DDY4D2M",
    "Hasan Salame": "U09DS6TJETF",
    "Algemar Kennel": "U09MXMU76MB",
    "Vincent Dodson": "U09K1SXDZK2",
    "Blue Mendoza": "U09FWNPA9RN",
    "Juan Botero": "U0BQ1B7S1JT",
    "Ellen Dent": "U0AV7DPC5B8",
    "Mercy Ohiokhai": "U0BTU765Q30",
    "David Robinson": "U0C04K0KQ91",    # Dana Iverson, the owner of this office
}
LEDGER = Path(__file__).resolve().parents[2] / "output" / "first_round_scorecards" / "posted.json"
# ~30 threads + ~40 replies in one go: the first v2 sample (10/8) hit Slack's
# 'ratelimited' halfway. Wait out Retry-After, and pace the posts and deletes.
PAUSE_S = 1.2


def _client():
    """Lucy's user token on purpose (lucy_reporting), like the day's post,
    retrying when Slack rate-limits."""
    from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    client.retry_handlers.append(RateLimitErrorRetryHandler(max_retry_count=6))
    return client


def _say(client, **kw):
    time.sleep(PAUSE_S)
    return client.chat_postMessage(unfurl_links=False, unfurl_media=False, **kw)


def _drop(client, channel: str, ts: str) -> None:
    time.sleep(PAUSE_S)
    client.chat_delete(channel=channel, ts=ts)


def office_name(office: str) -> str:
    return SAME_OFFICE.get(office, office)


def emoji(score: int) -> str:
    """Camila's board colors (2026-10-05): under 50 red, 50 blue, over 50 green."""
    return "🔴" if score < 50 else ("🔵" if score == 50 else "🟢")


def _doc_url(doc_id: str) -> str:
    return f"https://docs.google.com/document/d/{doc_id}/edit"


def _top(labels: List[str], n: int = 3) -> str:
    return ", ".join(board._tally(labels).split(", ")[:n])


def by_office(rows: List[Dict], day: dt.date) -> Dict[str, List[Dict]]:
    """{office: that day's audit rows, oldest first}. Rows without an office
    (a Zoom not in ZOOMS INFO) can't be placed and are left out."""
    out: Dict[str, List[Dict]] = {}
    for r in sorted(rows, key=lambda r: r.get("time") or ""):
        if r.get("date") == day.isoformat() and r.get("score") is not None and r.get("office"):
            out.setdefault(office_name(r["office"]), []).append(r)
    return out


DIVIDER = "━━━━━━━━━━━━━━━━━━━━"


def _plural(n: int) -> str:
    return f"{n} interview{'s' if n != 1 else ''}"


def interviewers(rows: List[Dict], *, by_score: bool = True) -> List[tuple]:
    """[(name, average, her rows)] lowest average first (Eve, 2026-10-08: the
    weak ones are what to see first); an unnamed Zoom goes last. by_score=False
    (office threads without scores): by name, so the order ranks no one."""
    people: Dict[str, List[Dict]] = {}
    for r in rows:
        people.setdefault(r["interviewer"], []).append(r)
    out = [(n, board._avg([int(r["score"]) for r in mine]), mine) for n, mine in people.items()]
    return sorted(out, key=lambda p: (bool(board._NOT_A_PERSON.match(p[0])),
                                      p[1] if by_score else 0, p[0]))


def office_people(rows: List[Dict]) -> List[tuple]:
    """interviewers() in the order the office thread shows them."""
    return interviewers(rows, by_score=SHOW_SCORES)


def head_text(office: str, day: dt.date, *, sample: bool = False) -> str:
    """The thread's parent: the title alone (Rafael, 2026-10-09: "less
    verbiage on the title of the thread, and more instead of the thread").
    A FATHOM_LINKS office also tags its owner on a 2nd line (a plain name in
    the sample, so the owner isn't pinged by a test)."""
    title = f"📋 *1st Round Scorecards — {office}'s office — {day:%a} {day.month}/{day.day}*"
    uid = FATHOM_LINKS.get(office)
    if not uid:
        return title
    if office in NO_TAG:
        return f"{title}\nToday's interview recordings are in the thread 🎥"
    who = f"@{office}" if sample else f"<@{uid}>"
    return f"{title}\n{who} today's interview recordings are in the thread 🎥"


OVERVIEW = "_overview"      # the overview reply's name in posts() and the ledger
OVERVIEW_START = "Office average"
OVERVIEW_NO_SCORE = "Today's 1st rounds"
OVERVIEW_STARTS = (OVERVIEW_START, OVERVIEW_NO_SCORE)


def overview_text(rows: List[Dict]) -> str:
    """The thread's first reply: the office's day at a glance, one interviewer
    per line, lowest first (Carlos Hidalgo, 2026-10-09: "spaced out more")."""
    if not SHOW_SCORES:
        lines = [f"{OVERVIEW_NO_SCORE}: *{_plural(len(rows))}*", ""]
        lines += [f"• {n} — {_plural(len(mine))}" for n, _, mine in office_people(rows)]
        return "\n".join(lines)
    avg = board._avg([int(r["score"]) for r in rows])
    lines = [f"{OVERVIEW_START}: *{avg}/100* {emoji(avg)}  ·  {_plural(len(rows))}", ""]
    lines += [f"{emoji(a)}  {n} — *{a}*" for n, a, _ in interviewers(rows)]
    return "\n".join(lines)


def _bullets(tally: str) -> List[str]:
    return [f"• {t}" for t in tally.split(", ")]


def person_text(name: str, avg: int, mine: List[Dict]) -> str:
    """One interviewer's scorecard = one reply in the thread, behind a divider.
    Each section is its own block, one item per line, a blank line between."""
    top = (f"*{name}* — {avg}/100 {emoji(avg)}  ·  {_plural(len(mine))}" if SHOW_SCORES
           else f"*{name}* — {_plural(len(mine))}")
    blocks = [[DIVIDER, top]]
    flags = [f for r in mine for f in r.get("flags") or []]
    missed = [m for r in mine for m in r.get("missed") or []]
    if flags:
        blocks.append(["🚩 *Red flags*"] + _bullets(_top(flags)))
    if missed:
        blocks.append(["❌ *Most missed*"] + _bullets(_top(missed)))
    tips = next((r["coaching"] for r in reversed(mine) if r.get("coaching")), [])
    if tips:
        tips = [f"• {day_pdf._you(board._first_sentence(t))}" for t in tips[:2]]
        # a blank line between tips too: each is a long sentence
        blocks.append(["💡 *Feedback*"] + [x for t in tips for x in ("", t)][1:])
    audits = [f"<{_doc_url(r['doc'])}|{t}>" for r, t in zip(mine, _times(mine)) if r.get("doc")]
    if audits:
        blocks.append(["📄 *Full audits:*  " + "  ·  ".join(audits)])
    if videos_line(mine):
        blocks.append([videos_line(mine)])
    return "\n\n".join("\n".join(b) for b in blocks)


def _clock(hhmm: str) -> str:
    if not hhmm:
        return "audit"
    return dt.datetime.strptime(hhmm, "%H:%M").strftime("%I:%M %p").lstrip("0")


def _times(mine: List[Dict]) -> List[str]:
    """What each interview's link says: its time, or "Interview 2" for an
    uploaded file nobody knows the time of (its 8 AM is made up)."""
    return [f"Interview {i}" if r.get("no_clock") else _clock(r.get("time"))
            for i, r in enumerate(mine, 1)]


def videos_line(mine: List[Dict]) -> str:
    """The links to her recordings; "" = none. Uploaded ones are in Drive."""
    links = [(r["fathom"], t) for r, t in zip(mine, _times(mine)) if r.get("fathom")]
    if not links:
        return ""
    label = "Recordings" if any("drive.google" in u for u, _ in links) else "Fathom recordings"
    return f"🎥 *{label}:*  " + "  ·  ".join(f"<{u}|{t}>" for u, t in links)


def add_fathom(rows: List[Dict], day: dt.date, meetings=None, doc_link=None) -> None:
    """Put each FATHOM_LINKS office's Fathom share link on its audit rows
    (r['fathom']). The audit doc's text has no link in it, so the day's
    recordings are matched by owner (ZOOMS INFO, as run.py does) + start
    minute -- the doc's name carries the same start time. Only fetched when
    a FATHOM_LINKS office interviewed that day; no match = no link."""
    want = [r for r in rows if r.get("date") == day.isoformat()
            and office_name(r.get("office") or "") in FATHOM_LINKS]
    if not want or all("fathom" in r for r in want):
        return
    if meetings is None:
        from automations.first_round_scorecards import zooms
        meetings = fathom.meetings_on(day)
        for m in meetings:
            m["owner"] = zooms.owner(m, fathom.start_ct(m))
    links = {}
    for m in meetings:
        url = m.get("share_url") or m.get("url")
        if url and m.get("owner"):
            links[(office_name(m["owner"]), fathom.start_ct(m).strftime("%H:%M"))] = url
    # An uploaded recording (uploaded.py) can share its office and minute with
    # someone else's Fathom one (Raf's rooms run at once): there only the audit
    # doc knows whose link is whose.
    ups = [m for m, _, _ in day_cache(day) if m.get("source") == "upload"]
    ask = {(office_name(m.get("owner") or ""), fathom.start_ct(m).strftime("%H:%M")) for m in ups}
    for r in want:
        key = (office_name(r["office"]), r.get("time") or "")
        r["fathom"] = "" if key in ask else links.get(key, "")
    # Eve 12/02: Gabby's 12/1 1:47 PM (Miguel Zaragoza) was graded from Fathom,
    # but the day's list no longer matched it. The audit doc carries the link
    # (doc.py writes it): read it from there for the few rows still missing one.
    for r in want:
        if not r["fathom"] and r.get("doc"):
            r["fathom"] = (doc_link or _doc_fathom_link)(r["doc"])
        if not r["fathom"]:
            print(f"  {r['office']} {r.get('interviewer')} {r.get('time')}: no recording link found")
    blind = {m.get("share_url") for m in ups
             if not m.get("time_known", True) and not m.get("scheduled_ct")}
    for r in want:
        if r["fathom"] and r["fathom"] in blind:
            r["no_clock"] = True


_FATHOM_URL = re.compile(r"https://fathom\.video/share/[A-Za-z0-9_-]+")
_DRIVE_URL = re.compile(r"https://drive\.google\.com/file/d/[A-Za-z0-9_-]+")


def _doc_fathom_link(doc_id: str) -> str:
    """The audit doc's recording link, Fathom's or the uploaded file's in Drive
    (as uploaded.meeting writes it); '' if none / unreadable. The
    plain-text export drops links, so this one reads the doc as HTML."""
    try:
        from automations.first_round_scorecards import drive_auth
        html = drive_auth.service().files().export(
            fileId=doc_id, mimeType="text/html").execute().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 -- one doc must not sink the post
        print(f"  audit doc {doc_id}: unreadable ({type(exc).__name__})")
        return ""
    hit = _FATHOM_URL.search(html)
    if hit:
        return hit.group(0)
    hit = _DRIVE_URL.search(html)
    return hit.group(0) + "/view" if hit else ""


def _safe_fathom(rows: List[Dict], day: dt.date) -> None:
    try:
        add_fathom(rows, day)
    except Exception as exc:  # noqa: BLE001 -- the scorecards go out without links
        print(f"FATHOM LINKS FAILED {type(exc).__name__}: {exc} - posted without them")


def day_cache(day: dt.date) -> List[tuple]:
    """The day's graded interviews as run.py saved them: [(meeting, result, why)]."""
    try:
        saved = json.loads((DAY_ROWS_DIR / f"{day.isoformat()}.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for v in saved.values():
        m, result, why = v["row"]
        if isinstance(m.get("scheduled_ct"), str) and m["scheduled_ct"]:
            try:
                m["scheduled_ct"] = dt.datetime.fromisoformat(m["scheduled_ct"])
            except ValueError:
                pass
        out.append((m, result, why))
    return out


def pdf_rows(mine: List[Dict], cache: List[tuple]) -> List[tuple]:
    """The graded interviews behind these audit rows, or [] unless EVERY row is
    found (a PDF missing one of her interviews would be wrong). Matched by the
    Fathom link, else by office + start minute when only one interview has it."""
    graded = []
    for m, result, why in cache:
        if not result or why:
            continue
        try:
            when = fathom.start_ct(m).strftime("%H:%M")
        except Exception:  # noqa: BLE001
            continue
        graded.append(((m.get("share_url") or m.get("url") or ""),
                       (office_name(m.get("owner") or ""), when), (m, result, why)))
    out, seen = [], set()
    for r in mine:
        hit = [g for url, _, g in graded if r.get("fathom") and url == r["fathom"]]
        if not hit:
            key = (office_name(r.get("office") or ""), r.get("time") or "")
            hit = [g for _, k, g in graded if k == key]
        if len(hit) != 1 or id(hit[0]) in seen:
            return []
        seen.add(id(hit[0]))
        out.append(hit[0])
    return out


def pdf_note(name: str, mine: List[Dict]) -> str:
    """The PDF's note: who + how many, and the recordings (clickable in Slack)."""
    lines = [f"*{name}* — {_plural(len(mine))}"]
    if SHOW_SCORES and mine:
        avg = board._avg([int(r["score"]) for r in mine])
        lines = [f"*{name}* — {avg}/100 {emoji(avg)}  ·  {_plural(len(mine))}"]
    if videos_line(mine):
        lines.append(videos_line(mine))
    return "\n\n".join(lines)


def _office_pdf(office: str, name: str, mine: List[Dict], cache: List[tuple], day: dt.date):
    """Her day PDF for this office (a Path), or None."""
    graded = pdf_rows(mine, cache)
    if not graded:
        print(f"  {office} {name}: no PDF (her grades aren't all here) - text card")
        return None
    links = {str(m.get("recording_id")): _doc_url(r["doc"])
             for r, (m, _, _) in zip(mine, graded) if r.get("doc")}
    folder = PDF_DIR / (re.sub(r"[^A-Za-z0-9]+", "-", office).strip("-") or "office")
    try:            # her last earlier day, for "Most improved" (Megan 12/14)
        from automations.first_round_scorecards import run as _run
        prev = _run._prev_rows(day, name)
    except Exception:  # noqa: BLE001
        prev = None
    return day_pdf.make(name, day, graded, links, out_dir=folder, scores=SHOW_SCORES, prev=prev)


def _upload(client, channel: str, ts: str, path, name: str, day: dt.date, note: str) -> bool:
    time.sleep(PAUSE_S)
    try:
        resp = client.files_upload_v2(channel=channel, thread_ts=ts, file=str(path),
                                      filename=path.name, initial_comment=note,
                                      title=f"{name} · 1st Round Scorecard · {day:%b} {day.day}")
    except Exception as exc:  # noqa: BLE001
        print(f"  {name}: PDF upload FAILED {type(exc).__name__}: {exc} - text card")
        return False
    return bool(resp.get("ok"))


def posts(rows: List[Dict], day: dt.date, *, sample: bool = False) -> List[tuple]:
    """[(office, channel or '', parent text, [(interviewer, reply text)])] for
    the day, offices by name. The first reply is the overview (OVERVIEW)."""
    out = []
    for office, mine in sorted(by_office(rows, day).items()):
        out.append((office, CHANNELS.get(office, ""), head_text(office, day, sample=sample),
                    [(OVERVIEW, overview_text(mine))]
                    + [(n, person_text(n, a, r)) for n, a, r in office_people(mine)]))
    return out


def _ledger() -> Dict:
    try:
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(data: Dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(data, indent=1), encoding="utf-8")


def post_day(rows: List[Dict], day: dt.date, *, sample: bool, only: str = "") -> int:
    """Each office's thread in its channel (or every office's in the sample
    group DM). The thread and each reply are kept in the ledger, so a re-run
    after a failure finishes the same thread and never posts one twice.
    Returns 1 if any post failed."""
    client = _client()
    _safe_fathom(rows, day)       # run.py hands board.LAST_ROWS straight here
    todo = [p for p in posts(rows, day, sample=sample) if not only or p[0] == only]
    if not todo:
        print("OFFICE POSTS: no audited interview with an office that day")
        return 0
    dm = ""
    if sample:
        dm = client.conversations_open(users=",".join(SAMPLE_TO))["channel"]["id"]
        if only in FATHOM_LINKS:
            _say(client, channel=dm, text=(
                f"👀 *Sample — {only}'s office thread with Fathom links, "
                f"{day:%a} {day.month}/{day.day}*\n"
                f"Same daily thread as now, plus: {only} tagged on top, and each "
                "interviewer's reply ends with a 🎥 link to every recording of the day. "
                "No scores in any office thread anymore: feedback only (the scores stay "
                "in #ars-recruiting-numbers). Nothing has gone to the office yet."))
        else:
            _say(client, channel=dm, text=(
                f"👀 *Sample v2 — 1st Round office scorecards for {day:%a} {day.month}/{day.day}*\n"
                "Each office gets ONE thread like the ones below in its recruiting channel, every "
                "day after 6 PM once the day is audited. Open the thread for each interviewer's "
                "feedback. Nothing has gone to the offices yet."))
    failed = 0
    cache = day_cache(day) if OFFICE_PDF else []
    offices = by_office(rows, day)
    for office, channel, head, replies in todo:
        people = {n: mine for n, _, mine in office_people(offices.get(office, []))}
        if not sample and not channel:
            print(f"  {office}: NO CHANNEL - not posted (add it to office_post.CHANNELS)")
            continue
        where = dm or channel
        key = f"{day.isoformat()} {channel}"
        try:
            ts = None if sample else _ledger().get("_office_threads", {}).get(key)
            if not ts:
                resp = _say(client, channel=where, text=head)
                ts = resp.get("ts") if resp.get("ok") else None
                if not ts:
                    raise RuntimeError("no thread")
                if not sample:
                    data = _ledger()
                    data["_office_threads"] = dict(list({**data.get("_office_threads", {}),
                                                         key: ts}.items())[-300:])
                    _save(data)
            done = set(_ledger().get("_office_posted", []))
            for name, text in replies:
                rkey = f"{key} {name}"
                if not sample and rkey in done:
                    continue
                path = (_office_pdf(office, name, people.get(name, []), cache, day)
                        if OFFICE_PDF and name != OVERVIEW and cache else None)
                if not (path and _upload(client, where, ts, path, name, day,
                                         pdf_note(name, people.get(name, [])))):
                    resp = _say(client, channel=where, thread_ts=ts, text=text)
                    if not resp.get("ok"):
                        raise RuntimeError(f"reply {name} not posted")
                if not sample:
                    data = _ledger()
                    data["_office_posted"] = (data.get("_office_posted", []) + [rkey])[-1500:]
                    _save(data)
        except Exception as exc:  # noqa: BLE001
            print(f"  {office}: FAILED {type(exc).__name__}: {exc}")
            failed += 1
            continue
        print(f"  {office}: thread + {len(replies) - 1} scorecard(s){' (sample)' if sample else ''}")
    return 1 if failed else 0


# ---- the uploaded recordings, the morning after -----------------------------------
# Eve, 2026-12-21 (Megan: "Is Valen submitting recordings?"): the recordings an
# interviewer uploads (uploaded.py) were only in #ars-recruiting-numbers. They go
# in the office's thread too, like everyone's. Graded overnight, so they join the
# thread of the day they're from; not before 8 AM CT, a new thread tags the owner.
UPLOADS_FROM = dt.time(8, 0)
UPLOADS_KEEP_DAYS = 7               # an office that keeps failing is let go after this
_COUNT = re.compile(r"(\d+) interviews?\b")


def queue_uploads(day: dt.date, graded: Dict[str, List]) -> None:
    """Remember the offices whose thread for `day` is missing these uploads."""
    offices = {office_name(m["owner"]) for rows in graded.values()
               for m, result, why in rows if result and not why and m.get("owner")}
    if not offices:
        return
    data = _ledger()
    due = data.setdefault("_office_uploads_due", {})
    due[day.isoformat()] = sorted(offices | set(due.get(day.isoformat(), [])))
    _save(data)


def post_uploads(now: dt.datetime) -> int:
    """Lucy 1's tick: the queued offices' threads brought up to date. One that
    fails stays queued for the next tick. Returns 1 if any failed."""
    due = _ledger().get("_office_uploads_due", {})
    if not due or now.time() < UPLOADS_FROM:
        return 0
    failed = 0
    for iso, offices in sorted(due.items()):
        day = dt.date.fromisoformat(iso)
        left: List[str] = []
        if (now.date() - day).days <= UPLOADS_KEEP_DAYS:
            rows = day_rows(day)
            for office in offices:
                try:
                    bad = add_to_thread(rows, day, office)
                except Exception as exc:  # noqa: BLE001 -- the other offices go on
                    print(f"  {office}: UPLOADS FAILED {type(exc).__name__}: {exc}")
                    bad = 1
                if bad:
                    left.append(office)
        failed += len(left)
        data = _ledger()
        if left:
            data["_office_uploads_due"][iso] = left
        else:
            data["_office_uploads_due"].pop(iso, None)
        _save(data)
    return 1 if failed else 0


def add_to_thread(rows: List[Dict], day: dt.date, office: str) -> int:
    """One office's thread = every audited interview of the day, in the format
    it already has: a new interviewer gets her reply, one whose day grew gets
    her reply swapped for the whole day, the averages on top are edited. Goes by
    what the thread says now, so a retry never leaves anyone twice."""
    mine = by_office(rows, day).get(office)
    channel = CHANNELS.get(office, "")
    if not mine or not channel:
        print(f"  {office}: {'no audited interview' if channel else 'NO CHANNEL'} - uploads not posted")
        return 0
    key = f"{day.isoformat()} {channel}"
    ts = _ledger().get("_office_threads", {}).get(key)
    if not ts:                      # nobody there was on Fathom: the thread starts here
        return post_day(rows, day, sample=False, only=office)
    client = _client()
    me = client.auth_test()["user_id"]
    live = [r for r in client.conversations_replies(channel=channel, ts=ts, limit=200)["messages"][1:]
            if r.get("user") == me]
    cache = day_cache(day) if OFFICE_PDF else []
    done = []
    for name, avg, hers in office_people(mine):
        old = [r for r in live if _reply_name(r.get("text") or "") == name]
        same = [r for r in old if _said_count(r.get("text") or "") == len(hers)]
        if not same:
            path = _office_pdf(office, name, hers, cache, day) if cache else None
            if not (path and _upload(client, channel, ts, path, name, day, pdf_note(name, hers))):
                if not _say(client, channel=channel, thread_ts=ts,
                            text=person_text(name, avg, hers)).get("ok"):
                    raise RuntimeError(f"reply {name} not posted")
            print(f"  {office}: {name} {'updated' if old else 'added'} ({_plural(len(hers))})")
        for r in old:
            if r not in same:       # only once the new one is up
                for f in r.get("files") or []:
                    client.files_delete(file=f["id"])
                try:                # deleting the file may already take the reply
                    _drop(client, channel, r["ts"])
                except Exception:  # noqa: BLE001
                    pass
        done.append(f"{key} {name}")
    top = next((r for r in live if (r.get("text") or "").startswith(OVERVIEW_STARTS)), None)
    if top:
        time.sleep(PAUSE_S)
        client.chat_update(channel=channel, ts=top["ts"], text=overview_text(mine))
    else:
        _say(client, channel=channel, thread_ts=ts, text=overview_text(mine))
    done.append(f"{key} {OVERVIEW}")
    data = _ledger()
    was = data.get("_office_posted", [])
    data["_office_posted"] = (was + [k for k in done if k not in was])[-1500:]
    _save(data)
    return 0


def _said_count(text: str) -> int:
    """'*Ana* — 62/100 🟢  ·  2 interviews' -> 2 (0 = doesn't say)."""
    line = next((ln for ln in text.split("\n") if "* — " in ln), "")
    hit = _COUNT.search(line)
    return int(hit.group(1)) if hit else 0


SUMMARY_CHANNEL = "C0C42793AKS"     # #ars-recruiting-numbers: Camila + Perla, every office


def summary_text(rows: List[Dict], day: dt.date) -> str:
    """Camila, 2026-10-08: "one big summary with everyone in red, blue and
    green each day". Every interviewer of the day, every office, grouped by
    color; each with her office and how many interviews.
    Megan, 2026-12-11: highest score first (green, blue, then red), and the
    score leads each line: "56 - *Angela* · Vincent Dodson · 6 interviews".
    An unnamed Zoom still goes last in its color."""
    today = [r for r in rows if r.get("date") == day.isoformat() and r.get("score") is not None]
    if not today:
        return ""
    avg = board._avg([int(r["score"]) for r in today])
    people = sorted(interviewers(today),
                    key=lambda p: (bool(board._NOT_A_PERSON.match(p[0])), -p[1], p[0]))
    lines = [f"📊 *1st Round Summary — {day:%a} {day.month}/{day.day}*",
             f"Everyone's average: *{avg}/100* {emoji(avg)}  ·  {_plural(len(today))}  ·  "
             f"{len(people)} interviewer{'s' if len(people) != 1 else ''}"]
    for dot, label, keep in (("🟢", "Over 50", lambda a: a > 50),
                             ("🔵", "50", lambda a: a == 50),
                             ("🔴", "Under 50", lambda a: a < 50)):
        group = [(n, a, mine) for n, a, mine in people if keep(a)]
        if not group:
            continue
        lines += ["", f"{dot} *{label}* ({len(group)})"]
        for n, a, mine in group:
            offices = sorted({office_name(r["office"]) for r in mine if r.get("office")})
            where = f" · {', '.join(offices)}" if offices else ""
            lines.append(f"{a} - *{n}*{where} · {_plural(len(mine))}")
    return "\n".join(lines)


def post_summary(rows: List[Dict], day: dt.date, *, sample: bool) -> int:
    """The day's big summary: #ars-recruiting-numbers once a day, or the group DM."""
    text = summary_text(rows, day)
    if not text:
        print("SUMMARY: no audited interview that day")
        return 0
    key = day.isoformat()
    if not sample and key in _ledger().get("_summary_posted", []):
        print("SUMMARY: already posted")
        return 0
    client = _client()
    where = (client.conversations_open(users=",".join(SAMPLE_TO))["channel"]["id"]
             if sample else SUMMARY_CHANNEL)
    try:
        ok = _say(client, channel=where, text=text).get("ok")
    except Exception as exc:  # noqa: BLE001
        print(f"SUMMARY FAILED {type(exc).__name__}: {exc}")
        return 1
    if not ok:
        print("SUMMARY FAILED")
        return 1
    print(f"SUMMARY: posted{' (sample)' if sample else ''}")
    if not sample:
        data = _ledger()
        data["_summary_posted"] = (data.get("_summary_posted", []) + [key])[-60:]
        _save(data)
    return 0


_OLD_LINE = re.compile(r"^• \*(.+?)\* (\d+)(.*)$")
_GROUP_LINE = re.compile(r"^\S+ \*(Over 50|50|Under 50)\* \(\d+\)$")


def resort_summary_text(live: str) -> str:
    """A summary posted in the old order ("• *Angela* 56 · ...", lowest first)
    rewritten in today's (summary_text), from the post's own lines: only the
    order and the line format change, never a number. "" = nothing to change."""
    head: List[str] = []
    groups: Dict[str, Dict] = {}
    cur = ""
    for ln in live.split("\n"):
        g, p = _GROUP_LINE.match(ln), _OLD_LINE.match(ln)
        if g:
            cur = g.group(1)
            groups[cur] = {"head": ln, "people": []}
        elif p and cur:
            groups[cur]["people"].append((p.group(1), int(p.group(2)), p.group(3)))
        elif ln.strip() and not cur:
            head.append(ln)
        elif ln.strip():
            return ""                        # a line this doesn't know: leave the post alone
    if not groups or not any(g["people"] for g in groups.values()):
        return ""
    out = head[:]
    for label in ("Over 50", "50", "Under 50"):
        if label in groups:
            out += ["", groups[label]["head"]]
            out += [f"{a} - *{n}*{rest}" for n, a, rest in sorted(
                groups[label]["people"],
                key=lambda p: (bool(board._NOT_A_PERSON.match(p[0])), -p[1], p[0]))]
    return "\n".join(out)


def restyle_summary(day: dt.date) -> int:
    """Megan, 2026-12-11: the day's summary Lucy already posted, re-sorted
    highest first in place (same post, nothing new)."""
    client = _client()
    start = dt.datetime.combine(day, dt.time(), tzinfo=fathom.CT).timestamp()
    title = f"1st Round Summary — {day:%a} {day.month}/{day.day}"
    found = [m for m in client.conversations_history(
                 channel=SUMMARY_CHANNEL, oldest=str(start),
                 latest=str(start + 2 * 86400), limit=200).get("messages", [])
             if title in (m.get("text") or "").split("\n")[0]]
    if len(found) != 1:
        print(f"SUMMARY: {len(found)} found for {title} - not edited")
        return 1
    text = resort_summary_text(found[0].get("text") or "")
    if not text:
        print("SUMMARY: already in the new order (or not one Lucy can read) - not edited")
        return 0
    print(text)
    client.chat_update(channel=SUMMARY_CHANNEL, ts=found[0]["ts"], text=text)
    print("SUMMARY: re-sorted in place")
    return 0


SAMPLE_MARKS = ("👀 *Sample", "📋 *1st Round Scorecard")


def clear_sample() -> int:
    """Delete the samples Lucy posted in the group DM (Eve, 2026-10-08: the
    old format goes before the new one is sent). Only Lucy's own messages that
    start like a sample, thread replies included; anything a person wrote stays."""
    client = _client()
    me = client.auth_test()["user_id"]
    dm = client.conversations_open(users=",".join(SAMPLE_TO))["channel"]["id"]
    gone = 0
    for m in client.conversations_history(channel=dm, limit=200).get("messages", []):
        if m.get("user") != me or not (m.get("text") or "").startswith(SAMPLE_MARKS):
            continue
        if m.get("reply_count"):
            for r in client.conversations_replies(channel=dm, ts=m["ts"], limit=200)["messages"][1:]:
                if r.get("user") == me:
                    _drop(client, dm, r["ts"])
                    gone += 1
        _drop(client, dm, m["ts"])
        gone += 1
    print(f"SAMPLE CLEARED: {gone} message(s) deleted in the group DM")
    return gone


def _squash(s: str) -> str:
    return "".join(c for c in s.lower() if c.isalnum())


def find_office(name: str, offices) -> str:
    """'carlos', 'Carlos-Hidalgo', 'carloshidalgo' -> 'Carlos Hidalgo' (one
    word, no spaces, so it survives the mini queue's Args cell)."""
    hits = [o for o in offices if _squash(o).startswith(_squash(name))]
    if len(hits) != 1:
        raise SystemExit(f"--restyle {name!r}: matches {hits or 'no office'}")
    return hits[0]


def _reply_name(text: str) -> str:
    """'━━━…\\n*Miroslava* — 62/100 …' -> 'Miroslava' (old and new format)."""
    for line in text.split("\n"):
        if line.startswith("*") and "* — " in line:
            return line[1:line.index("* — ")]
    return ""


def restyle(rows: List[Dict], day: dt.date, office: str, *, channel: str = "",
            prune: bool = False) -> int:
    """Re-write an office thread Lucy ALREADY posted in today's format: same
    thread, same link, edited in place, nothing new posted (Carlos Hidalgo,
    2026-10-09, wanted the 10/8 one spaced out too). Only Lucy's own messages;
    an interviewer without a reply in that thread is left out, not added.
    A thread from before the title-only parent (10/9) has no overview reply:
    the overview goes on top of its first reply instead of a new message."""
    mine = by_office(rows, day).get(office)
    if not mine:
        print(f"RESTYLE: no audited interview for {office} on {day}")
        return 1
    channel = channel or CHANNELS.get(office, "")
    head = head_text(office, day)
    top = overview_text(mine)
    new = {n: person_text(n, a, r) for n, a, r in office_people(mine)}
    client = _client()
    me = client.auth_test()["user_id"]
    start = dt.datetime.combine(day, dt.time(), tzinfo=fathom.CT).timestamp()
    # Slack hands the emoji back as ':clipboard:', so match the title after it
    title = head.split("\n")[0].split(" ", 1)[1]
    found = [m for m in client.conversations_history(
                 channel=channel, oldest=str(start), latest=str(start + 3 * 86400),
                 limit=200).get("messages", [])
             if m.get("user") == me and title in (m.get("text") or "").split("\n")[0]]
    if len(found) != 1:
        print(f"RESTYLE: {len(found)} thread(s) for {office} {day} in {channel} - nothing edited")
        return 1
    ts = found[0]["ts"]
    time.sleep(PAUSE_S)
    client.chat_update(channel=channel, ts=ts, text=head)
    print(f"  {office}: thread edited")
    edited = set()
    replies = [r for r in client.conversations_replies(channel=channel, ts=ts, limit=200)
               ["messages"][1:] if r.get("user") == me]
    old_thread = not any((r.get("text") or "").startswith(OVERVIEW_STARTS) for r in replies)
    for i, r in enumerate(replies):
        text = r.get("text") or ""
        name = _reply_name(text)
        with_top = text.startswith(OVERVIEW_STARTS) or (old_thread and i == 0 and name in new)
        if not with_top and name not in new:
            if prune and name:      # a name that was really someone else's (fix_day)
                _drop(client, channel, r["ts"])
                print(f"  {office}: {name} removed")
            continue
        body = new.get(name, "")
        if with_top:
            body = top + (f"\n\n{body}" if body else "")
        time.sleep(PAUSE_S)
        client.chat_update(channel=channel, ts=r["ts"], text=body)
        if name in new:
            edited.add(name)
        print(f"  {office}: {name or 'overview'} edited")
    for name in new:
        if name not in edited:
            print(f"  {office}: {name} has no reply in that thread - left out")
    return 0


def restyle_all(rows: List[Dict], day: dt.date) -> int:
    """Every office's thread for the day, one pass, one read of the audits
    (Eve, 2026-10-09: the 10/8 threads of every office, not just Carlos's).
    An office that fails is printed and the rest go on. Returns 1 if any failed."""
    failed = 0
    for office in sorted(by_office(rows, day)):
        if not CHANNELS.get(office):
            print(f"  {office}: NO CHANNEL - nothing to edit")
            continue
        try:
            failed += restyle(rows, day, office)
        except Exception as exc:  # noqa: BLE001
            print(f"  {office}: FAILED {type(exc).__name__}: {exc}")
            failed += 1
    print(f"RESTYLE ALL: done, {failed} office(s) not edited")
    return 1 if failed else 0


def day_rows(day: dt.date) -> List[Dict]:
    """The week's audit rows with the 'Same person?' merges, like the board."""
    rows = board.scores(board.monday(day))
    rows = board.apply_merges(rows, board.merges(board.read_same()))
    _safe_fathom(rows, day)
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="first_round_scorecards.office_post")
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, Central)")
    ap.add_argument("--sample", action="store_true",
                    help="post every office's scorecard in the group DM Rafael + Camila + Eve")
    ap.add_argument("--post", action="store_true", help="LIVE: each office's channel")
    ap.add_argument("--clear-sample", action="store_true",
                    help="first delete the earlier samples Lucy posted in that group DM")
    ap.add_argument("--summary-only", action="store_true",
                    help="only the day's big summary (with --sample: in the group DM)")
    ap.add_argument("--restyle", metavar="OFFICE",
                    help="edit that office's already-posted thread for --date into today's "
                         "format (e.g. carlos, or all); posts nothing new")
    ap.add_argument("--only", metavar="OFFICE",
                    help="post just that office's thread, no summary (a backfill: e.g. "
                         "khalil, for an office added to CHANNELS after its days went by)")
    ap.add_argument("--fix-office", metavar="OFFICE",
                    help="one office's posted day: right interviewer name + AppStream "
                         "times, no re-grading (see fix_day.py). Dry-run without --post")
    ap.add_argument("--interviewer", help="with --fix-office: the right name")
    ap.add_argument("--restyle-summary", action="store_true",
                    help="re-sort the day's summary Lucy already posted, highest first, "
                         "in place (same post, no number changes)")
    args = ap.parse_args(argv)
    day = (dt.date.fromisoformat(args.date) if args.date
           else dt.datetime.now(dt.timezone.utc).astimezone(fathom.CT).date())
    if args.restyle_summary:
        return restyle_summary(day)
    if args.fix_office:
        from automations.first_round_scorecards import fix_day
        return fix_day.fix(day, args.fix_office, args.interviewer, post=args.post)
    if args.restyle:
        rows = day_rows(day)
        if args.restyle.lower() == "all":
            return restyle_all(rows, day)
        return restyle(rows, day, find_office(args.restyle, by_office(rows, day)))
    if args.clear_sample:
        clear_sample()
    rows = day_rows(day)
    if args.only:
        hits = [o for o in by_office(rows, day) if _squash(o).startswith(_squash(args.only))]
        only = hits[0] if len(hits) == 1 else ""
        if len(hits) > 1:
            raise SystemExit(f"--only {args.only!r}: matches {hits}")
        if not only:
            print(f"ONLY {args.only}: no audited interview that day")
            return 0
        for office, channel, head, replies in posts(rows, day):
            if office == only:
                print(f"\n=== {office} -> {channel or 'NO CHANNEL'} ===\n{head}")
                for _, text in replies:
                    print(f"  ↳ {text}")
        if not (args.sample or args.post):
            print("\nDRY-RUN: nothing posted")
            return 0
        return post_day(rows, day, sample=args.sample, only=only)
    print(summary_text(rows, day))
    if args.summary_only:
        if not (args.sample or args.post):
            print("\nDRY-RUN: nothing posted")
            return 0
        return post_summary(rows, day, sample=args.sample)
    for office, channel, head, replies in posts(rows, day):
        print(f"\n=== {office} -> {channel or 'NO CHANNEL'} ===\n{head}")
        for _, text in replies:
            print(f"  ↳ {text}")
    if not (args.sample or args.post):
        print("\nDRY-RUN: nothing posted")
        return 0
    rc = post_day(rows, day, sample=args.sample)
    return post_summary(rows, day, sample=args.sample) or rc


if __name__ == "__main__":
    raise SystemExit(main())
