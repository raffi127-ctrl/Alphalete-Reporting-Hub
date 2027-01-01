"""The /personality test, scored for a front desk / admin hire.

Megan 2027-01-01: "I need that test outside of slack to send to admin
applicants so that we can see their results. We're looking for specific traits
for front desk / administrative person."

Same 40 rows as Jiraiya's (questions.json). On top of the four types, each
picked word can raise or lower five front-desk traits -- the word lists are in
front_desk.json, so what we look for is edited there, not here. The applicant
page is apply_app.py; results land on the "Admin Applicants" tab.

The score is a conversation starter for the interview, not a pass/fail: nobody
has checked it against how hires actually turned out, so no label here says
hire or don't.
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
from pathlib import Path

from automations.personality import bot

CONFIG = Path(__file__).resolve().parent / "front_desk.json"
SHEET_TAB = "Admin Applicants"
EMAIL_JOB = "personality_results_email"   # schedule_config id
LOCAL = bot.RESULTS.parent / "admin_applicants.jsonl"
# (Strong from, Good from), on 0-100. Random tapping averages in the mid 40s
# with a tight spread overall (the tests pin this), so 60 overall is already
# well clear of luck. One trait tops out lower in practice -- a pick for one
# trait is a pick not made for another -- so its bar sits lower.
FIT_BANDS, TRAIT_BANDS = (70, 60), (65, 50)
GREEN = bot.GREEN
YELLOW = {"red": 1.0, "green": 0.949, "blue": 0.8}
RED = {"red": 0.957, "green": 0.8, "blue": 0.8}


def load_config(path=CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load():
    """(questions with the applicant swaps applied, config), checked: a
    misspelled word in front_desk.json would otherwise just never score."""
    data, cfg = copy.deepcopy(bot.load()), load_config()
    known = {r[t] for r in data["rows"] for t in bot.TYPES}
    used = [w for tr in cfg["traits"].values()
            for w in tr["plus"] + tr["minus"]] + list(cfg["swap"])
    bad = sorted({w for w in used if w not in known})
    if bad:
        raise ValueError("front_desk.json has words that aren't in "
                         "questions.json: {}".format(", ".join(bad)))
    return data, cfg


def shown(row, t, cfg):
    """(word, meaning) as the applicant sees it. Scoring always uses the
    original word, so a swap can't break the trait lists."""
    s = cfg["swap"].get(row[t])
    if s:
        return s["word"], s["means"]
    return row[t], (row.get("means") or {}).get(t, "")


def _points(word, trait) -> int:
    return (word in trait["plus"]) - (word in trait["minus"])


def _spans(data, trait):
    """(lowest, highest) total this trait can reach across all rows."""
    per = [[_points(r[t], trait) for t in bot.TYPES] for r in data["rows"]]
    return sum(map(min, per)), sum(map(max, per))


def traits(data, cfg, answers) -> dict:
    """{trait key: 0-100}; 0 = every warning word, 100 = every good one."""
    out = {}
    for k, tr in cfg["traits"].items():
        lo, hi = _spans(data, tr)
        raw = sum(_points(data["rows"][i - 1][t], tr)
                  for i, t in answers.items())
        out[k] = round(100 * (raw - lo) / (hi - lo))
    return out


def fit(data, cfg, answers) -> int:
    """0-100 overall, every trait counting the same. One pick per row means
    nobody can max all five at once, so 100 is the best ANYONE could score,
    not an average no human can reach."""
    spans = {k: _spans(data, tr) for k, tr in cfg["traits"].items()}

    def val(word):
        return sum(_points(word, tr) / (spans[k][1] - spans[k][0])
                   for k, tr in cfg["traits"].items())
    rows = [[val(r[t]) for t in bot.TYPES] for r in data["rows"]]
    lo, hi = sum(map(min, rows)), sum(map(max, rows))
    got = sum(rows[i - 1][bot.TYPES.index(t)] for i, t in answers.items())
    return round(100 * (got - lo) / (hi - lo))


def label(score, bands=FIT_BANDS) -> str:
    return "Strong" if score >= bands[0] else \
        "Good" if score >= bands[1] else "Low"


def _now():
    """Central time: the web page's host clock is UTC."""
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo("America/Chicago"))
    except Exception:  # noqa: BLE001 — Windows without tzdata
        return _dt.datetime.now()


def ask_about(data, cfg, answers) -> list:
    """The warning words they picked for themselves -- interview questions."""
    out = []
    for i, t in sorted(answers.items()):
        row = data["rows"][i - 1]
        if any(_points(row[t], tr) < 0 for tr in cfg["traits"].values()):
            out.append(shown(row, t, cfg)[0])
    return out


def header(cfg) -> list:
    """Wired That Way results first (Megan 2027-01-01: "following as closely
    to the wired that way version as we can"), the front desk extra after."""
    return (["Date", "Name", "Email", "Phone", "Primary", "Secondary"]
            + [t.capitalize() for t in bot.TYPES]
            + ["Front Desk Fit", "Fit Score"]
            + [tr["name"] for tr in cfg["traits"].values()]
            + ["Ask About In The Interview", "Answers", "Emailed"])


def sheet_row(data, cfg, name, email, phone, picks, when=None) -> list:
    answers = bot.answers_of(picks)
    tiers = bot.ranked(bot.score(answers))

    def names(i):
        return " + ".join(data["types"][t]["name"] for t in tiers[i]) \
            if len(tiers) > i else ""
    f = fit(data, cfg, answers)
    when = when or _now()
    scores = bot.score(answers)
    return ([when.strftime("%Y-%m-%d %H:%M"), name, email, phone,
             names(0), names(1)] + [scores[t] for t in bot.TYPES]
            + [label(f), f] + list(traits(data, cfg, answers).values())
            + [", ".join(ask_about(data, cfg, answers)),
               "picks " + picks, ""])


def format_requests(sheet_id, cfg) -> list:
    """House look (Georgia 12, centered) + fit and trait cells colored by
    band, as rules so every new row colors itself."""
    from gspread.utils import rowcol_to_a1
    head = header(cfg)

    def let(i):
        return rowcol_to_a1(1, i + 1)[:-1]
    first = head.index("Popular")
    score, ask = head.index("Fit Score"), \
        head.index("Ask About In The Interview")

    def rng(c0, c1, r0=1):
        return {"sheetId": sheet_id, "startRowIndex": r0,
                "startColumnIndex": c0, "endColumnIndex": c1}

    def rule(first_col, c0, c1, test, color):
        return {"addConditionalFormatRule": {"index": 0, "rule": {
            "ranges": [rng(c0, c1)], "booleanRule": {
                "condition": {"type": "CUSTOM_FORMULA", "values": [
                    {"userEnteredValue": "=AND({c}2<>\"\",{t})".format(
                        c=first_col, t=test.format(c=first_col + "2"))}]},
                "format": {"backgroundColor": color}}}}}
    reqs = [{"repeatCell": {
        "range": {"sheetId": sheet_id}, "cell": {"userEnteredFormat": {
            "textFormat": {"fontFamily": "Georgia", "fontSize": 12},
            "horizontalAlignment": "CENTER", "verticalAlignment": "MIDDLE",
            "wrapStrategy": "WRAP"}},
        "fields": "userEnteredFormat(textFormat,horizontalAlignment,"
                  "verticalAlignment,wrapStrategy)"}},
        {"repeatCell": {
            "range": {"sheetId": sheet_id, "startRowIndex": 0,
                      "endRowIndex": 1},
            "cell": {"userEnteredFormat": {"textFormat": {
                "fontFamily": "Georgia", "fontSize": 12, "bold": True}}},
            "fields": "userEnteredFormat.textFormat"}},
        {"updateDimensionProperties": {
            "range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                      "startIndex": 0, "endIndex": len(head)},
            "properties": {"pixelSize": 170}, "fields": "pixelSize"}},
        {"updateDimensionProperties": {
            "range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                      "startIndex": ask, "endIndex": ask + 1},
            "properties": {"pixelSize": 380}, "fields": "pixelSize"}}]
    for (strong, good), cells in (
            # the fit word and fit score, both colored off the score
            (FIT_BANDS, [("$" + let(score), score - 1, score + 1)]),
            (TRAIT_BANDS, [(let(score + 1), score + 1, ask)])):
        for test, color in (("{c}>=%d" % strong, GREEN),
                            ("{c}>=%d,{c}<%d" % (good, strong), YELLOW),
                            ("{c}<%d" % good, RED)):
            reqs += [rule(f, c0, c1, test, color) for f, c0, c1 in cells]
    # Primary green, secondary blue -- same as the "Lucy Personality" tab.
    four = "${}2:${}2".format(let(first), let(first + 3))
    c = let(first)
    reqs += [
        rule(c, first, first + 4, "{c}=MAX(%s)" % four, GREEN),
        rule(c, first, first + 4, "{c}>0,{c}=MAXIFS(%s,%s,\"<\"&MAX(%s))"
             % (four, four, four), bot.BLUE),
        rule("E", 4, 5, "TRUE", GREEN), rule("F", 5, 6, "TRUE", bot.BLUE)]
    return reqs


def open_tab(sh, cfg):
    """The results tab, built with its look the first time."""
    import gspread
    head = header(cfg)
    try:
        return sh.worksheet(SHEET_TAB)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=SHEET_TAB, rows=500, cols=len(head))
        ws.update(values=[head], range_name="A1")
        ws.freeze(rows=1)
        sh.batch_update({"requests": format_requests(ws.id, cfg)})
        return ws


def save(gc, row, cfg) -> None:
    """Append one applicant, never overwrite. RAW, because a stranger typed
    the name and email: '=IMPORTXML(...)' must land as text, not run."""
    head = header(cfg)
    ws = open_tab(gc.open_by_key(bot.MASTER_SHEET_ID), cfg)
    got = ws.row_values(1)
    if got[:len(head)] != head:
        raise RuntimeError("the '{}' tab's header changed -- not writing into "
                           "the wrong columns".format(SHEET_TAB))
    ws.append_row(row, value_input_option="RAW", table_range="A1")
    # The result is safe now. If the queue hiccups the applicant is still
    # done, and the next test's run mails this row too (Emailed is blank).
    try:
        from automations.day_orchestrator import queue_enqueue
        queue_enqueue.enqueue(gc, "rerun", EMAIL_JOB, by="auto:personality",
                              machine="Lucy 1")
    except Exception as e:  # noqa: BLE001
        print("[personality] email job not queued: {}".format(e), flush=True)


def save_local(row, cfg, path=LOCAL) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(dict(zip(header(cfg), row))) + "\n")
