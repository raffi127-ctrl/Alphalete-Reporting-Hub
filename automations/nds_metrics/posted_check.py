"""READ-ONLY: is Tableau posting the lines the rep order logs call "Active (not posted)"?

Carlos 2026-12-09: "are you sure tableau isn't updating? because we got our
direct deposit and we're getting paid already on a lot of [sales] that are
saying active/not posted". The pictures read ONE export a day (the morning
pull, cached as nds_orderlog_<date>.csv and reused by the 9am send). This
pulls the same view FRESH into its own file (the day's cache is never
touched) and logs, for the crew's wireless lines, both exports side by side:

  * when each was pulled and the newest event date in it;
  * the status / date columns it carries and how many crew rows fill each;
  * per Mon-Sun ORDER week: lines, Active/Posted, DTR Active Date, Posted
    Date, cl.DD Date (the deposit that paid it), and the lines the 9am
    pictures called "Active (not posted)" (how many of those the deposit
    had already paid);
  * the deposit weeks (cl.DD Date) on the lines;
  * what the fresh export says about every line the morning one left
    "Active (not posted)", in total and per rep;
  * with a NAME, that rep's recent lines one by one (last 4 of the number,
    no customer names).

Nothing is written (beyond the fresh export file), posted or sent.
  lucy rerun nds_metrics --posted-check [NAME]
"""
from __future__ import annotations

import collections
import datetime as dt
from pathlib import Path
from typing import Dict, Optional

DEAD = ("Cancelled", "Disconnected")


def facts(cols, crew) -> Dict[tuple, dict]:
    """{line key: facts} for the crew's wireless lines. `old` = what the 9am
    pictures showed (Tableau's posted date only); `new` = picture_status,
    which also counts a line the deposit paid (cl.DD Date)."""
    from automations.nds_metrics import rep_order_log as ROL
    from automations.nds_metrics.run import _c, _parse_date
    I = ROL._cols_index(cols)
    i_merged = cols.find("status (dtr, else saraplus)")
    out: Dict[tuple, dict] = {}
    for r in crew:
        g = lambda k: _c(cols, r, I[k]) if I.get(k) is not None else ""   # noqa: E731
        prod = (g("prod") or "").upper()
        if prod and "WIRELESS" not in prod:
            continue
        od = _parse_date(g("od"))
        if od is None:
            continue
        raw = ROL._status(g("dtr"), g("spe"))
        act, posted, dd = _parse_date(g("act")), _parse_date(g("posted")), _parse_date(g("dd"))
        tact = act or posted
        old = ROL.NOT_POSTED if (raw == "Active" and tact is None) else raw
        out[ROL.line_key(g("spm"), g("tn"))] = {
            "rep": g("rep"), "od": od, "raw": raw, "old": old, "new": ROL.picture_status(raw, tact, dd),
            "act": act, "posted": posted, "dd": dd, "tn4": g("tn")[-4:],
            "merged": _c(cols, r, i_merged) if i_merged is not None else "",
            "dtr": g("dtr"), "spe": g("spe")}
    return out


def _d(d) -> str:
    return d.strftime("%m/%d") if d else "-"


def summary(label: str, path: Path, cols, crew, F: Dict[tuple, dict], today: dt.date, log=print) -> None:
    from automations.nds_metrics import rep_order_log as ROL
    from automations.nds_metrics.run import _c
    when = dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%m/%d %H:%M")
    try:
        from automations.shared import tableau_freshness as tf
        newest, col = tf.newest_date(path, today=today)
    except Exception as e:  # noqa: BLE001
        newest, col = None, type(e).__name__
    log(f"[check] {label}: {path.name} pulled {when}; newest event date {newest} ({col}); "
        f"{len(F)} crew wireless line(s)")
    keys = ("date", "status", "dd", "post", "paid", "activ", "deposit", "commission")
    fills = ["%s=%d" % (h, sum(1 for r in crew if _c(cols, r, i)))
             for i, h in enumerate(cols.header) if any(k in h.lower() for k in keys)]
    log(f"[check] {label}: date/status columns (crew rows filled): " + "; ".join(fills))
    weeks: Dict[dt.date, collections.Counter] = collections.defaultdict(collections.Counter)
    for f in F.values():
        c = weeks[ROL._deposit_week(f["od"])]
        c["lines"] += 1
        c["active"] += f["raw"] in ("Active", "Posted")
        c["act"] += f["act"] is not None
        c["posted"] += f["posted"] is not None
        c["dd"] += f["dd"] is not None
        c["np"] += f["old"] == ROL.NOT_POSTED
        c["np_dd"] += f["old"] == ROL.NOT_POSTED and f["dd"] is not None
    log(f"[check] {label}: ORDER week  | lines | Active/Posted | DTR Active Date | Posted Date | cl.DD Date "
        f"| 'Active (not posted)' at 9am (of them already paid: cl.DD Date)")
    for mon in sorted(weeks)[-6:]:
        c = weeks[mon]
        log("[check] %s:   %s-%s |  %3d  |      %3d      |       %3d       |     %3d     |    %3d     |   %3d (%d)" % (
            label, _d(mon), _d(mon + dt.timedelta(days=6)), c["lines"], c["active"], c["act"], c["posted"],
            c["dd"], c["np"], c["np_dd"]))
    dds = collections.Counter(f["dd"] for f in F.values() if f["dd"])
    log(f"[check] {label}: deposit weeks on the lines (cl.DD Date): "
        + (", ".join("%s=%d" % (_d(d), n) for d, n in sorted(dds.items())[-8:]) or "none"))


def compare(morning: Dict[tuple, dict], fresh: Dict[tuple, dict], log=print) -> collections.Counter:
    """What the fresh export says about each line the 9am pictures left 'Active (not posted)'."""
    from automations.nds_metrics import rep_order_log as ROL
    np = {k: f for k, f in morning.items() if f["old"] == ROL.NOT_POSTED}
    total: collections.Counter = collections.Counter()
    per_rep: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for k, f in np.items():
        g = fresh.get(k)
        if f["dd"] is not None:
            what = "paid already at 9am (cl.DD Date %s)" % _d(f["dd"])
        elif g is None:
            what = "not in the fresh export"
        elif g["dd"] is not None:
            what = "paid now (cl.DD Date %s)" % _d(g["dd"])
        elif g["act"] or g["posted"]:
            what = "posted now"
        elif g["raw"] in DEAD:
            what = g["raw"].lower() + " now"
        else:
            what = "still not posted"
        total[what] += 1
        per_rep[f["rep"]][what] += 1
    log(f"[check] the 9am pictures' {len(np)} 'Active (not posted)' line(s), per the FRESH export: "
        + (", ".join("%s %d" % (w, n) for w, n in total.most_common()) or "none"))
    for rep, c in sorted(per_rep.items(), key=lambda kv: -sum(kv[1].values()))[:25]:
        log(f"[check]   {rep[:26]:26} {sum(c.values()):3d}: " + ", ".join("%s %d" % (w, n) for w, n in c.most_common()))
    return total


def rep_detail(name: str, morning: Dict[tuple, dict], fresh: Dict[tuple, dict], today: dt.date,
               log=print, weeks: int = 3) -> int:
    since = today - dt.timedelta(days=7 * weeks)
    rows = sorted(((k, f) for k, f in morning.items()
                   if name.lower() in f["rep"].lower() and f["od"] >= since), key=lambda kv: kv[1]["od"])
    log(f"[check] {name!r}: {len(rows)} line(s) ordered since {_d(since)} "
        f"(order | ..last4 | 9am: status (export status / DTR / act / posted / dd) | fresh: same)")
    for k, f in rows[:60]:
        g = fresh.get(k) or {}
        log("[check]   %s ..%s | 9am: %s (%s / %s / %s / %s / %s) | fresh: %s (%s / %s / %s / %s / %s)" % (
            _d(f["od"]), f["tn4"], f["old"], f["merged"] or f["spe"], f["dtr"] or "-", _d(f["act"]),
            _d(f["posted"]), _d(f["dd"]), g.get("new", "-"), g.get("merged") or g.get("spe", "-"),
            g.get("dtr") or "-", _d(g.get("act")), _d(g.get("posted")), _d(g.get("dd"))))
    return len(rows)


def run(today: dt.date, name: Optional[str] = None, log=print) -> dict:
    from automations.nds_metrics import run as R
    quiet = lambda *_a, **_k: None   # noqa: E731
    morning_path = R.OUT_DIR / f"nds_orderlog_{today.isoformat()}.csv"
    if not morning_path.exists():
        log(f"[check] no morning export for {today} -- pulling the day's one first")
        morning_path = R.pull(today, log=log)
    fresh_path = R.OUT_DIR / f"nds_orderlog_check_{today.isoformat()}_{dt.datetime.now():%H%M}.csv"
    R.pull(today, log=log, out=fresh_path)
    mc, m_crew = R.load_crew(morning_path, log=quiet)
    fc, f_crew = R.load_crew(fresh_path, log=quiet)
    morning, fresh = facts(mc, m_crew), facts(fc, f_crew)
    summary("9AM", morning_path, mc, m_crew, morning, today, log=log)
    summary("FRESH", fresh_path, fc, f_crew, fresh, today, log=log)
    total = compare(morning, fresh, log=log)
    if name:
        rep_detail(name, morning, fresh, today, log=log)
    return {"morning": len(morning), "fresh": len(fresh), "not_posted": dict(total)}
