"""SMS log pull — every text an office sent or received over a date range, off
the AppStream **SMS List Report** (Reports → NEW REPORTS → SMS List Report,
`index.cfm?p=336`), into the control sheet, one tab per office.

WHY THIS AND NOT THE CALENDAR WALK (Megan 2026-09-26): `sms_thread_dump` reads
threads off each *booking*, so it only ever sees applicants who booked — and
the people most likely to have been left on read are exactly the ones who never
did. This page has no such filter. It also carries two columns the Chat History
does not:

  * **Sent By** — "AI Messaging" on an automated send, the recruiter's name on
    a human one. This is the real answer to "how quick are our HUMAN recruiters
    responding"; the calendar walk could only guess from who booked.
  * **Status** — Delivered / Error, so a text that never arrived stops counting
    as one we sent.

  lucy rerun sms_log --office 11280,23965,24065   # no --machine: goes to the emptiest of Lucy 2/1/3
  ... pull_log.py --office 11280 --week 2       # the week before last
  ... pull_log.py --office 11280 --dates 09-19-2026,09-25-2026
  ... pull_log.py --dry-run                     # scrape, print counts, no write

READ-ONLY on AppStream. The only writes are the sheet tab and a local JSON.

Page mechanics (confirmed from a live screenshot 2026-09-26, office 11280):
From Date / To Date are plain text inputs in **MM-DD-YYYY**, both prefilled
with today; a **Search** button reloads the grid in place. The header then
reads "Bandwidth V2 SMS for <from> - <to>", which the pull checks before it
believes a single row. Columns: No, Type (In/Out), Queued At, Sent At, Sender,
Sender Phone, Recipient, Recipient Phone, Applicant Removed, Source, SMS Type,
Body, Character Count, Credits Used, Status, Sent By. One ordinary day in
Raf's office is ~870 rows, so a week is ~5,000.
"""
from __future__ import annotations  # Lucy 2 runs Python 3.9 — keep lazy

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from automations.recruiting_report import fetch_office as fo
from automations.recruiting_report import fill as _fill
from automations.shared.tableau_patchright import appstream_direct_session
from automations.sms_thread_dump.run import _recruiting_week

from automations.sms_audit.logs_book import SHEET_ID as CONTROL_SHEET_ID  # noqa: E402
TAB_PREFIX = "SMS Log"
OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output"

# What we keep. "No", "Applicant Removed", "Character Count" and "Credits Used"
# are dropped — a week of four offices is ~20k rows and none of those four
# change an answer.
COLUMNS = ["type", "queued_at", "sent_at", "sender", "sender_phone",
           "recipient", "recipient_phone", "source", "sms_type", "body",
           "status", "sent_by"]
HEADER_MAP = {
    "type": "type", "queued at": "queued_at", "sent at": "sent_at",
    "sender": "sender", "sender phone": "sender_phone",
    "recipient": "recipient", "recipient phone": "recipient_phone",
    "source": "source", "sms type": "sms_type", "body": "body",
    "status": "status", "sent by": "sent_by",
}
CELL_CAP = 45000
WRITE_CHUNK = 4000        # rows per update call — see _write_tab


def _rqst(page):
    m = re.search(r"rqst=([A-Za-z0-9_-]+)", page.url or "")
    if m:
        return m.group(1)
    m = re.search(r"rqst=([A-Za-z0-9_-]+)",
                  page.evaluate("() => document.documentElement.innerHTML") or "")
    return m.group(1) if m else None


def _fmt(d):
    return d.strftime("%m-%d-%Y")


def diagnose(page):
    """Everything about the filter form, in one shot. A failed Search is a
    guessing game otherwise, and every guess costs a queue round trip."""
    return page.evaluate(
        r"""() => {
             const q = s => [...document.querySelectorAll(s)];
             return {
               url: location.href,
               inputs: q('input').slice(0, 40).map(i => ({
                 tag: 'input', type: i.type, name: i.name, id: i.id,
                 value: (i.value || '').slice(0, 40),
                 readonly: i.readOnly, hidden: i.offsetParent === null,
                 onclick: (i.getAttribute('onclick') || '').slice(0, 120)})),
               selects: q('select').slice(0, 10).map(s2 => ({
                 name: s2.name, id: s2.id, value: s2.value})),
               buttons: q('button, input[type=submit], input[type=button], a[onclick]')
                 .slice(0, 25).map(b => ({
                   tag: b.tagName, text: (b.innerText || b.value || '').trim().slice(0, 40),
                   id: b.id, name: b.name,
                   onclick: (b.getAttribute('onclick') || '').slice(0, 160),
                   href: (b.getAttribute('href') || '').slice(0, 120)})),
               forms: q('form').slice(0, 6).map(f => ({
                 name: f.name, id: f.id, action: (f.action || '').slice(0, 160),
                 method: f.method,
                 fields: [...f.elements].slice(0, 30).map(
                   e => (e.name || e.id || e.type) + '=' + String(e.value || '').slice(0, 24))})),
               header: ((document.body.innerText || '').match(
                 /SMS for[^\n]*/) || ['(no SMS for … header)'])[0],
             };
           }""")


def _print_diagnosis(office, d):
    print("[sms_log] --- diagnose {} ---".format(office), flush=True)
    print("  url: {}".format(d.get("url")), flush=True)
    print("  header: {}".format(d.get("header")), flush=True)
    for i in d.get("inputs", []):
        if i["hidden"] and not i["value"]:
            continue
        print("  input type={type} name={name!r} id={id!r} value={value!r} "
              "readonly={readonly} hidden={hidden} onclick={onclick!r}".format(**i),
              flush=True)
    for b in d.get("buttons", []):
        print("  button <{tag}> {text!r} id={id!r} onclick={onclick!r} href={href!r}"
              .format(**b), flush=True)
    for f in d.get("forms", []):
        print("  form {name!r} action={action!r} method={method}".format(**f), flush=True)
        print("    fields: {}".format(", ".join(f["fields"])), flush=True)


def _set_range(page, lo, hi):
    """Fill the date range. There are FOUR fields, not two (confirmed from the
    form dump 2026-09-26):

        startDate  / endDate   MM-DD-YYYY   the visible boxes
        startDate2 / endDate2  MM/DD/YYYY   hidden, written by the datepicker

    The server reads the *2 pair. Setting only the visible boxes — which is
    what the first two attempts did — leaves the hidden pair on today, and
    Search happily returns today while the boxes on screen say otherwise.
    Both pairs get set, each in its own format."""
    slash_lo, slash_hi = lo.replace("-", "/"), hi.replace("-", "/")
    filled = page.evaluate(
        r"""([lo, hi, slashLo, slashHi]) => {
             const byName = n => document.querySelector(
               "input[name='" + n + "']");
             const pairs = [["startDate", lo], ["endDate", hi],
                            ["startDate2", slashLo], ["endDate2", slashHi]];
             const missing = [], set = [];
             for (const [name, v] of pairs) {
               const el = byName(name);
               if (!el) { missing.push(name); continue; }
               el.value = v;
               el.dispatchEvent(new Event('input', {bubbles: true}));
               el.dispatchEvent(new Event('change', {bubbles: true}));
               set.push(name + '=' + v);
             }
             if (!set.length) {
               // nothing matched by name — fall back to whatever holds a date
               const ins = [...document.querySelectorAll('input')].filter(
                 i => /^\d{2}[-/]\d{2}[-/]\d{4}$/.test((i.value || '').trim()));
               if (ins.length < 2) return 'no date fields at all';
               ins[0].value = lo; ins[1].value = hi;
               return 'fallback: set the first two dated inputs';
             }
             return 'ok ' + set.join(' ') +
                    (missing.length ? ' (absent: ' + missing.join(',') + ')' : '');
           }""", [lo, hi, slash_lo, slash_hi])
    print("[sms_log] dates: {}".format(filled), flush=True)
    if filled.startswith("no date fields"):
        raise RuntimeError("SMS List Report: " + filled)
    return filled


def _submit(page, lo, hi):
    """Press Search, and keep trying other ways until the grid header says it
    heard us. The first attempt filled the fields and clicked Search and the
    page still showed TODAY (2026-09-26), so the click alone is not enough —
    rather than guess which one works, try each and report the winner."""
    def _clicked():
        page.wait_for_load_state("networkidle")
        time.sleep(2.0)
        try:
            _confirm_range(page, lo, hi)
            return True
        except Exception:
            return False

    ways = [
        ("Search button (role)",
         lambda: page.get_by_role("button", name=re.compile(r"^\s*Search\s*$", re.I))
                     .first.click(timeout=5000)),
        ("Search input[type=submit]",
         lambda: page.locator("input[type=submit][value*='Search' i]").first.click(timeout=5000)),
        ("submit the named form",
         lambda: page.evaluate(
             r"""() => {
                  const f = document.forms['from'] ||
                            (document.querySelector("input[name='startDate2']") || {}).form;
                  if (f) f.submit();
                }""")),
        ("Enter in the To field",
         lambda: page.evaluate(
             r"""() => {
                  const to = document.querySelector("input[name='endDate']");
                  if (!to) return;
                  to.focus();
                  to.dispatchEvent(new KeyboardEvent('keydown',
                    {key: 'Enter', keyCode: 13, which: 13, bubbles: true}));
                }""")),
    ]
    last = ""
    for name, how in ways:
        try:
            how()
        except Exception as e:  # noqa: BLE001
            last = "{}: {}".format(name, type(e).__name__)
            continue
        if _clicked():
            print("[sms_log] date range took via {}".format(name), flush=True)
            return name
        last = "{}: grid did not change".format(name)
        # the click may have reset the fields — put them back before the next try
        try:
            _set_range(page, lo, hi)
        except Exception:
            pass
    raise RuntimeError("Search never took the date range ({})".format(last))


def _confirm_range(page, lo, hi):
    """The grid header restates the window it is showing. Trust nothing until
    it matches what we asked for — a Search that silently did not take would
    otherwise hand back TODAY's rows labelled as the week's."""
    txt = page.evaluate("() => document.body.innerText") or ""
    m = re.search(r"SMS for\s*(\d{2}/\d{2}/\d{4})\s*-\s*(\d{2}/\d{2}/\d{4})", txt)
    if not m:
        raise RuntimeError("no 'SMS for <from> - <to>' header — did Search run?")
    got = (m.group(1).replace("/", "-"), m.group(2).replace("/", "-"))
    if got != (lo, hi):
        raise RuntimeError("grid shows {} → {}, asked for {} → {}".format(
            got[0], got[1], lo, hi))
    tot = re.search(r"Total:\s*(\d+)\s*\|\s*Incoming:\s*(\d+)\s*\|\s*Outgoing:\s*(\d+)", txt)
    return (int(tot.group(1)), int(tot.group(2)), int(tot.group(3))) if tot else (None, None, None)


def _scrape_grid(page):
    """Rows as dicts keyed by the header text, so a column moving does not
    silently shift every field one to the left."""
    return page.evaluate(
        r"""(wanted) => {
             const tbl = [...document.querySelectorAll('table')].find(
               t => t.offsetParent !== null && /Recipient Phone/.test(t.innerText)
                    && /Sent By/.test(t.innerText));
             if (!tbl) return {error: 'no grid'};
             const rows = [...tbl.querySelectorAll('tr')];
             const head = rows.find(r => r.querySelectorAll('th').length
                                      || /Recipient Phone/.test(r.innerText));
             if (!head) return {error: 'no header row'};
             const names = [...head.querySelectorAll('th, td')].map(
               c => (c.innerText || '').replace(/\s+/g, ' ').trim().toLowerCase()
                     .replace(/[^a-z ]/g, '').trim());
             const out = [];
             for (const tr of rows) {
               if (tr === head) continue;
               const tds = [...tr.querySelectorAll('td')];
               if (tds.length < names.length - 2) continue;
               const rec = {};
               tds.forEach((td, i) => {
                 const key = wanted[names[i]];
                 if (key) rec[key] = (td.innerText || '').replace(/\s+/g, ' ').trim();
               });
               if (rec.type || rec.body) out.push(rec);
             }
             return {rows: out, columns: names};
           }""", HEADER_MAP)


def _write_tab(records, meta, office, own_book=False, suffix=""):
    """own_book: write to THIS Lucy's own queue workbook instead of Recruiting
    Logs, as tab 'SMS Log <office><suffix>' -- for a machine whose Google token
    cannot open Recruiting Logs (Carlos's Mac mini, 2026-12-23) to read texts
    for more than one week. Same pattern as admin_bookings."""
    tab = "{} {}{}".format(TAB_PREFIX, office, suffix)
    if own_book:
        from automations.shared import preview_tab
        book = preview_tab._own_book()
    else:
        book = CONTROL_SHEET_ID
    sh = _fill._client().open_by_key(book)
    try:
        ws = sh.worksheet(tab)
        ws.clear()
    except Exception:  # noqa: BLE001
        ws = sh.add_worksheet(tab, rows=max(len(records) + 10, 100),
                              cols=len(COLUMNS))
    if ws.row_count < len(records) + 5:
        ws.resize(rows=len(records) + 5, cols=len(COLUMNS))
    rows = [[meta] + [""] * (len(COLUMNS) - 1), list(COLUMNS)]
    for r in records:
        rows.append([str(r.get(c, ""))[:CELL_CAP] for c in COLUMNS])
    # One ordinary DAY in Raf's office is ~3,500 messages, so a week is ~20,000
    # rows and a single update is a multi-megabyte request that times out
    # halfway and leaves the tab holding part of a week with no sign of it.
    # Chunked, and the local JSON is written first either way, so a failed
    # sheet write costs a re-upload rather than the pull.
    for start in range(0, len(rows), WRITE_CHUNK):
        chunk = rows[start:start + WRITE_CHUNK]
        ws.update(values=chunk, range_name="A{}".format(start + 1), raw=True)
        if len(rows) > WRITE_CHUNK:
            print("[sms_log]   wrote rows {}-{} of {}".format(
                start + 1, start + len(chunk), len(rows)), flush=True)
    return tab, len(rows)


def pull_office(page, tok, office, owner, lo, hi, diag=False):
    if owner:
        if not fo._switch_office(page, office, owner, confirm_denial=True):
            raise RuntimeError("cannot reach office {}".format(office))
        time.sleep(1.5)
        tok = _rqst(page) or tok
    else:
        page.goto("https://www.applicantstream.com/index.cfm?p=104&rqst={}"
                  "&newOfficeId={}".format(tok, office))
        page.wait_for_load_state("networkidle")
        time.sleep(1.0)

    page.goto("https://www.applicantstream.com/index.cfm?rqst={}&p=336".format(tok))
    page.wait_for_load_state("networkidle")
    time.sleep(1.5)
    if diag:
        _print_diagnosis(office, diagnose(page))
    _set_range(page, lo, hi)
    _submit(page, lo, hi)
    total, incoming, outgoing = _confirm_range(page, lo, hi)
    got = _scrape_grid(page)
    if got.get("error"):
        raise RuntimeError("grid: {}".format(got["error"]))
    rows = got["rows"]
    print("[sms_log] {}: page says Total {} (in {} / out {}), scraped {}"
          .format(office, total, incoming, outgoing, len(rows)), flush=True)
    # The page's own total is the check on our parse. A short read here means a
    # column moved or a row shape changed, and a quietly short log reads as
    # "nobody texted them" — the exact wrong answer for this audit.
    if total is not None and len(rows) < total:
        print("[sms_log] {}: WARNING scraped {} of {} rows — check the grid columns"
              .format(office, len(rows), total), flush=True)
    return rows, (total, incoming, outgoing)


REPORT_ID = "sms_log"


def short_read(scraped, total):
    """Why this office's log can't be trusted as COMPLETE, or None.

    The page's own Total is the only outside count we have. Fewer rows than
    it means a column moved or a row shape changed; no Total at all means
    there is nothing to check the read against — either way the tab may hold
    part of a week, and a quietly short log reads as "nobody texted them"."""
    if total is None:
        return "the page showed no Total to check the read against"
    if scraped < total:
        return "scraped {} of the page's {} texts".format(scraped, total)
    return None


def record_delivery(done, bad, retry_args):
    """Today's run manifest — the proof a clean run closes its ticket with.

    2026-10-07: open since 9/27 as "ran clean, but nothing can confirm it
    DELIVERED". Eve: an exit-0 rule isn't enough, runs often leave info
    unfilled. So an office only counts when its tab was written with EVERY
    text the page says exists; a failed, empty, short or unwritten office is
    a named failed part and the ticket stays open. Never raises."""
    try:
        from automations.shared import run_manifest
        run_manifest.write_manifest(
            REPORT_ID, succeeded=done, failed=bad,
            retry_args=retry_args if bad else [],
            note="{} office(s) complete, {} not".format(len(done), len(bad)))
    except Exception as e:  # noqa: BLE001
        print("[sms_log] couldn't write the run manifest ({}: {}) — the tabs "
              "are written, but the ticket won't close itself".format(
                  type(e).__name__, e), flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--office", default="11280",
                    help="one id or a comma list, e.g. 11280,23965,24065")
    ap.add_argument("--owner", default="",
                    help="owner name for the office picker; blank uses the "
                         "newOfficeId hop (one owner only, so pass it per run)")
    ap.add_argument("--dates", default="",
                    help="FROM,TO in MM-DD-YYYY; default the last full Sat-Fri week")
    ap.add_argument("--week", type=int, nargs="?", const=1, default=0,
                    help="1 = the recruiting week just finished, 2 = the one before")
    ap.add_argument("--diagnose", action="store_true",
                    help="dump the filter form's inputs, buttons and forms "
                         "before searching — one round trip instead of guesses")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--own-book", action="store_true",
                    help="write tab 'SMS Log <office> <FROM>' to this Lucy's own "
                         "queue workbook (not Recruiting Logs); no delivery record")
    a = ap.parse_args(argv)

    offices = [o.strip() for o in str(a.office).split(",") if o.strip()]
    if a.dates:
        parts = [s.strip() for s in a.dates.split(",") if s.strip()]
        if len(parts) != 2:
            ap.error("--dates takes exactly FROM,TO in MM-DD-YYYY")
        lo, hi = parts
    else:
        start, end = _recruiting_week(back=a.week or 1)
        lo, hi = _fmt(start), _fmt(end)
    print("[sms_log] offices {} · {} → {}".format(offices, lo, hi), flush=True)

    OUTPUT_DIR.mkdir(exist_ok=True)
    rc = 0
    done, bad, bad_offices = [], [], []

    def _miss(office, why):
        bad.append("{}: {}".format(office, why))
        bad_offices.append(office)

    with appstream_direct_session(verbose=True) as page:
        page.wait_for_timeout(3000)
        tok = _rqst(page)
        if not tok:
            raise RuntimeError("no rqst token on the console page")
        for office in offices:
            try:
                rows, totals = pull_office(page, tok, office, a.owner, lo, hi,
                                           diag=a.diagnose)
            except Exception as e:  # noqa: BLE001 — one office must not kill the rest
                why = "{}: {}".format(type(e).__name__,
                                      (str(e).splitlines() or [""])[0][:200])
                print("[sms_log] {}: FAILED {}".format(office, why), flush=True)
                _miss(office, "pull failed — " + why)
                rc = 1
                continue
            (OUTPUT_DIR / "sms_log_{}.json".format(office)).write_text(
                json.dumps(rows, indent=1, ensure_ascii=False))
            meta = ("sms_log {:%Y-%m-%d %H:%M} office={} range={}..{} rows={} "
                    "page_total={}".format(dt.datetime.now(), office, lo, hi,
                                           len(rows), totals[0]))
            if a.dry_run:
                print("[sms_log] DRY RUN — no sheet write. " + meta, flush=True)
                continue
            if not rows:
                print("[sms_log] {}: nothing scraped — tab left alone".format(office),
                      flush=True)
                _miss(office, "nothing scraped")
                rc = 1
                continue
            try:
                if a.own_book:
                    tab, n = _write_tab(rows, meta, office, own_book=True,
                                        suffix=" " + lo)
                else:
                    tab, n = _write_tab(rows, meta, office)
            except Exception as e:  # noqa: BLE001 — the next office still runs
                print("[sms_log] {}: sheet write FAILED {}: {}".format(
                    office, type(e).__name__, e), flush=True)
                _miss(office, "sheet write failed — {}".format(type(e).__name__))
                rc = 1
                continue
            print("[sms_log] {}: {} rows → tab '{}'".format(office, n, tab), flush=True)
            why = short_read(len(rows), totals[0])
            if why:
                _miss(office, why)
            else:
                done.append(office)
    if not a.dry_run and not a.own_book:
        record_delivery(done, bad, ["--office", ",".join(bad_offices),
                                    "--dates", "{},{}".format(lo, hi)])
    return rc


if __name__ == "__main__":
    sys.exit(main())
