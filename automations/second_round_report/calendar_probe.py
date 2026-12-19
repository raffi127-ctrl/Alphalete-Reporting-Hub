"""A READ-ONLY map of an ApplicantStream office: its calendar, menus and the
scripts behind their buttons (Carlos 2026-12-06).

Carlos: "on applicant stream now ... where you pick an office, you can pick
Nicholas Murugara ... any second rounds that were done that are being counted
towards Verizon, I want those to get added to Nicholas's applicant stream
calendar without the applicant getting all the emails and text messages ...
play around with applicant stream to see how you can manually add people into
the second round calendar and then move them into being scheduled to start."

Before anyone is added by hand, this answers "what does the site offer, and
what does each button send": which office the picker shows for a name, what
the calendar page holds (every link, field, button and its onclick), which
menu pages exist, and the source of the page functions that schedule, add or
message. It needs the AppStream session, so it runs on Lucy 2:

    lucy rerun second_round_report --calendar-probe --probe-find "nicholas,murugara,murrugarra"
    lucy rerun second_round_report --calendar-probe --probe-office 11580 --probe-goto "p=102"

The findings go to the control sheet's "AS Calendar Probe" tab (rewritten each
run) because a queue result cell holds ~470 characters.

WHAT IT MAY DO: type in the office picker, switch office (this report's own
browser profile, so no other run's session moves), open pages by URL, read the
page. WHAT IT NEVER DOES: click a button, submit a form, or open a link that
carries anything but a page number -- on this site a link with more on it can
be an action. Emails and phone numbers on a page are masked before they are
written; the session token never leaves the machine.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Dict, List, Optional

TAB = "AS Calendar Probe"
HEADER = ["Seq", "Step", "Kind", "A", "B", "C", "D", "Probed At"]
CELL = 1800                      # characters kept per cell
FOLLOW_DEFAULT = (r"setting|applicant|sms|text|e-?mail|template|message|calendar|add|schedul|manual|"
                  r"automat|notif|interview|office|account|import")
FUNCS_DEFAULT = (r"sms|text|mail|notif|schedul|resched|interview|offer|showed|doneby|done_by|bob|board|"
                 r"start|orient|add|save|find|search|move|status|action")
# only pure menu links are opened: index.cfm with these parameters and no others
_SAFE_PARAMS = {"p", "rqst"}

_DUMP_JS = r"""async (opts) => {
  const trim = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const vis = el => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const out = {url: location.href, title: document.title, links: [], ctrls: [], heads: [], funcs: [],
               scripts: [], text: (document.body ? document.body.innerText : '')};
  const seen = new Set();
  document.querySelectorAll('a[href]').forEach(a => {
    const h = a.getAttribute('href') || '';
    const key = trim(a.innerText || a.title || '', 70) + '|' + h.replace(/rqst=[A-Fa-f0-9-]+/, '');
    if (seen.has(key)) return;
    seen.add(key);
    out.links.push({t: trim(a.innerText || a.title || a.getAttribute('aria-label') || '', 70), h: h.slice(0, 300),
                    o: trim(a.getAttribute('onclick') || '', 240), v: vis(a)});
  });
  const cseen = new Set();
  document.querySelectorAll('input,select,textarea,button,[onclick],[data-toggle],[data-target]').forEach(el => {
    const tag = el.tagName.toLowerCase();
    if (tag === 'a' && !el.getAttribute('onclick')) return;
    const rec = {tag: tag, type: el.getAttribute('type') || '', id: el.id || '', name: el.getAttribute('name') || '',
                 val: trim(tag === 'select' ? '' : (el.value || ''), 60), txt: trim(el.innerText || el.title || el.placeholder || '', 70),
                 o: trim(el.getAttribute('onclick') || el.getAttribute('onchange') || '', 240),
                 cls: trim(el.className && el.className.baseVal === undefined ? el.className : '', 60), v: vis(el), opts: ''};
    if (tag === 'select') rec.opts = [...el.options].slice(0, 14).map(o => trim(o.text, 28) + (o.selected ? '*' : '')).join(' / ');
    if (rec.type === 'checkbox' || rec.type === 'radio') rec.val += el.checked ? ' [checked]' : ' [ ]';
    // one of each kind of row control is enough: the calendar repeats them per applicant
    const k = [rec.tag, rec.type, rec.name.replace(/\d+/g, '#'), rec.id.replace(/\d+/g, '#'), rec.txt.replace(/\d+/g, '#'),
               rec.o.replace(/\d+/g, '#').slice(0, 60)].join('|');
    if (cseen.has(k)) return;
    cseen.add(k);
    out.ctrls.push(rec);
  });
  document.querySelectorAll('tr').forEach(tr => {
    const cells = [...tr.children];
    if (!cells.length) return;
    const allTh = cells.every(c => c.tagName === 'TH');
    const one = cells.length === 1 && trim(cells[0].innerText, 200).length > 3 &&
                trim(cells[0].innerText, 200) === trim(cells[0].innerText, 200).toUpperCase();
    if (allTh || one) out.heads.push(cells.map(c => trim(c.innerText, 40)).join(' | ').slice(0, 900));
  });
  out.heads = [...new Set(out.heads)].slice(0, 60);
  const want = new RegExp(opts.funcs, 'i');
  const scan = (src, where) => {
    const re = /function\s+([A-Za-z0-9_$]+)\s*\(/g;
    let m;
    const names = [];
    while ((m = re.exec(src)) !== null) {
      names.push(m[1]);
      if (want.test(m[1])) out.funcs.push({w: where, n: m[1], s: src.slice(m.index, m.index + opts.funcLen)});
    }
    // ajax targets, wherever they sit
    const urls = [...new Set((src.match(/["'][^"'\s]*\.(?:cfm|cfc)[^"'\s]*["']/g) || []).map(s => s.slice(1, -1)))];
    out.scripts.push({w: where, names: names.join(' ').slice(0, 1700), urls: urls.join(' ').slice(0, 1700), len: src.length});
  };
  let i = 0;
  for (const s of document.querySelectorAll('script')) {
    const src = s.getAttribute('src');
    if (!src) { scan(s.textContent || '', 'inline#' + (i++)); continue; }
    if (/jquery|bootstrap|socket\.io|moment|select2|datatables|popper|fontawesome|google|gstatic|cloudflare|tinymce|ckeditor/i.test(src)) {
      out.scripts.push({w: src.slice(0, 200), names: '(library, not read)', urls: '', len: 0});
      continue;
    }
    try {
      const u = new URL(src, location.href);
      if (u.host !== location.host) { out.scripts.push({w: src.slice(0, 200), names: '(other host, not read)', urls: '', len: 0}); continue; }
      const r = await fetch(u.href, {credentials: 'same-origin'});
      scan(await r.text(), u.pathname.slice(0, 120));
    } catch (e) { out.scripts.push({w: src.slice(0, 200), names: '(could not read: ' + e + ')', urls: '', len: 0}); }
  }
  return out;
}"""

_PICKER_JS = r"""() => [...document.querySelectorAll('ul.ui-autocomplete li')]
  .filter(li => li.offsetWidth || li.offsetHeight)
  .map(li => (li.innerText || '').split('\n').map(s => s.trim()).filter(Boolean).join(' / ').slice(0, 200))"""


def mask(s, phones: bool = True) -> str:
    """Session token, emails and phone numbers never reach the sheet. Phones are
    masked only in cells that hold page text or field values: in a link or a
    script a ten-digit run is an id, and masking it would hide what the link does."""
    s = str(s or "")
    s = re.sub(r"rqst=[A-Fa-f0-9-]{8,}", "rqst=T", s)
    # the token also sits bare in hidden fields (appstream_rqst, name=rqst): the
    # first probe wrote it to the tab 30 times through those. Any id of its shape goes.
    s = re.sub(r"\b[A-Fa-f0-9]{8}-[A-Fa-f0-9]{4}-[A-Fa-f0-9]{4}-[A-Fa-f0-9]{4,16}", "T", s)   # even cut short: 30 characters of it is most of it
    s = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "<email>", s)
    # a posted form carries it url-encoded (email=name%40host): the dummy's went into the tab that way
    s = re.sub(r"[A-Za-z0-9._+-]+%40[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "<email>", s)
    # a phone posted as a parameter is masked everywhere, even where ids are left alone
    s = re.sub(r"\b(_?phone|_?cellPhone|toPhone)=(?:%2B|\+)?\d{7,}", r"\1=<phone>", s)
    if phones:
        s = re.sub(r"(?:\+?\b1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b|\b1\d{10}\b", "<phone>", s)
    return s


def safe_menu_link(href: str) -> bool:
    """A link this probe may open: index.cfm with a page number and the session
    token, nothing else (anything more can be an action on this site)."""
    h = (href or "").strip()
    if not h or h.lower().startswith(("javascript:", "#", "mailto:", "tel:")):
        return False
    if "index.cfm" not in h.lower() or "?" not in h:
        return False
    if h.lower().startswith("http") and "applicantstream.com" not in h.lower():
        return False
    q = h.split("?", 1)[1].split("#", 1)[0]
    keys = {kv.split("=", 1)[0].lower() for kv in q.split("&") if kv}
    return "p" in keys and keys <= _SAFE_PARAMS


def page_no(href: str) -> str:
    m = re.search(r"[?&]p=(\d+)", href or "")
    return m.group(1) if m else ""


class Sink:
    def __init__(self, log=print):
        self.rows: List[List[str]] = []
        self.log = log
        self.stamp = dt.datetime.now().isoformat(timespec="seconds")

    def add(self, step: str, kind: str, a="", b="", c="", d="", phones: str = "abcd") -> None:
        """`phones`: which of the four cells get phone numbers masked."""
        self.rows.append([str(len(self.rows) + 1), step, kind] +
                         [mask(x, k in phones)[:CELL] for k, x in zip("abcd", (a, b, c, d))] + [self.stamp])

    def page(self, step: str, d: Dict, text_chunks: int = 4) -> None:
        self.add(step, "META", d.get("url"), d.get("title"), "text %d chars" % len(d.get("text") or ""),
                 "%d links, %d controls" % (len(d.get("links") or []), len(d.get("ctrls") or [])), phones="")
        for h in d.get("heads") or []:
            self.add(step, "HEAD", h)
        for l in d.get("links") or []:
            self.add(step, "LINK", l.get("t"), l.get("h"), l.get("o"), "" if l.get("v") else "hidden", phones="a")
        for c in d.get("ctrls") or []:
            self.add(step, "CTRL", "%s %s id=%s name=%s%s" % (c.get("tag"), c.get("type"), c.get("id"), c.get("name"),
                                                             "" if c.get("v") else " (hidden)"),
                     "%s | %s" % (c.get("val"), c.get("txt")), c.get("o"), c.get("opts") or c.get("cls"), phones="b")
        for s in d.get("scripts") or []:
            self.add(step, "SCRIPT", s.get("w"), s.get("names"), s.get("urls"), "%s chars" % s.get("len"), phones="")
        for f in d.get("funcs") or []:
            src = f.get("s") or ""
            self.add(step, "FUNC", f.get("n"), f.get("w"), src[:CELL], src[CELL:2 * CELL], phones="")
        text = d.get("text") or ""
        for i in range(text_chunks):
            chunk = text[i * CELL:(i + 1) * CELL]
            if not chunk.strip():
                break
            self.add(step, "TEXT", "part %d" % (i + 1), chunk)
        self.log("[probe] %s: %s | %d links, %d controls, %d functions kept"
                 % (step, mask(d.get("url"))[:90], len(d.get("links") or []), len(d.get("ctrls") or []),
                    len(d.get("funcs") or [])))


def _dump(app, funcs: str, func_len: int) -> Dict:
    app.page.wait_for_timeout(1500)
    return app.page.evaluate(_DUMP_JS, {"funcs": funcs, "funcLen": func_len})


def picker(app, query: str) -> List[str]:
    """What the office picker lists for `query`. Types, reads, clears -- no click."""
    if not app._focus_search_box():
        app._reload_console()
        if not app._focus_search_box():
            return ["(no office picker on the page)"]
    box = app.page.locator("#searchMC")
    box.fill("")
    box.type(query, delay=60)
    app.page.wait_for_timeout(2500)
    rows = app.page.evaluate(_PICKER_JS) or []
    box.fill("")
    try:
        app.page.keyboard.press("Escape")
    except Exception:  # noqa: BLE001
        pass
    return rows


def pick_office(hits: List[str], prefer: str) -> Optional[str]:
    """The office id to open from the picker's lines ("id / owner / company"):
    the one line matching `prefer`, else the only line listed. Two candidates =
    None -- the probe lists them and stops rather than open a stranger's office."""
    ids = []
    for r in hits:
        m = re.match(r"\s*(\d{3,6})\b", r)
        if m and (m.group(1), r) not in ids:
            ids.append((m.group(1), r))
    liked = [i for i, r in ids if prefer and re.search(prefer, r, re.I)]
    if len(set(liked)) == 1:
        return liked[0]
    return ids[0][0] if len({i for i, _ in ids}) == 1 else None


def run(find: List[str], office: Optional[str], gotos: List[str], follow: str, funcs: str,
        max_follow: int = 12, func_len: int = 3400, prefer: str = r"mur+[ua]g", log=print) -> List[List[str]]:
    from automations.second_round_report.appstream_people import _session
    sink = Sink(log)
    with _session(log) as app:
        app.open_retention_details()
        hits: List[str] = []
        for q in find:
            rows = picker(app, q)
            for r in rows or ["(nothing listed)"]:
                sink.add("picker", "OFFICE", q, r)
            hits += [r for r in rows if r not in hits]
            log("[probe] picker %r -> %s" % (q, rows[:6]))
        target = office or pick_office(hits, prefer)
        if not target:
            sink.add("picker", "STOP", "no single office to open for %s (listed: %d line(s)); name one with --probe-office"
                     % (", ".join(find), len(hits)))
            return sink.rows
        try:
            owner = app.select_office(target)
        except Exception as e:  # noqa: BLE001
            sink.add("office", "STOP", "could not open office %s" % target, "%s: %s" % (type(e).__name__, str(e)[:300]))
            log("[probe] could not open office %s: %s" % (target, str(e)[:200]))
            return sink.rows
        sink.add("office", "OPENED", target, owner)
        log("[probe] office %s = %s" % (target, owner))

        base = "https://applicantstream.com/index.cfm"
        first = None
        for g in gotos or ["p=102"]:
            g = g.strip().lstrip("?&")
            if not re.match(r"^[A-Za-z0-9_=&.%:/ -]+$", g) or "rqst" in g.lower():
                sink.add("goto " + g[:40], "SKIP", "not a plain parameter list")
                continue
            app.page.goto("%s?rqst=%s&%s" % (base, app.token, g), wait_until="domcontentloaded")
            d = _dump(app, funcs, func_len)
            sink.page("goto " + g, d, text_chunks=14)      # a full first-day list: about 1,300 characters a person
            first = first or d
        # menu pages worth a look, by their link text -- pure page links only
        want = re.compile(follow, re.I) if follow else None
        todo, seen_p = [], {page_no(g) for g in (gotos or ["p=102"])}
        for l in (first or {}).get("links") or []:
            p = page_no(l.get("h"))
            if want and p and p not in seen_p and safe_menu_link(l.get("h")) and want.search(l.get("t") or ""):
                seen_p.add(p)
                todo.append((l.get("t"), p))
        for t, p in todo[:max_follow]:
            try:
                app.page.goto("%s?rqst=%s&p=%s" % (base, app.token, p), wait_until="domcontentloaded")
                sink.page("menu %s (p=%s)" % (t, p), _dump(app, funcs, func_len), text_chunks=3)
            except Exception as e:  # noqa: BLE001
                sink.add("menu %s (p=%s)" % (t, p), "ERROR", "%s: %s" % (type(e).__name__, str(e)[:300]))
        if len(todo) > max_follow:
            sink.add("menu", "NOTE", "not opened (over the limit of %d): %s"
                     % (max_follow, ", ".join("%s p=%s" % x for x in todo[max_follow:])))
    return sink.rows


def write_tab(rows: List[List[str]], log=print, tab: str = TAB) -> None:
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.second_round_report.appstream_people import CONTROL_SHEET
    sh = open_by_key(CONTROL_SHEET)
    try:
        ws = sh.worksheet(tab)
    except Exception:  # noqa: BLE001 -- first probe: make the tab
        ws = sh.add_worksheet(title=tab, rows=max(200, len(rows) + 10), cols=len(HEADER))
    _retry(lambda: ws.clear())
    if ws.row_count < len(rows) + 5:
        ws.add_rows(len(rows) + 5 - ws.row_count)
    if ws.col_count < len(HEADER):
        ws.add_cols(len(HEADER) - ws.col_count)
    for i in range(0, len(rows) + 1, 400):       # big cells: write in slices
        block = ([HEADER] + rows)[i:i + 400]
        if block:
            _retry(lambda b=block, at=i: ws.update("A%d" % (at + 1), b, value_input_option="RAW"))
    log("[probe] wrote %d row(s) to '%s'" % (len(rows), tab))
