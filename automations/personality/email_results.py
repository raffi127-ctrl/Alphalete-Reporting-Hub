"""Email each finished admin-applicant test to Raf, Megan and Aisha.

Megan 2027-01-01: "we would want the results sent as an email to
Raf/Myself/Aisha that has the applicants name/details on it."

The web page can't send mail (the Gmail app password lives on the Lucys), so
finishing a test drops `rerun personality_results_email` on Lucy 1's queue.
This mails every row on the "Admin Applicants" tab whose Emailed cell is blank
and stamps it, so a run that fails is caught up by the next one and nobody is
mailed twice.

  python -m automations.personality.email_results --dry-run
"""
from __future__ import annotations

import argparse
import datetime as _dt
from html import escape

from automations.personality import bot, front_desk as FD

# Who gets them lives on this tab of AUTOMATION MASTER, one address per row:
# the repo is public, and it lets Megan add or drop a person herself.
TO_TAB = "Admin Applicants Emails"
HEX = {"Strong": "#d9ead3", "Good": "#fff2cc", "Low": "#f4cccc"}
TYPE_BAR = {"popular": "#e0b000", "powerful": "#cc4125",
            "perfect": "#3d78c8", "peaceful": "#6aa84f"}   # Slack's colors
BAR = {"Strong": "#6aa84f", "Good": "#e0b000", "Low": "#cc4125"}


def type_lines(rec) -> tuple:
    """[("Primary", names, [descriptions]), ("Secondary", ...)] plus the
    four totals, from the picks -- same scoring as the Slack test (Megan
    2027-01-01: "a primary and a secondary, just like the Wired That Way
    version"). A tie names every tied type, as Slack does."""
    data = bot.load()
    scores = bot.score(bot.answers_of(str(rec["Answers"]).split()[-1]))
    out = []
    for title, tier in zip(("Primary", "Secondary"), bot.ranked(scores)):
        out.append((title, " + ".join("{} ({})".format(
            data["types"][t]["name"], scores[t]) for t in tier),
            [data["types"][t]["classic"] for t in tier]))
    # bars, highest first (Megan picked bars over the strengths/weaknesses
    # table 2027-01-01)
    totals = [(data["types"][t]["name"], scores[t], TYPE_BAR[t])
              for t in sorted(bot.TYPES, key=lambda k: -scores[k])]
    return out, totals


def bar_row(name, value, of, color, note="") -> str:
    return (
        '<tr><td style="padding:6px 12px 6px 0;width:170px">{n}</td>'
        '<td style="padding:6px 0"><table width="240" cellpadding="0" '
        'cellspacing="0" style="background:#eeeeee"><tr><td width="{w}" '
        'style="background:{c};height:14px;font-size:1px">&nbsp;</td><td '
        'style="font-size:1px">&nbsp;</td></tr></table></td>'
        '<td style="padding:6px 0 6px 12px"><b>{v}</b> {note}</td></tr>'
    ).format(n=escape(name), w=max(2, round(240 * value / of)), c=color,
             v=value, note=note)


def build(rec, cfg, gid=None) -> tuple:
    """(subject, html, text) for one applicant. rec = {header: cell}. Every
    cell is escaped: the applicant typed the name and contact details."""
    e = {k: escape(str(v)) for k, v in rec.items()}
    fit = str(rec["Front Desk Fit"])
    subject = "Work Style Evaluation: {} - {} / {}".format(
        " ".join(str(rec["Name"]).split()), rec["Primary"],
        rec["Secondary"] or "no secondary")
    ask = str(rec["Ask About In The Interview"]).strip()
    bars, lines = [], []
    for tr in cfg["traits"].values():
        v = int(rec[tr["name"]])
        lb = FD.label(v, FD.TRAIT_BANDS)
        bars.append(bar_row(tr["name"], v, 100, BAR[lb], lb))
        lines.append("{}: {} {}".format(tr["name"], v, lb))
    tiers, totals = type_lines(rec)
    type_bars = "".join(bar_row(n, v, 40, c) for n, v, c in totals)
    tier_html = "".join(
        '<div style="background:{bg};padding:10px 16px;margin:0 0 8px">'
        '<b>{t}: {n}</b>{d}</div>'.format(
            bg="#d9ead3" if t == "Primary" else "#cfe2f3", t=t, n=escape(n),
            d="".join('<div style="font-size:14px;margin-top:4px">{}</div>'
                      .format(escape(x)) for x in desc))
        for t, n, desc in tiers)
    link = "https://docs.google.com/spreadsheets/d/" + bot.MASTER_SHEET_ID
    if gid is not None:             # open on the Admin Applicants tab itself
        link += "/edit#gid={}".format(gid)
    html = (
        '<div style="font-family:Georgia,serif;font-size:16px;color:#1a1a1a;'
        'max-width:560px"><div style="color:#555">Work Style Evaluation</div><h2 style="margin:0 0 4px">{name}</h2>'
        '<div>{email}<br>{phone}<br>Finished {date}</div>'
        '<div style="margin-top:16px">{tiers}</div><table cellpadding="0" '
        'cellspacing="0" style="font-family:Georgia,serif;font-size:15px;'
        'margin:12px 0 24px">{type_bars}</table>'
        '<div style="background:{bg};padding:10px 16px;margin:0 0 8px">'
        '<b>Front Desk Fit: {fit}</b> &nbsp;{score}/100</div>'
        '<table cellpadding="0" cellspacing="0" style="font-family:Georgia,'
        'serif;font-size:15px">{bars}</table>'
        '<p><b>Ask about in the interview</b><br>They picked these for '
        'themselves: {ask}</p>'
        '<p style="margin-top:24px"><a href="{link}">Review all applicants'
        '</a></p></div>'
    ).format(name=e["Name"], email=e["Email"], phone=e["Phone"],
             date=e["Date"], bg=HEX.get(fit, "#eeeeee"), fit=e["Front Desk Fit"],
             score=e["Fit Score"], bars="".join(bars),
             ask=escape(ask) or "nothing stood out",
             tiers=tier_html, type_bars=type_bars, link=link)
    text = "\n".join(
        [str(rec["Name"]), str(rec["Email"]), str(rec["Phone"]), ""]
        + ["{}: {}".format(t, n) for t, n, _ in tiers]
        + ["{}: {}".format(n, v) for n, v, _ in totals]
        + ["", "Front Desk Fit: {} {}/100".format(fit, rec["Fit Score"])]
        + lines + ["Ask about in the interview: " + (ask or
                                                     "nothing stood out"),
                   "", "Review all applicants: " + link])
    return subject, html, text


def recipients(sh) -> list:
    """Column A under its header. Empty is an error, never "sent to nobody"."""
    got = [v.strip() for v in sh.worksheet(TO_TAB).col_values(1)[1:]
           if "@" in v]
    if not got:
        raise RuntimeError("no addresses on the '{}' tab".format(TO_TAB))
    return got


def run(ws, cfg, send, to, dry_run=False, stamp=True) -> int:
    """Mail every un-stamped row. Stamped right after each send, so one bad
    row can't make the good ones go out again."""
    head = FD.header(cfg)
    vals = ws.get_all_values()
    if not vals or vals[0][:len(head)] != head:
        raise RuntimeError("the '{}' tab's header changed".format(FD.SHEET_TAB))
    col, sent, failed = head.index("Emailed"), 0, []
    for i, r in enumerate(vals[1:], 2):
        r = r + [""] * (len(head) - len(r))
        if not r[0].strip() or r[col].strip():
            continue
        try:
            send(*build(dict(zip(head, r)), cfg, ws.id), to=to,
                 dry_run=dry_run, tag="personality-row{}".format(i))
        except Exception as ex:  # noqa: BLE001 — mail the rest, then fail
            failed.append("row {}: {}: {}".format(i, type(ex).__name__, ex))
            continue
        if stamp and not dry_run:
            ws.update_cell(i, col + 1,
                           _dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
        sent += 1
    print("[personality] {} result email(s) {}".format(
        sent, "previewed" if dry_run else "sent"), flush=True)
    if failed:
        raise RuntimeError("not emailed: " + "; ".join(failed))
    return sent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--to", nargs="*", help="test copy; does not stamp")
    a = ap.parse_args()
    from automations.recruiting_report.fill import open_by_key
    from automations.shared.hub_notify_email import send_html
    sh = open_by_key(bot.MASTER_SHEET_ID)
    run(sh.worksheet(FD.SHEET_TAB), FD.load_config(), send_html,
        a.to or recipients(sh), a.dry_run, stamp=not a.to)


if __name__ == "__main__":
    main()
