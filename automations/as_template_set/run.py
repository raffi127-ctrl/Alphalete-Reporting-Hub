"""Change ONE saved ApplicantStream SMS template's wording (Carlos 2026-12-25).

Carlos approved new wording for his office's "On Hold 1" text. Sandy sets On
Hold when someone picks up but can't talk ("I'm at work, call me back"), and
the old text promised *we* would reach out "once I have my hiring manager's
availability" — which is not what was just said on the phone.

  lucy rerun as_template_set --preset onhold_callback            # look only
  lucy rerun as_template_set --preset onhold_callback --save     # change it

Without --save nothing is clicked except the template's own Edit link: it
prints the edit form's text boxes and buttons. With --save it only proceeds
when the box still holds the expected OLD wording, fills the new wording,
clicks the one Save/Update button, then reopens the template and prints what
is saved. Touches no other template, office, setting, or applicant.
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
from automations.recruiter_retention.run import _rqst
from automations.shared.tableau_patchright import appstream_direct_session

# Approved wording lives here, not on the command line, so quoting in the
# queue can never change a word of it.
PRESETS = {
    "onhold_callback": dict(
        office="11580", owner="Carlos Hidalgo",
        section="On Hold", template="On Hold 1",
        expect_old="hiring manager's availability",
        new=("No problem! I'll give you a call back later today or first thing "
             "tomorrow to get your interview set up. If it's easier, just text "
             "me a time that works."),
    ),
}

SAVE_RX = re.compile(r"^\s*(save|update)(\s+template)?(\s+changes)?\s*$", re.I)


def _edit_links(page):
    """Every Edit link on the SMS templates page with its section + name
    (same row-walk the read-only probe uses)."""
    return page.evaluate(
        """() => {
          const out = [];
          const els = [...document.querySelectorAll('a,button')];
          const heads = [...document.querySelectorAll('b,strong,h1,h2,h3,h4,td,div,span')]
            .filter(e => /:$/.test((e.innerText||'').trim()) && (e.innerText||'').length < 60);
          els.forEach((a, i) => {
            if ((a.innerText||'').trim() !== 'Edit') return;
            let name = '', n = a;
            for (let hops = 0; hops < 12 && n; hops++) {
              n = n.parentElement; if (!n) break;
              const t = (n.innerText||''); const st = t.search(/\\b(Not Activated|Activated)\\b/);
              if (st > 0) { const lines = t.slice(0, st).split(/\\n/).map(x => x.trim()).filter(Boolean);
                            name = lines.length ? lines[lines.length - 1] : ''; break; }
            }
            let best = '', bestPos = -1; const pos = a.getBoundingClientRect().top + window.scrollY;
            heads.forEach(h => { const hp = h.getBoundingClientRect().top + window.scrollY;
              if (hp <= pos && hp > bestPos) { bestPos = hp; best = (h.innerText||'').trim(); } });
            out.push({i, head: best.replace(/:$/,''), name});
          });
          return out;
        }""")


def _open_edit(page, rqst, section, template):
    page.goto(f"https://applicantstream.com/index.cfm?rqst={rqst}&p=332",
              wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2500)
    hits = [l for l in _edit_links(page)
            if l["name"].strip() == template and l["head"].startswith(section)]
    if len(hits) != 1:
        print(f"STOP: expected exactly one Edit for {section!r}/{template!r}, "
              f"found {len(hits)}", flush=True)
        return False
    page.evaluate("(i) => [...document.querySelectorAll('a,button')][i].click()",
                  hits[0]["i"])
    page.wait_for_timeout(3000)
    return True


def _find_box(page, expect):
    """(frame, textarea index, value) for the textarea holding `expect`."""
    for fr in [page.main_frame] + [f for f in page.frames if f != page.main_frame]:
        try:
            vals = fr.evaluate("() => [...document.querySelectorAll('textarea')].map(t => t.value||'')")
        except Exception:  # noqa: BLE001
            continue
        for k, v in enumerate(vals):
            if expect.lower() in v.lower():
                return fr, k, v
    return None, None, None


def _controls(fr):
    return fr.evaluate(
        """() => ({
          boxes: [...document.querySelectorAll('textarea')].map(t => ({name: t.name||t.id||'', len: (t.value||'').length,
                   start: (t.value||'').slice(0,90)})),
          buttons: [...document.querySelectorAll('button,input[type=submit],input[type=button],a.btn')]
                   .map(b => ((b.innerText||b.value||'').trim()).slice(0,40)).filter(Boolean)})""")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="as_template_set")
    ap.add_argument("--preset", required=True, choices=sorted(PRESETS))
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args(argv)
    P = PRESETS[args.preset]
    with appstream_direct_session(verbose=True) as page:
        page.wait_for_timeout(3000)
        page.wait_for_selector("#searchMC", timeout=20000)
        if not fo._switch_office(page, P["office"], P["owner"], confirm_denial=True):
            print(f"STOP: cannot reach office {P['office']}", flush=True)
            return 2
        page.wait_for_timeout(1500)
        rqst = _rqst(page)
        print(f"office {P['office']} — template {P['section']!r} / {P['template']!r}", flush=True)
        if not _open_edit(page, rqst, P["section"], P["template"]):
            return 2
        fr, k, old = _find_box(page, P["expect_old"])
        if fr is None:
            fr2, k2, cur = _find_box(page, P["new"][:40])
            if fr2 is not None:
                print("ALREADY SAVED — the box already holds the new wording:\n" + cur, flush=True)
                return 0
            print("STOP: no text box holds the expected old wording; nothing changed.", flush=True)
            print(_controls(page.main_frame), flush=True)
            return 2
        c = _controls(fr)
        print(f"current text: {old}\nboxes: {c['boxes']}\nbuttons: {c['buttons']}", flush=True)
        saves = [b for b in c["buttons"] if SAVE_RX.match(b)]
        if not args.save:
            print(f"LOOK ONLY — would fill box #{k} and click {saves!r}. Nothing changed.", flush=True)
            return 0
        if len(set(saves)) != 1:
            print(f"STOP: need exactly one Save/Update button, saw {saves!r}; nothing changed.", flush=True)
            return 2
        fr.locator("textarea").nth(k).fill(P["new"])
        fr.wait_for_timeout(500)
        label = saves[0]
        btn = fr.locator("button,input[type=submit],input[type=button],a.btn").filter(
            has_text=re.compile(rf"^\s*{re.escape(label)}\s*$", re.I))
        if btn.count() == 0:
            btn = fr.locator(f"input[value='{label}']")
        btn.first.click(no_wait_after=True)
        page.wait_for_timeout(4000)
        # verify by reopening
        if not _open_edit(page, rqst, P["section"], P["template"]):
            return 2
        fr3, k3, now = _find_box(page, P["new"][:40])
        if fr3 is None:
            print("CHECK FAILED — reopened template does not show the new wording.", flush=True)
            fr4, k4, cur = _find_box(page, P["expect_old"])
            print("still old wording" if fr4 is not None else "box text unknown", flush=True)
            return 3
        print("SAVED AND VERIFIED — template now reads:\n" + now, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
