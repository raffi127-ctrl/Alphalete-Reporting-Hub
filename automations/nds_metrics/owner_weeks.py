"""Activation Rate by Week Ending for OTHER owners' offices.

Carlos 2026-11-23: "Make me an activation rate by week ending for Khalil
Colten Jairo and Rafael and send to me only on slack".

The same board and counting as the crew's 'NDS Activation Rate by Week
Ending (Tableau)' (activation_by_week.aggregate_tableau + render), for a
WHOLE office: every rep under the owner, no crew filter.

  * An NDS owner (Khalil Mansour, Colten Wright, Jairo Ruiz ...): the NDS-SN
    ORDERLOG export nds_metrics pulls every morning (run.pull: 60-day
    window, every owner on it). Wireless lines by sp.Order Date week;
    activated = Posted or Disconnected; cancelled = Canceled, never posted.
    A line AT&T has not posted that SaraPlus shows Active (spe.Status, on the
    same export) counts as activated too -- live_lines() below.
  * An owner who is NOT on that export falls back to the D2D 'A.Order Log'
    (fiber_metrics.pull). Rafael Hidalgo's office (11280) has no NDS code
    (not one of the 67 owners on the 11/15 NDS export) but sells wireless
    phones on its AT&T codes (Carlos 2026-11-23: "Rafael sells wireless
    phones so you should be able to see phones on his order log as well"):
    his WIRELESS lines by order-date week, the same count as the NDS
    boards; fiber / video / voice lines stay out. Posted or Disconnected =
    activated.

One summary picture first (an office-total row per owner, a column per
week ending), then one board per owner with a row per rep. The last
SUMMARY_WEEKS (6) weeks, the newest week on the far LEFT (Carlos
2026-12-01). Nothing is sent without --dm or --thread-ts: --dm sends to
those Slack ids only; --thread-ts puts the summary in the NDS Metrics
thread ("today" finds today's thread in #alphalete-gp-sales; Carlos
2026-12-01: "post on the nds metrics thread as well moving forward").

    lucy rerun nds_metrics_probe --owner-weeks "Khalil Mansour;Colten Wright;Jairo Ruiz;Rafael Hidalgo"
    lucy rerun nds_metrics_probe --owner-weeks "..." --dm U046G04P5LG
    lucy rerun nds_metrics_probe --owner-weeks "..." --summary-only --thread-ts today
    ... [--thread-owners "Carlos Hidalgo;Khalil Mansour;..."]   only these on the thread's copy
    ... [--refresh]   pull both order logs again first (SCI corrected them during the day)
    ... --summary-only --bundle morning [--bundle-dry]   the Morning Reports PDF's page (Carlos 2026-12-10)
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import re
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_metrics import activation_by_week as AW
from automations.nds_metrics.run import OUT_DIR, Cols, _c, _parse_date

LOOKBACK_DAYS = 60          # both pulls' windows (run.pull / fiber_metrics.pull)
# Carlos 2026-12-01: "the activation report by WE can you make it the last 6
# weeks of activations instead. make the most recent week on the far left"
# ("moving forward"). The crew's own two boards in the NDS Metrics thread
# followed on 2026-12-06 (activation_by_week.WEEKS = 6, newest first). 6 weeks
# + the one in progress = at most 49 days, inside the 60-day pulls.
SUMMARY_WEEKS = 6
# both pictures' subtitle: what live_lines() + aggregate_tableau() count
ACTIVATED_IS = ("activated = posted by AT&T, or Active in SaraPlus when AT&T has not posted it yet; "
                "a line that disconnected after activating still counts")
# --thread-ts today: today's NDS Metrics thread opens ~7am on Lucy 2; the
# owners' tables are built on Lucy 1 from 9:00. A late thread is waited for
# this long, looked for every THREAD_POLL_S, then the post is skipped (the
# DM has already gone).
THREAD_WAIT_S = 1800
THREAD_POLL_S = 300


def _tokens(s: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", str(s or "").lower())


def owner_name(label: str) -> str:
    """'KHALIL MANSOUR\\r [alphalete management group, inc. dba hab]' ->
    'KHALIL MANSOUR' (the Owner & Office cell, business name dropped)."""
    return " ".join(str(label or "").split("[")[0].split())


def match_owner(query: str, labels: Sequence[str]) -> List[str]:
    """The owner labels whose OWNER NAME holds every token of `query`, in any
    order ('Jairo Ruiz' -> 'JAIRO RUIZ\\r [profits management, inc.]')."""
    q = _tokens(query)
    if not q:
        return []
    return sorted({lab for lab in labels
                   if all(t in _tokens(owner_name(lab)) for t in q)})


def collapse_measures(cols: Cols, data: list, log=print) -> list:
    """The NDS-SN export is long-format: every line twice, once per measure
    (Unit Count / Sales (All)). Keep one measure, as load_crew does."""
    i_mn = cols.find("measure names")
    if i_mn is None:
        return data
    measures = sorted({str(r[i_mn]).strip() for r in data if len(r) > i_mn})
    keep = next((m for m in measures if "unit count" in m.lower()),
                measures[0] if measures else "")
    out = [r for r in data if len(r) > i_mn and str(r[i_mn]).strip() == keep]
    log("[owner-weeks] long-format export: kept measure %r (%d -> %d)"
        % (keep, len(data), len(out)))
    return out


def load_export(rows: list, log=print) -> Tuple[Cols, list, int]:
    """Parsed export rows -> (Cols, line rows, owner column index). The
    header is the first row with a Rep column."""
    hdr_i = next(i for i, r in enumerate(rows)
                 if any(str(c).strip().lower() == "rep" for c in r))
    cols = Cols(rows[hdr_i])
    data = [r for r in rows[hdr_i + 1:] if any(str(c).strip() for c in r)]
    data = collapse_measures(cols, data, log=log)
    i_owner = cols.need("owner", "owner name", "owner & office", "owner")
    return cols, data, i_owner


def office_rows(cols: Cols, data: list, i_owner: int, query: str) -> Tuple[list, List[str]]:
    """-> (the owner's line rows, the owner labels matched)."""
    labels = sorted({str(r[i_owner]).strip() for r in data if len(r) > i_owner})
    hit = set(match_owner(query, labels))
    rows = [r for r in data if len(r) > i_owner and str(r[i_owner]).strip() in hit]
    return rows, sorted(hit)


# AT&T's posting in SCI's order logs stopped after the morning of 12/4/2026 --
# on the NDS log and the D2D one alike. Every office on this table had the same
# activated counts on 12/4, 12/5, 12/7, 12/9 and 12/10 (Carlos 7 of 119 for WE
# 12/6, Colten 22 of 255, Raf 3 of 154) while the 12/6 deposit was already
# paying those lines. Carlos 2026-12-09: "remake ... all the stuff that uses
# the order log". His own boards are filled by sara_fill, off his SaraPlus
# feeds; there are none for the other offices, but this rate needs no date,
# only whether the line went active, and spe.Status on the same export is
# SaraPlus's status and still moves every day. A line AT&T posts later reads
# the same either way, so nothing here has to be switched off.
SETTLED = ("posted", "disconnect", "cancel")     # AT&T has posted or closed the line
FROM_SARA = {"active": "Posted", "disconnected": "Disconnected"}   # went active, as the board counts it


def live_lines(cols: Cols, rows: list, log=print, label: str = "") -> Tuple[list, collections.Counter]:
    """-> (rows, Counter). Each WIRELESS line AT&T has neither posted nor
    closed that SaraPlus shows Active (or Disconnected: it was active first)
    reads as Posted (Disconnected) for the count. Copies; the export's own rows
    are never changed. Counter: 'active' / 'disconnected' lines moved, 'paid'
    = of them already on a deposit (cl.DD Date), and one key per week ending."""
    i_st, i_spe = cols.find("dtr status"), cols.find("spe.status")
    n: collections.Counter = collections.Counter()
    if i_st is None or i_spe is None or i_st == i_spe:
        log("[owner-weeks] %s: no DTR Status + spe.Status pair on the export -- AT&T's posting only"
            % (label or "office"))
        return rows, n
    i_prod = cols.find("product type (broken out)", "product type")
    i_od = cols.find("sp.order date (copy)", "sp.order date", "order date")
    i_dd = cols.find("cl.dd date")
    out = []
    for r in rows:
        dtr, spe = _c(cols, r, i_st).lower(), _c(cols, r, i_spe).lower()
        prod = _c(cols, r, i_prod).upper() if i_prod is not None else "WIRELESS"
        if spe in FROM_SARA and not any(w in dtr for w in SETTLED) \
                and (not prod or "WIRELESS" in prod):
            r = list(r) + [""] * (i_st + 1 - len(r))          # a copy, long enough to hold the cell
            r[i_st] = FROM_SARA[spe]
            n[spe] += 1
            if i_dd is not None and _c(cols, r, i_dd):
                n["paid"] += 1
            od = _parse_date(_c(cols, r, i_od)) if i_od is not None else None
            if od:
                n[AW.week_ending(od)] += 1
        out.append(r)
    weeks = sorted(k for k in n if isinstance(k, dt.date))
    log("[owner-weeks] %s: %d line(s) SaraPlus shows Active that AT&T has not posted, counted as activated"
        "%s%s%s"
        % (label or "office", n["active"],
           " (+%d Disconnected)" % n["disconnected"] if n["disconnected"] else "",
           "; %d of them already paid by a deposit" % n["paid"] if i_dd is not None else "",
           "; by week ending: " + ", ".join("%s=%d" % (w.strftime("%m/%d"), n[w]) for w in weeks)
           if weeks else ""))
    return out, n


def _counts(cols: Cols, rows: list, *names) -> str:
    i = cols.find(*names)
    if i is None:
        return "n/a"
    c = collections.Counter(_c(cols, r, i) or "(blank)" for r in rows)
    return ", ".join("%s=%d" % kv for kv in c.most_common(8))


class Office:
    """One owner's board inputs: the aggregate plus how it was read."""

    def __init__(self, query: str, label: str, campaign: str, weeks, data,
                 pulled_at=None):
        self.query = query
        self.label = label             # 'Khalil Mansour'
        self.campaign = campaign       # 'NDS' | 'D2D'
        self.weeks = weeks
        self.data = data
        self.pulled_at = pulled_at


def _pretty(label: str) -> str:
    return " ".join(w.capitalize() for w in owner_name(label).split())


def _label(query: str, hit: str) -> str:
    """The name as asked ('Carlos Hidalgo'), not the export's owner cell
    ('CARLOS HIDALGO TX' would read 'Carlos Hidalgo Tx'); a one-word query
    keeps the export's full name ('khalil' -> 'Khalil Mansour')."""
    words = query.split()
    if len(words) >= 2:
        return " ".join(w[:1].upper() + w[1:] for w in words)
    return _pretty(hit)


def read_offices(queries: Sequence[str], today: dt.date, log=print,
                 nds_path: Optional[Path] = None, d2d_path: Optional[Path] = None,
                 refresh: bool = False, lenient: bool = False) -> Tuple[List[Office], List[str]]:
    """-> (offices in the asked order, queries found on neither export).
    `refresh` = pull both logs again over this morning's copies first.
    `lenient` = an unreadable D2D log leaves its owners off (the PDF page goes
    without Rafael's row) instead of losing the whole table."""
    from automations.office_metrics import nds_orderlog as NO
    since = today - dt.timedelta(days=LOOKBACK_DAYS)
    if nds_path is None:
        from automations.nds_metrics import run as NM
        nds_path = NM.refresh(today, log=log) if refresh else NM.pull(today, log=log)
    ncols, ndata, n_owner = load_export(NO._read_csv(nds_path), log=log)
    n_pulled = dt.datetime.fromtimestamp(Path(nds_path).stat().st_mtime)
    log("[owner-weeks] NDS-SN export %s: %d line(s), %d owner(s)"
        % (Path(nds_path).name, len(ndata),
           len({str(r[n_owner]).strip() for r in ndata if len(r) > n_owner})))
    found: Dict[str, Office] = {}
    missing = []
    for q in queries:
        rows, hit = office_rows(ncols, ndata, n_owner, q)
        if len(hit) > 1:
            log("[owner-weeks] %r matches %d NDS owners (%s) -- add the last name"
                % (q, len(hit), " | ".join(owner_name(h) for h in hit)))
            missing.append(q)
            continue
        if not rows:
            missing.append(q)
            continue
        log("[owner-weeks] %s -> %s: %d line(s); products: %s; status: %s"
            % (q, owner_name(hit[0]), len(rows),
               _counts(ncols, rows, "product type (broken out)", "product type"),
               _counts(ncols, rows, "dtr status", "spe.status")))
        rows, _n = live_lines(ncols, rows, log=log, label=q)
        weeks, data = AW.aggregate_tableau(ncols, rows, today, weeks=SUMMARY_WEEKS,
                                           since=since)
        found[q] = Office(q, _label(q, hit[0]), "NDS", weeks, data, n_pulled)
    fallback = [q for q in missing]
    missing = []
    if fallback:
        log("[owner-weeks] not on the NDS export: %s -> trying the D2D order log"
            % ", ".join(fallback))
        from automations.commission_sheet.sources import read_crosstab
        try:
            if d2d_path is None:
                from automations.fiber_metrics import run as FM
                d2d_path = FM.refresh(today, log=log) if refresh else FM.pull(today, log=log)
            dcols, ddata, d_owner = load_export(read_crosstab(Path(d2d_path)), log=log)
        except Exception as e:  # noqa: BLE001
            if not (lenient and found):
                raise
            log("[owner-weeks] D2D order log unreadable (%s: %s) -- %s left off"
                % (type(e).__name__, str(e)[:120], ", ".join(fallback)))
            return [found[q] for q in queries if q in found], fallback
        d_pulled = dt.datetime.fromtimestamp(Path(d2d_path).stat().st_mtime)
        log("[owner-weeks] D2D export %s: %d line(s); header: %s"
            % (Path(d2d_path).name, len(ddata), " | ".join(dcols.header)[:900]))
        for q in fallback:
            rows, hit = office_rows(dcols, ddata, d_owner, q)
            if len(hit) != 1 or not rows:
                log("[owner-weeks] %r: %s on the D2D log either"
                    % (q, ("%d owners match (%s)" % (len(hit), " | ".join(owner_name(h) for h in hit)))
                       if hit else "no owner"))
                missing.append(q)
                continue
            log("[owner-weeks] %s -> %s (D2D): %d line(s); products: %s; status: %s"
                % (q, owner_name(hit[0]), len(rows),
                   _counts(dcols, rows, "product type (broken out)", "product type", "product"),
                   _counts(dcols, rows, "dtr status", "spe.status")))
            rows, _n = live_lines(dcols, rows, log=log, label=q)
            weeks, data = AW.aggregate_tableau(dcols, rows, today, weeks=SUMMARY_WEEKS,
                                               since=since)
            found[q] = Office(q, _label(q, hit[0]), "D2D", weeks, data, d_pulled)
    for q in missing:
        log("[owner-weeks] %r: NOT FOUND on either export -- left off" % q)
    return [found[q] for q in queries if q in found], missing


# ---------------------------------------------------------------- render ----

def _sub(o: Office, today: dt.date) -> str:
    what = ("wireless lines off the Tableau NDS-SN order log"
            if o.campaign == "NDS" else
            "wireless lines (phones, tablets, watches) off the Tableau D2D order log -- "
            "his own AT&T codes, no NDS code; fiber / video lines left out")
    return ("%s's whole office — %s (of the sales made each Mon–Sun week: "
            "activated/sold %s; %s; cancels count as sold; "
            "* = week in progress; last %d weeks, newest on the left; export pulled %s)"
            % (o.label, today.strftime("%B %d, %Y"), what, ACTIVATED_IS, SUMMARY_WEEKS,
               o.pulled_at.strftime("%m/%d %H:%M") if o.pulled_at else "n/a"))


def board_name(o: Office) -> str:
    """'NDS Activation Rate by Week Ending' / 'Wireless Activation Rate by
    Week Ending' (a D2D office's phones)."""
    return "%s Activation Rate by Week Ending" % ("NDS" if o.campaign == "NDS" else "Wireless")


def owner_png(o: Office, today: dt.date, out_dir: Path = OUT_DIR) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "_", o.label.lower()).strip("_")
    out = out_dir / ("owner_weeks_%s.png" % slug)
    return AW.render(newest_first(o.weeks), o.data, out, today=today,
                     title="%s — %s" % (o.label.upper(), board_name(o).upper()),
                     sub=_sub(o, today), total_label="Office Total",
                     active_reps_only=True)


def newest_first(weeks) -> List[dt.date]:
    """Week endings newest first: the column order of every owners' board
    (Carlos 2026-12-01: "make the most recent week on the far left")."""
    return sorted(weeks, reverse=True)


def summary_weeks(offices: Sequence[Office], weeks: int = SUMMARY_WEEKS) -> List[dt.date]:
    """The last `weeks` week endings any office has, NEWEST FIRST."""
    return newest_first({we for o in offices for we in o.weeks})[:weeks]


def summary_png(offices: Sequence[Office], today: dt.date, out_dir: Path = OUT_DIR,
                file_name: str = "owner_weeks_summary.png", missing: Sequence[str] = ()) -> Path:
    """One row per owner (office total), one column per week ending.
    `missing` = owners whose order log could not be read, said under the title."""
    from automations.b2b_metrics.rep_boards import render_table_png
    weeks = summary_weeks(offices)
    this_we = AW.week_ending(today)
    columns = ["WE %s%s" % (we.strftime("%-m/%-d"), "*" if we >= this_we else "")
               for we in weeks]
    col_of = dict(zip(weeks, columns))
    rows = []
    for o in offices:
        rows.append((o.label, "", False, AW.cells_for(o.data.get(AW.TOTAL, {}), weeks,
                                                      col_of, today)))
    d2d = [o.label.split()[0] for o in offices if o.campaign != "NDS"]
    sub = ("Whole offices — %s (of the sales made each Mon–Sun week: activated/sold "
           "wireless lines + rate off Tableau's NDS-SN order log%s; %s; "
           "cancels count as sold; * = week in progress; last %d weeks, "
           "newest on the left)"
           % (today.strftime("%B %d, %Y"),
              ("; %s's off the D2D order log (his own AT&T codes)" % " & ".join(d2d))
              if d2d else "", ACTIVATED_IS, len(weeks)))
    if missing:
        sub += " — not available today: %s" % ", ".join(missing)
    return render_table_png("ACTIVATION RATE BY WEEK ENDING — OWNERS", sub, columns,
                            rows, out_dir / file_name)


def log_office(o: Office, today: dt.date, log=print) -> None:
    log("[owner-weeks] == %s (%s) ==" % (o.label, o.campaign))
    if o.weeks:
        AW.log_rows(AW.rows_from(o.weeks, o.data, today), log=log)
    reps = [k for k in o.data if k != AW.TOTAL
            and any((o.data[k].get(we) or {}).get("lines") for we in o.weeks)]
    log("[owner-weeks] %s: %d rep(s) with a line in the weeks shown" % (o.label, len(reps)))


# ------------------------------------------------------------------ main ----

def todays_thread_ts(today: dt.date, *, client=None, wait_s: int = THREAD_WAIT_S,
                     poll_s: int = THREAD_POLL_S, log=print, sleep=time.sleep
                     ) -> Optional[str]:
    """Today's NDS Metrics thread: the newest top-level message in
    #alphalete-gp-sales whose text is run.thread_header(today). Read off the
    channel, not Lucy 2's thread_<date>.json: the owners' tables are built
    on Lucy 1, which never has that file (its own copy, if a test run ever
    left one, is the fallback when the channel can't be read). Waits up to
    `wait_s` for a thread that opens late; None = no thread today."""
    from automations.nds_metrics import run as R
    from automations.nds_metrics import tracker_copy as TC
    header = R.thread_header(today)
    deadline = time.time() + max(0, wait_s)
    while True:
        try:
            if client is None:
                from automations.shared import slack_metrics_post as smp
                client = smp._client()
            hits = [m for m in TC._history(client, R.CHANNEL[1], today)
                    if TC._unescape(m.get("text")).strip().startswith(header)
                    # a parent, not a reply sent back to the channel
                    and m.get("thread_ts", m.get("ts")) == m.get("ts")]
        except Exception as e:  # noqa: BLE001
            log("[owner] could not read %s for today's thread (%s: %s)"
                % (R.CHANNEL[0], type(e).__name__, str(e)[:160]))
            sp = R._state_path(today)
            try:
                return (json.loads(sp.read_text()).get("ts") or None) if sp.exists() else None
            except (OSError, ValueError):
                return None
        if hits:
            ts = max(hits, key=lambda m: float(m.get("ts") or 0))["ts"]
            log("[owner] today's NDS Metrics thread: %s" % ts)
            return ts
        if time.time() + poll_s > deadline:
            log("[owner] no '%s' thread in %s" % (header, R.CHANNEL[0]))
            return None
        log("[owner] '%s' not posted yet -- looking again in %ds" % (header, poll_s))
        sleep(poll_s)


def resolve_thread_ts(thread_ts: Optional[str], today: dt.date, log=print,
                      **kw) -> Optional[str]:
    """--thread-ts as given: a ts, or "today" = today's NDS Metrics thread."""
    if thread_ts and thread_ts.strip().lower() == "today":
        return todays_thread_ts(today, log=log, **kw)
    return thread_ts


def in_thread(client, channel: str, thread_ts: str, title: str, file_name: str) -> bool:
    """Is this table already a reply in the thread? Its caption names the
    title in bold, or -- an upload's text can come back empty -- its file
    name does (nds_metrics.run.reply_is_section's rule)."""
    from automations.nds_metrics.tracker_copy import _unescape
    resp = client.conversations_replies(channel=channel, ts=thread_ts, limit=200)
    for m in resp.get("messages", []) or []:
        if m.get("ts") == thread_ts:
            continue
        if ("*%s*" % title) in _unescape(m.get("text")):
            return True
        if any((f.get("name") or "") == file_name for f in (m.get("files") or [])):
            return True
    return False


def post_to_thread(path, comment: str, thread_ts: str, log=print,
                   channel: Optional[str] = None, *, title: Optional[str] = None,
                   force: bool = False) -> bool:
    """One picture as a reply in a thread of #alphalete-gp-sales (the NDS
    Metrics thread) from the metrics token -- the token that thread is
    posted with (nds_metrics.run.post_thread), so it reads as one poster.
    Carlos 2026-11-23: "Send the churn and activation of totals on the nDS
    metrics thread"; 2026-12-01: every day ("moving forward"). With `title`
    a table already in the thread is not posted again (a rerun of the 9:00
    job) unless `force`. -> posted?"""
    from automations.nds_metrics.run import CHANNEL
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    channel = channel or CHANNEL[1]
    if title and not force and in_thread(client, channel, thread_ts, title, Path(path).name):
        log("[owner] %s is already in thread %s -- not posted again (--force re-posts)"
            % (title, thread_ts))
        return False
    client.files_upload_v2(channel=channel, thread_ts=thread_ts,
                           initial_comment=comment,
                           file_uploads=[{"file": str(path), "filename": Path(path).name}])
    log("[owner] posted %s in thread %s" % (Path(path).name, thread_ts))
    return True


def post_to_todays_thread(path, comment: str, thread_ts: str, today: dt.date, *,
                          title: str, force: bool = False, log=print) -> bool:
    """post_to_thread after resolving --thread-ts ("today" = find it). No
    thread -> logged, nothing posted, never raises past a Slack error."""
    ts = resolve_thread_ts(thread_ts, today, log=log)
    if not ts:
        log("[owner] %s: no NDS Metrics thread to post in -- skipped" % title)
        return False
    return post_to_thread(path, comment, ts, log=log, title=title, force=force)


def names_after(args: Sequence[str], flag: str) -> List[str]:
    """The owner names after `flag`: every word up to the next flag, split on
    ';' or ',' -- so a quoted "Khalil Mansour;Colten Wright" and the queue's
    unquoted words read the same."""
    args = list(args)
    if flag not in args:
        return []
    words = []
    for a in args[args.index(flag) + 1:]:
        if a.startswith("--"):
            break
        words.append(a.strip("'\""))
    return [q.strip() for q in re.split(r"[;,]", " ".join(words)) if q.strip()]


def pick(offices: Sequence, names: Sequence[str]) -> list:
    """The offices whose label is one of `names` (case-insensitive; a
    one-word name matches the first name), in the offices' own order."""
    want = [n.strip().lower() for n in names if n and n.strip()]

    def hit(label: str) -> bool:
        lab = label.strip().lower()
        return any(lab == w or (" " not in w and lab.split()[:1] == [w]) for w in want)
    return [o for o in offices if hit(o.label)]


def _arg(args: Sequence[str], flag: str) -> Optional[str]:
    if flag not in args:
        return None
    j = list(args).index(flag)
    return args[j + 1] if j + 1 < len(args) else None


THREAD_TITLE = "Owners — Activation Rate by Week Ending"


def run(queries: Sequence[str], dm: Optional[str] = None, log=print,
        today: Optional[dt.date] = None, summary_only: bool = False,
        thread_ts: Optional[str] = None, force: bool = False,
        thread_owners: Optional[Sequence[str]] = None, refresh: bool = False,
        bundle: Optional[str] = None, bundle_dry: bool = False) -> int:
    """`summary_only` = build + send just the owners summary (Carlos
    2026-11-23, on the summary: "I like this one. Add me to it").
    `thread_ts` (a ts or "today") = the summary also goes in the NDS
    Metrics thread, after the DM so a late thread never holds the DM up.
    `thread_owners` = only those owners on the thread's copy; the DM keeps
    everyone (Carlos 2026-12-03 added Atef to the report he is sent, the
    thread's table was not part of that ask). `bundle` = the summary is a page
    of that text bundle (BUNDLE_PART below); a failure tells the bundle there
    is no page today rather than holding the PDF to its last tick."""
    today = today or dt.date.today()
    try:
        offices, missing = read_offices(queries, today, log=log, refresh=refresh, lenient=bool(bundle))
        if offices and bundle:
            for o in offices:
                log_office(o, today, log=log)
            hand_off(dict(to_payload(offices, today, missing), bundle=bundle, dry=bundle_dry), log)
            if not (dm or thread_ts):
                return 0
    except Exception as e:  # noqa: BLE001 -- the PDF must not wait on a page that never comes
        if bundle:
            no_page(bundle, today, "%s: %s" % (type(e).__name__, str(e)[:120]), log, dry=bundle_dry)
        raise
    if not offices:
        log("[owner-weeks] nobody found -- nothing built")
        if bundle:
            no_page(bundle, today, "nobody on either order log", log, dry=bundle_dry)
        return 1
    for o in ([] if bundle else offices):
        log_office(o, today, log=log)
    shots = [("summary", summary_png(offices, today))]
    for o in ([] if summary_only else offices):
        if not o.weeks:
            log("[owner-weeks] %s: no lines in the window -- no board" % o.label)
            continue
        shots.append((o.label, owner_png(o, today)))
    for name, path in shots:
        log("[owner-weeks] built %s -> %s" % (name, path))
    if dm:
        dm_shots(shots, offices, missing, dm, today, log=log)
    elif not thread_ts:
        log("[owner-weeks] no --dm: built only, nothing sent")
    if thread_ts:
        thread_path = shots[0][1]
        if thread_owners:
            some = pick(offices, thread_owners)
            if not some:
                log("[owner-weeks] --thread-owners %s matched nobody -- nothing for the thread"
                    % "; ".join(thread_owners))
                return 0
            if len(some) < len(offices):
                thread_path = summary_png(some, today, file_name="owner_weeks_thread.png")
                log("[owner-weeks] thread copy: %s -> %s"
                    % (", ".join(o.label for o in some), thread_path))
        post_to_todays_thread(thread_path, "\U0001F4C6 *%s*\nSource: Tableau" % THREAD_TITLE,
                              thread_ts, today, title=THREAD_TITLE, force=force, log=log)
    return 0


# ------------------------------------------- the Morning Reports PDF page ----
# Carlos 2026-12-10, about "the activation board that includes me, jairo,
# Khalil, Atef, and Raf": "Let's include it in the morning reports file." The
# table he is DM'd at 9:00, every owner on it. Only Lucy 1's Tableau login sees
# them all and the bundle's folders are on Lucy 2, so it travels the way the
# owners' churn page does (owner_churn.hand_off): Lucy 1 hands over the
# NUMBERS, Lucy 2 draws the page and drops it. Scheduled as owner_weeks_pdf.

BUNDLE_PART = "owner_weeks"        # text_bundles.config morning part
DELIVER_FLAG = "--owner-weeks-deliver"


def to_payload(offices: Sequence[Office], today: dt.date, missing: Sequence[str] = ()) -> dict:
    """Just what the summary shows: each office's lines sold / activated per week ending."""
    return {"day": today.isoformat(), "missing": list(missing),
            "offices": [{"label": o.label, "campaign": o.campaign,
                         "weeks": {we.isoformat(): [int(c["lines"]), int(c["activated"])]
                                   for we, c in ((we, (o.data.get(AW.TOTAL) or {}).get(we)) for we in o.weeks) if c}}
                        for o in offices]}


def from_payload(p: dict) -> Tuple[List[Office], List[str], dt.date]:
    offices = []
    for d in p.get("offices") or []:
        per = {dt.date.fromisoformat(we): {"lines": int(x[0]), "activated": int(x[1])}
               for we, x in (d.get("weeks") or {}).items()}
        offices.append(Office(d["label"], d["label"], d.get("campaign", "NDS"), sorted(per), {AW.TOTAL: per}))
    return offices, list(p.get("missing") or []), dt.date.fromisoformat(p["day"])


def hand_off(payload: dict, log=print) -> None:
    """The page's numbers to the machine that keeps the bundle (drawn right here when this is it)."""
    from automations.nds_metrics import owner_churn as OC
    if OC._this_machine() == OC.BUNDLE_HOME:
        deliver(payload, log)
        return
    from automations.day_orchestrator import mini_control as mc
    mc.enqueue("rerun", "nds_metrics_probe %s %s" % (DELIVER_FLAG, OC.encode(payload)),
               by="owner_weeks", machine=OC.BUNDLE_HOME, auto=True)
    log("[owner-weeks] handed the %s page to %s" % (payload["bundle"], OC.BUNDLE_HOME))


def no_page(bundle: str, today: dt.date, why: str, log=print, dry: bool = False) -> None:
    """Tell the bundle there is no page today, on whichever machine keeps it."""
    try:
        hand_off({"bundle": bundle, "day": today.isoformat(), "none": why, "dry": dry}, log)
    except Exception as e:  # noqa: BLE001
        log("[owner-weeks] could not say there is no page today (%s)" % e)


def deliver(payload: dict, log=print) -> int:
    """On Lucy 2: draw the page from the handed-over numbers and drop it into
    the bundle; a 'none' payload (or a failed draw) marks the page empty. A dry
    one is drawn and left on the machine (text_bundles --with can show it)."""
    from automations.text_bundles import config as BC
    from automations.text_bundles import store as BS
    bundle, dry = payload.get("bundle") or "morning", bool(payload.get("dry"))
    day = dt.date.fromisoformat(payload["day"])

    def none(why):
        if not dry:
            BS.mark_none(bundle, BUNDLE_PART, day, why)
        log("[owner-weeks] no %s page today (%s)%s" % (bundle, why, " -- DRY, not marked" if dry else ""))
    if payload.get("none") or not payload.get("offices"):
        none(payload.get("none") or "no offices in the payload")
        return 0 if payload.get("none") else 1
    offices, missing, day = from_payload(payload)
    try:
        path = summary_png(offices, day, file_name="owner_weeks_bundle.png", missing=missing)
    except Exception as e:  # noqa: BLE001
        none("%s: %s" % (type(e).__name__, str(e)[:120]))
        raise
    if dry:
        log("[owner-weeks] DRY: drew %s for the %s bundle, not dropped" % (path, bundle))
        return 0
    log("[owner-weeks] dropped into the %s bundle: %s" % (bundle, BS.drop(BC.token(bundle, BUNDLE_PART), THREAD_TITLE, [path])))
    return 0


def deliver_entry(args: Sequence[str]) -> int:
    """probe.py's --owner-weeks-deliver <payload>."""
    from automations.nds_metrics import owner_churn as OC
    args = list(args)
    return deliver(OC.decode(args[args.index(DELIVER_FLAG) + 1]), log=lambda m: print(m, flush=True))


def dm_shots(shots, offices, missing, dm: str, today: dt.date, log=print) -> None:
    """The pictures to the Slack ids in `dm` (Carlos), one DM each."""
    import os
    from automations.shared import slack_metrics_post as smp
    # Lucy 1 (the machine whose Tableau sees every owner) has no 'Lucy' bot
    # token: DM from the per-user metrics token there, like metrics_shot /
    # activations_today do (as_bot=False).
    as_bot = bool(os.environ.get("SLACK_BOT_TOKEN")) or smp.BOT_TOKEN_PATH.exists()
    if not as_bot:
        log("[owner-weeks] no Lucy bot token on this machine -- DMs go from the metrics token")
    stamp = today.strftime("%B %d, %Y")
    names = ", ".join(o.label.split()[0] for o in offices)
    for name, path in shots:
        if name == "summary":
            comment = ("\U0001F4C6 *Activation Rate by Week Ending — %s* — %s\nSource: Tableau"
                       % (names, stamp))
            if missing:
                comment += "\n(not found on Tableau: %s)" % ", ".join(missing)
        else:
            o = next(x for x in offices if x.label == name)
            comment = ("\U0001F4C6 *%s — %s*\nSource: Tableau" % (o.label, board_name(o)))
        for user in [u.strip() for u in str(dm).split(",") if u.strip()]:
            smp.dm_user_with_file(Path(path), user=user, file_name=Path(path).name,
                                  comment=comment, as_bot=as_bot)
        log("[owner-weeks] DM'd %s to %s" % (name, dm))


def entry(args: Sequence[str]) -> int:
    """probe.py's --owner-weeks "A;B;C" [--dm U...]."""
    args = list(args)
    i = args.index("--owner-weeks")
    words = []                      # every word up to the next flag, so an
    for a in args[i + 1:]:          # unquoted "Khalil Mansour;Colten ..." works too
        if a.startswith("--"):
            break
        words.append(a.strip("'\""))
    raw = " ".join(words)
    queries = [q.strip() for q in re.split(r"[;,]", raw) if q.strip()]
    if not queries:
        print("[owner-weeks] usage: --owner-weeks \"Khalil Mansour;Colten Wright\" [--dm U...]")
        return 2
    dm = None
    if "--dm" in args:
        j = args.index("--dm")
        dm = args[j + 1] if j + 1 < len(args) else None
    return run(queries, dm=dm, log=lambda m: print(m, flush=True),
               summary_only="--summary-only" in args,
               thread_ts=_arg(args, "--thread-ts"), force="--force" in args,
               thread_owners=names_after(args, "--thread-owners") or None,
               refresh="--refresh" in args, bundle=_arg(args, "--bundle"), bundle_dry="--bundle-dry" in args)
