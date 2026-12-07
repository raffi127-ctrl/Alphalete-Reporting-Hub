"""A scripted walk through ONE ApplicantStream office for a DUMMY applicant,
logging everything each step sends (Carlos 2026-12-06).

Carlos wants the Verizon team's conducted second rounds on Nicholas's
ApplicantStream office calendar, then "scheduled to start", "without the
applicant getting all the emails and text messages". Asked whether to try it
on a dummy carrying his own cell and email first: "Yes start with dummy
applicant. Make sure you look through text and email templates to make sure
there are none set up."

This is the dummy's driver. It needs the AppStream session, so it runs on
Lucy 2, one short list of steps per run, and writes what happened to the
control sheet's "AS Calendar Walk" tab (rewritten each run):

    lucy rerun second_round_report --calendar-walk "goto p=601 ;; dump entry"

Steps, ' ;; ' between them:
    goto p=601                      open a page by its parameters
    fill CSS => value               type into one field
    select CSS => label             choose an option by its label
    check CSS  /  uncheck CSS       a checkbox or radio
    click CSS                       click the ONE visible element matching
    rows TEXT                       show every table row holding TEXT: cells + controls
    rowclick TEXT || CSS            click CSS inside the ONE row holding TEXT
    rowselect TEXT || CSS || label  choose an option inside that row
    rowcheck TEXT || CSS            tick a box / radio inside that row
    dialog accept | dismiss         how to answer the next confirm() boxes (default dismiss)
    wait 1500                       milliseconds
    dump LABEL                      the page: fields, buttons, open dialogs, text
    html CSS                        the markup of the first match
    grep REGEX                      where the page's scripts mention REGEX, with context
    expect TEXT                     stop unless the page shows TEXT

{first} {last} {phone} {email} in a step are the dummy's, read on the machine
from the control sheet's "AS Dummy" tab -- never from the repo (it is public)
and never from the queue row.

GUARDS
  * It acts in ALLOWED_OFFICES only, and re-reads "Office ID: <id>" off the
    page before every step that changes something.
  * A row step acts on the one row holding the given text (the dummy's name);
    two rows = stop.
  * confirm() boxes are dismissed unless a step said `dialog accept`, and each
    one's message is logged -- "send them a text message?" is such a box.
  * Every request a step fires (form posts and background calls, with what was
    posted) and each background answer is logged, so "did that button send
    anything" is read, not assumed. A send the SERVER does on its own shows in
    no request -- that is what the dummy's real cell and email, and the
    office's SMS / email reports, are for.
  * The first step that fails ends the walk; what was done up to it is written.
"""
from __future__ import annotations

import re
from typing import Dict, List

from automations.second_round_report.calendar_probe import CELL, Sink, mask

TAB = "AS Calendar Walk"
IDENTITY_TAB = "AS Dummy"
#: the only offices this may act in. 23536 = Nicolas Murrugarra, High Value Acquisitions, Inc.
ALLOWED_OFFICES = {"23536"}
CHANGING = {"fill", "select", "check", "uncheck", "click", "rowclick", "rowselect", "rowcheck"}
VERBS = CHANGING | {"goto", "rows", "dialog", "wait", "dump", "html", "grep", "expect"}
STEP_TIMEOUT_MS = 9000
_STATIC = re.compile(r"\.(?:js|css|png|jpe?g|gif|svg|ico|woff2?|ttf|map)(?:\?|$)|socket\.io|google|gstatic|"
                     r"cloudflare|cdn-cgi/|fontawesome|hotjar|intercom|getTodayPopStats", re.I)

_ROWS_JS = r"""(needle) => {
  const trim = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  document.querySelectorAll('tr[data-walk-row]').forEach(tr => tr.removeAttribute('data-walk-row'));
  const rows = [...document.querySelectorAll('tr')].filter(tr =>
      (tr.innerText || '').toLowerCase().includes(needle.toLowerCase()) &&
      ![...tr.querySelectorAll('tr')].some(t => (t.innerText || '').toLowerCase().includes(needle.toLowerCase())));
  return rows.slice(0, 8).map((tr, i) => {
    tr.setAttribute('data-walk-row', String(i + 1));
    const table = tr.closest('table');
    let head = '';
    if (table) {
      const h = [...table.querySelectorAll('tr')].find(r => r.querySelector('th'));
      if (h) head = [...h.children].map(c => trim(c.innerText, 22)).join(' | ');
    }
    return {
      n: i + 1, head: head.slice(0, 900),
      cells: [...tr.children].map(td => trim(td.innerText, 70)).join(' | ').slice(0, 1700),
      ctrls: [...tr.querySelectorAll('input,select,textarea,button,a,[onclick],img[title],span[title],i[title]')].map(el => {
        const tag = el.tagName.toLowerCase();
        let s = tag + (el.getAttribute('type') ? '[' + el.getAttribute('type') + ']' : '') +
                (el.id ? '#' + el.id : '') + (el.getAttribute('name') ? ' name=' + el.getAttribute('name') : '') +
                (typeof el.className === 'string' && el.className ? ' .' + trim(el.className, 50).replace(/ /g, '.') : '');
        if (tag === 'select') s += ' {' + [...el.options].slice(0, 16).map(o => trim(o.text, 26) + (o.selected ? '*' : '')).join(' / ') + '}';
        else if (el.type === 'checkbox' || el.type === 'radio') s += ' value=' + trim(el.value, 20) + (el.checked ? ' [checked]' : ' [ ]');
        else if (el.value) s += ' value=' + trim(el.value, 40);
        const t = trim(el.innerText || el.title || '', 50);
        if (t) s += ' "' + t + '"';
        const oc = trim(el.getAttribute('onclick') || el.getAttribute('onchange') || '', 160);
        if (oc) s += ' on=' + oc;
        const hr = el.getAttribute('href');
        if (hr && hr !== '#') s += ' href=' + hr.slice(0, 140);
        if (!(el.offsetWidth || el.offsetHeight)) s += ' (hidden)';
        return s;
      }),
    };
  });
}"""

_PAGE_JS = r"""() => {
  const trim = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const vis = el => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const nav = el => !!el.closest('nav, .navbar, #menu, .mega, ul.nav, .dropdown-menu, #header, .header');
  const out = {url: location.href, title: document.title, ctrls: [], links: [], dialogs: [], text: ''};
  document.querySelectorAll('input,select,textarea,button,[onclick]').forEach(el => {
    if (nav(el)) return;
    const tag = el.tagName.toLowerCase();
    let s = tag + (el.getAttribute('type') ? '[' + el.getAttribute('type') + ']' : '') + (el.id ? '#' + el.id : '') +
            (el.getAttribute('name') ? ' name=' + el.getAttribute('name') : '');
    if (tag === 'select') s += ' {' + [...el.options].slice(0, 40).map(o => trim(o.text, 26) + (o.selected ? '*' : '')).join(' / ') + '}';
    else if (el.type === 'checkbox' || el.type === 'radio') s += ' value=' + trim(el.value, 20) + (el.checked ? ' [checked]' : ' [ ]') + (el.disabled ? ' DISABLED' : '');
    else if (el.type !== 'hidden' && el.value) s += ' value=' + trim(el.value, 50);
    else if (el.type === 'hidden') s += ' value=' + (/rqst/i.test((el.id || '') + (el.getAttribute('name') || '')) ? 'T' : trim(el.value, 60));
    const t = trim(el.innerText || el.title || el.placeholder || '', 60);
    if (t && tag !== 'select') s += ' "' + t + '"';
    const oc = trim(el.getAttribute('onclick') || el.getAttribute('onchange') || '', 200);
    if (oc) s += ' on=' + oc;
    if (!vis(el)) s += ' (hidden)';
    out.ctrls.push(s);
  });
  document.querySelectorAll('a[href]').forEach(a => {
    if (nav(a) || !vis(a)) return;
    const h = a.getAttribute('href') || '';
    out.links.push(trim(a.innerText || a.title || '', 50) + ' -> ' + h.slice(0, 200) + (a.getAttribute('onclick') ? ' on=' + trim(a.getAttribute('onclick'), 160) : ''));
  });
  document.querySelectorAll('.ui-dialog, .modal, .swal2-popup, .sweet-alert, .bootbox, [role=dialog]').forEach(d => {
    if (vis(d)) out.dialogs.push(trim(d.innerText, 1700));
  });
  const body = document.body ? document.body.innerText : '';
  const at = body.indexOf('Office ID:');
  out.text = at >= 0 ? body.slice(at) : body;
  return out;
}"""

_GREP_JS = r"""async (opts) => {
  const re = new RegExp(opts.re, 'ig');
  const hits = [];
  const scan = (src, where) => {
    let m, last = -1e9;
    while ((m = re.exec(src)) !== null && hits.length < opts.max) {
      if (m.index - last < opts.ctx) continue;       // one snippet per neighbourhood
      last = m.index;
      hits.push({w: where, at: m.index, s: src.slice(Math.max(0, m.index - opts.ctx), m.index + opts.ctx * 2)});
    }
  };
  let i = 0;
  for (const s of document.querySelectorAll('script')) {
    const src = s.getAttribute('src');
    if (!src) { scan(s.textContent || '', 'inline#' + (i++)); continue; }
    if (/jquery|bootstrap|socket\.io|moment|select2|datatables|popper|fontawesome|google|gstatic|cloudflare|ext-all|switchery|colorpicker/i.test(src)) continue;
    try {
      const u = new URL(src, location.href);
      if (u.host !== location.host) continue;
      scan(await (await fetch(u.href, {credentials: 'same-origin'})).text(), u.pathname.slice(0, 100));
    } catch (e) {}
  }
  return hits;
}"""


class WalkStop(Exception):
    """A step could not be done as asked; the walk ends here."""


def parse(script: str) -> List[Dict[str, str]]:
    """'verb rest ;; verb rest' -> steps. An unknown verb is an error before
    anything runs: half a walk is worse than none."""
    steps = []
    for raw in re.split(r"\s*;;\s*", script or ""):
        raw = raw.strip()
        if not raw:
            continue
        verb, _, rest = raw.partition(" ")
        verb = verb.lower()
        if verb not in VERBS:
            raise ValueError("unknown step %r (steps: %s)" % (verb, ", ".join(sorted(VERBS))))
        steps.append({"verb": verb, "arg": rest.strip(), "raw": raw})
    return steps


def split_arg(arg: str, sep: str, n: int) -> List[str]:
    parts = [p.strip() for p in arg.split(sep)]
    if len(parts) != n or not all(parts[:n - 1]):
        raise WalkStop("step needs %d part(s) split by %r: %r" % (n, sep, arg))
    return parts


def fill_in(text: str, who: Dict[str, str]) -> str:
    """{first} {last} {phone} {email} -> the dummy's. A placeholder with no
    value stops the walk rather than typing '{phone}' into a form."""
    def sub(m):
        v = (who.get(m.group(1)) or "").strip()
        if not v:
            raise WalkStop("the '%s' tab has no %s" % (IDENTITY_TAB, m.group(1)))
        return v
    # {first} {last} {phone} {email} are the dummy's; any other {key} on the tab works the same way
    # (12/6: {phone_nico} etc., the leaders' own numbers, which their edit form requires)
    return re.sub(r"\{([a-z][a-z0-9_]*)\}", sub, text)


def read_identity() -> Dict[str, str]:
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.second_round_report.appstream_people import CONTROL_SHEET
    try:
        ws = open_by_key(CONTROL_SHEET).worksheet(IDENTITY_TAB)
    except Exception:  # noqa: BLE001 -- no tab: steps without placeholders still run
        return {}
    vals = _retry(lambda: ws.get("A1:B40"))
    return {str(r[0]).strip().lower(): str(r[1]).strip() for r in vals if len(r) >= 2}


def _office_on_page(page) -> str:
    try:
        m = re.search(r"Office ID:\s*(\d+)", page.evaluate("() => document.body ? document.body.innerText.slice(0, 4000) : ''") or "")
    except Exception:  # noqa: BLE001
        return ""
    return m.group(1) if m else ""


def _one(page, css: str, what: str):
    loc = page.locator(css)
    vis = [i for i in range(min(loc.count(), 30)) if loc.nth(i).is_visible()]
    if len(vis) != 1:
        raise WalkStop("%s: %d visible element(s) match %r, need exactly 1" % (what, len(vis), css))
    return loc.nth(vis[0])


def _describe(loc) -> str:
    try:
        return loc.evaluate(
            "el => (el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.getAttribute('name') ? ' name=' + "
            "el.getAttribute('name') : '') + ' \"' + ((el.innerText || el.value || el.title || '').replace(/\\s+/g, ' ')"
            ".trim().slice(0, 60)) + '\"' + (el.getAttribute('onclick') ? ' on=' + el.getAttribute('onclick').slice(0, 200) : ''))")
    except Exception:  # noqa: BLE001
        return "(could not describe)"


def _row(page, needle: str) -> str:
    """Mark the ONE row holding `needle`; return a selector for it."""
    rows = page.evaluate(_ROWS_JS, needle) or []
    if len(rows) != 1:
        raise WalkStop("%d row(s) hold %r, need exactly 1" % (len(rows), needle))
    return 'tr[data-walk-row="1"]'


def _settle(page, ms: int = 1800) -> None:
    try:
        page.wait_for_load_state("domcontentloaded", timeout=15000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(ms)


def _dump_page(page, sink: Sink, step: str) -> None:
    d = page.evaluate(_PAGE_JS)
    sink.add(step, "META", d.get("url"), d.get("title"), "office on page: %s" % (_office_on_page(page) or "?"), phones="")
    for t in d.get("dialogs") or []:
        sink.add(step, "OPEN DIALOG", t)
    for c in d.get("ctrls") or []:
        sink.add(step, "CTRL", c)
    for l in d.get("links") or []:
        sink.add(step, "LINK", l, phones="")
    text = d.get("text") or ""
    for i in range(4):
        chunk = text[i * CELL:(i + 1) * CELL]
        if not chunk.strip():
            break
        sink.add(step, "TEXT", "part %d" % (i + 1), chunk)


def run(script: str, office: str, log=print) -> List[List[str]]:
    from automations.second_round_report.appstream_people import _session
    sink = Sink(log)
    if office not in ALLOWED_OFFICES:
        sink.add("start", "STOP", "office %s is not one this walk may act in (%s)" % (office, ", ".join(sorted(ALLOWED_OFFICES))))
        return sink.rows
    try:
        steps = parse(script)
    except ValueError as e:
        sink.add("start", "STOP", str(e))
        return sink.rows
    who = read_identity()
    cur = {"step": "start"}
    mode = {"accept": False}

    def on_dialog(d):
        try:
            sink.add(cur["step"], "DIALOG", d.type, (d.message or "")[:CELL], "accepted" if mode["accept"] else "dismissed")
            (d.accept() if mode["accept"] else d.dismiss())
        except Exception:  # noqa: BLE001
            pass

    def on_request(req):
        try:
            if _STATIC.search(req.url) or req.resource_type in ("image", "stylesheet", "font", "media", "script"):
                return
            try:
                post = req.post_data or ""
            except Exception:  # noqa: BLE001 -- binary body
                post = "(binary)"
            sink.add(cur["step"], "REQ", "%s %s" % (req.method, req.resource_type), req.url[:700], post[:CELL], phones="c")
        except Exception:  # noqa: BLE001
            pass

    def on_response(resp):
        try:
            rq = resp.request
            if rq.resource_type not in ("xhr", "fetch") or _STATIC.search(resp.url):
                return
            try:
                body = (resp.text() or "")[:600]
            except Exception:  # noqa: BLE001
                body = "(no body)"
            sink.add(cur["step"], "ANSWER", str(resp.status), resp.url[:400], body, phones="c")
        except Exception:  # noqa: BLE001
            pass

    with _session(log) as app:
        page = app.page
        try:
            page.set_default_timeout(STEP_TIMEOUT_MS)
        except Exception:  # noqa: BLE001
            pass
        app.open_retention_details()
        try:
            owner = app.select_office(office)
        except Exception as e:  # noqa: BLE001
            sink.add("start", "STOP", "could not open office %s" % office, "%s: %s" % (type(e).__name__, str(e)[:300]))
            return sink.rows
        on_page = _office_on_page(page)
        sink.add("start", "OFFICE", office, owner, "office on page: %s" % (on_page or "?"))
        if on_page != office:
            sink.add("start", "STOP", "the page shows office %r, not %s -- nothing done" % (on_page, office))
            return sink.rows
        page.on("dialog", on_dialog)
        page.on("request", on_request)
        page.on("response", on_response)
        base = "https://applicantstream.com/index.cfm"
        for i, st in enumerate(steps, start=1):
            verb, arg = st["verb"], st["arg"]
            cur["step"] = "%d %s" % (i, st["raw"][:70])
            log("[walk] step %s" % cur["step"])
            try:
                if verb in CHANGING:
                    here = _office_on_page(page)
                    if here != office:
                        raise WalkStop("the page shows office %r, not %s" % (here, office))
                    arg = fill_in(arg, who)
                if verb == "goto":
                    g = arg.lstrip("?&")
                    if not re.match(r"^[A-Za-z0-9_=&.%:/ -]+$", g) or "rqst" in g.lower():
                        raise WalkStop("goto takes a plain parameter list, got %r" % arg)
                    page.goto("%s?rqst=%s&%s" % (base, app.token, g), wait_until="domcontentloaded")
                    _settle(page)
                    here = _office_on_page(page)
                    if here and here != office:
                        raise WalkStop("after goto the page shows office %r, not %s" % (here, office))
                elif verb == "wait":
                    page.wait_for_timeout(max(0, min(int(arg or "1000"), 20000)))
                elif verb == "dialog":
                    if arg not in ("accept", "dismiss"):
                        raise WalkStop("dialog takes accept or dismiss")
                    mode["accept"] = arg == "accept"
                    sink.add(cur["step"], "NOTE", "confirm() boxes will be %sed from here" % arg)
                elif verb == "expect":
                    if arg.lower() not in (page.evaluate("() => document.body ? document.body.innerText : ''") or "").lower():
                        raise WalkStop("the page does not show %r" % arg)
                    sink.add(cur["step"], "OK", "the page shows it")
                elif verb == "dump":
                    _dump_page(page, sink, cur["step"])
                elif verb == "html":
                    loc = page.locator(arg)
                    if loc.count() == 0:
                        raise WalkStop("nothing matches %r" % arg)
                    h = loc.first.evaluate("el => el.outerHTML") or ""
                    sink.add(cur["step"], "HTML", "%d match(es)" % loc.count(), h[:CELL], h[CELL:2 * CELL], h[2 * CELL:3 * CELL], phones="")
                elif verb == "grep":
                    hits = page.evaluate(_GREP_JS, {"re": arg, "max": 14, "ctx": 600}) or []
                    if not hits:
                        sink.add(cur["step"], "GREP", "no script mentions it")
                    for h in hits:
                        sink.add(cur["step"], "GREP", "%s @%s" % (h.get("w"), h.get("at")), (h.get("s") or "")[:CELL], phones="")
                elif verb == "rows":
                    rows = page.evaluate(_ROWS_JS, fill_in(arg, who)) or []
                    if not rows:
                        sink.add(cur["step"], "ROW", "no row holds it")
                    for r in rows:
                        sink.add(cur["step"], "ROW", "row %s cells" % r.get("n"), r.get("cells"), r.get("head"))
                        for c in r.get("ctrls") or []:
                            sink.add(cur["step"], "ROW CTRL", "row %s" % r.get("n"), c, phones="")
                elif verb == "fill":
                    css, val = split_arg(arg, "=>", 2)
                    _one(page, css, "fill").fill(val)
                    sink.add(cur["step"], "DONE", "filled %s" % css, "(%d characters)" % len(val), phones="")
                elif verb == "select":
                    css, label = split_arg(arg, "=>", 2)
                    _one(page, css, "select").select_option(label=label)
                    _settle(page, 900)
                    sink.add(cur["step"], "DONE", "selected %r in %s" % (label, css), phones="")
                elif verb in ("check", "uncheck"):
                    loc = _one(page, arg, verb)
                    sink.add(cur["step"], "TARGET", _describe(loc), phones="")
                    (loc.check() if verb == "check" else loc.uncheck())
                    _settle(page, 900)
                    sink.add(cur["step"], "DONE", "%sed %s" % (verb, arg), phones="")
                elif verb == "click":
                    loc = _one(page, arg, "click")
                    sink.add(cur["step"], "TARGET", _describe(loc), phones="")
                    loc.click(no_wait_after=True)
                    _settle(page)
                    sink.add(cur["step"], "DONE", "clicked %s" % arg, "now at: %s" % page.url[:200], phones="")
                elif verb in ("rowclick", "rowcheck"):
                    needle, css = split_arg(arg, "||", 2)
                    loc = _one(page, "%s %s" % (_row(page, needle), css), verb)
                    sink.add(cur["step"], "TARGET", _describe(loc), phones="")
                    (loc.click(no_wait_after=True) if verb == "rowclick" else loc.check())
                    _settle(page)
                    sink.add(cur["step"], "DONE", "%s %s in the row holding %r" % (verb, css, needle), phones="")
                elif verb == "rowselect":
                    needle, css, label = split_arg(arg, "||", 3)
                    loc = _one(page, "%s %s" % (_row(page, needle), css), verb)
                    sink.add(cur["step"], "TARGET", _describe(loc), phones="")
                    loc.select_option(label=label)
                    _settle(page)
                    sink.add(cur["step"], "DONE", "selected %r in %s in the row holding %r" % (label, css, needle), phones="")
            except Exception as e:  # noqa: BLE001 -- any failure ends the walk, with the page as it stands
                sink.add(cur["step"], "STOP", "%s: %s" % (type(e).__name__, str(e)[:500]))
                log("[walk] STOPPED at step %s: %s" % (cur["step"], str(e)[:200]))
                try:
                    _dump_page(page, sink, cur["step"] + " (page at the stop)")
                except Exception:  # noqa: BLE001
                    pass
                break
        else:
            log("[walk] all %d step(s) done" % len(steps))
        page.wait_for_timeout(1500)       # let late background calls land in the log
    return sink.rows


def write_tab(rows: List[List[str]], log=print) -> None:
    from automations.second_round_report import calendar_probe as CP
    CP.write_tab(rows, log=log, tab=TAB)
