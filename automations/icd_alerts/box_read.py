"""Read THIS machine's My Service Cloud account and count today's Box work.

THE SHAPE ON THE WIRE IS THE SHAPE OF THE BOARD. read_day() returns exactly
what sara_read.read_day() returns -- {'records': {...}, 'sales': {...}} -- so
the relay, the live sales board and the Slack alerts all consume it with no
new pipeline. See icd_sales_board/relay_read.py, which says the same thing
from the other end.

  records -> contracts AWAITING SIGNATURE, per rep.
             Box's nearest thing to a SaraPlus credit check, and the fast
             alert: it lands minutes after the work rather than at the close.
  sales   -> {rep: {"Sales": n, "Volume": v}}, per rep.
             The six substatuses the office calls sold, plus the annual volume
             those contracts carry.

TWO HALVES, DELIBERATELY SPLIT. tally() is arithmetic over rows and is tested.
read_day() drives a browser and is not -- there is no Box account here to sign
into, and the office's own credentials are theirs. So everything that can be
wrong about the COUNTING is covered, and what remains unproven is the
navigation, which the first real run will show.

THE SESSION IS THE FRAGILE PART. SaraPlus signs in fresh every sweep; this
cannot, because of the authenticator. A sweep that finds a login form has lost
the session, and that is a person's problem to fix -- never an office with no
sales. See servicecloud.session_lost().
"""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Dict, List, Optional

from automations.icd_alerts import config as C
from automations.shared import servicecloud as SC


class AccountProblem(RuntimeError):
    """Something the office can fix, phrased for the office."""


class SignInInProgress(RuntimeError):
    """Somebody is signing in at the keyboard this very moment.

    Deliberately NOT an AccountProblem: nothing is wrong, and reporting it
    would alert on the exact minute the office is doing what we asked.
    """


def signin_in_progress() -> bool:
    """Is a sign-in window open right now?

    A STALE LOCK IS IGNORED. A crashed sign-in must not be able to mute this
    office's sales for the rest of the afternoon -- the failure mode of a
    forgotten lock has to be noise, never silence.
    """
    try:
        held = dt.datetime.fromisoformat(
            C.SC_SIGNIN_LOCK.read_text().strip())
    except (OSError, ValueError):
        return False
    age = dt.datetime.now() - held
    return age < dt.timedelta(minutes=C.SC_SIGNIN_LOCK_MINUTES)


class SignInNeeded(AccountProblem):
    """The session is gone and only a person with the authenticator can fix it.

    ITS OWN CLASS BECAUSE IT NEEDS ITS OWN ALERT. Ryan McSpadden, asked how
    often the authenticator is needed: "It saves typically, but it feels
    random when it logs me out" (2026-09-15). So this is not a rare edge --
    it will happen, unpredictably, and the office will not know it has
    happened. Every other fault here is ours to chase; this one is the only
    thing the OWNER can act on, and until they do their sales read as zero.
    """


# TWO FORMATS, BECAUSE THE SCREEN AND THE WIRE DISAGREE. The grid shows
# "09/15/2026 06:13 PM"; the API returns "2026-09-15 18:13:46" for the same
# contract. Reading Ryan's live data with only the screen's format matched
# nothing at all and the day came back EMPTY -- no error, no rows, just an
# office that looked like it had sold nothing (2026-09-15).
_DATE_US = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")     # 09/15/2026
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")    # 2026-09-15


def initiated_on(value: str) -> Optional[dt.date]:
    """The day a contract was initiated, or None if the cell cannot be read.

    None, not today. A cell we cannot parse is unknown, and counting it as
    today would put somebody else's week into this morning's number.
    """
    text = str(value or "")
    m = _DATE_ISO.search(text)
    if m:
        year, month, day = (int(g) for g in m.groups())
    else:
        m = _DATE_US.search(text)
        if not m:
            return None
        month, day, year = (int(g) for g in m.groups())
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


COL_ACCOUNTS = "Accounts"      # how many accounts (meters/ESIIDs) the contract covers
# True when a Requires TPV Review contract's history says TPV passed at some
# point -- set by prove_tpv_from_history(), read by tally_window().
COL_TPV_PASSED = "TPV Passed In History"


def _accounts(row: Dict) -> int:
    """How many sales this contract row is worth: its account count, never
    below 1. Missing, blank or unreadable means one -- the old rule -- so a
    reader that does not carry the count cannot make a rep's day shrink."""
    try:
        n = int(float(str(row.get(COL_ACCOUNTS) or "").strip() or 1))
    except (TypeError, ValueError):
        return 1
    return n if n >= 1 else 1


def _volume(value) -> int:
    """'51,000' -> 51000. Anything unreadable is zero, never a guess."""
    digits = re.sub(r"[^0-9]", "", str(value or ""))
    return int(digits) if digits else 0


def tally_window(rows: List[Dict], days: List[dt.date]) -> Dict:
    """{day: {'records':..., 'sales':...}} for SEVERAL days at once.

    A CONTRACT BECOMES A SALE LATER THAN IT IS SOLD. Megan 2026-09-15: "you
    need to track past days in case status changes here and we need to count
    something as a sale". A rep sells on Monday, the contract sits at
    "Awaiting Signature", and on Wednesday it passes TPV -- and it was always
    Monday's sale. Reading only today would have counted it on Wednesday under
    whoever happened to be having a good day, or not at all.

    So a sale belongs to its INITIATED date and its status is whatever the
    status is NOW. Re-reading a window rewrites the days in it, which is what
    makes a board that fills itself correct rather than merely current.
    """
    out = {d: {"records": {}, "sales": {}} for d in days}
    seen_status: List[str] = []
    wanted = set(days)

    for row in rows or []:
        when = initiated_on(row.get(SC.COL_INITIATED))
        if when not in wanted:
            continue
        rep = str(row.get(SC.COL_AGENT) or "").strip()
        if not rep:
            continue
        status = str(row.get(SC.COL_SUBSTATUS) or "").strip()
        seen_status.append(status)
        bucket = out[when]

        # WORKING AND SOLD ARE NOT EXCLUSIVE. A sale was logged first, so it
        # belongs in both -- "working" is every real contract, "sales" is the
        # ones that closed. Counting them as either/or would make a rep's
        # working number FALL as their sales rose.
        # ONE CONTRACT CAN BE SEVERAL SALES. A business with two meters signs
        # one contract covering two accounts, and the office counts that as
        # two (Ryan 2026-09-28: "technically 2 m for the business, so it's
        # technically 2 contracts"). The row carries how many; a row that
        # does not know says 1, which is what every contract was before.
        each = _accounts(row)
        if SC.is_logged(status):
            bucket["records"][rep] = bucket["records"].get(rep, 0) + each
        if SC.is_completed(status) or row.get(COL_TPV_PASSED):
            got = bucket["sales"].setdefault(
                rep, {"Sales": 0, "Volume": 0, "Big": 0, "Huge": 0})
            got["Sales"] += each
            # The volume is the CONTRACT's, already summed across its
            # accounts (17,000 = 11,000 + 6,000 on Max's), so it is added
            # once. The tiers below are per contract too: one big deal with
            # two meters is one big deal.
            got["Volume"] += _volume(row.get("Adjusted Annual Volume"))
            # HOW LOUD, decided per CONTRACT and carried as counts. The bar is
            # one contract's term and volume, not the rep's day, so it cannot
            # be worked out from the totals afterwards.
            #
            # A HUGE CONTRACT IS ALSO A BIG ONE -- it meets the term rule and
            # then some. Making them exclusive would drop a rep's Big count as
            # their contracts got larger, the same trap as working-vs-sold.
            loud = SC.contract_tier(row.get(SC.COL_TERM),
                                    row.get("Adjusted Annual Volume"))
            if loud:
                got["Big"] += 1
            if loud == "huge":
                got["Huge"] += 1

    for d in out:
        out[d]["unknown"] = []
    if days:
        out[days[0]]["unknown"] = SC.unknown_statuses(seen_status)
    return out


def tally(rows: List[Dict], day: dt.date) -> Dict:
    """{'records': {...}, 'sales': {...}, 'unknown': [...]} for ONE day.

    ROWS FOR OTHER DAYS ARE IGNORED, not assumed absent: the grid is sorted
    newest first and a day's contracts sit among yesterday's, so a reader that
    takes what it is given would fold the whole week into today.

    A rep with no name is skipped rather than bucketed under "". An unnamed
    row is a grid problem; inventing a rep out of it would put sales on a
    board under a blank heading.

    ONE DAY IS A WINDOW OF ONE. This used to be its own copy of the loop
    below, and the two drifted the moment a rule changed: "Big" was added to
    the window's sale and not to this one, so a single-day read would have
    reported every sale as ordinary (2026-09-15). There is now one rule and
    one place to change it.
    """
    return tally_window(rows, [day])[day]


def _context(p, headless: bool):
    """The Service Cloud profile. NEVER rotated.

    sara_read throws a wedged profile away and signs in again, because a
    SaraPlus login is an email and a password. This profile IS the two-factor
    session: discarding it costs the owner standing at their Mac with an
    authenticator, not a retry.
    """
    C.SC_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    return p.chromium.launch_persistent_context(
        str(C.SC_PROFILE_DIR), headless=headless, args=["--disable-sync"])


def row_from_edge(edge: Dict) -> Dict:
    """One contractsList edge -> the row shape tally() reads.

    THE API'S NAMES ARE NOT THE SCREEN'S. "Initiated Date" on the grid is
    created_date on the wire, and the agent is a nested object rather than a
    string. A reader written off the column headings would never have found
    either -- which is why the query was captured from the page rather than
    guessed.
    """
    agent = edge.get(SC.FIELD_AGENT) or {}
    name = (agent or {}).get("name") or {}
    rep = " ".join(x for x in (name.get("first_name"), name.get("last_name"))
                   if x).strip()
    sub = edge.get(SC.FIELD_SUBSTATUS) or {}
    return {
        SC.COL_CONTRACT_ID: edge.get(SC.FIELD_CONTRACT_ID) or "",
        SC.COL_AGENT: rep,
        SC.COL_INITIATED: edge.get(SC.FIELD_INITIATED) or "",
        SC.COL_SUBSTATUS: (sub or {}).get("substatus") or "",
        "Adjusted Annual Volume": edge.get(SC.FIELD_VOLUME) or 0,
        # MONTHS. Half of what makes a sale worth shouting about, and absent
        # from this reader until 2026-09-15 -- see SC.is_big. Missing is kept
        # as "" rather than 0 so is_big can tell "no term on the wire" apart
        # from "a term of zero".
        SC.COL_TERM: edge.get(SC.FIELD_TERM, ""),
        SC.COL_BUSINESS: edge.get(SC.FIELD_BUSINESS) or "",
        # How many accounts the contract covers. A list is counted; anything
        # else (null on the wire, the legacy query) is left blank and reads
        # as one downstream. NEVER the numbers themselves -- a count is all
        # the board needs and all that leaves the machine.
        COL_ACCOUNTS: _count_accounts(edge),
    }


def _count_accounts(edge: Dict):
    """The customer's account list if the API filled it, else the contract's
    own, else blank (reads as one). A count, never the numbers."""
    cust = edge.get("customer") or {}
    for lst in ((cust.get("accounts") if isinstance(cust, dict) else None),
                edge.get("accounts")):
        if isinstance(lst, list):
            return len(lst)
    return ""


def rows_from_response(payload: Dict) -> List[Dict]:
    """Every edge in a contractsList response, as rows. Never raises.

    An envelope that carries errors returns NOTHING rather than a short list:
    a partial page read as a whole one is how an office's number comes out low
    with nothing to say why.
    """
    if not payload_ok(payload):
        return []
    data = ((payload or {}).get("data") or {}).get("contractsList") or {}
    return [row_from_edge(e) for e in (data.get("edges") or [])]


def payload_ok(payload: Dict) -> bool:
    """Did the API answer the query, as opposed to complaining about it?"""
    data = ((payload or {}).get("data") or {}).get("contractsList") or {}
    return not ((payload or {}).get("errors") or (data.get("errors") or []))


# HOW THE ROWS ARE FETCHED, and why it is done from inside the page.
#
# The grid is a DevExtreme DataGrid split across four tables, with no <thead>
# and only ~18 of a 50-row page rendered at a time. Scraping it would read LOW
# and look fine. The data comes from a GraphQL endpoint instead
# (SC.GRAPHQL_URL), which answers paging, virtualisation and "one day among
# many" at once.
#
# BUT THE AUTH IS THE APP'S. The request carries `authorization` and `api-key`
# headers the SPA holds. Reproducing them would mean storing somebody's token
# in this repo, and tokens expire. So this asks the PAGE to make the call: the
# app's own fetch, with the app's own headers, from a session the office
# signed into. Nothing here ever sees a token and it keeps working when Box
# rotates one.
GRAPHQL_URL = SC.GRAPHQL_URL

# Page one is what the grid asks for. Bigger pages mean fewer round trips for
# a week's window, and the server decides whether to honour it.
PER_PAGE = 100
MAX_PAGES = 40          # 4000 contracts. A stop, not an expectation.


# The query itself, captured from the app's own call on 2026-09-15 rather
# than guessed: the API's field names are not the grid's column headings, and
# a reader written off the headings would have found neither the agent nor the
# sale date.
# WHERE THE ACCOUNTS ARE, found by asking (introspection is switched off).
# Round 1 of the 2026-09-28 probe (Roshan's machine): the contract row has an
# `accounts` list (QtQuoteAccount, with account_number). Round 2: that list
# is NULL on every one of 300 rows -- the list endpoint never fills it. What
# IS filled is `customer { accounts { account_number } }` (ContractAccount),
# which is the ACCOUNTS section Ryan scrolled through on the customer page:
# one entry per meter/ESIID. So that is what is read. GRAPHQL_QUERY_LEGACY is
# the query as it was, and _fetch_page falls back to it the moment the API
# answers the new one with errors -- a schema change on their side must cost
# the account count, never the day.
GRAPHQL_QUERY = """query ($input: ContractsListQueryInput) {
  contractsList(input: $input) {
    edges {
      contract_id
      customer { accounts { account_number } }
      business_name
      adjusted_annual_volume
      created_date
      term
      agent { name { first_name last_name } email }
      contract_substatus { substatus }
    }
    errors { error_message }
  }
}"""

GRAPHQL_QUERY_LEGACY = """query ($input: ContractsListQueryInput) {
  contractsList(input: $input) {
    edges {
      contract_id
      business_name
      adjusted_annual_volume
      created_date
      term
      agent { name { first_name last_name } email }
      contract_substatus { substatus }
    }
    errors { error_message }
  }
}"""


# HOW THE APP'S OWN AUTH IS BORROWED.
#
# THIS USED TO MONKEY-PATCH window.fetch FROM INSIDE THE PAGE, and it could
# never have worked here. patchright runs page.evaluate in an ISOLATED WORLD,
# so the patch landed on a different `window` than the app's: the real request
# went past unseen, __lucyHeaders stayed undefined, and the forged call below
# went out with no Authorization at all. Cross-origin, unauthorised, it failed
# at the network layer -- "TypeError: Failed to fetch", which is what Ryan's
# machine reported at 13:54 on 2026-09-16, minutes after his sign-in finally
# worked.
#
# It looked right when it was written because it was tried in a browser
# console, which IS the main world. The isolated world is exactly the kind of
# difference that does not show up until it is on somebody else's computer.
#
# So the headers are taken at the PLAYWRIGHT level instead, where there is no
# main world and no isolated one -- just the request, as the browser actually
# sent it. Nothing is stored: they live on this object and die with the
# context, same as before.
class _Borrowed:
    """The auth headers from the app's own GraphQL call."""

    SKIP = {"content-length", "host", "connection", "accept-encoding"}

    def __init__(self):
        self.headers = {}

    def watch(self, page) -> None:
        page.on("request", self._seen)

    def _seen(self, request) -> None:
        try:
            if "gql" not in (request.url or "").lower():
                return
            if (request.method or "").upper() != "POST":
                return
            got = {k.lower(): v for k, v in (request.headers or {}).items()
                   if k.lower() not in self.SKIP}
            if got:
                self.headers = got
        except Exception:  # noqa: BLE001 — a listener must never break a read
            pass

    def ready(self) -> bool:
        """Did we actually see one? An Authorization header is the point; a
        content-type alone is what we would have invented ourselves."""
        return any(k in self.headers
                   for k in ("authorization", "x-auth-token", "cookie"))


def _body(n: int, query: str = GRAPHQL_QUERY) -> Dict:
    return {"query": query,
            "variables": {"input": {
                "page": n, "per_page": PER_PAGE, "search": "",
                "sorting": [{"name": "id", "direction": "DESCENDING"}]}}}


# Set once a page has fallen back, so the log says it once and the rest of the
# read does not ask the failing query again.
_LEGACY = {"on": False}


def _fetch_page(page, n: int, borrowed=None, log=print) -> List[Dict]:
    """One page of contracts, through the CONTEXT's own request API.

    NOT page.evaluate. A fetch issued from inside the page is a cross-origin
    call subject to CORS, made from an isolated world that does not carry the
    app's credentials -- which is precisely how this failed. page.request goes
    through the browser's network stack with the context's cookie jar and no
    CORS preflight at all.
    """
    headers = dict((borrowed.headers if borrowed else None) or {})
    headers.setdefault("content-type", "application/json")
    query = GRAPHQL_QUERY_LEGACY if _LEGACY["on"] else GRAPHQL_QUERY
    res = page.request.post(GRAPHQL_URL, headers=headers, data=_body(n, query))
    if not res.ok:
        raise AccountProblem(
            "My Service Cloud refused the request for this office's sales "
            "(HTTP %d). Nothing is wrong with the numbers -- we could not "
            "ask for them." % res.status)
    payload = res.json()
    if not payload_ok(payload) and query is GRAPHQL_QUERY:
        # THE ACCOUNT COUNT IS OPTIONAL, THE DAY IS NOT. If their schema has
        # moved under the accounts field, ask the old way and carry on.
        _LEGACY["on"] = True
        log("the accounts field was refused -- reading contracts the old "
            "way (every contract counts once): %s" % _short(payload)[:200])
        res = page.request.post(GRAPHQL_URL, headers=headers,
                                data=_body(n, GRAPHQL_QUERY_LEGACY))
        if not res.ok:
            raise AccountProblem(
                "My Service Cloud refused the request for this office's "
                "sales (HTTP %d)." % res.status)
        payload = res.json()
    return rows_from_response(payload)


def fetch_rows(page, days: List[dt.date], log=print,
               borrowed=None) -> List[Dict]:
    """Every contract initiated on any of `days`, newest first.

    STOPS WHEN IT HAS PASSED THE WINDOW, not when it finds nothing. The grid
    is sorted newest-first, so once a whole page is older than the oldest day
    we want, everything after it is older too. Reading to the end would be
    fifty-three pages to find one morning.

    A page that comes back EMPTY stops it as well -- that is the end of the
    list, and continuing would spin to MAX_PAGES for no reason.
    """
    oldest = min(days)
    out: List[Dict] = []
    for n in range(1, MAX_PAGES + 1):
        rows = _fetch_page(page, n, borrowed, log=log)
        if not rows:
            break
        out.extend(rows)
        dates = [initiated_on(r.get(SC.COL_INITIATED)) for r in rows]
        real = [d for d in dates if d]
        if real and max(real) < oldest:
            # This whole page predates the window; so does everything after.
            break
        log("  page %d: %d row(s)" % (n, len(rows)))
    return out


# ONE CONTRACT, SEVERAL ACCOUNTS (Ryan McSpadden, 2026-09-28, screen recording
# of Max Allen's WHATACARS AUTO SALES contract: two ESIIDs on Floyd Cir, 6,000
# and 11,000 kWh, one contract row -- "technically counts as 2 contracts, but
# the AI is reading it as one"). The contractsList edge we read carries the
# summed volume (17,000) and nothing about how many accounts are under it.
#
# THE FIELD NAMES ARE NOT KNOWN AND CANNOT BE GUESSED IN THE LIVE QUERY: an
# unknown field makes GraphQL answer with `errors`, rows_from_response then
# returns NOTHING, and the office's whole day reads as zero. So the schema is
# asked about SEPARATELY, once per probe id, on the session the office already
# has (Megan 2026-09-28: "do what makes sense long term ... the most
# accurate"), and the answer rides the fault pipe home under a "probe-" stage
# that post.notify_faults files without posting. Field NAMES only -- no
# customer data leaves the machine. The live query does not change until the
# answer is in hand.
PROBE_ID = "box-accounts-2026-09-28c"
PROBE_MARK = C.APP_DIR / "box-schema-probe.txt"
# Round 1 (2026-09-28, Roshan's machine) settled: `accounts { account_number }`
# is valid on the edge; `accounts_count`, `esiid`, `id` are not; `customer {
# accounts { ... } }` exists (type ContractAccount) with fields unknown.
# Round 2 asks what the window's rows actually CARRY, as counts.
# Round 3 is the counts report alone: does the live read now carry them?
PROBE_CANDIDATES = ()


def _gql(page, body: Dict, borrowed=None) -> Dict:
    """One call through the context, same road as _fetch_page."""
    headers = dict((borrowed.headers if borrowed else None) or {})
    headers.setdefault("content-type", "application/json")
    res = page.request.post(GRAPHQL_URL, headers=headers, data=body)
    try:
        payload = res.json()
    except Exception:  # noqa: BLE001 -- a non-JSON answer is still an answer
        payload = {"_text": (res.text() or "")[:300]}
    if not isinstance(payload, dict):
        payload = {"_raw": str(payload)[:300]}
    payload.setdefault("_status", res.status)
    return payload








def _short(payload: Dict) -> str:
    """One line about an answer: the error text, or that it worked. Data is
    cut to the KEYS it came back with -- names, never values."""
    errs = (payload or {}).get("errors") or []
    if errs:
        return "ERR " + "; ".join(str((e or {}).get("message") or e)[:120] for e in errs[:2])
    data = (payload or {}).get("data")
    if data is None:
        return "no data (%s)" % ((payload or {}).get("_status"))
    return "OK keys=%s" % _keys(data)


def _keys(obj, depth: int = 0) -> str:
    if depth > 7:
        return "..."
    if isinstance(obj, dict):
        return "{" + ", ".join("%s:%s" % (k, _keys(v, depth + 1)) for k, v in list(obj.items())[:12]) + "}"
    if isinstance(obj, list):
        return "[%d x %s]" % (len(obj), _keys(obj[0], depth + 1) if obj else "")
    return type(obj).__name__




def prove_tpv_from_history(page, rows: List[Dict], days: List[dt.date],
                           borrowed=None, log=print) -> int:
    """Mark each Requires TPV Review contract in the window whose history
    says TPV passed. Returns how many were marked. NEVER raises.

    A lookup that fails leaves the contract uncounted -- exactly what it was
    before this existed -- so a history hiccup can cost a sale or two, never
    the day.
    """
    wanted = set(days)
    todo = [r for r in rows or []
            if SC.needs_tpv_history(r.get(SC.COL_SUBSTATUS))
            and initiated_on(r.get(SC.COL_INITIATED)) in wanted
            and str(r.get(SC.COL_CONTRACT_ID) or "").strip()]
    if not todo:
        return 0
    passed, failed = 0, 0
    for r in todo:
        try:
            payload = _gql(page, SC.history_body(r.get(SC.COL_CONTRACT_ID)),
                           borrowed)
            if payload.get("errors") or not isinstance(payload.get("data"), dict):
                failed += 1
                continue
            edges = ((payload["data"].get("history") or {}).get("edges")) or []
            if SC.history_says_tpv_passed(edges):
                r[COL_TPV_PASSED] = True
                passed += 1
        except Exception:  # noqa: BLE001 -- one lookup must never cost the read
            failed += 1
    log("requires TPV review: %d checked, %d passed TPV in history%s"
        % (len(todo), passed, (", %d lookup(s) failed" % failed) if failed else ""))
    return passed


def account_count_report(rows: List[Dict]) -> str:
    """'42 rows: blank=3, 1=35, 2=3, 4=1' -- what the live read carries."""
    tally: Dict[str, int] = {}
    for r in rows or []:
        k = str(r.get(COL_ACCOUNTS) if r.get(COL_ACCOUNTS) not in ("", None) else "blank")
        tally[k] = tally.get(k, 0) + 1
    multi = ["%sx%s" % (r.get(SC.COL_CONTRACT_ID) or "?", r.get(COL_ACCOUNTS))
             for r in rows or [] if isinstance(r.get(COL_ACCOUNTS), int) and r.get(COL_ACCOUNTS) > 1]
    return "%d rows: %s%s" % (len(rows or []), ", ".join(
        "%s=%d" % (k, tally[k]) for k in sorted(tally, key=lambda x: (x == "blank", x))),
        ("; multi: " + ", ".join(multi[:20])) if multi else "")


def probe_accounts_schema(page, borrowed=None, log=print, rows=None) -> Optional[str]:
    """Ask My Service Cloud how a contract's accounts are exposed. Returns the
    report text, or None when this probe id already ran here. NEVER raises."""
    try:
        if PROBE_MARK.exists() and PROBE_MARK.read_text().strip() == PROBE_ID:
            return None
    except Exception:  # noqa: BLE001
        pass
    lines = ["probe %s" % PROBE_ID, "live read carries: " + account_count_report(rows or [])]
    try:
        # Likely spellings on a ONE-row query, reported as worked / did
        # not, never with the row.
        for cand in PROBE_CANDIDATES:
            q = GRAPHQL_QUERY.replace("contract_id\n", "contract_id %s\n" % cand, 1)
            body = {"query": q, "variables": {"input": {"page": 1, "per_page": 1, "search": "",
                    "sorting": [{"name": "id", "direction": "DESCENDING"}]}}}
            lines.append("try %-32s %s" % (cand, _short(_gql(page, body, borrowed))[:300]))
    except Exception as e:  # noqa: BLE001 -- a probe must never cost the read
        lines.append("probe stopped: %s: %s" % (type(e).__name__, str(e)[:200]))
    text = "\n".join(lines)
    try:
        PROBE_MARK.parent.mkdir(parents=True, exist_ok=True)
        PROBE_MARK.write_text(PROBE_ID)
    except Exception:  # noqa: BLE001
        pass
    try:
        from automations.icd_alerts import relay as R
        R.report_fault("probe-box-accounts", "Box accounts schema probe (%s)" % PROBE_ID,
                       text[:20000], log=log)
        log("schema probe sent (%d lines)" % len(lines))
    except Exception as e:  # noqa: BLE001
        log("schema probe could not be sent: %s" % type(e).__name__)
    return text


def session_alive(log=print) -> Optional[bool]:
    """Is this computer still signed in to My Service Cloud? One quiet look,
    no window. True / False, or None when it could not tell (the sweep had the
    profile open, the page would not load).

    WHY (Megan 2026-11-10): the finish-setup link opened the authenticator
    sign-in on EVERY run, even for an office whose session was fine -- "we
    just need it asking for the one or 2 that are missing".
    """
    from patchright.sync_api import sync_playwright
    if signin_in_progress():
        return None
    try:
        with sync_playwright() as p:
            ctx = _context(p, True)
            try:
                page = ctx.new_page()
                base = SC.LOGIN_URL.rsplit("/", 1)[0]
                page.goto(base + SC.CONTRACTS_PATH, timeout=SC.LOGIN_TIMEOUT_MS)
                page.wait_for_timeout(3000)
                return not SC.session_lost(page)
            finally:
                ctx.close()
    except Exception as e:  # noqa: BLE001 -- can't tell is not "signed out"
        log("  could not check the My Service Cloud sign-in: %s" % type(e).__name__)
        return None


# WHAT SIGNED THIS COMPUTER OUT (Megan 2026-12-28: "Record why she's signed
# out"). Roshan's office was signed out about eight times in two months,
# often in the middle of reads two minutes apart, and nothing written down
# said why: the fault carried a traceback, which is the same every time.
#
# A good read leaves a small note here: when it was, and which cookies the
# session held. When the session is gone, what the site shows now is set
# against that note. Cookies still here and in date = My Service Cloud ended
# the session on its side; cookies gone or past their date = it ran out here.
# NAMES AND DATES ONLY -- never a cookie's or a login key's value.
#
# THE FIRST LOOK IS KEPT and sent again with every repeat, because the relay
# counts repeats into one row and a later look says less. A good read clears it.
SESSION_NOTE = C.APP_DIR / "box-session-note.json"
SIGNOUT_NOTE = C.APP_DIR / "box-signout-evidence.txt"
SIGNIN_NOTE = C.APP_DIR / "box-last-signin.txt"


def _stamp_now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _cookie_dates(ctx) -> Dict[str, float]:
    """{"name @domain": expiry} for My Service Cloud. -1 = no end date."""
    out = {}
    for c in ctx.cookies():
        if "myservicecloud" in str(c.get("domain") or ""):
            out["%s @%s" % (c.get("name"), c.get("domain"))] = float(
                c.get("expires") or -1)
    return out


# Dates out of any login key the app keeps in the page. The key itself stays
# in the page: only its name and its two dates come back.
_LOGIN_KEY_DATES_JS = """() => {
  const out = [];
  for (const [where, box] of [["local", localStorage], ["session", sessionStorage]]) {
    for (let i = 0; i < box.length; i++) {
      const name = box.key(i);
      const m = String(box.getItem(name) || "").match(
        /eyJ[\\w-]+\\.(eyJ[\\w-]+)\\./);
      if (!m) continue;
      try {
        const d = JSON.parse(atob(m[1].replace(/-/g, "+").replace(/_/g, "/")));
        out.push([where + " " + name, d.iat || 0, d.exp || 0]);
      } catch (e) {}
    }
  }
  return out;
}"""


def _when(epoch) -> str:
    try:
        if float(epoch) <= 0:
            return "no end date"
        return dt.datetime.fromtimestamp(float(epoch)).isoformat(
            timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return "?"


def note_signed_in() -> None:
    """Somebody just signed in by hand (box_signin)."""
    try:
        SIGNIN_NOTE.parent.mkdir(parents=True, exist_ok=True)
        SIGNIN_NOTE.write_text(_stamp_now())
    except OSError:
        pass


def note_good_read(ctx) -> None:
    """Remember what a working session looked like. Never raises."""
    try:
        SESSION_NOTE.parent.mkdir(parents=True, exist_ok=True)
        SESSION_NOTE.write_text(json.dumps(
            {"at": _stamp_now(), "cookies": _cookie_dates(ctx)}))
        if SIGNOUT_NOTE.exists():
            SIGNOUT_NOTE.unlink()
    except Exception:  # noqa: BLE001 -- a note must never cost a read
        pass


def _plain_url(url: str) -> str:
    """No query and no fragment: a sign-in link can carry a code in either."""
    return str(url or "").split("?")[0].split("#")[0]


def signout_evidence(page, ctx, answers: List[str]) -> str:
    """What My Service Cloud showed when the session was gone. Never raises.

    `answers` is every page-level reply seen on the way ("302 /spa/...")."""
    try:
        kept = SIGNOUT_NOTE.read_text()
        if kept.strip():
            return kept
    except OSError:
        pass
    out = ["signed out, first seen %s" % _stamp_now()]

    def _add(what, fn):
        try:
            out.append("%s %s" % (what, fn()))
        except Exception as e:  # noqa: BLE001 -- keep whatever else we can
            out.append("%s unreadable (%s)" % (what, type(e).__name__))

    try:
        note = json.loads(SESSION_NOTE.read_text())
    except (OSError, ValueError):
        note = {}
    _add("last sign-in by hand -", lambda: SIGNIN_NOTE.read_text().strip()
         if SIGNIN_NOTE.exists() else "not recorded yet")
    out.append("last good read - %s" % (note.get("at") or "not recorded yet"))
    _add("page -", lambda: _plain_url(page.url))
    out.append("replies - %s" % (", ".join(answers[-12:]) or "none seen"))

    def _cookies():
        had, have = note.get("cookies") or {}, _cookie_dates(ctx)
        now = dt.datetime.now().timestamp()
        lines = ["%s until %s" % (n, _when(e)) for n, e in sorted(have.items())]
        for n, e in sorted(had.items()):
            if n not in have:
                lines.append("%s GONE (%s)" % (
                    n, "had run out" if 0 < e <= now else
                    "was good until %s" % _when(e)))
        return "; ".join(lines) or "none"
    _add("cookies -", _cookies)
    _add("login keys -", lambda: "; ".join(
        "%s from %s until %s" % (n, _when(a), _when(b))
        for n, a, b in page.evaluate(_LOGIN_KEY_DATES_JS)) or "none")

    # A PAGE STILL LOADING LOOKS SIGNED OUT TOO. Three of Roshan's December
    # alerts were a single miss on the first read of the day.
    def _again():
        page.wait_for_timeout(5000)
        return "%s at %s" % ("still signed out" if SC.session_lost(page)
                             else "SIGNED IN AFTER ALL", _plain_url(page.url))
    _add("5 seconds later -", _again)

    def _words():
        if SC.APP_PATH_MARKER in (page.url or "").lower():
            return "(inside the app, not copied)"   # could be a customer list
        return " ".join((page.inner_text("body") or "").split())[:300]
    _add("page says -", _words)

    text = "\n".join(out)
    try:
        SIGNOUT_NOTE.parent.mkdir(parents=True, exist_ok=True)
        SIGNOUT_NOTE.write_text(text)
    except OSError:
        pass
    return text


def _watch_answers(page) -> List[str]:
    """Collect the site's page-level replies: status and path, nothing else."""
    seen: List[str] = []

    def _on(resp):
        try:
            if ("myservicecloud" in resp.url
                    and (resp.request.is_navigation_request()
                         or resp.status in (401, 403, 419, 440))):
                seen.append("%d %s" % (resp.status, _plain_url(resp.url)))
        except Exception:  # noqa: BLE001
            pass
    page.on("response", _on)
    return seen


def read_day(day: Optional[dt.date] = None, *, headless: bool = True,
             log=print, back_days: int = 6) -> Dict:
    """Today's Box work, in the shape every other surface already reads.

    READS A WINDOW AND RETURNS TODAY. A contract sold on Monday can pass TPV
    on Wednesday, and it was always Monday's sale -- so the window is
    re-read every sweep and `days` carries the whole of it for a caller that
    wants to rewrite past days on the board. See tally_window().
    """
    from patchright.sync_api import sync_playwright

    day = day or C.today()
    days = [day - dt.timedelta(days=n) for n in range(back_days, -1, -1)]
    # NO CREDENTIAL CHECK HERE, DELIBERATELY. There used to be one, and it
    # refused to read anything unless a My Service Cloud password was saved
    # on the machine.
    #
    # THE PASSWORD CANNOT LOG ANYONE IN. My Service Cloud has two-factor, so
    # nothing here ever submits it -- _context opens the browser profile, and
    # THAT is the session. The saved password is used for exactly one thing:
    # showing the office which account to sign in as. It is a note, not a key.
    #
    # Ryan McSpadden, 2026-09-16: he ran the sign-in, and his machine still
    # reported "No My Service Cloud login is saved on this computer, so this
    # office's sales cannot be read". A signed-in computer, blocked from
    # reading by the absence of a string it never needed -- and the remedy it
    # printed told him to do the thing he had just done.
    #
    # The honest check is whether the SESSION is alive, and it is four lines
    # below. It gives the right answer whether or not a password was ever
    # typed.
    if signin_in_progress():
        # NOT A FAULT, AND NOT AN EMPTY DAY. Somebody is at the keyboard with
        # an authenticator open right now; barging in would take the profile
        # out from under them. This runs again in two minutes.
        log("somebody is signing in at the machine — leaving the browser "
            "alone this tick")
        raise SignInInProgress("a sign-in is happening at the machine")

    with sync_playwright() as p:
        ctx = _context(p, headless)
        try:
            page = ctx.new_page()
            answers = _watch_answers(page)
            base = SC.LOGIN_URL.rsplit("/", 1)[0]
            page.goto(base + SC.CONTRACTS_PATH,
                      timeout=SC.LOGIN_TIMEOUT_MS)
            if SC.session_lost(page):
                # NOT AN EMPTY DAY. The session has gone and a person has to
                # sign in with their authenticator -- reporting zero here is
                # the failure this whole module is written around.
                gone = SignInNeeded(
                    "My Service Cloud has signed this computer out, so no "
                    "sales can be read until somebody signs in again with "
                    "the authenticator code. Nothing is lost -- the contracts "
                    "are still there, we just cannot see them.")
                gone.evidence = signout_evidence(page, ctx, answers)
                raise gone
            # Let the app make one call of its own, so its headers can be
            # borrowed for ours. Re-entering the route is enough.
            borrowed = _Borrowed()
            borrowed.watch(page)
            page.goto(base + SC.CUSTOMERS_PATH, timeout=SC.LOGIN_TIMEOUT_MS)
            page.goto(base + SC.CONTRACTS_PATH, timeout=SC.LOGIN_TIMEOUT_MS)
            page.wait_for_timeout(4000)
            if not borrowed.ready():
                # SAY IT, rather than sending an unauthorised request and
                # reporting whatever the API says about it. This is the exact
                # state the old in-page sniffer was silently in for every
                # office: no headers, a forged call, and an error that named
                # the network instead of the cause.
                log("no authorised call seen from the app yet — asking anyway,"
                    " on the session cookies alone")
            rows = fetch_rows(page, days, log=log, borrowed=borrowed)
            log("contracts fetched: %d row(s) across the window" % len(rows))
            note_good_read(ctx)
            prove_tpv_from_history(page, rows, days, borrowed, log=log)
            # After the real read, never before it: the answer is wanted,
            # the day's numbers are needed.
            probe_accounts_schema(page, borrowed, log=log, rows=rows)
        finally:
            ctx.close()

    window = tally_window(rows, days)
    out = dict(window[day])
    # THE WHOLE WINDOW RIDES ALONG. A caller filling a board rewrites the past
    # days from this; a caller sending alerts uses only today. Neither has to
    # read twice.
    out["window"] = window
    log("awaiting signature: %d rep(s), sold: %d rep(s)"
        % (len(out["records"]), len(out["sales"])))
    if out.get("unknown"):
        log("substatuses nobody has ruled on: %s" % ", ".join(out["unknown"]))
    return out
