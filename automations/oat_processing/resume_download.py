#!/usr/bin/env python3
"""Read a phone number out of a DOWNLOADED resume / original message.

WHY (Carlos, 2026-08-27): "when you open a resume and the webpage comes up
blank, but you see something that says 'Download original message' or something
of the sort, you can click that download thing. That should download the resume,
and you can open up that download. That has a phone number. If that doesn't
work, then just leave it there. Don't remove that applicant."

So a blank viewer page with a download affordance is NOT a resume that has no
number — it is a resume we have not read yet. The in-page reader
(`lookup_resume_phone`) sees an empty body and, before this, called that
"confirmed uncontactable", which is exactly the verdict that gets an applicant
removed. This module is the second attempt, and its failure is deliberately
reported as BLOCKED (retryable, applicant stays) rather than as an empty resume.

Everything here except `download_and_read_phone` is a pure function of a file
path, so the parsing is unit-tested without a browser (test_resume_download.py).
"""
from __future__ import annotations  # Lucy 2 runs Python 3.9

import os
import re
import subprocess
import tempfile
import zipfile

# Same shape the in-page reader uses, so both paths agree on what a phone is.
PHONE_RE = re.compile(          # digit edges: see run._PHONE_RE
    r"(?<!\d)\+?1?[\s\-.]*\(?\d{3}\)?[\s\-.]*\d{3}[\s\-.]*\d{4}(?!\d)")

# Numbers that are never an applicant's cell. An Indeed "original message" is a
# real email with Indeed's own branding and footers in it, so first-match-from-top
# can otherwise hand back a support line and we would text the wrong person —
# worse than finding nothing, because it looks like success.
_TOLLFREE = {"800", "833", "844", "855", "866", "877", "888"}

# Link text that means "give me the raw item" on the Indeed/AppStream viewers.
DOWNLOAD_RE = re.compile(
    r"download\s+(original|the\s+original|message|resume|attachment|file)"
    r"|download\s+original\s+message|^\s*download\s*$", re.I)


def looks_like_real_phone(raw: str) -> bool:
    """True for a plausible applicant number: 10 digits (or 11 leading 1), not
    toll-free, not a single repeated digit, area code not starting 0/1."""
    d = re.sub(r"\D", "", raw or "")
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    if len(d) != 10:
        return False
    if d[:3] in _TOLLFREE:
        return False
    if d[0] in "01":
        return False
    if len(set(d)) <= 2:            # 0000000000, 1231231231-style junk
        return False
    return True


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# The email seen alongside the last phone extraction — read by run.py right
# after phone_from_file()/download_and_read_phone() so the walk can fill the
# real address over the job-board-generated one (Carlos, 2026-08-29: "when we
# open up the resume, we want to grab the email for everyone if it's there").
LAST_EMAIL = ""


def email_from_text(text: str) -> str:
    """First plausible personal email in the text — skip job-board relays."""
    for m in EMAIL_RE.finditer(text or ""):
        em = m.group(0)
        if not re.search(r"indeedemail\.com|indeed\.com|ziprecruiter|talroo",
                         em, re.I):
            return em
    return ""


def phone_from_text(text: str):
    """First plausible phone in `text`, reading top-down.

    Top-down on purpose: a resume header carries the applicant's own number,
    while the work-history further down carries former employers' numbers."""
    for m in PHONE_RE.finditer(text or ""):
        if looks_like_real_phone(m.group(0)):
            return m.group(0).strip()
    return None


# --------------------------------------------------------------------------- #
# Per-format text extraction
# --------------------------------------------------------------------------- #
def _mac_read(path: str, mode: str) -> str:
    """A resume file read by macOS itself (bin/read_file.js: PDFKit for a PDF's
    text, Vision for pictures). "" off a Mac or on any failure.

    WHY (2026-10-22). An office's own computer (LucyECO) gets only patchright
    -- no PyMuPDF, no pdfminer, no swift developer tools -- so EVERY resume
    that came down as a PDF read as "no phone in it", and Jorge Banos sat in
    Carlos's queue with his number in plain sight. osascript ships with every
    Mac: nothing to install, and no "install developer tools" window popping
    up on an owner's screen the way calling swift would."""
    import platform
    if platform.system() != "Darwin":
        return ""
    js = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin",
                      "read_file.js")
    if not os.path.exists(js):
        return ""
    try:
        r = subprocess.run(["osascript", "-l", "JavaScript", js, mode, path],
                           capture_output=True, timeout=90)
        return (r.stdout or b"").decode("utf-8", "replace")
    except Exception:                   # noqa: BLE001
        return ""


def _swift_usable() -> bool:
    """Is swift really there? On a Mac without Apple's developer tools the
    /usr/bin/swift shim pops an install window instead of running."""
    import shutil
    if not shutil.which("swift"):
        return False
    try:
        return subprocess.run(["xcode-select", "-p"], capture_output=True,
                              timeout=10).returncode == 0
    except Exception:                   # noqa: BLE001
        return False


def _text_from_pdf(path: str) -> str:
    try:
        import fitz                     # PyMuPDF
        with fitz.open(path) as doc:
            return "\n".join(p.get_text() for p in doc)
    except Exception:                   # noqa: BLE001 — try the other parser
        pass
    try:
        from pdfminer.high_level import extract_text
        return extract_text(path) or ""
    except Exception:                   # noqa: BLE001
        pass
    return _mac_read(path, "text")


def _text_from_ocr(path: str) -> str:
    """OCR a PDF/image with macOS Vision. Last resort, and the ONLY thing that
    reads an image resume.

    Carlos 2026-08-28, looking at Michelle Valencia's resume on screen with her
    number plainly visible: "you can open hers just fine, it's image vs a file
    you can copy and paste the number from, but the number is there for sure."
    Every text extractor returns "" on those, which the pipeline would otherwise
    read as a resume with no number — the exact verdict that removes someone who
    is perfectly contactable.

    Vision ships with macOS, so no install is needed on any machine that runs the
    push. PDFs are rasterised page by page with PyMuPDF first (200 dpi is plenty
    for a phone number and keeps a multi-page resume quick)."""
    here = os.path.dirname(os.path.abspath(__file__))
    swift_src = os.path.join(here, "bin", "ocr_image.swift")
    if not os.path.exists(swift_src) or not _swift_usable():
        # The office's own computer: same Vision, through osascript. Reads
        # images AND the pages of a picture-only PDF, no PyMuPDF needed.
        return _mac_read(path, "ocr")

    def _ocr(img_path: str) -> str:
        try:
            r = subprocess.run(["swift", swift_src, img_path],
                               capture_output=True, timeout=90)
            return (r.stdout or b"").decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return ""

    ext = os.path.splitext(path)[1].lower()
    if ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp"):
        return _ocr(path)
    if ext != ".pdf":
        return ""
    try:
        import fitz
    except Exception:  # noqa: BLE001
        return ""
    out = []
    tmpdir = tempfile.mkdtemp(prefix="oat_ocr_")
    try:
        with fitz.open(path) as doc:
            for i, page in enumerate(doc):
                if i >= 3:                 # the number lives on page 1 in practice
                    break
                png = os.path.join(tmpdir, f"p{i}.png")
                page.get_pixmap(dpi=200).save(png)
                out.append(_ocr(png))
    except Exception:  # noqa: BLE001
        return ""
    finally:
        try:
            for f in os.listdir(tmpdir):
                os.unlink(os.path.join(tmpdir, f))
            os.rmdir(tmpdir)
        except Exception:  # noqa: BLE001
            pass
    return "\n".join(out)


def _text_from_docx(path: str) -> str:
    """docx is a zip of XML — no third-party dependency needed."""
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", " ", xml)
    except Exception:                   # noqa: BLE001
        return ""


def _text_from_textutil(path: str) -> str:
    """macOS built-in: handles .doc/.rtf/.html/.txt/.odt without a dependency."""
    try:
        r = subprocess.run(["textutil", "-convert", "txt", "-stdout", path],
                           capture_output=True, timeout=30)
        return (r.stdout or b"").decode("utf-8", "replace")
    except Exception:                   # noqa: BLE001
        return ""


def _strip_html(s: str) -> str:
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", s)
    return re.sub(r"<[^>]+>", " ", s)


def _text_from_eml(path: str) -> str:
    """An .eml is the original application email. The number can be in the body
    OR inside an attached resume, so walk the parts and recurse into attachments."""
    import email
    from email import policy
    try:
        with open(path, "rb") as fh:
            msg = email.message_from_binary_file(fh, policy=policy.default)
    except Exception:                   # noqa: BLE001
        return ""
    chunks = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = (part.get_content_type() or "").lower()
        fname = part.get_filename() or ""
        try:
            payload = part.get_payload(decode=True)
        except Exception:               # noqa: BLE001
            continue
        if payload is None:
            continue
        if ctype.startswith("text/"):
            txt = payload.decode(part.get_content_charset() or "utf-8", "replace")
            chunks.append(_strip_html(txt) if "html" in ctype else txt)
            continue
        # An attachment — write it out and read it with its own extractor.
        ext = os.path.splitext(fname)[1].lower() or _ext_for_ctype(ctype)
        if not ext:
            continue
        tmp = tempfile.NamedTemporaryFile(suffix=ext, delete=False)
        try:
            tmp.write(payload)
            tmp.close()
            chunks.append(extract_text(tmp.name))
        finally:
            try:
                os.unlink(tmp.name)
            except Exception:           # noqa: BLE001
                pass
    return "\n".join(c for c in chunks if c)


def _ext_for_ctype(ctype: str) -> str:
    if "pdf" in ctype:
        return ".pdf"
    if "wordprocessingml" in ctype:
        return ".docx"
    if "msword" in ctype:
        return ".doc"
    if "rtf" in ctype:
        return ".rtf"
    return ""


def extract_text(path: str) -> str:
    """Text out of a downloaded file, dispatched on extension."""
    ext = os.path.splitext(path or "")[1].lower()
    if ext == ".pdf":
        return _text_from_pdf(path)
    if ext == ".docx":
        return _text_from_docx(path)
    if ext in (".eml", ".msg", ".mht", ".mhtml"):
        return _text_from_eml(path)
    if ext in (".doc", ".rtf", ".odt"):
        return _text_from_textutil(path)
    if ext in (".htm", ".html"):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                return _strip_html(fh.read())
        except Exception:               # noqa: BLE001
            return ""
    # .txt and anything else: read as text; harmless on binary (we just find no
    # phone and report it, which leaves the applicant alone).
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except Exception:                   # noqa: BLE001
        return ""


def phone_from_file(path: str):
    """Phone from a downloaded resume — text layer first, OCR only if that is
    empty. OCR costs a second or two, so it never runs on a file we could read."""
    global LAST_EMAIL
    LAST_EMAIL = ""
    txt = extract_text(path)
    # ONLY an actual resume file can carry the applicant's email. A downloaded
    # .eml is the application email TO THE OFFICE INBOX — every address in it
    # (To:, account footer) belongs to the office, and taking "the first email
    # in the text" typed the OWNER'S OWN ADDRESS into an applicant record
    # (Carlos, 2026-08-29: "why are you putting in my email?").
    if not path.lower().endswith(".eml"):
        LAST_EMAIL = email_from_text(txt)
    phone = phone_from_text(txt)
    if phone:
        return phone
    # No number in the text layer -> OCR, even when the layer had plenty of text.
    # Gating OCR on "text layer is empty" missed the common middle case: a resume
    # whose body is real text but whose CONTACT BLOCK is part of a graphic, which
    # is exactly how the designed templates on Indeed are built. The cost is a
    # couple of seconds on a file we were about to give up on anyway.
    ocr = _text_from_ocr(path)
    if not LAST_EMAIL and not path.lower().endswith(".eml"):
        LAST_EMAIL = email_from_text(ocr)
    return phone_from_text(ocr)


# --------------------------------------------------------------------------- #
# The browser half
# --------------------------------------------------------------------------- #
def find_download_link(pg):
    """(frame, locator) for a 'Download original message'-style control, else
    (None, None). Frames included — the viewer nests its content."""
    xp = ("xpath=//a[contains(translate(normalize-space(.),"
          "'DOWNLOAD','download'),'download')] "
          "| //button[contains(translate(normalize-space(.),"
          "'DOWNLOAD','download'),'download')]")
    for fr in ([pg] + list(getattr(pg, "frames", []) or [])):
        try:
            loc = fr.locator(xp)
            n = loc.count()
        except Exception:               # noqa: BLE001
            continue
        for i in range(min(n, 6)):
            try:
                el = loc.nth(i)
                if DOWNLOAD_RE.search((el.inner_text() or "").strip()):
                    return fr, el
            except Exception:           # noqa: BLE001
                continue
        if n:                            # a plain "Download" with odd wording
            try:
                return fr, loc.first
            except Exception:           # noqa: BLE001
                pass
    return None, None


# Anchors on the AppStream applicant panel that point at the applicant's OWN
# attached file. "User Guide" (usersguide.pdf) sits on the same page and must
# never match — it is AppStream's manual, not a resume.
_ATTACH_HREF_JS = r"""
() => [...document.querySelectorAll('a[href]')]
  .filter(a => /download\s*(attachment|original|message|resume|file)/i
                 .test((a.innerText || '').trim()))
  .map(a => a.href)
  .filter(u => !/usersguide/i.test(u))
"""


# HOW LONG TO WAIT FOR THE ATTACHMENT LINK TO APPEAR (2026-09-21).
#
# The first version looked ONCE and moved on. Live, that went 0 for 94 in one
# morning — every applicant "no attachment on the panel" — while the 2026-09-18
# probe had found the attachment on 3 of 3. The difference: the probe scanned
# every frame for tabs and file links FIRST, and that scan gave the panel time to
# finish loading. The applicant panel settles before its attachment frame does,
# so a read timed on the panel sees nothing. It is the 2026-09-13 bug in a new
# place (reference_panel_reads_before_frames_load), and it costs more than a
# missed number: the walk then falls through to Indeed, finds no link either, and
# SHELVES that applicant as "no resume" for 7 days.
#
# So poll — and the condition is the link itself being reachable, never "the
# page changed", per that same lesson. Returns the moment it appears, so an
# applicant who has an attachment costs nothing extra; one who has none costs at
# most this long.
ATTACH_WAIT_S = float(os.environ.get("OAT_ATTACH_WAIT_S", "4"))

# How long the last attachment_href() call waited, for the walk's log line — so
# the next time this goes 0-for-N the log says whether we waited or gave up.
LAST_ATTACH_WAIT_S = 0.0


def _attach_hrefs_now(page) -> str:
    # page.frames is re-read every call: the frame we want may not exist yet.
    for fr in ([page] + list(getattr(page, "frames", []) or [])):
        try:
            hrefs = fr.evaluate(_ATTACH_HREF_JS) or []
        except Exception:  # noqa: BLE001
            continue
        for u in hrefs:
            if u:
                return u
    return ""


_ATTACH_TAB_JS = r"""
() => [...document.querySelectorAll('a,li,button,div[role=tab]')]
  .some(e => /^\s*attachments?\s*$/i.test(e.textContent || ''))
"""


def _attachment_tab_state(page) -> str:
    """'no Attachment tab' / 'Attachment tab present, NO LINK' — for the log."""
    for fr in ([page] + list(getattr(page, "frames", []) or [])):
        try:
            if fr.evaluate(_ATTACH_TAB_JS):
                return "Attachment tab present, NO LINK"
        except Exception:  # noqa: BLE001
            continue
    return "no Attachment tab"


def attachment_href(page, wait_s: float = None) -> str:
    """The direct URL of the applicant's attached resume on the AppStream panel,
    or "" when the panel still offers none after waiting up to `wait_s`.

    Found by the 2026-09-18 probe: the panel (frame p=618) carries a plain
    'Download Attachment' anchor pointing at
    https://www.applicantStream.com/attachDay/<Y>/<M>/<D>/<id>… — same origin,
    no Indeed login and no Cloudflare between us and the file whose number
    Megan could see on screen."""
    import time as _time
    global LAST_ATTACH_WAIT_S
    wait_s = ATTACH_WAIT_S if wait_s is None else wait_s
    start = _time.monotonic()
    deadline = start + max(0.0, wait_s)
    while True:
        u = _attach_hrefs_now(page)
        if u or _time.monotonic() >= deadline:
            LAST_ATTACH_WAIT_S = _time.monotonic() - start
            return u
        # Let the page keep loading while we wait (a bare sleep would stall the
        # sync driver's event processing); fall back to sleep for test doubles.
        try:
            page.wait_for_timeout(250)
        except Exception:  # noqa: BLE001
            _time.sleep(0.25)


def phone_from_attachment(page):
    """(phone, detail) read from the applicant's AppStream attachment.

    FETCHED, NOT CLICKED. download_and_read_phone clicks its way to a file and,
    as a last resort, navigates the page to the href — safe on a throwaway Indeed
    tab, NOT safe here: this is the live applicant panel the walk is standing on,
    and a PDF that Chrome decides to render instead of download would move the
    panel out from under the walk. The request context carries the session
    cookies, so a plain GET gets the same bytes with nothing on screen changing.

    Every failure is reported as a reason string, never as 'no number' — the
    caller still has the Indeed path to try, and Carlos's standing rule is that
    an applicant we could not read is left alone."""
    href = attachment_href(page)
    if not href:
        # Say WHICH kind of "none" this is, so a 0-for-N day answers itself from
        # the log: a panel with no Attachment tab has nothing to read (the
        # applicant came in without one); a panel that HAS the tab but yielded no
        # link means the reader is missing it, which is a bug to chase.
        return None, ("no attachment on the panel (waited %.1fs; %s)"
                      % (LAST_ATTACH_WAIT_S, _attachment_tab_state(page)))
    try:
        resp = page.context.request.get(href, timeout=45000)
        if not resp.ok:
            return None, "attachment fetch HTTP %s" % resp.status
        body = resp.body()
    except Exception as e:  # noqa: BLE001
        return None, "attachment fetch failed: %s" % type(e).__name__
    if not body:
        return None, "attachment was empty"
    ext = ""
    for cand in (".pdf", ".docx", ".doc", ".rtf", ".txt"):
        if cand in href.lower():
            ext = cand
            break
    if not ext:
        # Trust the bytes over the URL: AppStream's attachDay URLs often carry no
        # extension at all, and phone_from_file dispatches on it.
        ext = ".pdf" if body[:5] == b"%PDF-" else ".txt"
    dest = os.path.join(tempfile.mkdtemp(prefix="oat_attach_"), "attachment" + ext)
    try:
        with open(dest, "wb") as fh:
            fh.write(body)
    except Exception as e:  # noqa: BLE001
        return None, "attachment save failed: %s" % type(e).__name__
    phone = phone_from_file(dest)
    if phone:
        return phone, ("from the AppStream attachment (%s, %d bytes, link after %.1fs)"
                       % (ext, len(body), LAST_ATTACH_WAIT_S))
    return None, "attachment read, no number in it (%s, %d bytes)" % (ext, len(body))


def download_and_read_phone(pg, timeout_ms: int = 45000):
    """Click the download affordance on a blank-looking resume page, read the
    file, and return (phone, detail).

    Returns (None, detail) when there is nothing to click or nothing readable.
    The CALLER must treat every failure here as retryable — Carlos's rule is that
    an applicant we could not read is left alone, never removed."""
    fr, el = find_download_link(pg)
    if el is None:
        return None, "no download link on the page"
    # THREE ways to start the download, in order. A plain .click() runs
    # Playwright's actionability checks and fails the moment anything overlaps
    # the link — a Chrome "Restore pages?" bubble parked over that corner is
    # enough, and that is exactly how Willy Jean-Felix came back "no phone" on
    # 2026-08-29 when his resume in fact had one. So: normal click, then a JS
    # click that ignores overlays, then navigating straight to the href.
    dl = None
    last_err = None
    for how in ("click", "jsclick", "href"):
        try:
            if how == "href":
                href = el.get_attribute("href")
                if not href:
                    continue
                with pg.expect_download(timeout=timeout_ms) as info:
                    (fr or pg).evaluate("u => { window.location.href = u }", href)
            else:
                with pg.expect_download(timeout=timeout_ms) as info:
                    if how == "click":
                        el.click(timeout=10000)
                    else:
                        el.evaluate("e => e.click()")
            dl = info.value
            break
        except Exception as e:          # noqa: BLE001
            last_err = f"{how}: {type(e).__name__}: {str(e)[:60]}"
            continue
    try:
        if dl is None:
            return None, f"download failed ({last_err})"
        name = dl.suggested_filename or "download"
        dest = os.path.join(tempfile.mkdtemp(prefix="oat_resume_"), name)
        dl.save_as(dest)
    except Exception as e:              # noqa: BLE001
        return None, f"download failed: {type(e).__name__}: {str(e)[:80]}"
    try:
        phone = phone_from_file(dest)
        size = os.path.getsize(dest)
    except Exception as e:              # noqa: BLE001
        return None, f"could not read {os.path.basename(dest)}: {type(e).__name__}"
    finally:
        try:
            os.unlink(dest)
        except Exception:               # noqa: BLE001
            pass
    if phone:
        return phone, f"from downloaded {name} ({size}B)"
    return None, f"downloaded {name} ({size}B) but no phone in it"
