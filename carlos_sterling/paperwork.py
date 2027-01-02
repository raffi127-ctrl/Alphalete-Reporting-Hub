"""Is each person's Blue Ink signed, and are they in Apex? LOOKS ONLY.

Signs in to Carlos's own accounts on his office computer, types in the search
boxes, reads the rows, closes. Saves, sends and changes nothing. In Apex every
request that could change something is stopped (apex.allowed).

Asked for through the private Office Jobs list (status.run_job):
  {"what": "blueink"|"apex", "people": [{"first","last","email"}]}
  {"what": "payroll", "periods": N}  -- exports his newest N finished pay
  periods from Apex (Payroll Entry -> Export, reads only) and sends back the
  section totals + the net-pay addition/deduction lines that his own P&L's
  'Payroll (Apex)' tabs hold. The CSVs are deleted here (2027-01-02).
Names come from that job, never from this file: this repo is public.
"""
import difflib
import re
import time
from urllib.parse import urlsplit

try:
    from carlos_sterling import apex, blueink, signin as S
    from carlos_sterling.roadmap import words
except ImportError:            # run by hand from its own folder
    import apex
    import blueink
    import signin as S
    from roadmap import words

BUDGET_S = 8 * 60              # the agent ends a whole tick at 20 minutes
LOOK = 2                       # sent back with each answer: which version of this file ran
KEEP = 6                       # rows sent back per search
NOBODY = "zzz-nobody-has-this@example.invalid"

# --- names -------------------------------------------------------------------


def near(a, b):
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def fit(first, last, theirs_first, theirs_last):
    """'same', 'close' (a spelling apart, or first and last swapped) or ''."""
    f, l = words(first), words(last)
    tf, tl = words(theirs_first), words(theirs_last)
    if not (f and l and tf and tl):
        return ""
    if f[0] == tf[0] and set(l) & set(tl):
        return "same"
    for x, y in ((tf, tl), (tl, tf)):
        if any(near(f[0], w) for w in x) and any(near(a, b) for a in l for b in y):
            return "close"
    return ""


def terms(p):
    """What to search, best first: email, whole name, surnames, first name."""
    first, last = words(p["first"]), words(p["last"])
    out = [p.get("email") or "", "%s %s" % (p["first"], p["last"])]
    if len(last) > 1:
        out.append("%s %s" % (first[0], last[0]))
    out += [w for w in last if len(w) > 3] + [first[0]]
    return [t for i, t in enumerate(out) if t and t not in out[:i]]


# --- Blue Ink ----------------------------------------------------------------
DASHBOARD = blueink.URL + "dashboard/"
SEARCH = "input[placeholder*='search' i]:visible"
STATES = ("Draft|Sent|Completed|Complete|Pending|Started|New|Ready|Signed|"
          "Cancelled|Canceled|Declined|Expired|Failed|Voided")
ROW = re.compile(r"\b(%s)(\d{1,2}/\d{1,2}/\d{2,4})\s*(.*?)(?=(?:%s)\d{1,2}/|"
                 r"\b(?:Draft|Sent|Completed) Sort:|\bShowing \d|\bNo Envelopes|$)"
                 % (STATES, STATES))
SIGNED = ("completed", "complete", "signed")


def envelopes(text):
    return [[a, d, what.strip()[:60]] for a, d, what in
            ROW.findall(" ".join((text or "").split()))]


def search_blueink(page, term):
    box = page.locator(SEARCH).first
    box.fill("")
    box.press_sequentially(term, delay=25)
    page.keyboard.press("Enter")
    page.wait_for_timeout(2500)
    for _ in range(15):
        text = page.inner_text("body") or ""
        if "Loading envelopes" not in text:
            return envelopes(text)
        page.wait_for_timeout(1000)
    raise S.Stop("Blue Ink's list never finished loading")


def look_blueink(page, p):
    """{term: rows}. Stops at the first search that shows a signed packet for
    this very email; a name alone keeps looking so a namesake can be told apart."""
    got = {}
    for t in terms(p):
        rows = search_blueink(page, t)
        if rows:
            got[t] = rows[:KEEP]
        if t == p.get("email") and any(r[0].lower() in SIGNED for r in rows):
            break
    return got


SEEN_JS = """() => JSON.stringify({
  boxes: [...document.querySelectorAll('input')].map(i => i.type + ':' + (i.placeholder || i.name || i.id)).slice(0, 8),
  says: (document.body.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 300)})"""


def seen(page):
    """Where it is standing, for a stop nobody is there to see. No box's contents."""
    try:
        return "%s %s" % (urlsplit(page.url).path, page.evaluate(SEEN_JS))
    except Exception as e:  # noqa: BLE001
        return "(page unreadable: %s)" % type(e).__name__


def open_blueink(p):
    ctx, page = blueink.open_browser(p, hidden=True)
    step = "opening it"
    try:
        page.goto(DASHBOARD, wait_until="domcontentloaded", timeout=60000)
        # The search box is the proof of being in: the address says /dashboard
        # for a moment even when signed out.
        page.wait_for_selector(SEARCH + ", " + blueink.EMAIL_BOX, timeout=45000)
        if not page.locator(SEARCH).count():
            step = "signing in"
            d = S.load_creds(blueink.CREDS)
            if not d:
                raise S.Stop("signed out, and no Blue Ink password is saved here")
            blueink.type_login(page, d)
            if not blueink.wait_signed_in(page, 45):
                raise S.Stop("Blue Ink did not accept the login (tried once)")
            step = "finding the search box"
            page.goto(DASHBOARD, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_selector(SEARCH, timeout=45000)
        step = "testing the search"
        if search_blueink(page, NOBODY):
            raise S.Stop("Blue Ink's search is not filtering, so it can't be trusted")
        return ctx, page
    except S.Stop:
        ctx.close()
        raise
    except Exception as e:  # noqa: BLE001 -- its own words can quote what was typed
        why = "%s while %s, at %s" % (type(e).__name__, step, seen(page))
        ctx.close()
        raise S.Stop(why) from None


# --- Apex --------------------------------------------------------------------
MARK_JS = r"""(want) => {
  const t = e => (e.innerText || e.value || '').replace(/\s+/g, ' ').trim().toLowerCase();
  document.querySelectorAll('[data-look]').forEach(e => e.removeAttribute('data-look'));
  const hit = [...document.querySelectorAll('a, li, button, [role=tab], input[type=submit]')]
    .filter(e => e.offsetParent && t(e) === want)
    .sort((a, b) => a.querySelectorAll('*').length - b.querySelectorAll('*').length)[0];
  if (hit) hit.setAttribute('data-look', '1');
  return !!hit; }"""
BOXES_JS = r"""() => {
  document.querySelectorAll('[data-box]').forEach(e => e.removeAttribute('data-box'));
  const ins = [...document.querySelectorAll('input')].filter(i => i.offsetParent && i.type !== 'hidden');
  const by = w => ins.find(i => ['placeholder', 'name', 'ng-model', 'aria-label', 'id']
    .map(a => i.getAttribute(a) || '').join(' ').toLowerCase().includes(w));
  const last = by('last'), first = by('first');
  if (last) last.setAttribute('data-box', 'last');
  if (first) first.setAttribute('data-box', 'first');
  return !!(last && first); }"""
ROWS_JS = r"""() => [...document.querySelectorAll('table tr')].filter(r => r.offsetParent)
  .map(r => [...r.querySelectorAll('td')].map(c => (c.innerText || '').replace(/\s+/g, ' ').trim()))
  .filter(c => c.length > 2)"""
HEADS_JS = r"""() => [...document.querySelectorAll('table th')].filter(h => h.offsetParent)
  .map(h => (h.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 30)).filter(x => x).slice(0, 20)"""


def press(page, label):
    if not page.evaluate(MARK_JS, label):
        raise S.Stop("Apex: no '%s' on the roster" % label)
    page.click("[data-look]", force=True, timeout=8000)


def roster_people(rows):
    """[first, last, status] only: pay and personal columns never leave here."""
    out = []
    for c in rows:
        state = next((x for x in c if re.fullmatch(r"active|pending|terminated|inactive", x, re.I)), "")
        if words(c[0]) and words(c[1]):
            out.append([c[0][:40], c[1][:40], state.lower()])
    return out


def search_apex(page, first, last):
    if not page.evaluate(BOXES_JS):
        raise S.Stop("Apex: no name boxes on the roster")
    page.fill("[data-box=last]", last, force=True, timeout=8000)
    page.fill("[data-box=first]", first, force=True, timeout=8000)
    press(page, "apply filters")
    page.wait_for_timeout(1800)
    for _ in range(20):
        if not page.evaluate("() => /loading .*data/i.test(document.body.innerText || '')"):
            return roster_people(page.evaluate(ROWS_JS))
        page.wait_for_timeout(500)
    raise S.Stop("Apex: the roster never finished loading")


def look_apex(page, p):
    """[[how, first, last, status]]: by surname, then by first name for odd spellings."""
    first, last = words(p["first"]), words(p["last"])
    found = []
    for f, l in [("", w) for w in last if len(w) > 2] + [(first[0], "")]:
        for tf, tl, state in search_apex(page, f, l):
            how = fit(p["first"], p["last"], tf, tl)
            if how and [how, tf, tl, state] not in found:
                found.append([how, tf, tl, state])
        if any(r[0] == "same" for r in found):
            break
    return found[:KEEP]


def open_roster(page):
    link = page.locator("a[href*='/roster' i]").first
    link.wait_for(state="attached", timeout=S.STEP_MS)
    link.evaluate("a => a.click()")      # in the app: a typed address bounces back
    page.wait_for_url("**/roster**", timeout=30000)
    for _ in range(25):
        if page.evaluate(MARK_JS, "all employees"):
            break
        page.wait_for_timeout(1000)
    press(page, "all employees")
    page.wait_for_timeout(1500)


# --- the job -----------------------------------------------------------------
def each(people, look, page, out, end):
    for p in people:
        name = "%s %s" % (p["first"], p["last"])
        if time.time() > end:
            out[name] = "not looked at: ran out of time"
            continue
        try:
            out[name] = look(page, p)
        except Exception as e:  # noqa: BLE001 -- one person never stops the rest
            out[name] = "could not look: %s" % (e if isinstance(e, S.Stop) else type(e).__name__)


def _gate(stopped):
    def gate(r):
        if apex.allowed(r.request.method, r.request.url):
            return r.continue_()
        u = urlsplit(r.request.url)
        said = "%s %s%s" % (r.request.method, u.hostname, u.path[:60])
        if said not in stopped and len(stopped) < 12:
            stopped.append(said)
        return r.abort("blockedbyclient")
    return gate


def payroll(payload, log=print):
    """Newest N finished pay periods -> {'status', 'periods': [{'per', 'tot',
    'people', 'file'}]}. Hidden browser, reads only, CSVs deleted. Never raises."""
    import datetime as dt
    import tempfile
    from pathlib import Path
    want = max(1, min(int(payload.get("periods") or 3), 8))
    out = {"look": LOOK, "periods": [], "stopped": []}
    tmp = Path(tempfile.mkdtemp(prefix="carlos-apex-"))
    try:
        from automations.carlos_payroll_pull import run as AP
        from automations.icd_alerts import pnl
        AP.OUT_DIR = tmp
        d = S.load_creds(apex.CREDS)
        if not d:
            raise S.Stop("no Apex login is saved on this computer")
        from patchright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                ctx = browser.new_context(service_workers="block", accept_downloads=True)
                ctx.route("**/*", _gate(out["stopped"]))
                page = ctx.new_page()
                apex.sign_in(page, d)
                try:
                    pnl.to_payroll(page)
                except SystemExit:
                    raise S.Stop("Apex showed its sign-in page again")
                today = dt.date.today()
                done = [pp for pp in AP.list_periods(page) if pp[2] < today][:want]
                if not done:
                    raise S.Stop("no finished pay period in the list")
                for idx, _, end in done:
                    path = AP.export_period(page, idx, end)
                    per, tot = AP.parse_apex(path)
                    out["periods"].append({"per": [per[0].isoformat(), per[1].isoformat()],
                                           "tot": tot, "people": AP.parse_apex_people(path),
                                           "file": path.name})
            finally:
                browser.close()
    except (Exception, SystemExit) as e:  # noqa: BLE001 -- a browser error can quote what was typed
        why = str(e) if isinstance(e, S.Stop) else "unexpected %s" % type(e).__name__
        out.update(status="error", error="payroll: %s" % why)
    else:
        out["status"] = "done"
    finally:
        for f in tmp.glob("*"):
            f.unlink()
        tmp.rmdir()
    log("carlos payroll: %s, %d period(s)" % (out["status"], len(out["periods"])))
    return out


def run_job(payload, log=print):
    """Never raises. An empty answer for somebody = searched, nothing there;
    words instead of a list = could NOT look, which is not the same thing."""
    what = payload.get("what")
    if what == "payroll":
        return payroll(payload, log)
    people = [{k: str(p.get(k) or "").strip() for k in ("first", "last", "email")}
              for p in payload.get("people") or []]
    people = [p for p in people if words(p["first"]) and words(p["last"])]
    if not people:
        return {"status": "error", "error": "nobody in the job"}
    out, extra, end = {}, {"look": LOOK}, time.time() + BUDGET_S
    try:
        from patchright.sync_api import sync_playwright
        with sync_playwright() as pw:
            if what == "blueink":
                ctx, page = open_blueink(pw)
                try:
                    each(people, look_blueink, page, out, end)
                finally:
                    ctx.close()
            else:
                d = S.load_creds(apex.CREDS)
                if not d:
                    raise S.Stop("no Apex login is saved on this computer")
                stopped = extra.setdefault("stopped", [])

                def gate(r):
                    if apex.allowed(r.request.method, r.request.url):
                        return r.continue_()
                    u = urlsplit(r.request.url)
                    said = "%s %s%s" % (r.request.method, u.hostname, u.path[:60])
                    if said not in stopped and len(stopped) < 12:
                        stopped.append(said)
                    return r.abort("blockedbyclient")
                browser = pw.chromium.launch(headless=False)
                try:
                    ctx = browser.new_context(service_workers="block")
                    ctx.route("**/*", gate)
                    page = ctx.new_page()
                    apex.sign_in(page, d)
                    open_roster(page)
                    extra["heads"] = page.evaluate(HEADS_JS)
                    each(people, look_apex, page, out, end)
                finally:
                    browser.close()
    except Exception as e:  # noqa: BLE001 -- a browser error can quote what was typed
        why = str(e) if isinstance(e, S.Stop) else "unexpected %s" % type(e).__name__
        return {"status": "error", "error": "%s: %s" % (what, why), "people": out, **extra}
    log("carlos %s: looked up %d" % (what, len(out)))
    return {"status": "done", "people": out, **extra}
