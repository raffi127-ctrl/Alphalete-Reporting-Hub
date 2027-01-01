"""Late Tableau: try again at 5 and 6 AM, and alert at 6 only if still behind.

Megan 2026-12-31: "maybe we try at 4 and then every hour and alert at 6am if
still delayed?" The 4am run is the first try. tableau_freshness holds its alert
(`held_alert`) instead of posting; this pulls just those sources again.

  * current again      -> the held alert is dropped; only a report that already
                          used the old numbers is named, so it can be updated
  * still behind at 6  -> the alert posts, whether or not the re-pull worked

Started by day_orchestrator/stall_watch on each Lucy's own poll, for the sources
THAT Lucy found late. Its own browser profile, so it never queues behind (or in
front of) the 4am run's browser; the re-pull gets PULL_LIMIT_S and is then cut
off, so a stuck Tableau can't delay the alert it is about.

    python -m automations.shared.tableau_recheck [--dry-run]
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from automations.shared import tableau_freshness as tf

RECHECK_HOURS = (5, 6)          # Central; 4am is the morning run itself
LAST_HOUR = 9                   # an alert still owed is retried until then
PULL_LIMIT_S = 8 * 60
REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILE_DIR = REPO_ROOT / ".browser_profile_tableau_recheck"   # gitignored name


def due(now: dt.datetime, last: str) -> str:
    """The slot to run now ("2026-12-31 05"), or "" for nothing to do. `last` =
    the slot already run. Hourly, and only while something is owed."""
    if not RECHECK_HOURS[0] <= now.hour <= LAST_HOUR:
        return ""
    slot = now.strftime("%Y-%m-%d %H")
    if slot == last or not (tf.held_alerts(now.date())
                            or tf.used_old_due(now.date())):
        return ""
    return slot


def pull_again(today: dt.date) -> None:
    """Download each late source once more. The download judges itself
    (tableau_patchright._freshness), which drops the held alert if it is
    current. One source failing never stops the next."""
    items, seen = [], set()
    for h in tf.held_alerts(today):
        pull = h.get("pull") or {}
        k = (pull.get("url"), pull.get("sheet"))
        # "view-data" reads are scraped, not exported: no crosstab to ask for.
        if not all(k) or k[1] == "view-data" or k in seen:
            continue
        seen.add(k)
        items.append((h, k[0], k[1]))
    if not items:
        return
    from automations.shared import tableau_patchright as tp
    os.environ.pop("METRICS_XTAB_CACHE", None)      # a cached copy is the old one
    with tempfile.TemporaryDirectory() as tmp, \
            tp.tableau_session(profile_dir=PROFILE_DIR) as page:
        for i, (h, url, sheet) in enumerate(items):
            # Named for the report that found it late, as the alert will be.
            os.environ["ALPHALETE_REPORT_ID"] = (h.get("reports") or [""])[0]
            try:
                tp.download_crosstab_patchright(
                    url, sheet, Path(tmp) / ("%d.csv" % i), page=page)
            except Exception as e:  # noqa: BLE001
                print("  could not pull %s again: %s: %s"
                      % (h.get("view"), type(e).__name__, str(e)[:160]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="list what is late; pull and post nothing")
    ap.add_argument("--pull", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    today = tf._ct_now().date()
    if a.pull:
        os.environ[tf.RECHECK_ENV] = "1"
        pull_again(today)
        return 0
    owed = tf.held_alerts(today)
    print("[%s] late Tableau sources: %d" % (tf._ct_now(), len(owed)))
    for h in owed:
        print("  - %s (newest %s)" % (h.get("view"), h.get("newest")))
    if a.dry_run:
        return 0
    if owed:
        _pull_in_its_own_process()
    left = len(tf.held_alerts(today))
    print("[%s] still late: %d, alerts posted: %d, reports on old numbers: %d"
          % (tf._ct_now(), left, tf.post_held(today), tf.post_used_old(today)))
    return 0


def _pull_in_its_own_process() -> None:
    try:
        subprocess.run([sys.executable, "-u", "-m",
                        "automations.shared.tableau_recheck", "--pull"],
                       cwd=str(REPO_ROOT), timeout=PULL_LIMIT_S)
    except subprocess.TimeoutExpired:
        print("  the re-pull took too long; going with what we had")
    except OSError as e:
        print("  the re-pull didn't start: %s" % e)


if __name__ == "__main__":
    raise SystemExit(main())
