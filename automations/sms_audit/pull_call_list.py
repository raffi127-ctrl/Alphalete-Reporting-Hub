"""Call Hub pull — every applicant on an office's call list with their
STATUS (Left Message 1..N / OPEN / On Hold / No Answer), off the CALL HUB,
`index.cfm?p=4000`.

THE PAGE IS p=4000, NOT p=501. Call List > Call Hub. p=501 is the old Call
List and its grid is not in the DOM at all — four scraping attempts found
only its toolbar, because there was nothing else to find. Megan pointed at
the right page (2026-09-28); nothing in the repo recorded it, and
applicant_tracker's own note ("Call List 501") is what sent me there.

WHY (Megan 2026-09-28). The SMS audit found 4,342 people on 11280 who got
exactly one text, and 4 of them booked. I called that abandoned. Megan:
"applicants are called and messaged multiple times though? What is their
status in the call list for the ones you say were only contacted once?
LM1/Open/LM2?"

She is right that the claim does not stand on texts alone. The Retention
Report shows the calls happening at volume — 577 Left Message One, 522 Two,
1,011 Three in a single week — and CLQ (Call List Quick) exists precisely to
mass-text the applicants there was no time to ring. So a single text may be
the LAST step of a worked applicant, not the only contact they ever had.
Nothing in p=336 can tell those apart; the status on the call list can.

HOW IT READS (2026-12-12). The hub fills its grid from one POST,
`/callhub/data/applicants.cfc` method=getSimpleCallListNew, which answers
JSON with `recordsTotal` and the rows. This pull lets the page make that
call, copies the page's own request (so the account, user and office ids
are the page's, never ours), and asks again for EVERY row. 11280's 1,771
came back in under 2 seconds.

What it replaced, and why both were wrong:
  * Clicking "Export". It is a menu now (Copy / Excel / PDF / Print / CSV),
    so the click opened the menu and the wait for a file timed out after
    2 minutes, every office, every Saturday.
  * Scrolling the grid as the fallback. The grid is 20 rows a page with a
    pager, so scrolling read the same 20 twice and called it 40. Every
    "Call List <office>" tab since September said rows=40.
And the audit never saw either: its readers (analyze.contact_lookup,
call_list.load_call_list, never_reached_xlsx) read callList_<office>.xls,
the EXPORT's file, which no Lucy had ever written. So the "called them"
side of the drop-off buckets has been empty on every weekly run. This pull
now writes that file itself, in the export's own 10-column layout and
wording, so those readers work unchanged.

WHICH ROWS. `show30fltr=true`: everyone on the call list, not only the
hub's default view (11280 on 12/12: 1,771 on the list, 968 in the default
view; the default hides people who have been worked to LM 9+ or rested).
Both counts are printed and kept in the tab's meta line.

EMPTY IS ONLY EMPTY WHEN THE SERVER SAYS SO. recordsTotal=0 from the data
call is ApplicantStream saying "nobody on this list" (23965 on 12/12, with
no filter set, from Megan's own login too) — that writes an empty list and
passes. A data call that fails, or answers fewer rows than its own total,
fails the office and writes nothing: a partial list read as a whole one is
the exact mistake this module was rewritten to stop.

  lucy rerun sms_call_list --office 11280   # no --machine: goes to the emptiest of Lucy 2/1/3
  ... pull_call_list.py --office 11280 --dry-run

READ-ONLY on ApplicantStream. Writes tab "Call List <office>",
output/call_list_<office>.json and output/callList_<office>.xls
(--dry-run writes the two local files only, never the sheet).
"""
from __future__ import annotations  # Lucy 2 runs Python 3.9 — keep lazy

import argparse
import datetime as dt
import html
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from automations.sms_audit.logs_book import SHEET_ID as CONTROL_SHEET_ID  # noqa: E402
TAB_PREFIX = "Call List"
OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output"
COLUMNS = ["applicant", "phone", "email", "status", "job_board", "entered"]
WRITE_CHUNK = 4000
CELL_CAP = 45000

DATA_PATH = "/callhub/data/applicants.cfc"
LIST_METHOD = "getSimpleCallListNew"
MAX_CALLS = 50          # pages per read if the server ever caps a call
READS = 3               # whole-list reads before an office fails
# ApplicantStream's "The request can not be processed" page comes back at
# random — at 2,000 rows (24065, 614 people) and at 500 (11280), 12/12 — and
# each one also emails THEIR tech support. Size is not the cause, so the
# answer is the SAME call again after a pause, not a smaller one.
RETRY_PAUSES = (3, 10)

# The Call Hub export's own columns, in its order (the hand export Megan
# pulled on 2026-09-28). The audit's readers index into these positions:
# [4] phone, [8] date saved (mm-dd-YYYY), [-1] status.
EXPORT_HEADER = ["First Name", "Last Name", "Job Board", "Email Address",
                 "Phone", "Cell Phone", "Rating Stars", "Notes",
                 "Date Saved to Call List", "Status"]


class PullError(RuntimeError):
    """The office's list could not be read whole. Nothing is written."""


class AnswerError(PullError):
    """The data call answered something other than rows (an HTTP error, or
    ColdFusion's HTML error page). Worth the same call again."""


def _page_text(s: str, n: int = 300) -> str:
    """An HTML error page as one readable line — the message is in there."""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s or "")
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s).strip()[:n]


def _rqst(page):
    m = re.search(r"rqst=([A-Za-z0-9_-]+)", page.url or "")
    if m:
        return m.group(1)
    m = re.search(r"rqst=([A-Za-z0-9_-]+)",
                  page.evaluate("() => document.documentElement.innerHTML") or "")
    return m.group(1) if m else None


def _dump_tables(page):
    """Every table with its first rows — so a failed read is diagnosed from
    one run instead of a round trip per guess."""
    return page.evaluate(
        r"""() => [...document.querySelectorAll('table')].map((t, i) => ({
             i: i, rows: t.querySelectorAll('tr').length,
             vis: t.offsetParent !== null,
             first: [...t.querySelectorAll('tr')].slice(0, 3).map(
               tr => [...tr.querySelectorAll('th,td')].map(
                 c => (c.innerText || '').replace(/\s+/g, ' ').trim()
               ).join(' | ').slice(0, 220))
           })).filter(x => x.rows > 1).slice(0, 8)""")


# ── status wording ───────────────────────────────────────────────────────
def export_status(label: str, code: str = "") -> str:
    """The hub's grid label in the EXPORT's wording, which is what the
    audit's readers were written against: analyze.CALLED matches on
    "Left Message" / "OPEN" / "Open" / "On Hold" / "No Answer".

    The grid says "LM 3" where the export said "Left Message 3", and
    "ON HOLD" where it said "On Hold". Left as the grid's words, every
    applicant would read as never called."""
    s = re.sub(r"\s+", " ", label or "").strip()
    m = re.match(r"^LM\s*(\d+)$", s, re.I)
    if m:
        return "Left Message {}".format(int(m.group(1)))
    u = s.upper()
    if u == "ON HOLD":
        return "On Hold"
    if u == "NO ANSWER":
        return "No Answer"
    if u.startswith("OPEN (CAME OFF HOLD"):
        return "Open (Came Off Hold)"
    if u == "OPEN":
        return "OPEN"
    return s or (code or "").strip()


def _saved(entered: str) -> str:
    """'12/11/2026' -> '12-11-2026' (the export's date format)."""
    return (entered or "").strip().replace("/", "-")


def to_record(d: dict) -> dict:
    """One data-call row -> the tab/JSON record (COLUMNS)."""
    return {
        "applicant": " ".join(x for x in ((d.get("first") or "").strip(),
                                          (d.get("last") or "").strip()) if x),
        "phone": (d.get("phone") or d.get("cellPhone") or "").strip(),
        "email": (d.get("email") or "").strip(),
        "status": export_status(d.get("statusLabel"), d.get("status")),
        "job_board": (d.get("board") or "").strip(),
        "entered": _saved(d.get("entered")),
    }


def export_html(rows: list, meta: str) -> str:
    """The rows as the hub's own export file: an HTML table named .xls,
    title line, header, then 10 cells per applicant."""
    e = lambda v: html.escape("" if v is None else str(v))
    out = ['<table border="1">',
           '<tr><td colspan="10"><b>{}</b></td></tr>'.format(e(meta)),
           "<tr>" + "".join("<th>{}</th>".format(e(h))
                            for h in EXPORT_HEADER) + "</tr>"]
    for d in rows:
        rating = d.get("rating")
        cells = [
            (d.get("first") or "").strip(), (d.get("last") or "").strip(),
            (d.get("board") or "").strip(), (d.get("email") or "").strip(),
            (d.get("phone") or "").strip(), (d.get("cellPhone") or "").strip(),
            rating if rating not in (None, 0, "0") else "",
            re.sub(r"\s+", " ", d.get("jobs") or "").strip(),
            _saved(d.get("entered")),
            export_status(d.get("statusLabel"), d.get("status")),
        ]
        out.append("<tr>" + "".join("<td>{}</td>".format(e(c))
                                    for c in cells) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


# ── the data call ────────────────────────────────────────────────────────
class ListCall:
    """The page's OWN getSimpleCallListNew request body.

    Start listening BEFORE the hub page loads: the grid asks for its list
    while the page is still coming up, and a listener attached after the
    load missed it on 11280 and 23965 (12/12 dry run, grid stuck on
    "Loading..."). If the load's call still is not seen, the hub's Refresh
    button makes it again. The request event fires when the call is SENT,
    so a slow answer does not matter — only the body is needed."""

    def __init__(self, page):
        self.page, self.body = page, None
        page.on("request", self._on_request)

    def _on_request(self, req):
        try:
            if DATA_PATH in req.url and req.method == "POST":
                body = req.post_data or ""
                if LIST_METHOD in body:
                    self.body = body
        except Exception:  # noqa: BLE001 — a listener must never raise
            pass

    def _refresh(self):
        try:
            self.page.evaluate(
                r"""() => {
                     const b = [...document.querySelectorAll('button')].find(
                       x => (x.innerText || '').trim() === 'Refresh');
                     if (b) b.click();
                   }""")
        except Exception:  # noqa: BLE001
            pass

    def wait(self, timeout_s: float = 45.0) -> str:
        start = time.time()
        refreshed = False
        try:
            while not self.body and time.time() - start < timeout_s:
                if not refreshed and time.time() - start > 10:
                    self._refresh()
                    refreshed = True
                self.page.wait_for_timeout(500)
        finally:
            self.close()
        if not self.body:
            raise PullError("the Call Hub never asked for its list "
                            "({} {} not seen in {:.0f}s)".format(
                                DATA_PATH, LIST_METHOD, timeout_s))
        return self.body

    def close(self):
        try:
            self.page.remove_listener("request", self._on_request)
        except Exception:  # noqa: BLE001
            pass


def _ask(page, body: str) -> dict:
    got = page.evaluate(
        r"""async ([path, body]) => {
             const r = await fetch(path, {method: 'POST',
               credentials: 'same-origin',
               headers: {'Content-Type':
                         'application/x-www-form-urlencoded; charset=UTF-8'},
               body: body});
             return {status: r.status, text: await r.text()};
           }""", [DATA_PATH, body])
    if got.get("status") != 200:
        raise AnswerError("data call answered HTTP {}: {}".format(
            got.get("status"), _page_text(got.get("text"))))
    try:
        j = json.loads(got.get("text") or "")
    except ValueError:
        raise AnswerError("data call answered an error page, not rows: "
                          "{}".format(_page_text(got.get("text"))))
    if not isinstance(j, dict) or "data" not in j:
        raise AnswerError("data call answered without rows: {!r}".format(
            str(j)[:200]))
    return j


def _with(params: list, **over) -> str:
    keys = set(over)
    kept = [(k, v) for k, v in params if k not in keys]
    return urlencode(kept + [(k, str(v)) for k, v in over.items()])


def _total(j: dict) -> int:
    for k in ("recordsFiltered", "recordsTotal"):
        if j.get(k) not in (None, ""):
            return int(j[k])
    raise PullError("data call gave no total")


def _ask_again(page, body: str) -> dict:
    """_ask, and the same call again after RETRY_PAUSES on an error page."""
    last = None
    for i, wait in enumerate((0,) + tuple(RETRY_PAUSES)):
        if wait:
            time.sleep(wait)
        try:
            return _ask(page, body)
        except AnswerError as e:
            last = e
            print("   ApplicantStream answered an error (try {} of {}): {}"
                  .format(i + 1, len(RETRY_PAUSES) + 1, str(e)[:200]),
                  flush=True)
    raise last


def _read_list(page, params: list, n: int) -> tuple:
    """(rows, total): the whole list in ONE call, sized from the count.

    One call is a snapshot. Paging a live list (ordered newest first) is
    not: an applicant added mid-read pushes everyone down a row, and on
    12/12 11280 came back with one person twice. Paging is only the
    fallback for a server that caps a call, and its gaps are caught by
    fetch_all's count check."""
    j = _ask_again(page, _with(params, start=0, length=n + 100,
                               show30fltr="true"))
    total = _total(j)
    rows = list(j.get("data") or [])
    cap, calls = len(rows), 1
    while cap and len(rows) < total and calls < MAX_CALLS:
        j = _ask_again(page, _with(params, start=len(rows), length=cap,
                                   show30fltr="true"))
        batch = j.get("data") or []
        if not batch:
            break
        rows.extend(batch)
        total = _total(j)
        calls += 1
    return rows, total


def fetch_all(page, body: str) -> tuple:
    """(rows, total, default_view_total) — every row on the list.

    Counts the list, reads it whole, and checks that the number of
    DIFFERENT applicants matches the server's own count. Short (a page that
    never came, the list moving under a paged read) is read again, up to
    READS times; still short fails the office — fewer rows than the count is
    never a result. default_view_total is only for the log line: when that
    ask errors it is None and the pull goes on."""
    params = parse_qsl(body, keep_blank_values=True)
    if not dict(params).get("accountId"):
        raise PullError("the page's request carries no accountId")
    try:
        view = _total(_ask_again(page, _with(params, start=0, length=1)))
    except AnswerError as e:
        print("   default-view count unavailable ({})".format(str(e)[:160]),
              flush=True)
        view = None
    n = _total(_ask_again(page, _with(params, start=0, length=1,
                                      show30fltr="true")))
    if n == 0:
        return [], 0, view
    got = []
    for attempt in range(READS):
        rows, total = _read_list(page, params, n)
        seen, got = set(), []
        for r in rows:
            key = r.get("popId") or r.get("id")
            if key not in seen:
                seen.add(key)
                got.append(r)
        if total and len(got) >= total:
            return got, total, view
        print("   read {} different applicants of the {} the server counts "
              "(rows {}) — reading again".format(len(got), total, len(rows)),
              flush=True)
        n = max(total, n)
    raise PullError("got {} different applicants of the {} the server "
                    "counts, {} reads in a row".format(len(got), n, READS))


def _office_on_page(page) -> str:
    """The office id the hub's header names (#11280 • …), or ''."""
    try:
        txt = page.evaluate(
            r"""() => {
                 const h = document.querySelector('header, nav, .navbar');
                 return ((h && h.innerText) || document.body.innerText || '')
                        .slice(0, 600);
               }""") or ""
    except Exception:  # noqa: BLE001
        return ""
    m = re.search(r"#(\d{4,6})\b", txt)
    return m.group(1) if m else ""


def pull_office(page, office: str, tok: str, accounts: dict) -> tuple:
    """(rows, total, view) for one office, or raise PullError."""
    from automations.recruiting_report import fetch_office as fo
    if fo._switch_office(page, office, "") is False:
        raise PullError("this ApplicantStream login cannot reach office "
                        "{}".format(office))
    page.wait_for_timeout(1500)
    tok = _rqst(page) or tok
    listen = ListCall(page)     # BEFORE the load — the grid asks during it
    try:
        page.goto("https://www.applicantstream.com/index.cfm?rqst={}&p=4000"
                  .format(tok), wait_until="domcontentloaded", timeout=40000)
        # NO networkidle: the hub keeps polling and never goes idle.
        try:
            page.wait_for_selector("table", timeout=30000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(3000)
        shown = _office_on_page(page)
        if shown and shown != office:
            raise PullError("the hub is on office {} — another job switched "
                            "it while this one was reading".format(shown))
        body = listen.wait()
    finally:
        listen.close()
    acct = dict(parse_qsl(body, keep_blank_values=True)).get("accountId", "")
    other = [o for o, a in accounts.items() if a == acct and o != office]
    if other:
        raise PullError("account {} already read as office {} — the switch "
                        "did not take".format(acct, other[0]))
    accounts[office] = acct
    rows, total, view = fetch_all(page, body)
    return rows, total, view


def _write_tab(records, meta, office):
    from automations.recruiting_report import fill as _fill
    tab = "{} {}".format(TAB_PREFIX, office)
    sh = _fill._client().open_by_key(CONTROL_SHEET_ID)
    try:
        ws = sh.worksheet(tab)
        ws.clear()
    except Exception:  # noqa: BLE001
        ws = sh.add_worksheet(tab, rows=max(len(records) + 10, 100),
                              cols=len(COLUMNS) + 1)
    if ws.row_count < len(records) + 5:
        ws.resize(rows=len(records) + 5, cols=len(COLUMNS) + 1)
    rows = [[meta] + [""] * (len(COLUMNS) - 1), list(COLUMNS)]
    for r in records:
        rows.append([str(r.get(c, ""))[:CELL_CAP] for c in COLUMNS])
    for start in range(0, len(rows), WRITE_CHUNK):
        ws.update(values=rows[start:start + WRITE_CHUNK],
                  range_name="A{}".format(start + 1), raw=True)
    return tab, len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--office", default="11280", help="one id or a comma list")
    # Accepted and ignored: the scroll reader it sized is gone (2026-12-12),
    # and the Hub card / old queue rows may still pass it.
    ap.add_argument("--max-pages", type=int, default=0, help=argparse.SUPPRESS)
    # Accepted and ignored: weekly_run hands every pull --week, and this one
    # rejecting it killed the 2026-10-10 Saturday run before it opened a
    # page. The call list is a snapshot of each applicant's CURRENT status
    # (LM1/LM2/Open...), not a dated log, so there is no week to filter.
    ap.add_argument("--week", type=int, nargs="?", const=1, default=0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    from automations.shared.tableau_patchright import appstream_direct_session

    offices = [o.strip() for o in str(a.office).split(",") if o.strip()]
    OUTPUT_DIR.mkdir(exist_ok=True)
    failed = []
    accounts = {}
    with appstream_direct_session(verbose=True) as page:
        page.wait_for_timeout(3000)
        tok = _rqst(page)
        if not tok:
            raise RuntimeError("no rqst token on the console page")
        for office in offices:
            try:
                rows, total, view = pull_office(page, office, tok, accounts)
            except Exception as e:  # noqa: BLE001 — one office, not the run
                failed.append(office)
                print("[call_list] {}: FAILED — {}".format(
                    office, str(e).splitlines()[0][:200]), flush=True)
                for t in _dump_tables(page):
                    print("   table {} ({} rows, visible={})".format(
                        t["i"], t["rows"], t["vis"]), flush=True)
                    for line in t["first"]:
                        print("      {}".format(line), flush=True)
                continue
            records = [to_record(d) for d in rows]
            meta = ("call list {:%Y-%m-%d %H:%M} office={} rows={} "
                    "(default view {})".format(dt.datetime.now(), office,
                                               len(records), view))
            if not records:
                print("[call_list] {}: ApplicantStream says 0 on the call "
                      "list (data call total=0) — an empty list, not a "
                      "failed read".format(office), flush=True)
            else:
                by = {}
                for r in records:
                    k = re.sub(r"\s+\d+$", "", r["status"]) or "(blank)"
                    by[k] = by.get(k, 0) + 1
                print("[call_list] {}: {} on the list ({} in the default "
                      "view) — {}".format(
                          office, len(records), view,
                          ", ".join("{} {}".format(k, n) for k, n in
                                    sorted(by.items(), key=lambda x: -x[1]))),
                      flush=True)
            (OUTPUT_DIR / "call_list_{}.json".format(office)).write_text(
                json.dumps(records, ensure_ascii=False), encoding="utf-8")
            (OUTPUT_DIR / "callList_{}.xls".format(office)).write_text(
                export_html(rows, meta), encoding="utf-8")
            if a.dry_run:
                print("[call_list] DRY RUN — no sheet write. " + meta,
                      flush=True)
                continue
            tab, n = _write_tab(records, meta, office)
            print("[call_list] {}: {} rows → tab '{}'".format(office, n, tab),
                  flush=True)
    if failed:
        print("[call_list] FAILED: {} of {} office(s): {}".format(
            len(failed), len(offices), ", ".join(failed)), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
