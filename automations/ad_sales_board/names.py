"""Applicant NAMES for the Ad Sales Board, joined from the Call List import.

The Source Report (p=702) is aggregate counts — it never says WHO came in. The
names already exist in a sheet, though: applicant_tracker's morning phase
(Lucy 1, 6:45am Mon–Sat) appends every "Sent to Call List" applicant to the old
org tracker's Call List tab with First, Last, Email, a Date-and-Time serial and
the AD they answered. So names are a plain Sheets read — no extra scraping.

What that choice means, honestly stated (also on the visible tab's note):
  * Names exist for ORG offices only — applicant_tracker doesn't cover the 11
    captainship-only offices, so their Names cells stay blank while Pull fills.
  * Names are the applicants SENT TO CALL LIST (the ones worth calling), not
    every processed email — Pull will normally exceed the name count.
  * The morning phase reads YESTERDAY and skips Sunday, so SATURDAY arrivals
    are never imported upstream; a Saturday name can be missing here while the
    Pull still counts it.
  * An applicant is dated by when they were sent to the call list, which can be
    a day after the email that Pull counts — tiny edge-of-week skew is normal.
"""
from __future__ import annotations  # Lucy 2 / mini run Python 3.9

import datetime as dt
import re
import time

from automations.indeed_source_report import parse

# The old org tracker — applicant_tracker's own workbook. Its Call List tab is
# written by the applicant_tracker service account daily, so the same credential
# this job writes with can always read it.
TRACKER_ID = "1nOuJ5kGtEf25XIgKE-_iu8-tUHA8kZ6hyDaJnaJNmVo"
CALL_LIST_RANGE = "'Call List'!A2:I"
CALL_LIST_TAB = "Call List"
# READ IN PIECES (2026-12-10). One GET of the whole tab was 184,241 rows /
# 46 MB and took 88 s against google-auth's 120 s read timeout -- it was ~70k
# rows when this was written in August. A slow Sheets afternoon tipped it
# over: three crashes 13:07-13:36, the 1 PM recruiting chain posted without
# the board. 40k rows is ~10 MB, ~20 s; each piece gets its own retries.
CHUNK_ROWS = 40000
CHUNK_TIMEOUT = 180
CHUNK_TRIES = 3
_RETRY_STATUS = {429, 500, 502, 503, 504}

# Some applications arrive wrapped as "[Action required] New application for
# <ad title>" — Indeed's forwarded-notification subject. It is a REAL applicant
# whose ad title sits after the prefix, but NOISE matched "action required"
# (a rule meant for Indeed's billing mail) and threw the row away.
# Found 2026-08-26: 37 of Carlos's 375 call-list names in one week wore it.
#
# The strip now lives in `parse` itself (2026-08-27), so the MONTHLY Source
# Report gets it too — it had been dropping the same rows all along. This alias
# stays so there is exactly ONE regex: two copies would drift, and the one that
# drifted would silently start junking real applicants again.
WRAPPER = parse.WRAPPER


def strip_wrapper(text):
    return WRAPPER.sub("", text or "")


# Call List "Owner Name" is AppStream's own spelling and it DRIFTS: the same
# person appears as "Carlos Hidalgo" and "CARLOS HIDALGO", and Salik Mallick's
# office has been both "Muhammad UI Haque" (capital i — what the roster carries)
# and "Muhammad Ul Haque". Casefold + collapse spaces, then patch the few known
# drifts by hand. An owner this map doesn't know is logged once, not guessed.
_ALIASES = {
    "muhammad ul haque": "Salik Mallick",
}


def _key(owner):
    return " ".join(str(owner).split()).lower()


def owner_map():
    from automations.funnel_board.roster import ORG, CAPTAINSHIP
    m = {}
    for name, _oid, owner in list(ORG) + list(CAPTAINSHIP):
        m[_key(owner)] = name
        m[_key(name)] = name       # some rows carry the display name itself
    m.update(_ALIASES)
    return m


_EPOCH = dt.date(1899, 12, 30)    # Sheets serial epoch


def _serial_date(v):
    try:
        return _EPOCH + dt.timedelta(days=int(float(v)))
    except (TypeError, ValueError):
        return None


def _get(sess, url, params, sleep=time.sleep):
    """One Sheets GET, retried on a timeout, a dropped connection, a 429 or a
    5xx. Anything else (a 403, a bad range) raises at once."""
    import requests
    for attempt in range(1, CHUNK_TRIES + 1):
        try:
            r = sess.get(url, params=params, timeout=CHUNK_TIMEOUT)
            if r.status_code in _RETRY_STATUS and attempt < CHUNK_TRIES:
                sleep(15 * attempt)
                continue
            r.raise_for_status()
            return r
        except (requests.exceptions.Timeout,
                requests.exceptions.ConnectionError):
            if attempt == CHUNK_TRIES:
                raise
            sleep(15 * attempt)
    raise RuntimeError("unreachable")


def _read_call_list(sess, api, sleep=time.sleep):
    """Every row of the Call List from row 2 down, read CHUNK_ROWS at a time.
    The tab's row count comes from its grid, so a blank stretch in the middle
    can't end the read early; trailing blank pieces come back empty."""
    meta = _get(sess, "%s/%s" % (api, TRACKER_ID),
                {"fields": "sheets.properties(title,gridProperties.rowCount)"},
                sleep=sleep).json()
    last = next(int(sh["properties"]["gridProperties"]["rowCount"])
                for sh in meta.get("sheets", [])
                if sh["properties"]["title"] == CALL_LIST_TAB)
    rows, start = [], 2
    while start <= last:
        end = min(start + CHUNK_ROWS - 1, last)
        rng = "'%s'!A%d:I%d" % (CALL_LIST_TAB, start, end)
        r = _get(sess, "%s/%s/values/%s" % (api, TRACKER_ID, rng),
                 {"valueRenderOption": "UNFORMATTED_VALUE"}, sleep=sleep)
        rows.extend(r.json().get("values", []))
        start = end + 1
    return rows


def load_call_list(sess, api, verbose=True):
    """All Call List rows as (manager, date, first, last, email, ad_string).

    One full read of the tab (~70k rows in 2026-08) — a few MB once a day is
    cheaper than being clever about offsets and silently missing backfilled
    rows. Rows whose owner the map doesn't know are counted and reported, never
    guessed into someone's board.
    """
    rows = _read_call_list(sess, api)
    omap = owner_map()
    out, unknown = [], {}
    for row in rows:
        row = list(row) + [""] * (9 - len(row))
        owner, first, last, email, _phone, _rating, _board, when, ad = row[:9]
        mgr = omap.get(_key(owner))
        if mgr is None:
            if str(owner).strip():
                unknown[str(owner)] = unknown.get(str(owner), 0) + 1
            continue
        d = _serial_date(when)
        if d is None:
            continue
        out.append((mgr, d, str(first).strip(), str(last).strip(),
                    str(email).strip().lower(), str(ad)))
    if unknown and verbose:
        print("  [names] call-list owners not on the roster (rows skipped): %s"
              % ", ".join("%s x%d" % kv for kv in sorted(unknown.items())), flush=True)
    return out


def in_window(call_rows, manager, start, end):
    """Deduped (first, last, ad, date) for one manager inside one ad-week."""
    seen, out = set(), []
    for mgr, d, first, last, email, ad in call_rows:
        if mgr != manager or not (start <= d <= end):
            continue
        k = (first.lower(), last.lower(), email)
        if k in seen:
            continue
        seen.add(k)
        out.append((first, last, ad, d))
    return out


def _ad_key(ad_string):
    """(base role, city) for a Call List Ad string, through the SAME pipeline
    the report subjects go through, so both sides land on identical keys."""
    title, city = parse.split_city(parse.clean(strip_wrapper(ad_string)))
    return parse.base_role(title).lower(), city.lower()


def attach(ads, name_rows, city_agnostic, week_start):
    """Hang each name on the merged ad row it answered, day-bucketed.

    Match by (base role, city) first; a name whose city doesn't pin a row (the
    ", N locations" postings arrive city-less) falls back to base role alone,
    taken by the row with the larger Pull when two accounts run the same role.
    City-agnostic managers (Carlos, Jamis — their rows merge cities already)
    match on base role directly. Anything still unmatched is returned rather
    than dropped: a name must never silently disappear from the board.

    Returns (names_for, days_for, unmatched_names, unmatched_days): names_for
    maps id(ad row) -> list of "First Last"; days_for maps the same key to a
    7-slot count list, day 0 = week_start (Monday) — the board's day cells.
    """
    by_base = {}
    for g in ads:
        by_base.setdefault(g["base"].lower(), []).append(g)
    names_for, days_for = {}, {}
    unmatched, unmatched_days = [], [0] * 7
    for first, last, ad, d in name_rows:
        base, city = _ad_key(ad)
        cands = by_base.get(base, [])
        target = None
        if cands:
            if city_agnostic or len(cands) == 1:
                target = max(cands, key=lambda g: g["rec"]["apps"])
            else:
                exact = [g for g in cands if g["city"].lower() == city]
                target = (exact[0] if len(exact) == 1
                          else max(cands, key=lambda g: g["rec"]["apps"]))
        slot = (d - week_start).days
        if target is None:
            unmatched.append("%s %s" % (first, last))
            if 0 <= slot < 7:
                unmatched_days[slot] += 1
        else:
            names_for.setdefault(id(target), []).append("%s %s" % (first, last))
            if 0 <= slot < 7:
                days_for.setdefault(id(target), [0] * 7)[slot] += 1
    return names_for, days_for, unmatched, unmatched_days
