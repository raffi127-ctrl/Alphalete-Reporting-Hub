"""Who has a background check on Carlos's Sterling? LOOKS ONLY, SENDS NOTHING.

TWO WAYS IN
  run_job()  a `bg_services` office job for Carlos's office (office_jobs.work).
             Nobody is at the Mac: hidden browser, and if somebody is already
             signed in with his User ID it stops and leaves them alone.
  by hand    status.py "Doe, Jane" "Roe, Richard"

Names come from the private job or the typed line, never from this file: this
repo is public. After signing in it only types in the search box. Page facts
learned from automations/icd_alerts/sterling_status.py, copied and kept apart.
"""
import json
import re
import sys
import time
import unicodedata

try:
    from carlos_sterling import signin as S
except ImportError:            # run by hand from its own folder
    import signin as S

DASHBOARD = "https://sterlingcheck.app/dashboard/#/dashboard/"
SEARCH = "input#quickSearchTextbox"
STAGE = "probe-carlos-bgstatus"
ROWS_JS = """() => [...document.querySelectorAll('[role=row]')].map(r => {
  const o = {};
  r.querySelectorAll('[col-id]').forEach(c => { o[c.getAttribute('col-id')] = (c.innerText || '').trim(); });
  return o;
}).filter(o => o.candidateName && (o.id || '').trim().toUpperCase() !== 'ID')"""


def words(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.findall(r"[a-z]+", s.lower().replace("'", "").replace("-", " "))


def fit(person, candidate):
    """'full' = every word of the name is there; 'part' = first name and one
    surname word; '' = somebody else."""
    last, _, first = person.partition(",")
    have, l, f = set(words(candidate)), words(last), words(first)
    if not (l and f) or f[0] not in have:
        return ""
    if set(l + f) <= have:
        return "full"
    return "part" if set(l) & have else ""


def matches(person, rows):
    out = []
    for r in rows:
        how = fit(person, r.get("candidateName", ""))
        if how:
            out.append({"fit": how, "status": r.get("status", ""),
                        "result": r.get("result", ""), "package": r.get("package", ""),
                        "created": r.get("createdDate", "")})
    return out


def look_up(page, person):
    last, _, first = [x.strip() for x in person.partition(",")]
    # A clean page each time, or the last search's rows can pass for this one's.
    page.goto(DASHBOARD, timeout=60000)
    page.reload(timeout=60000)
    for term in ("%s, %s" % (last, first), "%s %s" % (first, last)):
        box = page.locator(SEARCH).first
        box.wait_for(state="visible", timeout=60000)
        box.fill(term)
        box.press("Enter")
        page.get_by_text(re.compile("Order Search for", re.I)).first.wait_for(timeout=S.STEP_MS)
        for _ in range(12):
            page.wait_for_timeout(750)
            found = matches(person, page.evaluate(ROWS_JS) or [])
            if found:
                return found
    return []


def line(found):
    if not found:
        return "NOT on this Sterling"
    return "; ".join("%s%s (%s%s)" % (f["status"] or "?", ", " + f["result"] if f["result"] else "",
                                      f["created"], "" if f["fit"] == "full" else ", name only partly matches")
                     for f in found)


OFFICES = ("carlos", "carlos-b2batt")
BUDGET_S = 11 * 60             # the agent ends a whole tick at 20 minutes


def update_now(log=print):
    """{"what": "update"}: this Mac takes the current files now, not overnight.
    The agent's own checked updater, with only this Mac's once-a-day stamp
    cleared. The shared release number is not touched, so no other office's
    computer does anything. The next tick runs the new files."""
    try:
        from automations.icd_alerts import selfupdate
        selfupdate.STAMP.unlink(missing_ok=True)
        said = []
        took = selfupdate.run(log=lambda m: said.append(str(m)[:200]))
        for m in said:
            log(m)
        return {"status": "done" if took else "error", "updated": bool(took), "says": said[-3:],
                "error": "" if took else "nothing was replaced"}
    except Exception as e:  # noqa: BLE001 -- the Mac keeps the files it has
        return {"status": "error", "error": "update: %s" % type(e).__name__}


def run_job(payload, log=print):
    """-> {'status': 'done'|'error', 'people': {'First Last': [orders]}}.
    An empty list = searched, not on this Sterling. Never raises.
    {"what": "roadmap"} asks OwnerVille instead (roadmap.py): the relay only
    takes job kinds it knows, so both looks travel as `bg_services`."""
    if payload.get("what") == "update":
        return update_now(log)
    if payload.get("what") == "roadmap":
        from carlos_sterling import roadmap
        return roadmap.run_job(payload, log=log)
    if payload.get("what") in ("blueink", "apex"):
        from carlos_sterling import paperwork
        return paperwork.run_job(payload, log=log)
    people = [(str(p.get("first") or "").strip(), str(p.get("last") or "").strip())
              for p in payload.get("people") or []]
    people = [p for p in people if all(p)]
    creds = S.load_creds()
    if not people or not creds:
        return {"status": "error", "error": "nobody in the job" if creds
                else "no Sterling login saved on this computer"}
    out, end = {}, time.time() + BUDGET_S
    try:
        from patchright.sync_api import sync_playwright
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                str(S.PROFILE), headless=True, args=["--disable-sync"])
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                try:
                    S.sign_in(page, creds, attended=False)
                except Exception:
                    S.snap(page, "job-stopped")
                    raise
                page = ctx.pages[-1]
                for first, last in people:
                    name = "%s %s" % (first, last)
                    if time.time() > end:
                        out[name] = "not looked at: ran out of time"
                        continue
                    try:
                        out[name] = look_up(page, "%s, %s" % (last, first))
                    except Exception as e:  # noqa: BLE001 -- one never stops the rest
                        out[name] = "could not look: %s" % type(e).__name__
            finally:
                ctx.close()
    except Exception as e:  # noqa: BLE001 -- a browser error can quote what was typed
        why = str(e) if isinstance(e, S.Stop) else "unexpected %s" % type(e).__name__
        return {"status": "error", "error": "Sterling: %s" % why, "people": out}
    log("carlos sterling: looked up %d" % len(out))
    return {"status": "done", "people": out}


def main(argv=None):
    people = sys.argv[1:] if argv is None else argv
    if not people or any("," not in p for p in people):
        S.say('Give each person as "Last, First".')
        return 2
    creds = S.load_creds()
    if not creds:
        S.say("  No Sterling login is saved on this computer.")
        return 1
    from patchright.sync_api import sync_playwright
    S.say("Looking up %d people on your Sterling. Nothing gets sent. Don't click in "
          "that window (a few minutes)..." % len(people))
    out = {}
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                str(S.PROFILE), headless=False, args=["--disable-sync"])
            try:
                S.sign_in(ctx.pages[0] if ctx.pages else ctx.new_page(), creds, attended=True)
                page = ctx.pages[-1]
                for n, person in enumerate(people, 1):
                    try:
                        out[n] = look_up(page, person)
                        S.say("  %2d. %-28s %s" % (n, person, line(out[n])))
                    except Exception as e:  # noqa: BLE001 -- one person never stops the rest
                        out[n] = "could not look: %s" % type(e).__name__
                        S.say("  %2d. %-28s %s" % (n, person, out[n]))
            finally:
                ctx.close()
    except Exception as e:  # noqa: BLE001
        why = str(e) if isinstance(e, S.Stop) else "unexpected %s" % type(e).__name__
        S.say("  STOPPED: %s" % why)
        S.report("sterling status stopped after %d of %d: %s" % (len(out), len(people), why), STAGE)
        return 1
    # Small batches: a report's text is cut off when it is long.
    told = True
    items = sorted(out.items())
    for i in range(0, len(items), 3):
        told = S.report(json.dumps(dict(
            (n, v if isinstance(v, str) else [[f["fit"], f["status"], f["result"], f["created"]]
                                               for f in v[:3]])
            for n, v in items[i:i + 3])), STAGE) and told
    S.say("\nDONE. " + ("Claude has the results." if told else
                        "It couldn't report back: send Claude a screenshot of this window."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
