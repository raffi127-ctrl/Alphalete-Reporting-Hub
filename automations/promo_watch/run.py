"""Promo Watch — daily pictures of churn + cancel rate for a short list of reps, by DM.

Raf 2026-12-09: Trang wants to promote someone out, and Raf wants to watch the
churn and cancel rate of that person's team every day, by Slack DM to him and
Trang. Who gets each watch: watches.py. Which REPS are on it: a private Google
Sheet (watches.REPS_SHEET_ID, one tab per watch) — the repo is public, so rep
names never go in code. The last good read of each tab is kept, so a Sheets
blip doesn't stop the send; a tab with its "Rep" header but no names = the
watch is paused, nothing is sent.

ONGOING (Raf 2026-12-09, after the first picture: "Can we make the cancel and
the churn ongoing, please?"): three pictures in one DM, every metric day by
day with the newest day on the left — Cancel Rate, New Internet Churn,
Wireless Churn. Cancel's days come straight from Tableau; churn's are saved
each morning to the private Sheet, so churn fills in one day at a time (see
history.py).

SOURCES (both read for this run only, never from another report's files)
  Cancel rate   Tableau → CancelRatesRunningSumRaf → AllExpanded
                worksheet "Internet Cancel Rates (Daily)", rows where
                Owner Name = the watch's owner. Rate = running sum of canceled
                internet orders / internet sales over the view's 30-day window,
                one column per day — the newest 7 are shown.
  Churn         Tableau → ATT TRACKER 2_1 - D2D → CHURN → INTAllTeams (New
                Internet) and → WirelessAllTeams (Wireless, Megan 2026-12-09:
                "add it"), worksheet "ICD Churn", rows where
                ICD Owner Name (rep) = the watch's owner. Disconnects /
                activations for 0-30 / 30 / 60 / 90 days.
  All three views are the same all-office ones Trang's daily metrics thread slices
  (office_metrics.offices.ALL_OFFICE_*), so the numbers match that thread.
  Cell colors are Tableau's own Green / Yellow / Red, not ours.

THE TEAM ROW sums the watched reps' counts (cancels/sales, disconnects/
activations) and divides — a rate is never averaged.

SAFETY
  * Sends once per watch per day (state file); --force sends again.
  * A live send only goes out as Lucy. From a laptop the Slack token is the
    person's own, so the run refuses instead of DMing Trang as Megan.
  * Fails (exit 1) if any view has no rows for the owner or none of the
    watched reps are found — never a blank picture.

  python -m automations.promo_watch.run --dry-run          # pull + picture, no DM
  python -m automations.promo_watch.run --preview          # picture to Megan only
  python -m automations.promo_watch.run                    # the daily send
  python -m automations.promo_watch.run --csv-dir DIR --dry-run   # reuse ni/wl/cancel.csv
Python 3.9-safe; macOS + Windows.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

from automations.new_internet_churn import pull as ni
from automations.ongoing_cancel import pull as oc
from automations.office_metrics import offices
from automations.promo_watch import history as H
from automations.promo_watch import watches as W

REPORT_ID = "promo_watch"
PERIODS = ni.PERIODS                                  # ("0-30", "30", "60", "90")
# The wireless view's worksheet has its own name (opt_phase.WIRELESS_CHURN_SHEET);
# "ICD Churn" only matches it by the rename-tolerant fallback, with a warning.
WL_WORKSHEET = "ICD Churn (Wireless)"
LUCY_USER_ID = "U0BCG8F9B5Z"                          # Lucy Reporting (every Lucy box)
REPO = Path(__file__).resolve().parent.parent.parent
OUT_DIR = REPO / "output" / "promo_watch"
STATE = Path.home() / ".config" / "recruiting-report" / "promo_watch" / "state.json"


class WatchError(RuntimeError):
    pass


def _norm(name: str) -> str:
    return " ".join((name or "").split()).lower()


@contextlib.contextmanager
def _env(**kv):
    old = {k: os.environ.get(k) for k in kv}
    os.environ.update(kv)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ── pull ────────────────────────────────────────────────────────────────────

def pull(out_dir: Path) -> "tuple[Path, Path, Path]":
    """All three crosstabs in one hidden Tableau session."""
    from automations.shared.tableau_patchright import (
        download_crosstab_patchright, tableau_session)
    out_dir.mkdir(parents=True, exist_ok=True)
    ni_csv, wl_csv, cancel_csv = (out_dir / "ni.csv", out_dir / "wl.csv",
                                  out_dir / "cancel.csv")
    with tableau_session(headless=True, verbose=False) as page:
        download_crosstab_patchright(offices.ALL_OFFICE_CHURN_NI, ni.WORKSHEET,
                                     ni_csv, verbose=False, page=page)
        download_crosstab_patchright(offices.ALL_OFFICE_CHURN_WL, WL_WORKSHEET,
                                     wl_csv, verbose=False, page=page)
        download_crosstab_patchright(offices.ALL_OFFICE_CANCEL_VIEW, oc.WORKSHEET,
                                     cancel_csv, verbose=False, page=page)
    return ni_csv, wl_csv, cancel_csv


# ── build ───────────────────────────────────────────────────────────────────

def _rate(num, denom, places: int) -> Optional[str]:
    if not denom:
        return None
    return f"{num / denom * 100:.{places}f}%"


def _cancel_cell(per_day: dict, counts: dict, day: Optional[str]) -> Optional[dict]:
    if not day:
        return None
    val, color = per_day.get(day, ("", ""))
    c = counts.get(day) or [None, None]
    num, denom = c[0], c[1]
    if not val and denom:
        val = _rate(num or 0.0, denom, 1)
    if not val:
        return None
    return {"pct": val, "color": color or "", "num": num, "denom": denom}


def _team_churn(rows: list, key: str) -> dict:
    out = {}
    for p in PERIODS:
        slots = [r[key][p] for r in rows if p in r[key]]
        num = sum(s.get("num") or 0.0 for s in slots)
        den = sum(s.get("denom") or 0.0 for s in slots)
        if den:
            out[p] = {"pct": _rate(num, den, 2), "num": num, "denom": den, "color": ""}
    return out


def read_reps(values: list) -> list:
    """A Sheet tab's rows -> rep names from column A under a "Rep" header, in
    order, blanks + repeats dropped. No "Rep" header anywhere = [] AND raises,
    because that is a broken tab, not an empty list."""
    for i, row in enumerate(values):
        if row and str(row[0]).strip().lower() == "rep":
            break
    else:
        raise WatchError('the rep list tab has no "Rep" header in column A')
    out, seen = [], set()
    for row in values[i + 1:]:
        name = " ".join(str(row[0]).split()) if row else ""
        if name and _norm(name) not in seen:
            seen.add(_norm(name))
            out.append(name)
    return out


def load_reps(watch: W.Watch) -> list:
    cache = STATE.parent / f"{watch.key}-reps.json"
    try:
        from automations.recruiting_report import fill
        values = fill.open_by_key(W.REPS_SHEET_ID).worksheet(watch.title).get_all_values()
    except Exception as e:  # noqa: BLE001 — a Sheets blip: use the last good list
        print(f"  couldn't read the rep list ({type(e).__name__}: {e}); using the last copy")
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise WatchError(f"couldn't read the '{watch.title}' tab of the Promo Watch "
                             "Sheet and there's no saved copy on this machine")
    reps = read_reps(values)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(reps, ensure_ascii=False), encoding="utf-8")
    return reps


def build(watch: W.Watch, reps: list, churn: dict, cancel: dict, wireless: dict) -> dict:
    """churn / wireless = new_internet_churn.pull.parse() of the NI / wireless
    view, cancel = ongoing_cancel.pull.parse(), all already sliced to
    watch.owner. Returns what render() draws."""
    if not churn.get("reps"):
        raise WatchError(f"churn view returned no reps for {watch.owner} — "
                         "the INTAllTeams view or its owner filter changed")
    if not wireless.get("reps"):
        raise WatchError(f"wireless churn view returned no reps for {watch.owner} — "
                         "the WirelessAllTeams view or its owner filter changed")
    if not cancel.get("rows"):
        raise WatchError(f"cancel view returned no reps for {watch.owner} — "
                         "the AllExpanded view or its owner filter changed")
    days = cancel["days"]
    today = days[0] if days else None
    churn_by = {_norm(k): v for k, v in churn["reps"].items()}
    wl_by = {_norm(k): v for k, v in wireless["reps"].items()}
    cancel_by = {_norm(r["rep"]): r for r in cancel["rows"]}
    counts = cancel.get("counts") or {}

    rows = []
    for name in reps:
        ch = churn_by.get(_norm(name)) or {}
        wl = wl_by.get(_norm(name)) or {}
        cr = cancel_by.get(_norm(name))
        cnt = counts.get((cr["owner"], cr["rep"]), {}) if cr else {}
        per_day = cr["per_day"] if cr else {}
        rows.append({
            "rep": name,
            "cancel": _cancel_cell(per_day, cnt, today),
            "churn": {p: ch[p] for p in PERIODS if p in ch},
            "wl": {p: wl[p] for p in PERIODS if p in wl},
            "found": bool(ch or wl or cr),
        })

    missing = [r["rep"] for r in rows if not r["found"]]
    if len(missing) == len(rows):
        raise WatchError(f"none of the {len(rows)} reps on {watch.title} are in "
                         f"Tableau under {watch.owner} — check the names in its Sheet tab")

    def _sum_cancel(key):
        num = sum((r[key] or {}).get("num") or 0.0 for r in rows)
        den = sum((r[key] or {}).get("denom") or 0.0 for r in rows)
        pct = _rate(num, den, 1)
        return {"pct": pct, "color": "", "num": num, "denom": den} if pct else None

    return {
        "title": watch.title,
        "owner": watch.owner,
        "data_day": today,
        "rows": rows,
        "team": {"rep": f"Team ({len(rows)} reps)", "cancel": _sum_cancel("cancel"),
                 "churn": _team_churn(rows, "churn"), "wl": _team_churn(rows, "wl")},
        "missing": missing,
    }


def summary_text(board: dict) -> str:
    def c(cell):
        if not cell:
            return "—"
        if cell.get("denom"):
            return f"{cell['pct']} ({int(cell.get('num') or 0)}/{int(cell['denom'])})"
        return cell["pct"]
    lines = [f"{board['title']} — data through {board['data_day']}"]
    for r in [board["team"]] + board["rows"]:
        churn = "  ".join(f"{p}:{c(r['churn'].get(p))}" for p in PERIODS)
        wl = "  ".join(f"{p}:{c(r['wl'].get(p))}" for p in PERIODS)
        lines.append(f"  {r['rep']:<24} cancel {c(r['cancel']):<16} NI {churn}")
        lines.append(f"  {'':<24} {'':<23} WL {wl}")
    if board["missing"]:
        lines.append("  not in Tableau: " + ", ".join(board["missing"]))
    return "\n".join(lines)


# ── send ────────────────────────────────────────────────────────────────────

def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:  # noqa: BLE001
        return {}


def _save_state(key: str, day: str) -> None:
    st = _state()
    st[key] = day
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=1))


@contextlib.contextmanager
def _send_lock(key: str, stale_s: float = 1800):
    """Yield True while this process holds the send lock for `key`, False if
    another run holds it. Lock = a file created with O_EXCL (atomic on macOS
    and Windows); one older than `stale_s` is a crashed run's and is taken over."""
    lock = STATE.parent / f"{key}.sending"
    lock.parent.mkdir(parents=True, exist_ok=True)

    def _take() -> bool:
        try:
            os.close(os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except FileExistsError:
            return False

    got = _take()
    if not got:
        try:
            if time.time() - lock.stat().st_mtime > stale_s:
                lock.unlink()
                got = _take()
        except OSError:
            got = False
    try:
        yield got
    finally:
        if got:
            try:
                lock.unlink()
            except OSError:
                pass


def _sender_is_lucy() -> "tuple[bool, str]":
    from automations.shared.slack_metrics_post import _client
    me = _client().auth_test()
    return me.get("user_id") == LUCY_USER_ID, f"{me.get('user')} ({me.get('user_id')})"


def deliver(pngs: list, comment: str, users: list) -> dict:
    """All the pictures in ONE message to one group DM (users + the token's
    owner). Delivered = Slack said ok AND every picture is on the message."""
    from automations.shared.slack_metrics_post import _client
    client = _client()
    channel = client.conversations_open(users=",".join(users))["channel"]["id"]
    resp = client.files_upload_v2(
        channel=channel, initial_comment=comment,
        file_uploads=[{"file": str(p), "filename": p.name, "title": t} for p, t in pngs])
    files = resp.get("files") or []
    return {"ok": resp.get("ok"), "channel": channel,
            "files": [f.get("id") for f in files],
            "delivered": bool(resp.get("ok")) and len(files) == len(pngs)}


def _terminated_check(names: list, label: str, timeout_s: float = 60) -> None:
    """House rule: every report checks its names against Terminated ICDs. It
    reads a Sheet, which can stall on a quota wait (it did on 2026-12-09), so
    it runs on a side thread with a time limit and AFTER the DM — a slow Sheet
    never delays or blocks the send."""
    import threading

    def _go():
        try:
            from automations.shared import terminated_icds as ti
            ti.alert_terminated(names, report_label=label)
        except Exception as e:  # noqa: BLE001 — advisory only
            print(f"⚠ terminated check skipped ({e})")

    t = threading.Thread(target=_go, daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        print(f"⚠ terminated check skipped (no answer from the Sheet in {int(timeout_s)}s)")


def dm_line(board: dict, today: dt.date) -> str:
    return (f"👀 {board['title']} · Ongoing Cancel & Churn · "
            f"{today.strftime('%a')} {today.month}/{today.day}")


# ── main ────────────────────────────────────────────────────────────────────

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--watch", action="append", choices=sorted(W.BY_KEY),
                    help="only this watch (repeatable). Default: every watch.")
    ap.add_argument("--dry-run", action="store_true", help="pull + picture, no DM")
    ap.add_argument("--preview", nargs="?", const=W.MEGAN, metavar="SLACK_ID",
                    help="DM the picture only to this person (default Megan)")
    ap.add_argument("--force", action="store_true", help="send even if already sent today")
    ap.add_argument("--csv-dir", help="use ni.csv + cancel.csv already in this folder")
    ap.add_argument("--out", help=f"folder for the pictures (default {OUT_DIR})")
    a = ap.parse_args(argv)

    from automations.promo_watch import render
    today = dt.date.today()
    out = Path(a.out) if a.out else OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    chosen = [W.BY_KEY[k] for k in (a.watch or [w.key for w in W.WATCHES])]
    live = not a.dry_run and not a.preview

    if live:
        st = _state()
        todo = [w for w in chosen if a.force or st.get(w.key) != today.isoformat()]
        for w in chosen:
            if w not in todo:
                print(f"{w.title}: already sent today — nothing to do (--force to resend)")
        if not todo:
            return 0
        chosen = todo
        is_lucy, who = _sender_is_lucy()
        if not is_lucy:
            print(f"refusing to send: this machine's Slack token is {who}, not Lucy. "
                  "Run it on a Lucy, or use --preview / --dry-run here.")
            return 1

    reps_by = {}
    for w in list(chosen):
        try:
            reps_by[w.key] = load_reps(w)
        except WatchError as e:
            print(f"❌ {w.title}: {e}")
            return 1
        if not reps_by[w.key]:
            print(f"{w.title}: no reps listed in its Sheet tab — paused, nothing sent")
            chosen.remove(w)
    if not chosen:
        return 0

    if a.csv_dir:
        d = Path(a.csv_dir)
        ni_csv, wl_csv, cancel_csv = d / "ni.csv", d / "wl.csv", d / "cancel.csv"
    else:
        ni_csv, wl_csv, cancel_csv = pull(out / "_pull")
    print(f"pulled: {ni_csv.name}, {wl_csv.name}, {cancel_csv.name}")

    failed = []
    for w in chosen:
        try:
            reps = reps_by[w.key]
            with _env(CHURN_SLICE_OWNER=w.owner):
                churn = ni.parse(ni_csv)
                wireless = ni.parse(wl_csv)          # same parser + layout (wireless_churn.pull.parse)
            with _env(ONGOING_CANCEL_SLICE_OWNER=w.owner):
                cancel = oc.parse(cancel_csv, days=H.N_DAYS + 1)
            board = build(w, reps, churn, cancel, wireless)
            print(summary_text(board))

            # Churn history: what's saved + this morning's numbers. A failed
            # read must never be followed by a save — that would wipe the tab.
            try:
                saved = H.load(w)
            except Exception as e:  # noqa: BLE001
                print(f"⚠ couldn't read the churn history ({type(e).__name__}: {e}) — "
                      "today only, and nothing saved")
                saved = None
            hist = H.merge(saved or [], H.snapshot_rows(board, today), today)
            if live and saved is not None:
                try:
                    H.save(w, hist)
                except Exception as e:  # noqa: BLE001
                    print(f"⚠ churn history not saved ({type(e).__name__}: {e}) — "
                          "tomorrow's picture will be missing today")

            stem = f"{w.key}-promo-watch-{today.isoformat()}"
            pngs = [
                (render.render_cancel(w.title, H.ongoing_cancel(cancel, reps), today,
                                      out / f"{stem}-1-cancel.png"), "Cancel Rate"),
                (render.render_churn(w.title, "New Internet",
                                     H.ongoing_churn(hist, reps, "New Internet"), today,
                                     out / f"{stem}-2-new-internet-churn.png"),
                 "New Internet Churn"),
                (render.render_churn(w.title, "Wireless",
                                     H.ongoing_churn(hist, reps, "Wireless"), today,
                                     out / f"{stem}-3-wireless-churn.png"),
                 "Wireless Churn"),
            ]
            for p, _ in pngs:
                print(f"picture: {p}")
            if a.dry_run:
                continue
            users = [a.preview] if a.preview else list(w.dm_users)
            if not live:
                res = deliver(pngs, dm_line(board, today), users)
            else:
                with _send_lock(w.key) as got:
                    # Re-check under the lock: a scheduled run and a hand rerun
                    # on the same box must never both DM.
                    if not got or (_state().get(w.key) == today.isoformat() and not a.force):
                        print(f"{w.title}: another run is sending or already sent — skipped")
                        continue
                    res = deliver(pngs, dm_line(board, today), users)
                    if res.get("delivered"):
                        _save_state(w.key, today.isoformat())
            print(f"DM → {', '.join(users)}: {json.dumps(res)[:300]}")
            if not res["delivered"]:
                raise WatchError("the DM did not go through")
        except Exception as e:  # noqa: BLE001
            print(f"❌ {w.title}: {type(e).__name__}: {e}")
            failed.append(w.key)

    for w in chosen:                    # after the send: advisory, never blocks it
        _terminated_check(reps_by.get(w.key, []), w.title)
    if failed:
        return 1
    if live:
        from automations.shared.run_manifest import mark_clean
        mark_clean(REPORT_ID, kind="step")
    return 0


if __name__ == "__main__":
    sys.exit(main())
