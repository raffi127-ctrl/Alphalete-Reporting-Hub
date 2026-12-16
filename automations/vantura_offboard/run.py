"""Roll Call terminations -> retired in OwnerVille + deactivated in AO Slack.

Carlos 2026-12-13: "Whenever someone gets terminated on our roll call i want
you to go in and remove them from slack and also go on ownerville and retire."

    python -m automations.vantura_offboard.run                    # look only
    python -m automations.vantura_offboard.run --since 2026-11-01 # look only, window
    python -m automations.vantura_offboard.run --live --limit 1   # first real one
    python -m automations.vantura_offboard.run --live             # for real
    lucy rerun vantura_offboard --dry-run --report                # look only (base_args carry --live)

WHO. roll.candidates(): a Terminated row on the Vantura Roll Call, unless the
sheet also says that person is still around (another row, the NDS/Verizon
board without a T, the Name Aliases tab).

OWNERVILLE (office 11580). The machine's own session (rhidalgo) impersonates
Carlos's office through Office Access -- the same road owner_rep_audit reads
it by -- and uses p=20's Retire button (terminated_reps.ov_retire). Retires
only on exactly ONE live match in the active/lead lists, and never when:
  * that record's name also matches someone the sheet says is here;
  * that record STARTED after the Roll Call's Date Gone (a new hire who shares
    an old rep's name);
  * the rep sits on OwnerVille's admin list;
  * their Slack account is in ANOTHER office's '*-office-recruiting-<id>'
    channel (moved office, not gone -- the terminated_reps rule).

SLACK (AO workspace). Found by the EMAIL OwnerVille has for the rep, never by
name alone (a name-only match deactivated the wrong Logan Ellis on 10/1). When
that email leads to no live account (two live records with one name, no email,
or an old one), the Slack ID on the control workbook's 'NDS Rep Slack IDs' tab
is used instead: the account that rep's own 9am order log goes to (2026-12-16,
a rep with two OwnerVille records stayed on Slack after their T). Every check
below still runs on it.
Deactivated through SCIM with the AO admin token; admins/owners are left for
a person. Done only after users.info reads the account back as deactivated.

LOOK FIRST, ACT SECOND: every check runs before any click, and a run without
--live changes nothing anywhere.

NOTICE (Carlos 12/13: "whenever you remove post in recruiting slack. tag me
nico sebastian and valeria"): a --live run that removed someone posts ONE
short header in Carlos's office recruiting channel tagging the four, with the
names in the thread. A run that removed nobody but hit something new it
couldn't do DMs Carlos instead. Nothing at all when nothing changed.

STATE: output/vantura_offboard/state.json. A person is finished when
OwnerVille is retired (or already) and Slack is deactivated (or already, or
they never had an account); finished people are not looked at again. Lucy 1
only: the AO admin token and the Office Access login both live there.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.vantura_offboard import roll as RL

OFFICE = "11580"                     # Carlos's OwnerVille office
OWNER = "Carlos Hidalgo"             # DM goes to him (resources/owner-slack-ids.md)
REPO_ROOT = Path(__file__).resolve().parents[2]
STATE_PATH = REPO_ROOT / "output" / "vantura_offboard" / "state.json"
LOG_DIR = STATE_PATH.parent
PROFILE_DIR = REPO_ROOT / "automations" / "uploaded" / ".browser_profile_vantura_offboard"
NOTE = "Terminated on the Vantura Roll Call {date}"
LIVE_ROSTERS = ("active", "lead")    # ov_retire.roster's names for p=20's live lists
_OFFICE_CH = re.compile(r"office-recruiting-(\d+)$")

OV_DONE = ("done", "already")
# Kept on purpose: others sell under their SaraPlus login (roll.TRANSFERS_TAB).
# Not "finished", so a later run retires them once the transfers stop; never
# flagged either -- it isn't a problem for a person to fix.
OV_KEPT = "kept: others still sell under their SaraPlus login"
SLACK_DONE = ("done", "already", "none")
# Carlos's own exceptions, by name, on the control workbook (private, he can
# edit it): Name | Keep in OwnerVille | Keep on Slack | Why | Added.
CONTROL_SHEET = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
KEEP_TAB = "Roll Call Cleanup Keep"
# Key | Slack ID | Name: who gets which rep's 9am NDS order log
# (nds_metrics.rep_order_log.SLACK_MAP_TAB; key ALL = gets everybody's).
REP_SLACK_TAB = "NDS Rep Slack IDs"
NO_EMAIL = "no email in OwnerVille to find their Slack"
SEVERAL = "live people named like this in OwnerVille"
# The looser OwnerVille name match (a Jr / II on the record) acts only on people
# gone since the job went live. It also finds four who left long before that and
# are still on Slack (look run 12/16): they wait for Carlos's OK.
LOOSE_SINCE = dt.date(2026, 12, 14)
KEEP_OV = "kept in OwnerVille (Carlos's call)"
KEEP_SLACK = "kept on Slack (Carlos's call)"
# Carlos 12/13: "check for names that have active selling under atef C ... if
# theres a similar name send to me and don't remove anywhere." Source: the
# NDS order log (atef_sellers); the org-wide 3am order log on Lucy 1 does NOT
# carry Atef's office (checked 12/13).
ATEF_TOKENS = ("ATEF", "CHOUDHURY")  # the export's Owner & Office cell
ATEF_DAYS = 30
# Atef's office channels besides his '*-office-recruiting-23467' (which the
# moved-office rule already catches): an account in one of these works for him.
ATEF_CHANNELS = ("domin8",)          # #domin8-nds-sales
GP_SALES = "gp-sales"               # #alphalete-gp-sales, Carlos's sales channel


@dataclass
class Outcome:
    name: str
    campaign: str
    gone: str                        # Date Gone (ISO) or ""
    ov: str = ""                     # done | already | would retire | <why not>
    slack: str = ""                  # done | already | none | would deactivate | <why not>
    ov_record: str = ""              # the OwnerVille record it matched
    slack_name: str = ""             # the Slack account it matched
    atef: str = ""                   # Atef's seller this name looks like
    gp_sales: bool = False           # the Slack account sits in #alphalete-gp-sales
    email: str = ""
    notes: List[str] = field(default_factory=list)

    @property
    def finished(self) -> bool:
        return self.ov in OV_DONE and self.slack in SLACK_DONE


# ------------------------------------------------------------- OwnerVille side

def _start_date(rec: dict) -> Optional[dt.date]:
    s = str(rec.get("start") or "").strip()
    s = s.split(" ")[0] if re.match(r"^\d{1,4}[/-]", s) else s
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%m-%d-%Y", "%b %d, %Y",
                "%B %d, %Y", "%B, %d %Y %H:%M:%S", "%B, %d %Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _real_email(e: str) -> str:
    e = (e or "").strip().lower()
    # 'noemail@gmail.com' is OwnerVille's placeholder: matching Slack on it
    # would find anybody (terminated_reps, Logan Ellis).
    return "" if (not e or e.startswith("noemail") or "@" not in e) else e


def pick_ov(name: str, gone: Optional[dt.date], reps: List[dict],
            here: List[str]) -> Tuple[str, Optional[dict], str]:
    """(status, live record to retire or None, email for Slack).

    status: 'ok' (exactly one safe live match), 'already' (only retired
    records), or a plain-English reason nothing will be done."""
    from automations.terminated_reps.ov_retire import matches
    # matches() keeps a Jr / II as a name word, so OwnerVille's 'Cole Vane II'
    # was nobody's record for the Roll Call's 'Cole Ray Vane' (12/16).
    hits = matches(name, reps)
    if not hits and gone and gone >= LOOSE_SINCE:
        hits = [r for r in reps if RL.same_person(name, r["name"])]
    live = [h for h in hits if h.get("roster") in LIVE_ROSTERS]
    admin = [h for h in hits if h.get("roster") == "admin"]
    if admin:
        return "on OwnerVille's admin list, do it by hand", None, ""
    if not live:
        emails = {_real_email(h.get("email")) for h in hits} - {""}
        email = emails.pop() if len(emails) == 1 else ""
        if hits:
            return "already", None, email
        return NOT_FOUND, None, ""
    if len(live) > 1:
        when = [f"{d:%m/%d}" for d in sorted(d for d in map(_start_date, live) if d)]
        return (f"{len(live)} {SEVERAL}"
                + (f" (started {' and '.join(when)})" if len(when) == len(live) else "")), None, ""
    rec = live[0]
    # candidates() already dropped anyone whose own name matches someone here,
    # so a hit now means the RECORD is (or could be) an active person's.
    twin = next((x for x in here if RL.same_person(rec["name"], x)), None)
    if twin:
        return f"OwnerVille's '{rec['name']}' could be {twin}, who is still around", None, ""
    start = _start_date(rec)
    if gone and start and start > gone:
        return (f"OwnerVille's '{rec['name']}' started {start:%m/%d}, after they "
                f"left -- a different person?"), None, ""
    return "ok", rec, _real_email(rec.get("email"))


# ------------------------------------------------------------------ Slack side

def account_channels(cli, uid: str) -> Tuple[List[str], str]:
    """(names of the channels this account is in, '' or why they couldn't be read)."""
    from automations.terminated_reps.auto_deactivate import _retry
    try:
        chans, cursor = [], None
        while True:
            r = _retry(lambda: cli.users_conversations(
                user=uid, limit=200, cursor=cursor,
                types="public_channel,private_channel", exclude_archived=True))
            chans += r.get("channels", [])
            cursor = (r.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
    except Exception as e:                                      # noqa: BLE001
        return [], f"couldn't read their Slack channels ({type(e).__name__})"
    return [c.get("name") or "" for c in chans], ""


def other_office(chans: List[str], own: str = OFFICE) -> str:
    """Another office's recruiting channel among `chans`, or ''."""
    for name in chans:
        m = _OFFICE_CH.search(name)
        if m and m.group(1) != own:
            return "#" + name
    return ""


def _close(a: str, b: str) -> bool:
    """Two name words that are plausibly the same: equal, a nickname/prefix
    ('robb'/'robert', 'krish'/'krishneel'), one inside the other ('juanitah'
    from 'juanitah2004'), or a 4-letter common start ('daris'/'darita')."""
    if a == b:
        return True
    if min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)):
        return True
    if (len(a) >= 4 and a in b) or (len(b) >= 4 and b in a):
        return True
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n >= 4


def resembles(names, theirs) -> bool:
    """Does the Slack account's name look like the person? The EMAIL already
    matched, so this only has to catch a shared/mistyped email pointing at a
    clearly different person ('Office Hiring Desk', 'Angeles Hernandez' for
    'Azul Rivera'). First-name-only, nicknames and usernames pass (12/13 look
    run: 'Allison', 'Robb Polanco', 'juanitah2004'). A name with no real word
    in it ('A', 'E') says nothing either way, so the email decides."""
    mine = {t for n in names for t in RL.toks(n) if len(t) >= 3}
    other = {t for n in theirs for t in RL.toks(n) if len(t) >= 3}
    if not other or not mine:
        return True
    return any(_close(a, b) for a in mine for b in other)


def similar(a: str, b: str) -> bool:
    """Stricter than resembles(): the same person by roll.same_person, or two
    different name words that are close ('Maria Gonzales' ~ 'Maria Gonzalez',
    'Jose Ramos' ~ 'Jose Luis Ramos'). One shared first name is not enough."""
    if RL.same_person(a, b):
        return True
    ta = [t for t in dict.fromkeys(RL.toks(a)) if len(t) >= 2]
    tb = [t for t in dict.fromkeys(RL.toks(b)) if len(t) >= 2]
    used, hits = set(), 0
    for x in ta:
        y = next((y for y in tb if y not in used and _close(x, y)), None)
        if y:
            used.add(y)
            hits += 1
    return hits >= 2


def atef_sellers(today: dt.date, logfn=print) -> Tuple[Dict[str, dt.date], str]:
    """({rep: last order date} for Atef's office over the last 30 days, '' or
    why it couldn't be read). Atef sells NDS (Khalil's captainship): the same
    NDS-SN ORDERLOG export the captain report pulls on Lucy 1, sliced by the
    Owner & Office cell ("ATEF CHOUDHURY [domin8 ...]"). Read-only; the
    export is cached per day under output/nds_churn/."""
    from automations.nds_churn import captain_report as CR
    from automations.nds_churn import compute as C
    try:
        path = CR.pull_long(today, logfn, days=ATEF_DAYS)
        _, _, lines = C.load_owner_lines(path, log=logfn, owner_tokens=ATEF_TOKENS)
    except Exception as e:                                      # noqa: BLE001
        return {}, f"couldn't read the NDS order log ({type(e).__name__}: {e})"[:220]
    out: Dict[str, dt.date] = {}
    for ln in lines:
        rep = str(ln.get("rep") or "").strip()
        d = ln.get("order_date") or today
        if rep:
            out[rep] = max(out.get(rep, d), d)
    if not out:
        return {}, "no lines for Atef's office in the NDS order log"
    return out, ""


def read_keep(gc) -> Dict[str, Tuple[bool, bool]]:
    """{name: (keep in OwnerVille, keep on Slack)} from the control workbook."""
    yes = {"y", "yes", "true", "x", "✔", "✓", "keep"}
    try:
        vals = gc.open_by_key(CONTROL_SHEET).worksheet(KEEP_TAB).get_all_values()
    except Exception:                                           # noqa: BLE001
        return {}
    if not vals:
        return {}
    hdr = [h.strip().lower() for h in vals[0]]
    try:
        cn, co, cs = hdr.index("name"), hdr.index("keep in ownerville"), hdr.index("keep on slack")
    except ValueError:
        return {}
    out = {}
    for r in vals[1:]:
        r = r + [""] * len(hdr)
        if r[cn].strip():
            out[r[cn].strip()] = (r[co].strip().lower() in yes, r[cs].strip().lower() in yes)
    return out


def read_slack_ids(gc) -> Dict[str, str]:
    """{rep: Slack ID} from the control workbook's 'NDS Rep Slack IDs' tab.
    A name that has two different IDs on it is left out."""
    try:
        vals = gc.open_by_key(CONTROL_SHEET).worksheet(REP_SLACK_TAB).get_all_values()
    except Exception:                                           # noqa: BLE001
        return {}
    out: Dict[str, set] = {}
    for r in vals[1:]:
        key, uid, name = (str(c).strip() for c in (list(r) + ["", "", ""])[:3])
        if key.upper() != "ALL" and re.fullmatch(r"[UW][A-Z0-9]{6,}", uid) and len(RL.toks(name)) >= 2:
            out.setdefault(name, set()).add(uid)
    return {n: next(iter(ids)) for n, ids in out.items() if len(ids) == 1}


def listed_id(name: str, slack_ids: Optional[Dict[str, str]]) -> str:
    """That person's Slack ID on the order-log list, or '' (nobody, or two people it could be)."""
    ids = {uid for n, uid in (slack_ids or {}).items() if RL.same_person(name, n)}
    return ids.pop() if len(ids) == 1 else ""


def pick_slack_id(uid: str, cli, names: Tuple[str, ...] = ()) -> Tuple[str, Optional[dict]]:
    """pick_slack for an account we already have the ID of: same answers, same checks."""
    from automations.terminated_reps.auto_deactivate import _retry
    try:
        u = (_retry(lambda: cli.users_info(user=uid)) or {}).get("user")
    except Exception as e:                                      # noqa: BLE001
        return f"couldn't read Slack ({type(e).__name__}), next run retries", None
    return _judge(u, cli, names) if u else ("none", None)


def pick_slack(email: str, cli, users: Optional[dict],
               names: Tuple[str, ...] = ()) -> Tuple[str, Optional[dict]]:
    """(status, account to deactivate). status: 'ok', 'already', 'none' (no
    account with that email), or why not. `names`: the Roll Call / OwnerVille
    spellings -- the account's own name has to look like one of them, so a
    shared or mistyped email in OwnerVille can't take out somebody else."""
    from automations.terminated_reps.auto_deactivate import _retry
    if not email:
        return NO_EMAIL, None
    if users is not None:
        same = users.get(email, [])
        live = [u for u in same if not u.get("deleted")]
        if same and not live:
            return "already", None
        if len(live) > 1:
            return f"{len(live)} Slack accounts share their email", None
        u = live[0] if live else None
    else:
        try:
            r = _retry(lambda: cli.users_lookupByEmail(email=email))
        except Exception as e:                                  # noqa: BLE001
            return f"couldn't read Slack ({type(e).__name__}), next run retries", None
        u = (r or {}).get("user") if r else None
    return _judge(u, cli, names) if u else ("none", None)


def _judge(u: dict, cli, names: Tuple[str, ...]) -> Tuple[str, Optional[dict]]:
    """The checks every account goes through before it can be turned off."""
    if u.get("deleted"):
        return "already", None
    name = (u.get("profile") or {}).get("real_name") or u.get("real_name") or u.get("name")
    if u.get("is_admin") or u.get("is_owner") or u.get("is_primary_owner"):
        return f"{name} is a Slack admin, do it by hand", None
    if u.get("is_bot"):
        return f"{name} is a bot account", None
    prof = u.get("profile") or {}
    theirs = [x for x in (name, prof.get("display_name"), u.get("real_name"), u.get("name")) if x]
    if names and not resembles(names, theirs):
        return f"the Slack account with their email is named '{name}', not them?", None
    chans, err = account_channels(cli, u["id"])
    if err:
        return err, None
    other = other_office(chans)
    if other:
        return f"also in {other}, moved office?", None
    atef_ch = next((c for c in chans if any(k in c for k in ATEF_CHANNELS)), "")
    if atef_ch:
        return f"also in #{atef_ch}, Atef's office, moved office?", None
    return "ok", {"id": u["id"], "name": name,
                  "gp_sales": any(GP_SALES in c for c in chans)}


def deactivate(cli, acct: dict) -> str:
    from automations.owner_rep_audit.slack_ops import deactivate as scim_delete
    from automations.terminated_reps.auto_deactivate import _retry
    res = scim_delete(acct["id"])
    if res == "admin":
        return f"{acct['name']} is a Slack admin, do it by hand"
    if res != "ok":
        return f"Slack deactivate failed ({res})"
    back = _retry(lambda: cli.users_info(user=acct["id"])) or {}
    return ("done" if (back.get("user") or {}).get("deleted")
            else "deactivated, but Slack still shows it active")


# ----------------------------------------------------------------- the pass

def decide(g: RL.Gone, reps: List[dict], here: List[str], cli,
           users: Optional[dict], logins: List[str] = (),
           keep: Optional[Dict[str, Tuple[bool, bool]]] = None,
           atef: Optional[Dict[str, dt.date]] = None,
           slack_ids: Optional[Dict[str, str]] = None,
           ) -> Tuple[Outcome, Optional[dict], Optional[dict]]:
    """LOOK only: (outcome with what WOULD happen, record to retire, account to
    deactivate). A moved-office Slack veto stops the OwnerVille retire too;
    a login others still sell under keeps the OwnerVille record (Slack still
    comes off)."""
    o = Outcome(g.name, g.campaign, g.gone.isoformat() if g.gone else "")
    ov_status, rec, email = pick_ov(g.name, g.gone, reps, here)
    if ((ov_status == "ok" or SEVERAL in ov_status)
            and any(RL.same_person(g.name, x) for x in logins)):
        ov_status = OV_KEPT
    o.email = email
    if rec:
        o.ov_record = rec["name"]
    if cli is None:
        s_status, acct = "no Slack admin token on this machine", None
    else:
        mine = tuple(x for x in (g.name, o.ov_record) if x)
        s_status, acct = pick_slack(email, cli, users, mine)
        uid = listed_id(g.name, slack_ids)
        # Not on "already": that account was theirs and is off, and the list can
        # hold somebody else's ID for a login another rep sells under.
        if uid and s_status in (NO_EMAIL, "none"):
            s_status, acct = pick_slack_id(uid, cli, mine)
        if acct:
            o.slack_name = acct["name"]
    moved = s_status.startswith("also in")
    if ov_status == "ok":
        o.ov = f"skipped, Slack says {s_status}" if moved else "would retire"
    else:
        o.ov = ov_status
    o.slack = "would deactivate" if s_status == "ok" else s_status
    rec = rec if ov_status == "ok" and not moved else None
    acct = acct if s_status == "ok" else None
    if acct:
        o.gp_sales = bool(acct.get("gp_sales"))
    k = next((v for n, v in (keep or {}).items() if RL.same_person(g.name, n)), None)
    if k and k[0] and rec:
        o.ov, rec = KEEP_OV, None
    if k and k[1] and acct:
        o.slack, acct = KEEP_SLACK, None
    if rec or acct:
        mine = [x for x in (g.name, o.ov_record, o.slack_name) if x]
        twin = next((s for s in (atef or {}) if any(similar(m, s) for m in mine)), None)
        if twin:
            o.atef = twin
            why = f"looks like '{twin}', who sells under Atef -- left alone"
            if rec:
                o.ov, rec = why, None
            if acct:
                o.slack, acct = why, None
    return o, rec, acct


def settled(v: str) -> bool:
    """Nothing left for a person: done, already, never had it, or kept on purpose."""
    return v in OV_DONE or v in SLACK_DONE or v.startswith("kept")


def shared_dedupe(decided: list) -> None:
    """Two people pointing at ONE OwnerVille record or ONE Slack account is a
    name/email collision, not two terminations: neither gets touched."""
    from collections import Counter
    pks = Counter(rec["pk"] for _, _, rec, _ in decided if rec)
    ids = Counter(acct["id"] for _, _, _, acct in decided if acct)
    for i, (g, o, rec, acct) in enumerate(decided):
        if rec and pks[rec["pk"]] > 1:
            o.ov = f"one OwnerVille record matched {pks[rec['pk']]} people on the Roll Call"
            rec = None
        if acct and ids[acct["id"]] > 1:
            o.slack = f"one Slack account matched {ids[acct['id']]} people on the Roll Call"
            acct = None
        decided[i] = (g, o, rec, acct)


def _confirm_impersonate(page, office: str) -> Optional[str]:
    """On Office Access (p=901): find the office's row by account number and
    switch into it. Returns the pre-switch rqst, or None when the row or the
    switch isn't there. Same calls as owner_rep_audit.roster._impersonate."""
    from automations.focus_office_att import run_all_owners as R
    R._wait_office_table_loaded(page)
    page.locator("#promotingOffices_filter input").first.fill(office)
    page.wait_for_timeout(900)
    row = None
    for tr in page.locator("table#promotingOffices tbody tr").all():
        cells = tr.locator("td").all()
        if cells and cells[0].inner_text().strip() == office:
            row = tr
            break
    if row is None:
        return None
    office_id = row.locator("td").last.locator("button, a").first.get_attribute(
        "data-officeid", timeout=4000) or ""
    rqst = R.page_rqst(page)
    if not (office_id and rqst):
        return None
    ok = page.evaluate(
        """({officeId, rqst}) => (async () => {
            const r = await fetch("components/promotions/promotions.cfc", {
              method: "POST", credentials: "same-origin",
              headers: {"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                        "X-Requested-With": "XMLHttpRequest"},
              body: new URLSearchParams({rqst, officeid: officeId,
                                         method: "confirmImpersonate"}).toString()});
            try { const j = JSON.parse(await r.text());
                  return !!(j && j.data && j.data.success); } catch (e) { return false; }
        })()""", {"officeId": office_id, "rqst": rqst})
    return rqst if ok else None


def open_office(page, logfn=print, tries: int = 3) -> str:
    """Into office 11580's p=20 roster through Office Access; returns the
    impersonated rqst. OwnerVille stalls some evenings (12/13: the Office
    Access table once, the impersonated Welcome page once), so every load gets
    45-90s and the whole switch is retried, stepping back out in between."""
    from automations.focus_office_att import run_all_owners as R
    from automations.terminated_reps import ov_retire
    last = None
    for attempt in range(1, tries + 1):
        try:
            if not R._navigate_to_office_access(page):
                raise RuntimeError("couldn't reach OwnerVille's Office Access page")
            rqst = _confirm_impersonate(page, OFFICE)
            if not rqst:
                raise RuntimeError(f"office {OFFICE} not on Office Access, or the switch was refused")
            page.goto(f"{ov_retire.V2}?p=2&rqst={rqst}", wait_until="domcontentloaded", timeout=45000)
            rqst = R.page_rqst(page) or rqst
            page.goto(f"{ov_retire.V2}?p=20&rqst={rqst}", wait_until="domcontentloaded", timeout=90000)
            page.wait_for_selector("#table-rep-user-list", timeout=90000)
            return rqst
        except Exception as e:                                  # noqa: BLE001
            last = e
            logfn(f"  OwnerVille didn't open office {OFFICE} (try {attempt}/{tries}): "
                  f"{type(e).__name__}: {str(e)[:140]}")
            try:
                R._exit_impersonation(page)
            except Exception:                                   # noqa: BLE001
                pass
            page.wait_for_timeout(5000)
    raise RuntimeError(f"couldn't open office {OFFICE} after {tries} tries ({type(last).__name__})")


def office_check(reps: List[dict], board_names: List[str]) -> Tuple[bool, str]:
    """Is the roster we're looking at really Carlos's office? Most of the reps
    on his boards this week must be live in it -- Raf's own office (the login's
    home) would show almost none of them. Retiring by name in the wrong office
    is the one mistake this job can't take back."""
    live = [r["name"] for r in reps if r.get("roster") in LIVE_ROSTERS]
    names = [n for n in board_names if len(RL.toks(n)) >= 2]
    found = sum(1 for n in names if any(RL.same_person(n, x) for x in live))
    need = max(3, int(0.4 * len(names) + 0.999))
    return found >= need, f"{found} of {len(names)} board reps live here (need {need})"


GP_SALES_CHANNEL = "C07J46MQNUX"     # #alphalete-gp-sales (private, Carlos's)


def team_ids() -> set:
    """Every Slack id in resources/owner-slack-ids.md: owners, staff, team."""
    import re as _re
    path = REPO_ROOT / "resources" / "owner-slack-ids.md"
    try:
        return set(_re.findall(r"\bU[A-Z0-9]{8,12}\b", path.read_text(encoding="utf-8")))
    except OSError:
        return set()


def report(today: dt.date, sheet: dict, reps: List[dict], here: List[str],
           outs: List[Outcome], cli, users: Optional[dict], logfn=print,
           gone_all: Optional[List[str]] = None) -> None:
    """Carlos 12/13: "how many are left on our slack that aren't active? that
    are in alphalete gp sales but not active? whos active in ownerville thats
    not on roll call?" -- read-only, printed to the log."""
    roll = RL.all_names(sheet["roll"])
    board = [n for rows in sheet["boards"].values() for n, _ in RL.board_people(rows)]
    known = roll + board + [x for pair in sheet["aliases"] for x in pair]

    def on_roll(name: str) -> bool:
        return any(RL.same_person(name, k) or similar(name, k) for k in known)

    # (c) live in OwnerVille, never on the Roll Call
    live = [r for r in reps if r.get("roster") in LIVE_ROSTERS]
    missing = [r for r in live if not on_roll(r["name"])]
    future = [r for r in missing if (_start_date(r) or dt.date.min) > today]
    past = sorted((r for r in missing if r not in future),
                  key=lambda r: _start_date(r) or dt.date.min, reverse=True)
    logfn(f"  REPORT live in OwnerVille {OFFICE} but not on the Roll Call: {len(past)} "
          f"(+ {len(future)} future start dates left out)")
    for r in past:
        sd = _start_date(r)
        logfn(f"     OV-NOT-ON-ROLL {r['name']} | start {sd:%m/%d/%Y}" if sd else
              f"     OV-NOT-ON-ROLL {r['name']} | start ?")

    # (a) terminated on the Roll Call, Slack still on
    kept = [o for o in outs if o.slack.startswith("kept") or "Atef" in o.slack]
    by_id = {}
    for lst in (users or {}).values():
        for u in lst:
            by_id[u["id"]] = u
    live_names = {}
    for u in by_id.values():
        if u.get("deleted") or u.get("is_bot"):
            continue
        nm = (u.get("profile") or {}).get("real_name") or u.get("real_name") or ""
        live_names.setdefault(" ".join(RL.toks(nm)), []).append(u)
    unmatched = [o for o in outs if o.slack.startswith("no email") or o.ov == NOT_FOUND]
    likely = [o for o in unmatched if len(live_names.get(" ".join(RL.toks(o.name)), [])) == 1]
    logfn(f"  REPORT terminated but still on Slack: {len(kept)} kept on purpose, "
          f"{len(likely)} more likely still on (same name, no OwnerVille email to confirm)")
    for o in kept:
        logfn(f"     STILL-ON kept {o.name} | {o.slack}")
    for o in likely:
        logfn(f"     STILL-ON byname {o.name}")

    # (b) #alphalete-gp-sales members who aren't active
    if cli is None:
        return
    try:
        from automations.ao_cleanup.slack_read import _paged
        members = _paged(cli.conversations_members, "members", channel=GP_SALES_CHANNEL)
    except Exception as e:                                      # noqa: BLE001
        logfn(f"  REPORT #alphalete-gp-sales: couldn't read its members ({type(e).__name__}: {e})")
        return
    team = team_ids()
    gone_names = set(gone_all or []) | {o.name for o in outs}
    rows = []
    for uid in members:
        u = by_id.get(uid) or {}
        if u.get("deleted") or u.get("is_bot"):
            continue
        nm = (u.get("profile") or {}).get("real_name") or u.get("real_name") or u.get("name") or uid
        if uid in team:
            continue                                # owners / staff / team on file
        if any(RL.same_person(nm, h) or similar(nm, h) for h in here + board):
            continue                                # active on the Roll Call / boards
        tag = ("terminated on the Roll Call" if any(similar(nm, g) or RL.same_person(nm, g) for g in gone_names)
               else "not on your Roll Call")
        rows.append((tag, nm))
    logfn(f"  REPORT #alphalete-gp-sales: {len(members)} members, {len(rows)} not active "
          f"and not on the owners/team list")
    for tag, nm in sorted(rows):
        logfn(f"     GP-NOT-ACTIVE {nm} | {tag}")


def load_state() -> Dict[str, dict]:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def save_state(st: Dict[str, dict]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")


NOT_FOUND = "not found in OwnerVille"
MAX_NAMES = 15                       # longer lists go to the log, not the DM
# Carlos's office recruiting channel (AppStream 11580), from
# resources/owner-slack-ids.md -> "Recruiting audit channels".
RECRUITING_CHANNEL = "C09L1S3MQ1E"
# Who the post tags; ids come from resources/owner-slack-ids.md at run time.
TAG_PEOPLE = ("Carlos Hidalgo", "Nico Murrugarra", "Sebastian Avellaneda", "Valeria Rodea")
CHUNK = 3500                         # one thread reply stays well under Slack's cut


def report_text(day: dt.date, done: List[Outcome], new_flags: List[Outcome]) -> str:
    lines = [f"*Roll Call cleanup* ({day.month}/{day.day})"]
    unfound = [o for o in new_flags if o.ov == NOT_FOUND]
    new_flags = [o for o in new_flags if o.ov != NOT_FOUND]
    if done:
        lines.append("Removed from Slack and retired in OwnerVille:")
        for o in done:
            bits = []
            if o.ov == "done":
                bits.append("OwnerVille retired")
            if o.slack == "done":
                bits.append("Slack off")
            when = f", left {o.gone[5:7]}/{o.gone[8:10]}" if o.gone else ""
            lines.append(f"• {o.name}{when}: {' + '.join(bits) or 'nothing left to do'}")
    if new_flags:
        lines.append("Needs you:")
        for o in new_flags[:MAX_NAMES]:
            why = []
            if o.ov not in OV_DONE:
                why.append(f"OwnerVille: {o.ov}")
            if o.slack not in SLACK_DONE:
                why.append(f"Slack: {o.slack}")
            lines.append(f"• {o.name}: {' · '.join(why)}")
        if len(new_flags) > MAX_NAMES:
            lines.append(f"• …and {len(new_flags) - MAX_NAMES} more (Lucy 1 log)")
    if unfound:
        lines.append(f"{len(unfound)} not found in OwnerVille by name (most never "
                     f"got set up): {', '.join(o.name for o in unfound[:MAX_NAMES])}"
                     f"{'…' if len(unfound) > MAX_NAMES else ''}")
    return "\n".join(lines)


def dm_carlos(text: str) -> None:
    from automations.icd_alerts.offices import slack_id_on_file
    from automations.owner_rep_audit import slack_ops as S
    uid = slack_id_on_file(OWNER)
    if not uid:
        raise RuntimeError(f"no Slack id on file for {OWNER}")
    cli = S.lucy()
    S.send(cli, S.open_dm(cli, uid), text)


def _left(o: Outcome) -> str:
    return f" (left {int(o.gone[5:7])}/{int(o.gone[8:10])})" if o.gone else ""


def _why(o: Outcome) -> str:
    why = []
    if o.ov not in OV_DONE:
        why.append(f"OwnerVille: {o.ov}")
    if o.slack not in SLACK_DONE:
        why.append(f"Slack: {o.slack}")
    return " · ".join(why)


def _chunks(lines: List[str], size: int = CHUNK) -> List[str]:
    out, cur = [], ""
    for ln in lines:
        if cur and len(cur) + len(ln) + 1 > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n{ln}" if cur else ln
    if cur:
        out.append(cur)
    return out


def post_text(day: dt.date, done: List[Outcome], flags: List[Outcome],
              tags: List[str]) -> Tuple[str, List[str]]:
    """(short header for the channel, thread replies with the names)."""
    n_ov = sum(1 for o in done if o.ov == "done")
    n_sl = sum(1 for o in done if o.slack == "done")
    real = [o for o in flags if o.ov != NOT_FOUND]
    unfound = [o for o in flags if o.ov == NOT_FOUND]
    who = "person" if len(done) == 1 else "people"
    head = (f"🧹 *Roll Call cleanup* · {day.month}/{day.day} "
            f"{' '.join(f'<@{t}>' for t in tags)}\n"
            f"Removed {len(done)} {who} marked Terminated on the Roll Call: "
            f"{n_ov} retired in OwnerVille, {n_sl} taken off Slack. Names in the thread.")
    if real:
        head += f" {len(real)} couldn't be done automatically, Carlos has those in the thread too."
    lines = ["*Removed*"]
    for o in done:
        did = " + ".join(x for x, ok in (("OwnerVille", o.ov == "done"),
                                         ("Slack", o.slack == "done")) if ok)
        for side in (o.ov, o.slack):
            if side.startswith("kept"):
                did += f" ({side})"
        lines.append(f"• {o.name}{_left(o)}: {did}")
    if real:
        lines += ["", "*Couldn't do, needs a person*"]
        lines += [f"• {o.name}{_left(o)}: {_why(o)}" for o in real]
    if unfound:
        lines += ["", f"_{len(unfound)} more not found in OwnerVille by name "
                      f"(most never got set up)._"]
    return head, _chunks(lines)


def post_recruiting(day: dt.date, done: List[Outcome], flags: List[Outcome],
                    logfn=print) -> None:
    from automations.icd_alerts.offices import slack_id_on_file
    from automations.owner_rep_audit import slack_ops as S
    tags = []
    for person in TAG_PEOPLE:
        uid = slack_id_on_file(person)
        if uid:
            tags.append(uid)
        else:
            logfn(f"  ⚠ no Slack id on file for {person} -- not tagged")
    head, replies = post_text(day, done, flags, tags)
    cli = S.lucy()
    ts = S.send(cli, RECRUITING_CHANNEL, head)
    for r in replies:
        S.send(cli, RECRUITING_CHANNEL, r, thread_ts=ts)
    logfn(f"  posted in the recruiting channel ({len(replies)} thread replies)")


def run(today: dt.date, *, live: bool, since: Optional[dt.date] = None,
        limit: int = 0, notify: bool = True, do_report: bool = False,
        logfn=print) -> List[Outcome]:
    from automations.recruiting_report import fill
    gc = fill._client()
    sheet = RL.read(gc.open_by_key(RL.SHEET_ID))
    keep = read_keep(gc)
    logfn(f"  keep list ({KEEP_TAB}): {len(keep)} name(s)"
          + (": " + "; ".join(f"{n} [OV {'keep' if a else 'go'} / Slack {'keep' if b else 'go'}]"
                              for n, (a, b) in keep.items()) if keep else ""))
    slack_ids = read_slack_ids(gc)
    logfn(f"  order-log list ({REP_SLACK_TAB}): {len(slack_ids)} rep(s) with a Slack ID")
    atef, atef_err = atef_sellers(today, logfn)
    if atef_err:
        logfn(f"  ⚠ Atef check unavailable: {atef_err}")
        if live:
            raise RuntimeError(f"can't check Atef's sellers ({atef_err}) -- "
                               "nobody removed, next run retries")
    else:
        logfn(f"  Atef: {len(atef)} reps sold in the last 30 days (org order log)")
    if sheet["missing"]:
        logfn(f"  ⚠ tabs not found: {', '.join(sheet['missing'])}")
        if live and any(t in sheet["missing"] for t in RL.BOARD_TABS):
            raise RuntimeError("a Sales Board tab is missing, so this-week "
                               "protection can't be checked -- refusing --live")
    gone, skipped, here = RL.candidates(sheet["roll"], sheet["boards"],
                                        sheet["aliases"], since=since)
    state = load_state()
    todo = [g for g in gone if not state.get(g.key, {}).get("finished")]
    logfn(f"  Roll Call: {len(gone)} terminated people"
          f"{f' gone since {since}' if since else ''}, {len(skipped)} skipped "
          f"(still around / one-word name), {len(gone) - len(todo)} already "
          f"finished, {len(todo)} to check · {'LIVE' if live else 'look only'}")
    for name, why in skipped:
        logfn(f"     skip {name}: {why}")
    if not todo and not do_report:
        return []

    from automations.ao_cleanup import slack_read
    from automations.terminated_reps import ov_retire
    from automations.terminated_reps.auto_deactivate import OV_REASON, load_users
    try:
        cli = slack_read.client()
        try:    # one users.conversations per account: wait out Slack's rate limit
            from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler
            cli.retry_handlers.append(RateLimitErrorRetryHandler(max_retry_count=5))
        except Exception:                                       # noqa: BLE001
            pass
        users = load_users(cli, logfn)
        if users is not None:
            users = {k.lower(): v for k, v in users.items()}
    except Exception as e:                                      # noqa: BLE001
        logfn(f"  ⚠ no Slack admin token: {type(e).__name__}: {e}")
        cli, users = None, None

    from automations.focus_office_att import run_all_owners as R
    from automations.shared.tableau_patchright import ownerville_session

    outs: List[Outcome] = []
    acted = 0
    with ownerville_session(verbose=True, profile_dir=PROFILE_DIR) as page:
        try:
            rqst = open_office(page, logfn)
            reps = ov_retire.roster(page, rqst)
            n_live = sum(1 for r in reps if r["roster"] in LIVE_ROSTERS)
            sample = next((r["start"] for r in reps if r["roster"] in LIVE_ROSTERS and r.get("start")), "")
            logfn(f"  OwnerVille {OFFICE}: {len(reps)} records, {n_live} live "
                  f"(start date sample {sample!r} -> {_start_date({'start': sample})})")
            board = [n for rows in sheet["boards"].values()
                     for n, has_t in RL.board_people(rows) if not has_t]
            ok, why = office_check(reps, board)
            logfn(f"  office check: {why}")
            if not ok:
                raise RuntimeError(f"this doesn't look like office {OFFICE} ({why}) -- "
                                   "nothing touched")
            decided = [(g, *decide(g, reps, here, cli, users, sheet["login_owners"],
                                   keep=keep, atef=atef, slack_ids=slack_ids))
                       for g in todo]
            shared_dedupe(decided)
            for _, o, _, _ in decided:
                if o.atef:
                    logfn(f"  ATEF LOOKALIKE: {o.name} ~ {o.atef} "
                          f"(last sale {atef[o.atef]:%m/%d}) -- left alone")
            offs = [o for _, o, _, acct in decided if acct]
            logfn(f"  #alphalete-gp-sales: {sum(1 for o in offs if o.gp_sales)} of the "
                  f"{len(offs)} Slack accounts to turn off are in it")
            for g, o, rec, acct in decided:
                if live and (rec or acct) and (not limit or acted < limit):
                    acted += 1
                    if rec:
                        st, _ = ov_retire.retire_one(   # by the record's own spelling
                            page, rqst, rec["name"], reps, apply=True,
                            note=NOTE.format(date=(g.gone or today).strftime("%m/%d/%Y")))
                        o.ov = "done" if st == "RETIRED" else OV_REASON.get(st, st)
                    if acct:
                        o.slack = deactivate(cli, acct)
                    o.notes.append(f"acted {today.isoformat()}")
                outs.append(o)
        finally:
            R._exit_impersonation(page)

    if do_report:
        try:
            report(today, sheet, reps, here, outs, cli, users, logfn,
                   gone_all=[g.name for g in gone])
        except Exception as e:                                  # noqa: BLE001
            logfn(f"  ⚠ report failed: {type(e).__name__}: {e}")
    for o in outs:
        extra = []
        if o.ov_record and o.ov_record != o.name:
            extra.append(f"OV record: {o.ov_record}")
        if o.slack_name and o.slack_name != o.name:
            extra.append(f"Slack: {o.slack_name}")
        tail = f"  [{'; '.join(extra)}]" if extra else ""
        logfn(f"     {o.name:34} left={o.gone or '?':10} OV={o.ov:28} Slack={o.slack}{tail}")
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    (LOG_DIR / f"run_{today.isoformat()}{'' if live else '_look'}.json").write_text(
        json.dumps([asdict(o) for o in outs], indent=1, ensure_ascii=False), encoding="utf-8")
    if not live:
        return outs

    done, new_flags = [], []
    today_s = today.isoformat()
    for g, o in zip(todo, outs):
        prev = state.get(g.key, {})
        quiet = settled(o.ov) and settled(o.slack)
        flag = "" if quiet else f"OV={o.ov} | Slack={o.slack}"
        acted = (any(n.startswith("acted") for n in o.notes)
                 and (o.ov == "done" or o.slack == "done"))
        if acted:
            done.append(o)
        if flag and flag != prev.get("flag") and "would " not in flag:
            new_flags.append(o)
        state[g.key] = {"name": o.name, "gone": o.gone, "ov": o.ov, "slack": o.slack,
                        "flag": flag, "finished": o.finished, "updated": today_s,
                        "acted": today_s if acted else prev.get("acted", ""),
                        "posted": False if acted else prev.get("posted", True)}
    # Removals made earlier today by a run that didn't post (a --quiet test)
    # ride along in this post, so the channel gets ONE list for the day.
    keys_now = {g.key for g, o in zip(todo, outs) if o in done}
    earlier = [Outcome(v.get("name", k), "", v.get("gone", ""), ov=v.get("ov", ""),
                       slack=v.get("slack", ""))
               for k, v in state.items()
               if k not in keys_now and v.get("acted") == today_s
               and v.get("posted") is False]
    to_post = earlier + done
    save_state(state)
    if notify and to_post:
        try:
            post_recruiting(today, to_post, new_flags, logfn)
            for v in state.values():
                if v.get("acted") == today_s:
                    v["posted"] = True
            save_state(state)
        except Exception as e:                                  # noqa: BLE001
            logfn(f"  ⚠ recruiting channel post failed: {type(e).__name__}: {e}")
            try:
                dm_carlos(report_text(today, to_post, new_flags)
                          + f"\n_(couldn't post in the recruiting channel: {type(e).__name__})_")
            except Exception as e2:                             # noqa: BLE001
                logfn(f"  ⚠ DM to {OWNER} failed too: {type(e2).__name__}: {e2}")
    elif notify and new_flags:
        try:
            dm_carlos(report_text(today, [], new_flags))
        except Exception as e:                                  # noqa: BLE001
            logfn(f"  ⚠ DM to {OWNER} failed: {type(e).__name__}: {e}")
    return outs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true",
                    help="really retire + deactivate (default: look only)")
    ap.add_argument("--dry-run", "--look", action="store_true", dest="look",
                    help="look only, even with --live: the scheduler's base_args "
                         "carry --live, and `lucy rerun` appends flags AFTER them")
    ap.add_argument("--since", help="only Date Gone on/after YYYY-MM-DD")
    ap.add_argument("--limit", type=int, default=0,
                    help="with --live: act on at most this many people")
    ap.add_argument("--quiet", action="store_true",
                    help="with --live: no channel post, no DM")
    ap.add_argument("--report", action="store_true",
                    help="also print: live in OwnerVille but not on the Roll Call, "
                         "terminated but still on Slack, #alphalete-gp-sales not active")
    a = ap.parse_args(argv)
    if a.look and a.live:
        print("--dry-run beats --live: looking only, nothing will change")
        a.live = False
    since = dt.date.fromisoformat(a.since) if a.since else None
    outs = run(dt.date.today(), live=a.live, since=since, limit=a.limit,
               notify=not a.quiet, do_report=a.report)
    counts: Dict[str, int] = {}
    for o in outs:
        for side, v in (("OV", o.ov), ("Slack", o.slack)):
            k = f"{side} {v if v in OV_DONE + SLACK_DONE + ('would retire', 'would deactivate') else 'needs a person'}"
            counts[k] = counts.get(k, 0) + 1
    print("summary:", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "nothing to do")
    return 0


if __name__ == "__main__":
    sys.exit(main())
