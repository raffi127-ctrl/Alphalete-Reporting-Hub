"""📸 Tableau Metrics — a screenshot of the ATT TRACKER 2.1 "Metrics" view,
FILTERED to one office's owner, posted into that office's Metrics thread.

Raf 2026-07-16 (loom): "a screenshot of essentially this … provide each ICD with
the data for the office slack it's being posted in." It carries a bit of extra
data (5 GIG, etc.) beyond the crosstab metrics, and gets reps used to reading
Tableau. So this is an IMAGE metric — no crosstab parse; capture the view and
post the picture — unlike the other 11 which pull data.

Reuses:
  * tableau_screenshots.capture.capture_page — the same capture that grabs the
    country trackers (Download → Image, crop).
  * slack_metrics_post.post_reply_with_image — the same thread-post Rep
    Activations uses; it reads METRICS_CHANNEL_ID + METRICS_HEADER_LABEL from the
    env the office runner already sets, so the image lands in the right office's
    (labelled) thread with no extra wiring.

Per-office filter: the base view is ALL TEAMS; we scope it to the office by
appending a Tableau URL filter `?<FILTER_FIELD>=<owner>`. The exact filter
CAPTION on the Metrics view is the one thing that must be confirmed live (open
the view, read the filter's caption) — it defaults to "Owner Name" (matches the
other metrics) and is overridable via env METRICS_SHOT_FILTER_FIELD or --filter-
field so it can be corrected without a code change during the preview.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ALL-TEAMS Metrics view (Raf's loom). ?:iid=1 is the interaction id Tableau
# stamps; harmless to keep. We strip any existing query and re-append our own.
BASE_VIEW_URL = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                 "ATTTRACKER2_1-D2D/Metrics")

# Tableau URL-filters on the filter's DISPLAY CAPTION, not the field name.
# CONFIRMED LIVE 2026-08-06 (Megan): the Metrics view's owner filter is captioned
# "ICD Owner Name (rep)", NOT the "Owner Name" the other AT&T views use — so the
# old default never matched and every office's shot came back unscoped/empty.
# Still env-overridable in case the caption is ever renamed.
DEFAULT_FILTER_FIELD = os.environ.get("METRICS_SHOT_FILTER_FIELD",
                                      "ICD Owner Name (rep)")

# Raf's local office — the main #alphalete-sales report's owner (its module is
# separate, but its shot is captured in the same shared session as the rest).
MAIN_OWNER = "Rafael Hidalgo"

# Per-DAY shot cache. The first office to run captures EVERY office's shot in one
# logged-in session; the others just post their PNG from here (seconds, no
# browser). Keyed by date so a stale shot can never be posted as today's.
SHOT_CACHE = Path(os.environ.get("METRICS_SHOT_CACHE") or (
    Path(__file__).resolve().parents[2] / "output" / "office_metrics" / "shots"))

# PICTURES WHILE THE DATA DOWNLOADS (Megan 2026-12-27). The first office on each
# Lucy downloaded for ~14 min and THEN shot everyone's picture for ~9. The runner
# now starts the pictures in the background as the downloads begin; the picture
# step just waits for its own PNG. If the background run dies, the step captures
# exactly as before. Timed on Lucy 6: 21 min instead of 26 for the first office;
# Megan turned it on the same day. False = back to the old order.
PREWARM_LIVE = True
# Its own Chrome profile: the downloads hold the office's one the whole time.
PREWARM_PROFILE = (Path(__file__).resolve().parents[1] / "uploaded"
                   / ".browser_profile__metrics-shots")
# Not a runner metric, so not under its 20-minute limit; this only stops a hang.
PREWARM_BUDGET_S = 25 * 60


def build_view_url(owner: str | None, *, filter_field: str,
                   no_filter: bool = False) -> str:
    """The Metrics view — ALL TEAMS if no_filter, else scoped to one owner via a
    Tableau URL filter.

    Tableau reads the filter's caption + a URL-encoded value; a space in the
    caption or value must be %20. NO :embed / :showVizHome — capture_page drives
    Tableau's own Download→Image TOOLBAR, and embed mode hides that toolbar (the
    capture hung until it timed out). Match the working trackers: bare `?:iid=1`
    plus the filter."""
    base = BASE_VIEW_URL.split("?", 1)[0]
    params = []
    if not no_filter:
        # The Metrics view stores owner names UPPERCASE (confirmed live
        # 2026-08-06: the "ICD Owner Name (rep)" filter lists BRIAN TRAN, TRANG
        # CANAVAN, …). Tableau URL-filter values match the member string, so
        # upper-case the owner or the scope silently returns nothing (trang's
        # shot came back near-empty against lowercase "trang canavan").
        params.append(f"{quote(filter_field)}={quote((owner or '').upper())}")
    params.append(":iid=1")
    return f"{base}?{'&'.join(params)}"


def all_owners() -> list[str]:
    """Every owner that gets a shot: Raf's local office + the registry offices."""
    from automations.office_metrics import offices as _off
    owners = [MAIN_OWNER]
    owners += [_off.OFFICES[k].owner for k in _off.ORDER]
    # de-dupe, keep order
    seen, out = set(), []
    for o in owners:
        if o.lower() not in seen:
            seen.add(o.lower()); out.append(o)
    return out


def owners_on_this_box(today: "dt.date | None" = None) -> list[str]:
    """The owners whose metrics run on THIS Lucy today, Raf's first if his
    daily_metrics runs here. Falls back to all_owners() on any doubt.

    WHY (lucy-cleanup 3.3 + 2.4.5, 2026-12-01): the shot cache is a folder on
    the box, so the first office on each Lucy used to shoot every owner in the
    org (~45, up to the 12-minute budget) and the box then posted only its own.
    Lucy 1 posts Raf's picture alone and was rendering 44 others nobody on
    Lucy 1 reads. Same login, same cache; just stop shooting other boxes'
    offices. An office this misses (a hand rerun of a report scheduled on
    another box) is not lost: own_first() always puts the caller's own owner
    at the front, and its later runs capture from where this stopped.
    """
    import datetime as _dt
    try:
        from automations.day_orchestrator import registry
        from automations.office_metrics import offices as _off
        today = today or _dt.date.today()
        here = registry.this_machine()
        cfg = registry.load_config()
        ids = {r.report_id for r in registry.scheduled_today(cfg, today,
                                                             machine=here)}
        owners = [MAIN_OWNER] if "daily_metrics" in ids else []
        owners += [_off.OFFICES[k].owner for k in _off.ORDER
                   if _off.OFFICES[k].report_id in ids]
        seen, out = set(), []
        for o in owners:
            if o and o.lower() not in seen:
                seen.add(o.lower()); out.append(o)
        # Nothing scheduled here (a hand rerun routed to a quiet box): [] makes
        # own_first() shoot just the office that asked.
        return out
    except Exception:  # noqa: BLE001 — the old list is always a safe answer
        return all_owners()


def _cache_dir(today: "dt.date | None" = None) -> Path:
    import datetime as _dt
    today = today or _dt.date.today()
    return SHOT_CACHE / today.isoformat()


def cached_shot(owner: str) -> Path | None:
    """Today's already-captured PNG for this owner, or None."""
    p = _cache_dir() / f"{_slug(owner)}.png"
    return p if p.exists() and p.stat().st_size > 0 else None


@contextlib.contextmanager
def _capture_lock():
    """Yields True if we hold today's capture lock, False if someone else does.
    The kernel drops it when the holder dies, so it can't be left stuck."""
    import fcntl
    d = _cache_dir()
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".capturing", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def start_prewarm(owner: str, *, env: dict, headless: bool = False):
    """Start the pictures in the background, `owner` first. Returns the Popen,
    or None when there's nothing to do. Never raises: this is only a head start."""
    try:
        import fcntl  # noqa: F401 -- no lock on Windows, so no background run
        if cached_shot(owner):
            return None
        d = _cache_dir()
        d.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, "-u", "-m", "automations.office_metrics.metrics_shot",
               "--owner", owner, "--capture-only"]
        if headless:
            cmd.append("--headless")
        # Output to a file, never the runner's pipe: whoever launched the runner
        # reads that pipe to its end, and would wait for the pictures too.
        with open(d / "prewarm.log", "a") as log:
            return subprocess.Popen(
                cmd, cwd=str(Path(__file__).resolve().parents[2]), env=env,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True)
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ pictures didn't start early ({type(e).__name__}: {e}); "
              f"the picture step will take them", flush=True)
        return None


def wait_for_prewarm(owner: str, *, wait_s: float, poll_s: float = 3.0) -> "Path | None":
    """This owner's PNG from a capture already running, or None as soon as
    nobody is capturing (or after `wait_s`)."""
    started = time.monotonic()
    while True:
        png = cached_shot(owner)
        if png:
            return png
        try:
            with _capture_lock() as free:
                pass
        except Exception:  # noqa: BLE001 -- Windows / unreadable folder
            return None
        if free or time.monotonic() - started >= wait_s:
            return cached_shot(owner)
        time.sleep(poll_s)


def capture_only(owner: str, *, filter_field: str, headless: bool = False) -> int:
    """The background run: fill today's pictures, post nothing."""
    with _capture_lock() as mine:
        if not mine:
            print("another run is already taking today's pictures")
            return 0
        t0 = time.monotonic()
        got = capture_all(own_first(owner, owners_on_this_box()),
                          filter_field=filter_field, headless=headless,
                          budget_s=PREWARM_BUDGET_S, profile_dir=PREWARM_PROFILE)
        print(f"=== {len(got)} picture(s) in {time.monotonic() - t0:.0f}s ===",
              flush=True)
        return 0 if got else 1


def _looks_blank(png: Path) -> bool:
    """True when the board under the filter row has no data drawn in it.

    A real board has ~10% dark pixels below the filters; an owner missing from
    the view renders filter captions and white space — 0.000% (measured on all
    24 shots, 2026-10-10). 0.5% sits far from both."""
    try:
        from PIL import Image
        im = Image.open(png).convert("L")
    except Exception:  # noqa: BLE001 — can't judge it, don't block on it
        return False
    w, h = im.size
    body = im.crop((0, int(h * 0.18), w, int(h * 0.88)))
    hist = body.histogram()
    dark = sum(hist[:200])
    return dark / max(1, sum(hist)) < 0.005


def _slug(owner: str) -> str:
    return owner.lower().replace(" ", "_").replace("/", "-")


# The runner kills a metric at 20 minutes (runner.PER_METRIC_TIMEOUT_S). With 30+
# offices one pass no longer fits: the first office on each Lucy had its own
# picture on disk, kept shooting everyone else's, and died before posting it
# (Tableau Metrics dropped on daily_metrics + salik_metrics every morning from
# 2026-11-03). Stop in time to post; the next office resumes off the same cache.
# 12 -> 15 min 2026-12-26: Lucy 4 keeps 20 offices after the split, about 14 min
# of pictures, so one sign-in covers them. Still 5 min under the runner's limit.
CAPTURE_BUDGET_S = 15 * 60


def own_first(owner: str, owners: list[str]) -> list[str]:
    """`owners` with `owner` at the front, so the office running this capture
    always gets its own picture before the budget can run out."""
    return [owner] + [o for o in owners if o.lower() != owner.lower()]


def capture_all(owners: list[str], *, filter_field: str, headless: bool = False,
                verbose: bool = True, budget_s: "float | None" = None,
                profile_dir=None) -> dict:
    """Capture EVERY owner's filtered Metrics view inside ONE Tableau session.

    Why: the per-office capture used to open its own browser and do a full
    ownerville→Tableau SSO handshake for each office — eight logins for eight
    pictures of the same board (Megan 2026-07-16: "why is it so long if there's
    an all teams view?"). Logging in once and only re-filtering per office drops
    7 of the 8 logins; each office then costs just a re-render + export.

    Writes into a per-DAY cache so whichever office runs first pays the capture
    and the rest just post the PNG (same idea as METRICS_XTAB_CACHE).

    `budget_s`: stop starting new shots after this long. Offices left out aren't
    lost -- each one captures from where this stopped when its own run gets here."""
    from automations.shared.tableau_patchright import tableau_session
    from automations.tableau_screenshots import capture as _cap
    out_dir = _cache_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    got: dict = {}
    started = time.monotonic()
    kw = {"profile_dir": profile_dir} if profile_dir else {}
    with tableau_session(headless=headless, allow_form_login=False,
                         verbose=verbose, **kw) as page:
        for owner in owners:
            dest = out_dir / f"{_slug(owner)}.png"
            if dest.exists() and dest.stat().st_size > 0:
                got[owner] = dest
                if verbose:
                    print(f"  ↺ cached: {owner}", flush=True)
                continue
            if budget_s is not None and time.monotonic() - started >= budget_s:
                print(f"  ⏱ {int(budget_s // 60)} min used -- stopping here so this "
                      f"office can post; the next office resumes at {owner}",
                      flush=True)
                break
            url = build_view_url(owner, filter_field=filter_field)
            try:
                png = _cap.capture_page(page, _spec(owner, url), out_dir,
                                        verbose=verbose)
                Path(png).replace(dest)
                got[owner] = dest
                if verbose:
                    print(f"  ✓ {owner}: {dest.name} "
                          f"({dest.stat().st_size // 1024} KB)", flush=True)
            except Exception as e:  # noqa: BLE001 — one office must not kill the rest
                print(f"  ⚠ {owner}: capture failed — {type(e).__name__}: {e}",
                      flush=True)
    return got


def _spec(owner: str, url: str) -> dict:
    """capture_page spec — full-canvas image of the dashboard (like the country
    trackers' canvas crop). No bar-crop: the Metrics view is one board, not a
    stacked multi-page like the D2D tracker."""
    return {
        "id": f"metrics_shot_{owner.lower().replace(' ', '_')}",
        "title": f"Metrics — {owner}",
        "url": url,
        "crop": "canvas",
    }


def capture(owner: str | None, *, out_dir: Path, filter_field: str,
            no_filter: bool = False, headless: bool = False,
            verbose: bool = True) -> Path:
    """Log in to Tableau once, navigate to the Metrics view (owner-filtered, or
    all-teams if no_filter), and save the board as a PNG. Returns the image path."""
    from automations.shared.tableau_patchright import tableau_session
    from automations.tableau_screenshots import capture as _cap
    url = build_view_url(owner, filter_field=filter_field, no_filter=no_filter)
    if verbose:
        print(f"  view: {url}", flush=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = owner or "all_teams"
    with tableau_session(headless=headless, allow_form_login=False,
                         verbose=verbose) as page:
        return _cap.capture_page(page, _spec(tag, url), out_dir, verbose=verbose)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="metrics_shot")
    ap.add_argument("--owner", default=os.environ.get("METRICS_SHOT_OWNER"),
                    help="ICD Owner Name to filter the Metrics view to "
                         "(env METRICS_SHOT_OWNER).")
    ap.add_argument("--filter-field", default=DEFAULT_FILTER_FIELD,
                    help="Tableau filter caption on the Metrics view "
                         "(default 'Owner Name').")
    ap.add_argument("--live", action="store_true",
                    help="capture AND post the image into the office thread.")
    ap.add_argument("--dry-run", action="store_true",
                    help="capture + save the PNG to Downloads, DO NOT post "
                         "(preview the screenshot before wiring it live).")
    ap.add_argument("--no-filter", action="store_true",
                    help="capture the ALL-TEAMS view (no per-office filter) — "
                         "for Raf's #alphalete-sales / previewing the raw board.")
    ap.add_argument("--dm", default=None, metavar="USER",
                    help="preview: DM the captured PNG to this Slack user (id / "
                         "email / name) instead of posting to the office thread. "
                         "Overrides --live/--dry-run — nothing hits a channel.")
    ap.add_argument("--fresh", action="store_true",
                    help="ignore today's cached shot and re-capture this office "
                         "on its own (use if a cached capture went bad).")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--capture-only", action="store_true",
                    help="fill today's picture cache for this Lucy's offices and "
                         "stop; never posts (the runner's early start).")
    args = ap.parse_args(argv)

    # --no-filter needs no owner; a filtered shot does.
    if not args.no_filter and not args.owner:
        print("--owner (or METRICS_SHOT_OWNER) is required (or use --no-filter "
              "for the all-teams view).")
        return 2
    if args.capture_only:
        if not args.owner:
            print("--capture-only needs --owner")
            return 2
        return capture_only(args.owner, filter_field=args.filter_field,
                            headless=args.headless)
    live = args.live and not args.dry_run and not args.dm

    scope = "ALL TEAMS" if args.no_filter else args.owner
    mode = f"DM→{args.dm}" if args.dm else ("LIVE" if live else "DRY-RUN")
    out_dir = (Path.home() / "Downloads") if live else Path(tempfile.gettempdir())
    label = "Tableau Metrics — All Teams" if args.no_filter else \
            f"Tableau Metrics — {args.owner}"
    print(f"=== 📸 {label} — {mode} ===", flush=True)
    try:
        png = None
        # Shared-session path (the normal per-office run): reuse today's cached
        # shot if another office already captured it, else capture EVERY office
        # in ONE login and take mine from that. Turns 8 logins into 1.
        if not args.no_filter and not args.fresh:
            waited = time.monotonic()
            png = wait_for_prewarm(args.owner, wait_s=CAPTURE_BUDGET_S)
            if png:
                print(f"  ↺ using today's cached shot: {png.name}", flush=True)
            else:
                print("  no cached shot — capturing ALL offices in one session "
                      "(subsequent offices reuse these)", flush=True)
                got = capture_all(own_first(args.owner, owners_on_this_box()),
                                  filter_field=args.filter_field,
                                  headless=args.headless, verbose=True,
                                  # waiting counts: the runner's 20 min cover both
                                  budget_s=max(0.0, CAPTURE_BUDGET_S - (
                                      time.monotonic() - waited)))
                png = got.get(args.owner) or cached_shot(args.owner)
        if png is None:
            png = capture(args.owner, out_dir=out_dir,
                          filter_field=args.filter_field,
                          no_filter=args.no_filter, headless=args.headless,
                          verbose=True)
    except Exception as e:  # noqa: BLE001
        print(f"✗ capture failed: {type(e).__name__}: {e}")
        return 1
    if png is None:
        print(f"✗ no shot produced for {args.owner!r}")
        return 1
    print(f"✓ captured: {png}  ({png.stat().st_size // 1024} KB)", flush=True)
    if not args.no_filter and _looks_blank(png):
        # The owner isn't in the Metrics view's "ICD Owner Name (rep)" list, so
        # the filter lands on "None" and the board renders headers only. That
        # image went to Lala's inbox on 2026-10-10 [[feedback_never_post_blank]].
        if os.environ.get("PAUSE_WHEN_NO_SALES") == "1":
            # offices.Office.pause_when_no_sales: sells AT&T only some weeks.
            print(f"⏸ PAUSED: the Metrics board is empty for {args.owner!r} — "
                  f"no AT&T sales this week; nothing posted, comes back with "
                  f"the first sale")
            return 0
        # Don't leave the blank in today's cache: every retry reused it and could
        # never come out clean, even after Tableau filled in (nii, 2026-12-30).
        bad = cached_shot(args.owner)
        if bad and bad == Path(png):
            bad.unlink()
            print("  blank picture dropped; the next try takes a new one")
        print(f"✗ the Metrics board is EMPTY for {args.owner!r} — the owner "
              f"isn't in the view's ICD Owner Name (rep) list; NOT posting")
        return 1

    # Preview DM — image goes to one person, never a channel.
    if args.dm:
        from automations.shared.slack_metrics_post import (
            dm_user_with_file, SlackPostError)
        try:
            # as_bot=False → the per-user metrics token (SLACK_USER_TOKEN, the
            # xoxp Lucy token every metric already posts with). The bot token
            # isn't configured on the mini, so the default as_bot=True failed.
            dm_user_with_file(png, user=args.dm, as_bot=False,
                              comment=f"📸 Preview — {label} (scope: {scope})",
                              file_name=f"{label}.png")
            print(f"  ✓ Slack: DM'd preview to {args.dm}")
        except SlackPostError as e:
            print(f"✗ preview DM failed: {e}")
            return 1
        print("=== done ===")
        return 0

    if not live:
        print("  (dry-run — image saved, NOT posted. Open it to check the crop "
              "+ that it shows only this office's data.)")
        print("=== done ===")
        return 0

    from automations.shared.slack_metrics_post import (
        post_reply_with_image, SlackPostError)
    try:
        post_reply_with_image(
            png, comment="📸 Tableau Metrics",
            react_emoji="camera_with_flash", file_name=f"{label}.png")
        print("  ✓ Slack: posted Tableau Metrics screenshot")
    except SlackPostError as e:
        print(f"✗ Slack post failed: {e}")
        return 1
    print("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
