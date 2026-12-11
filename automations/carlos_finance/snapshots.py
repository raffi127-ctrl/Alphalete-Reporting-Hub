"""Carlos's P&L pictures in his Slack DM (Carlos 2026-11-29).

    "Every morning I want a screenshot of my overview sent like this and then every
     week whenever there's an update to the weekly override by icd I want a
     screenshot sent like this one"  -> Slack DM from Lucy (his pick)

1. OVERVIEW — every run: the Dashboard tiles + band labels (Dashboard!A8:I19), to a group DM
   of Carlos + Maud + Raf (Carlos 12/4: "send this me maud and Rafael every morning").
3. WEEKLY SUMMARY — every run: Carlos's own 'Weekly Summary' tab (A1:L<last row>), DM to Carlos ONLY
   (Carlos 12/6: "send this to me directly every morning updated").
2. OVERRIDE BY ICD (same group) — only when the newest week column (or its total) changed since
   the last picture: 'Override by ICD (Tableau)' I1 grid, ICD + Total + 8 newest weeks.

How the picture is made: Google's own PDF export of that range (same look as the
sheet, spreadsheets scope is enough), rendered to PNG (pypdfium2, else macOS
qlmanage). Runs on Lucy 2 after the Tiller + Security ledger jobs.
Python 3.9-safe.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from automations.carlos_finance.tiller_sync import PNL, TOKEN, _svc, col, log

CARLOS_SLACK = "U046G04P5LG"
# Morning overview goes to ONE group DM from Lucy: Carlos + Maud Miller + Rafael Hidalgo (Carlos 2026-12-04).
# Override-by-ICD picture goes to the same group, weekly (only when the newest week changes) — Carlos 12/4.
# IDs from resources/owner-slack-ids.md.
OVERVIEW_GROUP = [CARLOS_SLACK, "U045USN7NCD", "U045Z8N0ZQC"]
DASH_TAB, DASH_RANGE = "Dashboard", "A8:I19"   # col A = band labels (12/4)
ICD_TAB = "Override by ICD (Tableau)"
# Carlos 12/6: "send this to me directly every morning updated" — his own Weekly Summary tab (built by
# weekly_views.py at 06:45), DM'd to Carlos ONLY (not the group), every morning.
SUMMARY_TAB = "Weekly Summary"
ICD_WEEKS = 8
STATE = Path.home() / ".config" / "recruiting-report" / "carlos_snapshots.json"


def _token() -> str:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    c = Credentials.from_authorized_user_info(json.load(open(TOKEN)))
    c.refresh(Request())
    return c.token


def export_png(gid: int, rng: str, out: Path, *, landscape: bool = True, sheet_id: str = PNL) -> Path:
    import requests
    url = ("https://docs.google.com/spreadsheets/d/%s/export?format=pdf&gid=%s&range=%s&portrait=%s&fitw=true"
           "&gridlines=false&fzr=false&printtitle=false&sheetnames=false&pagenum=UNDEFINED&horizontal_alignment=CENTER"
           "&top_margin=0.05&bottom_margin=0.05&left_margin=0.05&right_margin=0.05") % (sheet_id, gid, rng, str(not landscape).lower())
    r = requests.get(url, headers={"Authorization": "Bearer " + _token()}, timeout=120)
    r.raise_for_status()
    if "pdf" not in r.headers.get("content-type", ""):
        raise RuntimeError("export returned %s, not a PDF" % r.headers.get("content-type"))
    pdf = out.with_suffix(".pdf")
    pdf.write_bytes(r.content)
    try:
        import pypdfium2 as pdfium
        page = pdfium.PdfDocument(str(pdf))[0]
        page.render(scale=3).to_pil().save(str(out))
    except ImportError:
        tmp = Path(tempfile.mkdtemp())
        subprocess.run(["qlmanage", "-t", "-s", "2400", "-o", str(tmp), str(pdf)], check=True, capture_output=True, timeout=120)
        (tmp / (pdf.name + ".png")).replace(out)
    _trim(out)
    return out


def _trim(png: Path) -> None:
    """Cut the white page margin around the table (PIL if present; otherwise leave as is)."""
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return
    im = Image.open(png).convert("RGB")
    box = ImageChops.difference(im, Image.new("RGB", im.size, (255, 255, 255))).getbbox()
    if box:
        pad = 12
        im.crop((max(0, box[0] - pad), max(0, box[1] - pad), min(im.width, box[2] + pad), min(im.height, box[3] + pad))).save(png)


def _gids(svc, sheet_id: str = PNL) -> dict:
    return {s["properties"]["title"]: s["properties"]["sheetId"] for s in svc.get(spreadsheetId=sheet_id, fields="sheets.properties").execute()["sheets"]}


def icd_grid(svc, sheet_id: str = PNL):
    """(range A1 string for I1 grid trimmed to ICD + Total + 8 weeks, newest week label, newest week total)."""
    v = svc.values().get(spreadsheetId=sheet_id, range="'%s'!I1:J400" % ICD_TAB).execute().get("values", [])
    last = max((i for i, r in enumerate(v) if r and str(r[0]).strip()), default=0) + 1
    top = svc.values().get(spreadsheetId=sheet_id, range="'%s'!K1:K2" % ICD_TAB).execute().get("values", [])
    week = str(top[0][0]).replace("\n", " · ") if top and top[0] else ""   # "P12 · wk 11/29"
    total = top[1][0] if len(top) > 1 and top[1] else ""
    last_col = col(10 + ICD_WEEKS - 1)          # I=8, J=9, K=10 … (col() is 0-based)
    return "I1:%s%d" % (last_col, last), week, total


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:  # noqa: BLE001
        return {}


def _save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=1))


def _dm(png: Path, comment: str, dry: bool) -> str:
    from automations.shared.slack_metrics_post import dm_user_with_file
    res = dm_user_with_file(png, user=CARLOS_SLACK, comment=comment, file_name=png.name, dry_run=dry)
    return json.dumps(res)[:200]


def _group_dm(png: Path, comment: str, dry: bool) -> str:
    """One group DM (Carlos + Maud + Raf) from Lucy for BOTH pictures — Carlos 12/4: "it needs to be a group message"."""
    from automations.shared.slack_metrics_post import dm_users_with_file
    res = dm_users_with_file(png, users=OVERVIEW_GROUP, comment=comment, file_name=png.name, dry_run=dry)
    if not dry and res.get("mode") != "group_dm":
        log("WARNING overview: group DM failed, fell back to %s" % res.get("mode"))
    return json.dumps(res)[:200]


TWO_WEEK_DAYS = (6, 0)   # Sun + Mon (Carlos 12/6): last week's final picture AND the new week's


def _wk_label(sat: dt.date) -> str:
    sun = sat - dt.timedelta(days=6)
    return "%s – %s" % (sun.strftime("%b %-d"), sat.strftime("%b %-d"))


def _two_week_overview(svc, gids, out_dir: Path, today: dt.date, dry: bool) -> None:
    """Carlos 12/6: "Sunday, when you send the overview, that's looking at the new week. Always send two
    screenshots: one for the prior week and one for the new week." Late card charges for Saturday post
    Sun/Mon, so both days send: LAST week (Sun–Sat just ended) then THIS week so far. Points the Dashboard
    week picker (C4) at each week in turn, then puts back whatever was there."""
    import time
    this_sat = today + dt.timedelta(days=(5 - today.weekday()) % 7)
    last_sat = this_sat - dt.timedelta(days=7)
    ser = lambda d: (d - dt.date(1899, 12, 30)).days
    hdr = svc.values().get(spreadsheetId=PNL, range="'Business Weekly'!4:4", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [[]])[0]
    orig = svc.values().get(spreadsheetId=PNL, range="Dashboard!C4", valueRenderOption="FORMULA").execute().get("values", [[""]])[0][0]
    shots = [(last_sat, "Last week · %s (final)" % _wk_label(last_sat)),
             (this_sat, "This week so far · %s" % _wk_label(this_sat))]
    try:
        for sat, title in shots:
            if ser(sat) not in hdr:
                log("overview: no Business Weekly column for week ending %s yet — skipped '%s'" % (sat, title))
                continue
            svc.values().update(spreadsheetId=PNL, range="Dashboard!C4", valueInputOption="USER_ENTERED",
                                body={"values": [["=DATE(%d,%d,%d)" % (sat.year, sat.month, sat.day)]]}).execute()
            time.sleep(4)
            png = export_png(gids[DASH_TAB], DASH_RANGE, out_dir / ("overview-%s-we-%s.png" % (today.isoformat(), sat.isoformat())))
            log("overview %s: %s -> %s" % (title, png, _group_dm(png, "Carlos P&L overview · %s" % title, dry)))
    finally:
        svc.values().update(spreadsheetId=PNL, range="Dashboard!C4", valueInputOption="USER_ENTERED",
                            body={"values": [[orig or "='Business Weekly'!C4"]]}).execute()


def summary_range(svc) -> str:
    """A1:L<last used row> — the table (A:I) plus the pay + food boxes (K:L), whichever runs longer."""
    v = svc.values().get(spreadsheetId=PNL, range="'%s'!A1:L120" % SUMMARY_TAB).execute().get("values", [])
    last = max((i for i, r in enumerate(v) if any(str(c).strip() for c in r)), default=0) + 1
    return "A1:L%d" % last


def run(*, overview: bool, icd: str, dry: bool, summary: bool = True, corrected: str = "", out_dir: Optional[Path] = None, as_of: Optional[dt.date] = None) -> int:
    svc = _svc()
    gids = _gids(svc)
    out_dir = out_dir or Path(tempfile.mkdtemp())
    today = as_of or dt.date.today()
    st = _state()
    if overview:
        if today.weekday() in TWO_WEEK_DAYS:
            _two_week_overview(svc, gids, out_dir, today, dry)
        else:
            png = export_png(gids[DASH_TAB], DASH_RANGE, out_dir / ("overview-%s.png" % today.isoformat()))
            log("overview: %s -> %s" % (png, _group_dm(png, "Carlos P&L overview · %s" % today.strftime("%a %b %-d"), dry)))
    if summary and SUMMARY_TAB in gids:
        png = export_png(gids[SUMMARY_TAB], summary_range(svc), out_dir / ("weekly-summary-%s.png" % today.isoformat()))
        log("weekly summary: %s -> %s" % (png, _dm(png, "Your weekly summary · %s" % today.strftime("%a %b %-d"), dry)))
    if icd != "off":
        rng, week, total = icd_grid(svc)
        # key on the week date only ("wk 11/29"), so adding the "P12" label (12/4) didn't look like a new week
        key = "%s|%s" % ("wk " + week.split("wk ")[-1] if "wk " in week else week, total)
        # icd_group_sent: the group never got the current picture (Carlos 12/4: "resend it tomorrow with
        # them in the group text") — so the first group run sends it once even if the week didn't change.
        if icd == "force" or key != st.get("icd_key") or not st.get("icd_group_sent"):
            png = export_png(gids[ICD_TAB], rng, out_dir / ("override-by-icd-%s.png" % today.isoformat()))
            caption = "Override by ICD updated · newest %s = %s" % (week, total)
            if corrected == "credico":   # Carlos 12/11: "yes, send the corrected override picture"
                caption = "Override by ICD, corrected · now includes the Credico overrides (Nico, Jahvid, Abel) · replaces this morning's picture"
            log("override by icd (%s, %s): %s -> %s" % (week, total, png, _group_dm(png, caption, dry)))
            if not dry:
                st["icd_key"] = key
                st["icd_group_sent"] = True
        else:
            log("override by icd: no change (%s = %s) — not sent" % (week, total))
    if not dry:
        st["last_run"] = dt.datetime.now().isoformat(timespec="seconds")
        _save_state(st)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="make the pictures, don't DM, don't update state")
    ap.add_argument("--no-overview", action="store_true")
    ap.add_argument("--no-summary", action="store_true", help="skip the Weekly Summary picture (Carlos-only DM)")
    ap.add_argument("--icd", choices=["auto", "force", "off"], default="auto", help="auto = only when the newest week changed")
    ap.add_argument("--corrected", choices=["credico"], default="", help="caption for a one-off corrected resend (use with --icd force)")
    ap.add_argument("--out", help="folder to keep the PNGs (default: temp)")
    ap.add_argument("--as-of", help="pretend today is YYYY-MM-DD (test the Sun/Mon two-week pictures)")
    a = ap.parse_args(argv)
    out = Path(a.out) if a.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    as_of = dt.date.fromisoformat(a.as_of) if a.as_of else None
    return run(overview=not a.no_overview, icd=a.icd, dry=a.dry_run, summary=not a.no_summary, corrected=a.corrected, out_dir=out, as_of=as_of)


if __name__ == "__main__":
    raise SystemExit(main())
