"""How far along is each person in OwnerVille's View Progress (Road Map)?

LOOKS ONLY. Opens the page, reads the table each campaign is drawn from, closes.
Clicks nothing, saves nothing, sends nothing. Runs on Carlos's office computer
with the OwnerVille sign-in it already uses for knocks.

Asked for through the private Office Jobs list ({"what": "roadmap", "people":
[...]}, see status.run_job). Names come from that job, never from this file:
this repo is public. Only the people asked about are answered.
"""
import re
import time
import unicodedata

BUDGET_S = 9 * 60              # the agent ends a whole tick at 20 minutes
MAX_JSON = 45000               # one sheet cell holds 50,000 characters
RED = ("danger", "bg-red", "text-red", "fa-times", "fa-xmark", "badge-error", "fa-ban")
GREEN = ("success", "green", "fa-check")
DATE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}(\s+\d{1,2}:\d{2}\s*[AP]M)?", re.I)


def words(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.findall(r"[a-z]+", s.lower().replace("'", "").replace("-", " "))


def fits(asked, theirs):
    """Same first name, and a surname word in common (middle names come and go)."""
    a, b = words(asked), words(theirs)
    return len(a) > 1 and len(b) > 1 and a[0] == b[0] and bool(set(a[1:]) & set(b[1:]))


def squeeze(cell):
    """One step as a few letters: colour (g/r/-), the words, and the date."""
    text, html = cell.get("text") or "", (cell.get("html") or "").lower()
    colour = "r" if any(m in html for m in RED) else "g" if any(m in html for m in GREEN) else "-"
    day = DATE.search(text)
    said = " ".join(DATE.sub(" ", text).split())[:40]
    if not (said or day) and colour == "-":
        return ""
    return "|".join((colour, said, day.group(0).split()[0] if day else ""))


def read_campaign(page, url, bid):
    from automations.obcl_ov_sweep import ov_json as J
    page.goto("%s&bid=%s" % (url, bid), wait_until="domcontentloaded", timeout=90000)
    html = page.content()
    heads, keys = J.headers(html), J.column_keys(html)
    if not heads or len(heads) != len(keys):
        raise RuntimeError("%d headers, %d columns" % (len(heads), len(keys)))
    from automations.b2b_dispositions.capture import capture_rqst
    recs = J.fetch_records(page, capture_rqst(page), bid)
    return heads, [(J.rep_name(r), J.cells_for(r, keys, len(heads))) for r in recs]


def answer(asked, campaigns):
    """{campaign: {'steps', 'on_it', 'people': {asked: {their name: [cells]}}}}"""
    out = {}
    for label, (heads, rows) in campaigns.items():
        # The first column is the person's own block (phone, email): never sent.
        keep = [i for i, h in enumerate(heads)
                if i and h and not re.search(r"\b(name|action|email|phone)\b", h.lower())]
        people = {}
        for who in asked:
            hits = {n: [squeeze(c[i]) for i in keep] for n, c in rows if fits(who, n)}
            if hits:
                people[who] = hits
        out[label] = {"steps": [heads[i] for i in keep], "on_it": len(rows), "people": people}
    return out


def run_job(payload, log=print):
    import json
    asked = ["%s %s" % (str(p.get("first") or "").strip(), str(p.get("last") or "").strip())
             for p in payload.get("people") or []]
    asked = [a for a in asked if len(words(a)) > 1]
    if not asked:
        return {"status": "error", "error": "nobody in the job"}
    got, trouble, end = {}, {}, time.time() + BUDGET_S
    try:
        from automations.b2b_dispositions.capture import capture_rqst
        from automations.headshots.ov_upload import VIEW_PROGRESS_P, _campaign_select
        from automations.icd_alerts.ov_session import ownerville_here
        with ownerville_here(log=log) as page:
            url = "https://v2.ownerville.com/index.cfm?p=%s&rqst=%s" % (
                VIEW_PROGRESS_P, capture_rqst(page))
            page.goto(url, wait_until="domcontentloaded", timeout=90000)
            options = _campaign_select(page).evaluate(
                "s => [...s.options].map(o => [o.value, (o.textContent || '').trim()])")
            for bid, label in options:
                if not bid or not label:
                    continue
                if time.time() > end:
                    trouble[label] = "ran out of time"
                    continue
                try:
                    got[label] = read_campaign(page, url, bid)
                except Exception as e:  # noqa: BLE001 -- one campaign never stops the rest
                    trouble[label] = "%s: %s" % (type(e).__name__, str(e)[:100])
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "error": "OwnerVille: %s: %s" % (type(e).__name__, str(e)[:160])}
    res = {"status": "done" if got else "error", "campaigns": answer(asked, got), "trouble": trouble}
    if len(json.dumps(res)) > MAX_JSON:
        return {"status": "error", "error": "answer too long for one job: ask about fewer people"}
    log("carlos road map: %d campaigns read" % len(got))
    return res
