"""Download a finished background check's report PDF off Carlos's Sterling.

Asked for through the private Office Jobs list (status.run_job):
  {"what": "report", "first": "...", "last": "...", "days": 365}
Names come from that job, never from this file: this repo is public.

READS ONLY. It signs in, searches, opens the order's side panel and clicks
only things whose words say report / PDF / download / view / print -- never
anything that says cancel, send, resend, order, adjudicate, dispute,
delete, submit or approve. Whatever PDF Sterling hands back (a download, a
new tab or a PDF response) is saved, then put in Carlos's OWN Gmail Drafts
with the app password this Mac already keeps for Sterling's login codes
(IMAP APPEND: nothing is sent to anybody). A picture of the panel goes in
the same draft so a miss can be fixed from the picture.
"""
import datetime as dt
import email.message
import imaplib
import re
import time

try:
    from carlos_sterling import signin as S
    from carlos_sterling import status as ST
except ImportError:            # run by hand from its own folder
    import signin as S
    import status as ST

LOOK = 1                       # sent back with each answer: which version ran
BUDGET_S = 12 * 60
OUT = S.HOME / "reports"
GO = re.compile(r"\breport|\bpdf|download|\bview\b|\bprint", re.I)
NEVER = re.compile(r"cancel|send|resend|order|adjudicat|dispute|delete|remove|"
                   r"submit|approve|reject|invite|edit|add|new|log ?out|sign ?out", re.I)
DRAFTS = ("[Gmail]/Drafts", "[Google Mail]/Drafts")

CLICKABLES_JS = """() => [...document.querySelectorAll('button, a, [role=button], [role=menuitem], [role=tab]')]
  .filter(e => e.offsetParent !== null)
  .map(e => ((e.innerText || e.getAttribute('aria-label') || e.title || '') + '').trim().replace(/\\s+/g, ' '))
  .filter(t => t && t.length < 60)"""


def recent(rows, first, last, days, today=None):
    """Matching rows inside `days`, newest first. Rows carry createdDate as
    the grid shows it (m/d/yyyy)."""
    today = today or dt.date.today()
    out = []
    for r in rows:
        if ST.fit("%s, %s" % (last, first), r.get("candidateName", "")) != "full":
            continue
        # Only finished orders carry a report: invites never do, and a drug
        # screen is not the background check (12/28: 15 rows, 2 such).
        if not (r.get("result") or "").strip() or "invite" in (r.get("status") or "").lower():
            continue
        if "drug" in (r.get("package") or "").lower():
            continue
        when = None
        for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
            try:
                when = dt.datetime.strptime((r.get("createdDate") or "").split()[0], fmt).date()
                break
            except (ValueError, IndexError):
                pass
        if when is not None and (today - when).days > days:
            continue
        out.append((when or dt.date.min, r))
    out.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in out]


def safe(text):
    return bool(GO.search(text or "")) and not NEVER.search(text or "")


def to_drafts(creds, subject, files, log=print):
    """Files [(name, bytes, mime)] into Carlos's own Gmail Drafts. Sends nothing."""
    addr, word = creds.get("gmail"), creds.get("gmail_app_password")
    if not (addr and word):
        return "no Gmail app password saved on this computer"
    msg = email.message.EmailMessage()
    msg["From"] = addr
    msg["To"] = addr
    msg["Subject"] = subject
    msg.set_content("Pulled off your Sterling by your office computer. Nothing was sent.")
    for name, data, mime in files:
        main, _, sub = mime.partition("/")
        msg.add_attachment(data, maintype=main, subtype=sub, filename=name)
    box = imaplib.IMAP4_SSL("imap.gmail.com", timeout=60)
    try:
        box.login(addr, word)
        for folder in DRAFTS:
            typ, _ = box.append('"%s"' % folder, "\\Draft", imaplib.Time2Internaldate(time.time()),
                                msg.as_bytes())
            if typ == "OK":
                return "in Drafts: %s" % subject
        return "Gmail would not take the draft"
    finally:
        try:
            box.logout()
        except Exception:  # noqa: BLE001
            pass


def grab(page, ctx, label, log=print):
    """Click one safe control; -> PDF bytes or None. Catches a download, a new
    tab that is a PDF, or any PDF response while it loads."""
    got = []

    def on_resp(resp):
        try:
            if "pdf" in (resp.headers.get("content-type") or "").lower():
                got.append(resp.body())
        except Exception:  # noqa: BLE001
            pass

    ctx.on("response", on_resp)
    try:
        el = page.get_by_text(label, exact=True).last
        try:
            with page.expect_download(timeout=20000) as dl:
                el.click()
            path = dl.value.path()
            if path:
                return open(path, "rb").read()
        except Exception:  # noqa: BLE001 -- no download: maybe a tab or a response
            pass
        page.wait_for_timeout(5000)
        for p in ctx.pages[1:]:
            try:
                p.wait_for_load_state(timeout=15000)
            except Exception:  # noqa: BLE001
                pass
        page.wait_for_timeout(3000)
        return next((b for b in got if b[:4] == b"%PDF"), None)
    finally:
        ctx.remove_listener("response", on_resp)


def run_job(payload, log=print):
    first = str(payload.get("first") or "").strip()
    last = str(payload.get("last") or "").strip()
    days = int(payload.get("days") or 365)
    creds = S.load_creds()
    if not (first and last):
        return {"status": "error", "error": "no name in the job", "look": LOOK}
    if not creds:
        return {"status": "error", "error": "no Sterling login saved on this computer", "look": LOOK}
    out = {"look": LOOK, "orders": [], "tried": [], "seen": []}
    shots, pdf = [], None
    end = time.time() + BUDGET_S
    try:
        from patchright.sync_api import sync_playwright
        OUT.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                str(S.PROFILE), headless=True, accept_downloads=True, args=["--disable-sync"])
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                S.sign_in(page, creds, attended=False)
                page = ctx.pages[-1]
                rows = []
                page.goto(ST.DASHBOARD, timeout=60000)
                page.reload(timeout=60000)
                box = page.locator(ST.SEARCH).first
                box.wait_for(state="visible", timeout=60000)
                box.fill("%s, %s" % (last, first))
                box.press("Enter")
                for _ in range(16):
                    page.wait_for_timeout(750)
                    rows = recent(page.evaluate(ST.ROWS_JS) or [], first, last, days)
                    if rows:
                        break
                out["orders"] = [{k: r.get(k, "") for k in ("id", "status", "result", "package", "createdDate")}
                                 for r in rows]
                for r in rows:
                    if pdf or time.time() > end:
                        break
                    oid = (r.get("id") or "").strip()
                    row = page.locator("[role=row]").filter(
                        has=page.locator('[col-id="id"]:text-is("%s")' % oid)).first
                    row.locator('[col-id="candidateName"]').first.click()
                    try:
                        page.get_by_text("#%s" % oid).first.wait_for(timeout=30000)
                    except Exception:  # noqa: BLE001
                        pass
                    page.wait_for_timeout(3000)
                    shots.append(("order-%s.png" % oid, page.screenshot(full_page=True), "image/png"))
                    seen = list(dict.fromkeys(page.evaluate(CLICKABLES_JS) or []))
                    out["seen"] = seen[:60]
                    for label in [t for t in seen if safe(t)]:
                        if time.time() > end:
                            break
                        out["tried"].append(label)
                        pdf = grab(page, ctx, label, log)
                        if pdf:
                            out["clicked"] = label
                            out["order"] = oid
                            break
                        # close any tab it opened and get back to the panel
                        for extra in ctx.pages[1:]:
                            if extra is not page:
                                extra.close()
                        page.bring_to_front()
                    if not pdf:
                        shots.append(("after-%s.png" % oid, page.screenshot(full_page=True), "image/png"))
                    page.goto(ST.DASHBOARD, timeout=60000)
                    page.reload(timeout=60000)
                    page.locator(ST.SEARCH).first.wait_for(state="visible", timeout=60000)
                    if not pdf and r is not rows[-1]:
                        box = page.locator(ST.SEARCH).first
                        box.fill("%s, %s" % (last, first))
                        box.press("Enter")
                        page.wait_for_timeout(4000)
            finally:
                ctx.close()
    except Exception as e:  # noqa: BLE001 -- a browser error can quote what was typed
        out["error"] = str(e)[:200] if isinstance(e, S.Stop) else "unexpected %s: %s" % (
            type(e).__name__, str(e).splitlines()[0][:160] if str(e) else "")
    files = list(shots)
    if pdf:
        out["pdf_bytes"] = len(pdf)
        out["pages"] = len(re.findall(rb"/Type\s*/Page(?!s)", pdf))
        name = "Sterling report %s %s %s.pdf" % (first, last, out.get("order", ""))
        (OUT / name).write_bytes(pdf)
        files.insert(0, (name, pdf, "application/pdf"))
    if files:
        try:
            out["draft"] = to_drafts(creds, "Sterling report - %s %s - %s" % (
                first, last, dt.datetime.now().strftime("%m/%d %H:%M")), files, log)
        except Exception as e:  # noqa: BLE001
            out["draft"] = "draft failed: %s" % type(e).__name__
    out["status"] = "done" if pdf else "error"
    if not pdf and "error" not in out:
        out["error"] = "no PDF came back" if rows_found(out) else "no order in the last %d days" % days
    log("carlos sterling report: %s" % ("pdf %d bytes" % len(pdf) if pdf else out.get("error")))
    return out


def rows_found(out):
    return bool(out.get("orders"))
