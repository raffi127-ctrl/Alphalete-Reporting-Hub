"""A picture of Carlos's live ads, sent by Lucy to him and Maddie Buck -- on request.

WHY (2026-12-03). Carlos: "Can you send a screenshot of all the ads we have
live with the city that they're in, the daily budget, and the account that
they're on, and all the accounts with no live ads over to Maddie Buck and I on
Slack? The message should come from you directly, not you sending it from my
name." "You" in Slack is Lucy (the bot), in the group message the intake watch
already uses -- never his own account.

WHAT IT SENDS. One PNG: every open ad on the newest block of 'carlos' live
ads' (title, city + zip, daily budget, account), the totals, and the accounts
with nothing live (every Octo profile in oat_processing/octo_profiles.json that
has no open ad). Plus a two-line caption with the same totals and names, so it
reads on a phone without opening the picture.

THE SIDE NOTE (Carlos, same day: "If there's history that the ad doesn't
forward the resumes, can you make a side note next to the name of the account
for the ones that don't have live ads?"). An empty account gets a note when its
MOST RECENT ads took applicants on Indeed ('Ad Ledger') and none reached
ApplicantStream ('Ad Sales Data') in the weeks those ads ran -- see
forwarding_notes(). Pinnacle on 12/3: its last 2 ads, 60 applicants, 0 arrived.
An account with no ad on the ledger gets no note: nothing to judge is not a
history.

HOW A REQUEST REACHES LUCY. This Mac holds no Slack token. The request is one
line in live_ads_post_request.txt ("YYYY-MM-DD HH:MM  who asked"), committed;
Lucy 2's 30-minute board pass pulls the repo, and intake_watch --send calls
deliver_if_asked() here. A request is sent ONCE (output/ad_ledger/
live_ads_post.json remembers it) and only while it is under a day old, so a
fresh clone or a lost state file can never re-send an old one.

    python -m automations.ad_ledger.live_ads_post               # preview: writes the PNG, prints the caption
    python -m automations.ad_ledger.live_ads_post --send        # Lucy only: send the pending request, if any
"""
from __future__ import annotations  # the office machines run Python 3.9

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from automations.ad_ledger import store

HERE = Path(__file__).resolve().parent
REQUEST_PATH = HERE / "live_ads_post_request.txt"
PROFILES_PATH = HERE.parent / "oat_processing" / "octo_profiles.json"
STATE_PATH = HERE.parents[1] / "output" / "ad_ledger" / "live_ads_post.json"
PNG_PATH = HERE.parents[1] / "output" / "ad_ledger" / "live_ads.png"
TRACKER_TAB = "carlos' live ads"
PEOPLE = ("U046G04P5LG", "U09HN07PPU5")     # Carlos, Maddie Buck (the account she uses) -- same group as intake_watch
REQUEST_MAX_AGE = dt.timedelta(hours=24)
MAX_TRIES = 2                               # per request line
MIN_APPLICANTS = 5                          # an ad with fewer on Indeed proves nothing about forwarding


# --- what is live -----------------------------------------------------------
def all_accounts() -> List[str]:
    """Every Indeed account Carlos has a profile for, as the tracker spells it."""
    out: List[str] = []

    def walk(o) -> None:
        if isinstance(o, dict):
            if "title" in o and "uuid" in o:
                out.append(store.account_name(str(o["title"]).strip()))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(json.loads(PROFILES_PATH.read_text(encoding="utf-8")))
    return out


def _week(v: str) -> Optional[dt.date]:
    try:
        return dt.datetime.strptime(str(v).strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def _money(v) -> float:
    try:
        return float(str(v).replace("$", "").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def build(rows: List[List], accounts: List[str], ledger: Optional[List[List]] = None,
          feed: Optional[List[List]] = None) -> Dict:
    """The open ads of the newest week block, the accounts with none, and a
    forwarding note for those of them that earned one. `rows` is the tracker
    A..I as it displays, header first."""
    body = [list(r) + [""] * (9 - len(r)) for r in rows[1:]]
    weeks = [w for w in (_week(r[0]) for r in body) if w]
    if not weeks:
        raise ValueError("no week block on the tracker")
    newest = max(weeks)
    ads = []
    for r in body:
        if _week(r[0]) != newest or not r[5].strip() or r[4].strip().lower() != "yes":
            continue
        m = re.match(r"^(.*?),\s*[A-Z]{2}\s+(\d{5})$", r[8].strip())
        city = "%s %s" % (m.group(1), m.group(2)) if m else r[8].strip()
        ads.append({"title": r[5].strip(), "city": city, "budget": _money(r[6]), "account": r[3].strip()})
    if len(ads) < 3:
        raise ValueError("only %d open ad(s) read -- the tracker is loading or mis-shaped" % len(ads))
    have = {store.account_name(a["account"]).lower() for a in ads}
    empty = [a for a in accounts if a.lower() not in have]
    daily = sum(a["budget"] for a in ads)
    notes = forwarding_notes(ledger or [], feed or [], empty)
    return {"ads": ads, "empty": empty, "notes": notes, "daily": daily, "weekly": daily * 7, "week_ending": newest}


def _squeeze(v: str) -> str:
    return re.sub(r"[^a-z]", "", str(v).lower())


def _day(v) -> Optional[dt.date]:
    s = str(v or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _monday(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def forwarding_notes(ledger: List[List], feed: List[List], accounts: List[str]) -> Dict[str, str]:
    """{account: note} for the accounts whose most recent ads did not forward.

    Per ad on the ledger with MIN_APPLICANTS or more on Indeed: the account's
    whole pull on 'Ad Sales Data' over the ad's weeks (posting week to last-
    activity week). By ACCOUNT, not by title -- the board renames titles
    ('AT&T Sales Representative (Spanish Required)' arrives as 'AT&T Sales
    Representative'). Zero pull = that ad did not forward. Counted back from
    the newest ad and stopped at the first one that did forward, so a break
    that was fixed is not held against the account."""
    if not ledger or not feed:
        return {}
    lx = {n: i for i, n in enumerate(ledger[0])}
    need = ("Indeed Account", "Posted", "Applicants (Indeed)", "Applies", "Last Activity")
    if any(n not in lx for n in need):
        return {}
    pulls = []                                       # (squeezed account, week start, pull)
    for r in feed[1:]:
        r = list(r) + [""] * (11 - len(r))
        wk = _day(r[10])
        if wk and str(r[2]).strip():
            pulls.append((_squeeze(r[2]), wk, _money(r[6])))
    if not pulls:
        return {}                                    # the feed did not load: no verdicts from an empty read
    out: Dict[str, str] = {}
    for acct in accounts:
        key = _squeeze(acct)[:6]
        ads = []
        for r in ledger[1:]:
            r = list(r) + [""] * (len(ledger[0]) - len(r))
            if store.account_name(str(r[lx["Indeed Account"]]).strip()) != acct:
                continue
            posted = _day(r[lx["Posted"]])
            n = int(max(_money(r[lx["Applicants (Indeed)"]]), _money(r[lx["Applies"]])))
            if posted and n >= MIN_APPLICANTS:
                ads.append((posted, _day(r[lx["Last Activity"]]) or posted, n))
        bad = []
        for posted, last, n in sorted(ads, reverse=True):
            lo, hi = _monday(posted), _monday(max(last, posted))
            if sum(p for a, wk, p in pulls if a.startswith(key) and lo <= wk <= hi) > 0:
                break
            bad.append((posted, n))
        if bad:
            since = min(d for d, _n in bad)
            out[acct] = ("Not forwarding resumes: its last %s took %d applicants on Indeed since %d/%d, "
                         "and 0 reached ApplicantStream" % (
                             "ad" if len(bad) == 1 else "%d ads" % len(bad), sum(n for _d, n in bad),
                             since.month, since.day))
    return out


def caption(data: Dict, now: dt.datetime) -> str:
    when = now.strftime("%a %m/%d, %I:%M %p").replace(" 0", " ").replace("/0", "/")
    return ("Carlos asked me to send you both his live ads. As of %s: *%d ads live*, $%s a day ($%s a week).\n"
            "Accounts with nothing live: %s." % (
                when, len(data["ads"]), format(data["daily"], ",.0f"), format(data["weekly"], ",.0f"),
                ", ".join(e + (" (not forwarding resumes)" if e in (data.get("notes") or {}) else "")
                          for e in data["empty"]) or "none"))


# --- the picture ------------------------------------------------------------
_BOLD = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
         r"C:\Windows\Fonts\arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
_PLAIN = ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
          r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def _font(paths: List[str], size: int):
    from PIL import ImageFont
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render(data: Dict, now: dt.datetime, path: Path) -> Path:
    from PIL import Image, ImageDraw
    big, head, bold, plain = _font(_BOLD, 44), _font(_BOLD, 26), _font(_BOLD, 28), _font(_PLAIN, 28)
    small = _font(_PLAIN, 24)
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    def w(text: str, font) -> int:
        try:
            return int(probe.textlength(text, font=font)) + 1
        except AttributeError:                      # an old Pillow
            return font.getsize(text)[0]

    cols = [("AD", "title", "l"), ("CITY", "city", "l"), ("DAILY BUDGET", "budget", "r"), ("ACCOUNT", "account", "l")]
    cell = lambda a, k: ("$%s" % format(a[k], ",.0f")) if k == "budget" else a[k]   # noqa: E731
    widths = [max([w(label, head)] + [w(cell(a, key), plain) for a in data["ads"]]) for label, key, _ in cols]
    pad, gap, row_h, margin = 22, 44, 54, 48
    table_w = sum(widths) + gap * (len(cols) - 1) + pad * 2
    when = now.strftime("%A, %b %d, %Y · %I:%M %p").replace(" 0", " ")
    sub = "%s · %d ads · $%s a day · $%s a week" % (when, len(data["ads"]), format(data["daily"], ",.0f"),
                                                    format(data["weekly"], ",.0f"))
    empty_lines = data["empty"] or ["None: every account has a live ad"]
    notes = data.get("notes") or {}
    note_h = 36
    width = max([table_w, w(sub, small), 640] + [w(e, plain) + pad * 2 for e in empty_lines]
                + [w(n, small) + pad * 2 for n in notes.values()]) + margin * 2
    table_w = width - margin * 2                    # a long note widens the bands, never runs off them
    height = (margin + 56 + 44 + 24 + row_h * (len(data["ads"]) + 2) + 56 + 40 + 16
              + row_h * len(empty_lines) + note_h * sum(1 for e in empty_lines if e in notes) + margin)
    img = Image.new("RGB", (width, height), "#ffffff")
    d = ImageDraw.Draw(img)
    ink, mute, line, band, dark = "#16202b", "#5b6877", "#d9dee5", "#f4f6f9", "#1f2d3d"
    y = margin
    d.text((margin, y), "Live ads", font=big, fill=ink)
    y += 56
    d.text((margin, y + 4), sub, font=small, fill=mute)
    y += 44 + 24
    xs, x = [], margin + pad
    for wd in widths:
        xs.append(x)
        x += wd + gap
    d.rectangle([margin, y, margin + table_w, y + row_h], fill=dark)
    for (label, _key, side), x0, wd in zip(cols, xs, widths):
        d.text((x0 + (wd - w(label, head) if side == "r" else 0), y + 14), label, font=head, fill="#ffffff")
    y += row_h
    for i, a in enumerate(data["ads"]):
        if i % 2:
            d.rectangle([margin, y, margin + table_w, y + row_h], fill=band)
        for (_label, key, side), x0, wd in zip(cols, xs, widths):
            t = cell(a, key)
            d.text((x0 + (wd - w(t, plain) if side == "r" else 0), y + 12), t, font=plain, fill=ink)
        y += row_h
    d.line([margin, y, margin + table_w, y], fill=line, width=2)
    total = "$%s" % format(data["daily"], ",.0f")
    d.text((xs[0], y + 12), "%d ads" % len(data["ads"]), font=bold, fill=ink)
    d.text((xs[2] + widths[2] - w(total, bold), y + 12), total, font=bold, fill=ink)
    d.text((xs[3], y + 12), "a day", font=plain, fill=mute)
    y += row_h + 56
    d.text((margin, y), "Accounts with no live ads (%d)" % len(data["empty"]), font=bold, fill=ink)
    y += 40 + 16
    for i, e in enumerate(empty_lines):
        h = row_h + (note_h if e in notes else 0)
        if not i % 2:
            d.rectangle([margin, y, margin + table_w, y + h], fill=band)
        d.text((margin + pad, y + 12), e, font=plain, fill=ink)
        if e in notes:
            d.text((margin + pad, y + 12 + 36), notes[e], font=small, fill="#b3261e")
        y += h
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(path), "PNG")
    return path


# --- the request ------------------------------------------------------------
def pending(now: dt.datetime, state: Dict) -> Optional[str]:
    """The request line still owed, or None. First non-comment line of the
    request file, starting 'YYYY-MM-DD HH:MM'."""
    try:
        lines = [x.strip() for x in REQUEST_PATH.read_text(encoding="utf-8").splitlines()]
    except OSError:
        return None
    line = next((x for x in lines if x and not x.startswith("#")), "")
    try:
        asked = dt.datetime.strptime(line[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    if line in (state.get("sent") or {}):
        return None
    if not dt.timedelta(minutes=-5) <= now - asked <= REQUEST_MAX_AGE:
        return None                                  # stale (or dated ahead): never sent late
    return line


def _load() -> Dict:
    try:
        d = json.loads(STATE_PATH.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(state: Dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=1))


def read_sheets():
    """(tracker A..I, 'Ad Ledger', 'Ad Sales Data' A..K) as they display."""
    from automations.recruiting_report.fill import open_by_key
    book = open_by_key(store.BOOK_ID)
    return (book.worksheet(TRACKER_TAB).get("A1:I400"), book.worksheet(store.LEDGER_TAB).get("A1:U400"),
            book.worksheet("Ad Sales Data").get("A1:K3000"))


def _upload(png: Path, text: str) -> None:
    """One group message from Lucy to PEOPLE with the picture. Refuses
    (SystemExit) on a machine that does not post as Lucy."""
    from automations.icd_alerts import post as P
    from automations.shared import slack_metrics_post as smp
    P._require_lucy()
    client = smp._client()
    channel = client.conversations_open(users=",".join(PEOPLE))["channel"]["id"]
    client.files_upload_v2(channel=channel, file=str(png), filename="live-ads.png", title="Live ads",
                           initial_comment=text)


def deliver_if_asked(now: Optional[dt.datetime] = None, log=print, read=read_sheets, upload=_upload) -> bool:
    """Send the picture when a request is owed. True when it went."""
    now = now or dt.datetime.now()
    state = _load()
    line = pending(now, state)
    if not line:
        return False
    tries = state.setdefault("tries", {})
    if tries.get(line, 0) >= MAX_TRIES:
        return False                                 # failed twice: stop, do not risk a double post
    tracker, ledger, feed = read()
    data = build(tracker, all_accounts(), ledger, feed)
    png = render(data, now, PNG_PATH)
    tries[line] = tries.get(line, 0) + 1             # counted BEFORE the upload: a timeout can still have posted
    _save(state)
    upload(png, caption(data, now))
    state.setdefault("sent", {})[line] = now.isoformat(timespec="minutes")
    _save(state)
    log("live ads picture: sent to the group (%d ads, %d empty accounts, %d with a forwarding note) for request '%s'" % (
        len(data["ads"]), len(data["empty"]), len(data["notes"]), line[:60]))
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--send", action="store_true", help="Lucy sends the pending request, if there is one")
    ap.add_argument("--out", default=str(PNG_PATH), help="where the preview PNG goes")
    a = ap.parse_args(argv)
    now = dt.datetime.now()
    if a.send:
        sent = deliver_if_asked(now)
        if not sent:
            print("live ads picture: no request owed")
        return 0
    tracker, ledger, feed = read_sheets()
    data = build(tracker, all_accounts(), ledger, feed)
    print(render(data, now, Path(a.out)))
    print(caption(data, now))
    for acct, note in data["notes"].items():
        print("note: %s -- %s" % (acct, note))
    print("request owed: %s" % (pending(now, _load()) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
