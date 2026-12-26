"""READ-ONLY probe (Carlos 2026-12-25): is there any ApplicantStream setting
that stops the call-list status texts (No Answer / Left Message) from going
to someone who is already texting with the AI?

Visits every Settings / AI / Call List / SMS page linked from the office
console (goto only — no clicks, no saves) and records each page's form
controls (checkbox/select/radio labels) plus every line that mentions
replies, the AI conversation, status changes, pausing or skipping texts.
Output: control-sheet tab 'AS Settings Probe <office>'.

  lucy rerun as_settings_probe --office 11580 --owner "Carlos Hidalgo"
"""
from __future__ import annotations

import argparse
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from automations.recruiting_report import fetch_office as fo
from automations.recruiting_report import fill as _fill
from automations.recruiter_retention.run import _rqst
from automations.shared.tableau_patchright import appstream_direct_session

CONTROL_SHEET_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
NAV = re.compile(r"setting|setup|call list|status|sms|text|\bai\b|automation|template|preference|"
                 r"rule|workflow|trigger|notif|campaign|drip|follow|conversation|escalat|voice", re.I)
KEY = re.compile(r"repl(y|ied|ies)|respond|response|conversation|\bAI\b|status|suppress|skip|pause|"
                 r"stop sending|do not send|don't send|automatic|auto[- ]?send|trigger|interrupt|"
                 r"already|engaged|opt|left message|no answer|call list", re.I)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="as_settings_probe")
    ap.add_argument("--office", default="11580")
    ap.add_argument("--owner", default="Carlos Hidalgo")
    ap.add_argument("--max-pages", type=int, default=45)
    ap.add_argument("--full", default="", help="comma list of p= numbers to dump in full (still read-only)")
    args = ap.parse_args(argv)
    rows = []

    def emit(s):
        print(s[:220], flush=True)
        for i in range(0, max(len(s), 1), 45000):
            rows.append([s[i:i + 45000]])

    with appstream_direct_session(verbose=True) as page:
        page.wait_for_timeout(3000)
        page.wait_for_selector("#searchMC", timeout=20000)
        if not fo._switch_office(page, args.office, args.owner, confirm_denial=True):
            emit(f"FATAL: cannot reach office {args.office}")
        else:
            page.wait_for_timeout(1500)
            rqst = _rqst(page)
            emit(f"=== office {args.office} — read-only settings probe ===")
            links = page.evaluate(
                """() => [...document.querySelectorAll('a')].map(a => ({
                      t: (a.innerText||a.title||'').replace(/\\s+/g,' ').trim().slice(0,80),
                      h: a.getAttribute('href')||''}))""")
            seen, todo = set(), []
            for l in links:
                m = re.search(r"[?&]p=(\d+)", l["h"])
                if not m or m.group(1) in seen:
                    continue
                if not (NAV.search(l["t"]) or NAV.search(l["h"])):
                    continue
                if re.search(r"logout|delete|remove|activate|deactivate|send|submit|save|action=|cancel|approve", l["t"] + l["h"], re.I):
                    continue
                seen.add(m.group(1))
                todo.append((l["t"], m.group(1)))
            emit(f"--- {len(todo)} pages to read: " + ", ".join(f"p={p} {t!r}" for t, p in todo))
            for t, p in todo[:args.max_pages]:
                try:
                    page.goto(f"https://applicantstream.com/index.cfm?rqst={rqst}&p={p}",
                              wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(2200)
                    info = page.evaluate(
                        """() => {
                          const lab = el => {
                            let s = '';
                            if (el.id) { const l = document.querySelector(`label[for="${el.id}"]`); if (l) s = l.innerText; }
                            if (!s && el.closest('label')) s = el.closest('label').innerText;
                            if (!s) { const p = el.parentElement; s = p ? (p.innerText||'') : ''; }
                            return s.replace(/\\s+/g,' ').trim().slice(0,160);
                          };
                          const ctl = [...document.querySelectorAll('input[type=checkbox],input[type=radio],select')]
                            .map(el => `${el.tagName.toLowerCase()}${el.type?':'+el.type:''} name=${el.name||el.id||''} `
                                      + `${el.checked?'[on] ':''}| ${lab(el)}`
                                      + (el.tagName==='SELECT' ? ' | options: ' + [...el.options].map(o=>o.text.trim()).slice(0,12).join(' / ') : ''));
                          return {title: document.title, text: document.body ? document.body.innerText : '', ctl};
                        }""")
                except Exception as e:  # noqa: BLE001
                    emit(f"##### p={p} {t!r}: failed {e.__class__.__name__}")
                    continue
                lines = [re.sub(r"\s+", " ", x).strip() for x in (info["text"] or "").split("\n")]
                hits = [x for x in lines if 8 < len(x) < 400 and KEY.search(x)
                        and not re.search(r"\(#\d+ - ", x)]
                emit(f"##### p={p} {t!r} — title {info['title']!r} — {len(info['ctl'])} controls, {len(hits)} keyword lines")
                for c in info["ctl"][:80]:
                    emit("  CTL " + c)
                for x in list(dict.fromkeys(hits))[:60]:
                    emit("  TXT " + x)
                if p in [x.strip() for x in args.full.split(",") if x.strip()]:
                    for x in lines:
                        if x and not re.search(r"\(#\d+ - |\+1 \(\d{3}\)", x):
                            emit("  FULL " + x[:400])
    tab = f"AS Settings Probe {args.office}"
    sh = _fill._client().open_by_key(CONTROL_SHEET_ID)
    try:
        ws = sh.worksheet(tab)
    except Exception:  # noqa: BLE001
        ws = sh.add_worksheet(title=tab, rows=max(len(rows) + 10, 100), cols=1)
    ws.clear()
    if ws.row_count < len(rows) + 5:
        ws.resize(rows=len(rows) + 5, cols=1)
    ws.update(rows, "A1")
    print(f"wrote {len(rows)} rows -> '{tab}'", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
