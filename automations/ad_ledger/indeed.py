"""Reads ONE Indeed employer account through its Octo profile.

Two pages, both read-only:

* the jobs list (open + paused + closed) -- every posting's own Indeed id,
  title, "City, ST zip", date posted, status, plan, daily budget, applicants;
* Analytics > Jobs and campaigns -- for ANY date range, per posting:
  impressions, clicks, apply starts, applies, spend. Indeed keeps 25 months.

WHY THE REPORT AND NOT THE JOBS LIST'S "$X total" (found 2026-11-29): that
figure is MONTH-TO-DATE -- the job page labels it "November 1, 2026 - Today"
-- so it reads $0 for an ad that closed last month and resets on the 1st.
The report takes a date range, so a day, a week or a posting's whole life is
one question.

HOW THE REPORT IS READ. The page's table prints title + city only, so two
postings of the same ad in the same city look alike. The page's own data
call (query id jobs_campaigns_geo_performance) carries EMPLOYER_JOB_ID --
the same id the jobs list links use -- so this module sets the date range in
the page's own picker and reads what the page fetched. It makes no call of
its own to Indeed.

RULES (the Octo session README's section 4 -- they are Carlos's):
never click a verify wall (wait it out), never download (so never Export),
never type a password; nothing here types anything but two dates. One field
of the report (METADATA_CATEGORY) holds an email address: it is never read
into a row, a log or a file.
"""
from __future__ import annotations  # the office machines run Python 3.9

import datetime as dt
import json
import random
import re
import sys
import time
from typing import Dict, List, Optional, Tuple

JOBS_URL = ("https://employers.indeed.com/jobs?status=open%2Cpaused%2Cclosed&claimed=false"
            "&createdOnIndeed=true&tab=0&sortDirection=DESC&sortField=datePostedOnIndeed")
REPORT_URL = "https://employers.indeed.com/analytics/report-jobs-campaigns"
REPORT_QUERY = "jobs_campaigns_geo_performance"
LIST_WAIT_S = 120
RANGE_WAIT_S = 45
PAUSE_S = (1.2, 2.6)          # between report questions; a person's pace

# Only these leave the report. No METADATA_CATEGORY (an email address).
DIMS = {"EMPLOYER_JOB_ID": "id", "JOB_ID": "job_key", "ACTUAL_TITLE": "title", "CITY": "city",
        "JOB_CREATE_DATE": "created", "JOB_STATUS": "report_status"}
METRICS = {"SUM_TOTAL_IMPRESSIONS": "impressions", "SUM_TOTAL_CLICKS": "clicks",
           "SUM_TOTAL_APPLY_STARTS": "apply_starts", "SUM_TOTAL_APPLIES": "applies",
           "TOTAL_SPEND": "spend", "LAST_JOB_ACTIVITY_DATE": "last_activity"}

JOBS_JS = r"""() => {
  const out = {rows: []};
  document.querySelectorAll('tr').forEach(tr => {
    const tds = [...tr.querySelectorAll('td')];
    if (!tds.length) return;
    const a = tr.querySelector('a[href*="employerJobId"]');
    let id = '';
    if (a) { try { id = new URL(a.href).searchParams.get('employerJobId') || ''; } catch (e) {} }
    if (!id) return;
    out.rows.push({id: id, cells: tds.map(td => (td.innerText||'').replace(/\s+/g,' ').trim().slice(0,260))});
  });
  const body = document.body ? document.body.innerText : '';
  const m = body.match(/\b(\d+)\s+results?\b/i);
  out.count = m ? parseInt(m[1], 10) : null;
  return out;}"""


# ---------------------------------------------------------------- pure parsing

def parse_job_row(job_id: str, cells: List[str]) -> Optional[Dict]:
    """One jobs-list row -> a posting. Cells (2026-11-29): [2] 'Title City, ST
    zip City, ST zip', [3] '16 All 16 New Matches' / '194 Applicants ...',
    [4] 'Standard $69.00 daily • $142.21 total ...' / 'Free Upgrade plan',
    [5] '2 days ago November 27, 2026', [7] status."""
    if not job_id or len(cells) < 8:
        return None
    m = re.match(r"^(.*?)\s+([^,]+, [A-Z]{2}(?: \d{5})?)\s+\2$", cells[2])
    title, loc = (m.group(1), m.group(2)) if m else (cells[2], "")
    z = re.search(r"(\d{5})$", loc)
    ap = re.match(r"(\d[\d,]*)", cells[3])
    dm = re.search(r"\$([\d,]+(?:\.\d\d)?) daily", cells[4])
    pm = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})", cells[5])
    posted = ""
    if pm:
        try:
            posted = dt.datetime.strptime(pm.group(1), "%B %d, %Y").date().isoformat()
        except ValueError:
            posted = ""
    return {"id": job_id, "title": title.strip(), "location": loc, "zip": z.group(1) if z else "",
            "applicants": int(ap.group(1).replace(",", "")) if ap else None,
            "plan": (cells[4].split(" ")[0] if cells[4] else ""),
            "budget": float(dm.group(1).replace(",", "")) if dm else None,
            "posted": posted, "status": cells[7]}


def _value(node: Dict):
    for k in ("idValue", "stringValue", "dateValue", "integralValue", "decimalValue"):
        if k in node and node[k] is not None:
            return node[k]
    return None


def parse_report(payload: Dict) -> List[Dict]:
    """The page's own answer for one date range -> one dict per posting."""
    try:
        edges = payload["data"]["groupedAnalyticsMetrics"]["data"]["edges"]
    except (KeyError, TypeError):
        return []
    out = []
    for e in edges or []:
        node = (e or {}).get("node") or {}
        row: Dict = {}
        for d in node.get("typedDimensions") or []:
            name = DIMS.get(d.get("dimensionId"))
            if name:
                row[name] = _value(d)
        for mtr in node.get("metrics") or []:
            name = METRICS.get(mtr.get("metricId"))
            if name:
                row[name] = _value(mtr)
        if not row.get("id"):
            continue
        for k in ("impressions", "clicks", "apply_starts", "applies"):
            try:
                row[k] = int(row.get(k) or 0)
            except (TypeError, ValueError):
                row[k] = 0
        try:
            row["spend"] = round(float(row.get("spend") or 0), 2)
        except (TypeError, ValueError):
            row["spend"] = 0.0
        out.append(row)
    return out


def range_of(request_body: str) -> Optional[Tuple[str, str]]:
    """(start, end) ISO dates of a jobs_campaigns_geo_performance request, else None."""
    if REPORT_QUERY not in (request_body or ""):
        return None
    try:
        qi = json.loads(request_body)["variables"]["queryInput"]
        if qi.get("id") != REPORT_QUERY:
            return None
        for ff in qi["filter"]["fieldFilters"]:
            for dr in ff.get("dateRangeFilter") or []:
                if dr.get("id") == "ACTIVITY_DATE":
                    return str(dr["start"]), str(dr["end"])
    except (KeyError, TypeError, ValueError):
        return None
    return None


# ---------------------------------------------------------------- the browser

def _body(page) -> str:
    try:
        return page.evaluate("() => document.body ? document.body.innerText : ''") or ""
    except Exception:  # noqa: BLE001
        return ""


def signed_out(page) -> bool:
    u = page.url or ""
    return "secure.indeed.com" in u or "/auth" in u or "account/login" in u


def read_jobs(page, walled, wait_clear, log) -> Tuple[Optional[List[Dict]], str]:
    """(postings on the first page of the list -- the 25 newest, or None, why)."""
    page.goto(JOBS_URL, wait_until="domcontentloaded", timeout=90000)
    deadline = time.time() + LIST_WAIT_S
    while time.time() < deadline:
        time.sleep(3)
        if signed_out(page):
            return None, "signed out"
        if walled(page):
            if not wait_clear(page, log):
                return None, "verify wall (waited, never clicked)"
            continue
        t = _body(page)
        if "Job status" in t or "No jobs" in t or "0 results" in t:
            time.sleep(2)
            got = page.evaluate(JOBS_JS)
            seen, rows = set(), []
            for r in got.get("rows") or []:
                if r["id"] in seen:
                    continue
                seen.add(r["id"])
                p = parse_job_row(r["id"], r["cells"])
                if p:
                    rows.append(p)
            return rows, "ok"
    return None, "jobs list never loaded"


class Report:
    """The Jobs-and-campaigns report on one page. ask(start, end) -> rows.

    Every answer is read with expect_response around the action that causes
    it. (A first cut polled with time.sleep and an on-response handler: the
    sync API only delivers events inside one of its own calls, so every
    range sat out its full timeout -- 2026-11-29.)"""

    def __init__(self, page, walled, wait_clear, log):
        self.page, self.walled, self.wait_clear, self.log = page, walled, wait_clear, log
        self.seen: Dict[Tuple[str, str], List[Dict]] = {}
        self.cur: Optional[Tuple[str, str]] = None

    @staticmethod
    def _is_report(r) -> bool:
        try:
            return "graphql" in (r.url or "") and range_of(r.request.post_data or "") is not None
        except Exception:  # noqa: BLE001
            return False

    def _take(self, r) -> Optional[Tuple[str, str]]:
        rng = range_of(r.request.post_data or "")
        if not rng:
            return None
        self.seen[rng] = parse_report(r.json())
        self.cur = rng
        return rng

    def open(self) -> str:
        for attempt in range(2):
            try:
                with self.page.expect_response(self._is_report, timeout=LIST_WAIT_S * 1000) as info:
                    self.page.goto(REPORT_URL, wait_until="domcontentloaded", timeout=90000)
                self._take(info.value)
            except Exception:  # noqa: BLE001 -- no answer: say why
                if signed_out(self.page):
                    return "signed out"
                if self.walled(self.page):
                    if not self.wait_clear(self.page, self.log):
                        return "verify wall (waited, never clicked)"
                    continue
            if self.cur:
                break
        if not self.cur:
            return "report never loaded"
        self.page.wait_for_timeout(1500)
        try:
            self.page.keyboard.press("Escape")      # the "Discover Indeed Analytics" card
        except Exception:  # noqa: BLE001
            pass
        self.page.wait_for_timeout(800)
        return "ok"

    def _type_date(self, idx: int, day: dt.date) -> None:
        box = self.page.locator('input[id^="ifl-InputFormField"]').nth(idx)
        box.click(timeout=10000)
        box.press("Meta+A" if sys.platform == "darwin" else "Control+A")
        box.type(day.strftime("%m/%d/%Y"), delay=25)
        box.press("Tab")
        self.page.wait_for_timeout(350)

    def ask(self, start: dt.date, end: dt.date, fresh: bool = False) -> Optional[List[Dict]]:
        key = (start.isoformat(), end.isoformat())
        if key in self.seen and not fresh:
            return self.seen[key]
        for attempt in range(2):
            try:
                if self.cur == key:
                    # the picker would change nothing; step off the range first
                    other = start - dt.timedelta(days=1)
                    if self.ask(other, other) is None:
                        return None
                self.seen.pop(key, None)
                self.page.get_by_role("button", name=re.compile("Choose date range")).first.click(timeout=15000)
                self.page.wait_for_timeout(700)
                # keep start <= end at every keystroke, or the picker corrects us
                cur_end = dt.date.fromisoformat(self.cur[1]) if self.cur else end
                order = ((1, end), (0, start)) if start > cur_end else ((0, start), (1, end))
                for idx, day in order:
                    self._type_date(idx, day)
                with self.page.expect_response(
                        lambda r: self._is_report(r) and range_of(r.request.post_data or "") == key,
                        timeout=RANGE_WAIT_S * 1000) as info:
                    self.page.get_by_role("button", name="Apply").first.click(timeout=10000)
                self._take(info.value)
                self.page.wait_for_timeout(int(random.uniform(*PAUSE_S) * 1000))
                return self.seen[key]
            except Exception as e:  # noqa: BLE001
                self.log("    report %s..%s: %s (try %d)" % (key[0], key[1], str(e).split("\n")[0][:120], attempt + 1))
            try:
                self.page.keyboard.press("Escape")
            except Exception:  # noqa: BLE001
                pass
            if self.walled(self.page) and not self.wait_clear(self.page, self.log):
                return None
            self.page.wait_for_timeout(2000)
        return None
