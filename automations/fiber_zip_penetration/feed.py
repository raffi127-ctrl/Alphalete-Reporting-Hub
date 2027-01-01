"""Tell Raf when his zip numbers are behind Tableau -- and again when they're not.

WHY (Eve 2026-12-04): the 4am fill ran off a Tableau feed two days behind
(ATTTRACKER2_1-D2D/FiberLeadPerformance newest 12/02 on 12/04). The Line Up and
the Zip Code Tracker quietly showed old numbers; the stale-source alert went to
#claudecorrections, where Raf never looks, and the refresh only happened because
someone re-ran it by hand. We can't make Tableau load on time, so:

  1. 4am fill on a stale feed -> it still fills (an old number beats a blank
     one, and Raf said a day-old snapshot is fine), and Lucy DMs Raf + Eve
     ONCE: "Tableau hasn't loaded <day> yet; your numbers show sales through
     <newest>; I'll refresh them and tell you here".
  2. The catch-up watcher (deploy/fiber_zip_catchup.sh, every 30 min on Lucy 1)
     re-runs the fill only while today is WAITING. When the feed has caught up
     and the fill landed -> one more DM: "updated -- sales through <newest>".

State is one small JSON per machine (output/fiber_zip_penetration/feed_state.json)
-- the watcher MUST run on the box that runs the 4am fill (Lucy 1), the same
constraint alphalete_production's watcher has.

"Stale" is the SAME bar the shared stale-source alert uses for this view
(tableau_freshness: 1 day behind is normal, so on Friday it needs Thursday), so
Raf's DM and the #claudecorrections thread never disagree.

Python 3.9-safe (Lucy runtime). Never raises into the run: a broken DM must not
fail a fill that worked.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Callable, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
STATE_PATH = REPO_ROOT / "output" / "fiber_zip_penetration" / "feed_state.json"

RAF = "U045Z8N0ZQC"
EVE = "U088E2KJEV8"
# One group DM: Raf + Eve (Eve is in every Lucy DM to an owner, so she sees it).
NOTIFY_USERS = [RAF, EVE]

# ON since 2026-12-04 (Eve OK on the sample: "la muestra se ve ok, prendelo"). The refresh itself
# runs either way; only the two DMs wait on this.
NOTIFY_ENABLED = True


# Fills a day that may ask for another one because of the Office Level row
# alone. Past it, it settles: a quiet day could look "behind" until night.
OFFICE_TRIES = 6


def _day(d: dt.date) -> str:
    """'Thu 12/3' -- no %-d (not on Windows)."""
    return "%s %d/%d" % (d.strftime("%a"), d.month, d.day)


def needs_for(view_url: str, sheet: str, today: dt.date) -> dt.date:
    """The newest date this export must reach today -- the shared alert's bar."""
    from automations.shared import tableau_freshness as tf
    label = tf._view_label(view_url, sheet)
    days = tf.source_max_days(label) or tf.DEFAULT_MAX_DAYS_BEHIND
    if tf.is_sunday_quiet_source(label) or tf.is_weekday_only_source(label):
        return tf.business_needs(today, days,
                                 skip_saturday=tf.is_weekday_only_source(label))
    return today - dt.timedelta(days=days)


def judge(path, view_url: str, sheet: str, today: dt.date) -> dict:
    """{'stale': bool|None, 'newest': date|None, 'needs': date}. stale=None
    means the export carries no date to judge -- treated as fresh (no DM)."""
    from automations.shared import tableau_freshness as tf
    needs = needs_for(view_url, sheet, today)
    try:
        newest, _col = tf.newest_date(path, today=today)
    except Exception:  # noqa: BLE001
        newest = None
    stale = None if newest is None else newest < needs
    return {"stale": stale, "newest": newest, "needs": needs}


def stale_text(newest: dt.date, needs: dt.date) -> str:
    return ("Heads up: Tableau hasn't loaded %s sales yet, so the zip penetration "
            "numbers on your Line Up and Zip Code Tracker show sales through %s. "
            "I'll refresh them as soon as Tableau updates and let you know here."
            % (_day(needs), _day(newest)))


def fresh_text(newest: dt.date) -> str:
    return ("Tableau updated. Your Line Up and Zip Code Tracker zip numbers are "
            "up to date now, with sales through %s." % _day(newest))


# ---------------------------------------------------------------- state

def load(today: dt.date, path: Path = STATE_PATH) -> dict:
    try:
        st = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    return st if st.get("date") == today.isoformat() else {}


def save(st: dict, today: dt.date, path: Path = STATE_PATH) -> None:
    try:
        st = dict(st, date=today.isoformat())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(st, default=str, indent=1), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print("  [feed] state not saved: %s" % e)


def waiting(today: dt.date, path: Path = STATE_PATH) -> bool:
    """True while today's fill went out on a stale feed and hasn't caught up."""
    return bool(load(today, path).get("waiting"))


# ---------------------------------------------------------------- decide

def after_fill(verdict: dict, filled_ok: bool, today: dt.date, *,
               dry_run: bool = False, send: Optional[Callable[[str], bool]] = None,
               path: Path = STATE_PATH, log=print,
               office_behind: bool = False) -> Optional[str]:
    """Called once per live full run, after the fill. Returns which DM went
    out ('stale' / 'fresh') or None. Pure apart from `send` and the state file.

      stale feed               -> 'waiting'; the stale DM once a day
      fresh feed while waiting -> the fresh DM once, only if the fill landed
      only the Office Level row behind -> 'waiting', no DM: the second pull
                                  of the view can lag the first (1/1/2027:
                                  12/30 beside 12/31) and nothing refreshed it
      anything else            -> nothing
    """
    try:
        st = load(today, path)
        send = send or _send
        if verdict.get("stale"):
            st["waiting"] = True
            st["newest"] = str(verdict["newest"])
            if st.get("stale_sent"):
                log("  [feed] still behind (newest %s) -- Raf already told today"
                    % verdict["newest"])
                if not dry_run:
                    save(st, today, path)
                return None
            text = stale_text(verdict["newest"], verdict["needs"])
            if dry_run:
                log("  [feed] DRY RUN -- would DM Raf + Eve: %s" % text)
                return "stale"
            if send(text):
                st["stale_sent"] = True
            save(st, today, path)
            return "stale" if st.get("stale_sent") else None
        tries = int(st.get("office_tries") or 0)
        if office_behind and tries < OFFICE_TRIES:
            log("  [feed] Office Level row is behind -- refreshing it later")
            if not dry_run:
                st.update(waiting=True, office_tries=tries + 1)
                save(st, today, path)
            return None
        if st.get("waiting") and verdict.get("newest") and filled_ok:
            text = fresh_text(verdict["newest"])
            if dry_run:
                log("  [feed] DRY RUN -- would DM Raf + Eve: %s" % text)
                return "fresh"
            sent = send(text) if st.get("stale_sent") else True
            if sent:
                # No "updated" without a "heads up" first: a refresh he was
                # never told about needs no all-clear.
                st.update(waiting=False, fresh_sent=bool(st.get("stale_sent")),
                          newest=str(verdict["newest"]))
                save(st, today, path)
            return "fresh" if sent and st.get("fresh_sent") else None
        return None
    except Exception as e:  # noqa: BLE001 -- never fails a fill that worked
        log("  [feed] notify step skipped: %s: %s" % (type(e).__name__, e))
        return None


def _send(text: str) -> bool:
    if not NOTIFY_ENABLED:
        print("  [feed] DM not sent (NOTIFY_ENABLED is off): %s" % text)
        # Off means "don't message Raf", not "pretend we did": the state keeps
        # waiting so the catch-up refresh still runs.
        return False
    try:
        from automations.icd_alerts.post import assert_posting_as_lucy
        from automations.shared import slack_metrics_post as smp
        assert_posting_as_lucy(log=print)
        client = smp._client()
        ch = client.conversations_open(users=",".join(NOTIFY_USERS))["channel"]["id"]
        client.chat_postMessage(channel=ch, text=text,
                                unfurl_links=False, unfurl_media=False)
        print("  [feed] DM'd Raf + Eve: %s" % text)
        return True
    except Exception as e:  # noqa: BLE001
        print("  [feed] DM failed: %s: %s" % (type(e).__name__, e))
        return False


def preview(user: str) -> int:
    """Both messages, with sample dates, to ONE person (Eve) -- the sample."""
    today = dt.date.today()
    newest, needs = today - dt.timedelta(days=2), today - dt.timedelta(days=1)
    from automations.icd_alerts.post import assert_posting_as_lucy
    from automations.shared import slack_metrics_post as smp
    assert_posting_as_lucy(log=print)
    client = smp._client()
    ch = client.conversations_open(users=user)["channel"]["id"]
    for t in (stale_text(newest, needs), fresh_text(needs)):
        client.chat_postMessage(channel=ch, text="[SAMPLE] " + t,
                                unfurl_links=False, unfurl_media=False)
    print("  [feed] sample sent to %s" % user)
    return 0
