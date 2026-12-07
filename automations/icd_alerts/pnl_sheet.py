"""The owner's PNL, written to a Google Sheet in HIS Google -- not ours.

WHY HIS (Eve 2026-10-27: "the point of Lucy Eco is that this info doesn't go
through us"). The payroll stays on his Mac and in his Drive. Our side only
hears counts (pnl_week.summary_line) and the sheet's link, which opens
nothing for anyone he hasn't shared it with.

ONE "ALLOW", ONCE. The owner clicks Allow on Google's page one time (the
window comes up by itself when he is at the Mac: autoprompt "pnl_google").
The permission asked is `drive.file`: Lucy can see and change ONLY the files
she made herself -- not the rest of his Drive, not his Gmail. That is also
why Lucy makes her own sheet instead of writing into his All In One: that
one would need the "every sheet you have" permission (Carlos's advice too:
"Lucy should make her own sheet", 2026-10-26).

Unlike the Gmail filter (gmail_filters, permission thrown away right after),
this one is KEPT: the PNL is weekly. It is saved on this Mac only, readable
by this user only (0600), like the Apex login (apex_login).

One spreadsheet ("Lucy PNL - <owner>"), one tab per week ("WE 11.29").
Writing a week again replaces that tab's numbers.

    python -m automations.icd_alerts.pnl_sheet --allow    # the Allow window

STDLIB ONLY, like relay.py.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import secrets
import threading
import time
import urllib.parse
from typing import Dict, List, Optional, Tuple

from automations.icd_alerts import config as C
from automations.icd_alerts import gmail_filters as GF

SCOPE = "https://www.googleapis.com/auth/drive.file"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
TOKEN_PATH = C.APP_DIR / "pnl-google.json"
WAIT_S = 300
TRIES = 3

ALLOW_STEPS = (
    "Lucy will put your weekly PNL in a Google Sheet, in YOUR Google.\n\n"
    "A Google page just opened.\n\n"
    "1. Pick the Google account you want the PNL in.\n"
    "2. If you see \"Google hasn't verified this app\": do NOT click "
    "\"Back to safety\". Click the small \"Advanced\" at the BOTTOM LEFT, then "
    "the small link \"Go to Recruiting Report (unsafe)\".\n"
    "3. If there is a box next to Google Drive, tick it.\n"
    "4. Click \"Continue\" (or \"Allow\").\n\n"
    "Lucy can only see the sheet she makes. Nothing else in your Drive.\n\n"
    "Then click OK here.")
UNTICKED = ("Almost! The Google Drive box wasn't ticked.\n\n"
            "Lucy will open the Google page again. This time tick the box "
            "next to Google Drive, then click \"Continue\".")
DONE = ("Done! Your PNL will show up in a Google Sheet called \"%s\" "
        "in your Google Drive, every Thursday.")
NOT_DONE = ("No problem. Lucy will ask again another day.")


# --- the saved permission -------------------------------------------------------
def _read() -> Dict:
    try:
        return json.loads(TOKEN_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _write(d: Dict) -> None:
    C.app_dir()
    TOKEN_PATH.write_text(json.dumps(d))
    try:
        TOKEN_PATH.chmod(0o600)
    except OSError:
        pass


def allowed() -> bool:
    return bool(_read().get("refresh_token"))


def sheet_id() -> str:
    return str(_read().get("sheet_id") or "")


def sheet_url(sid: str = "") -> str:
    sid = sid or sheet_id()
    return "https://docs.google.com/spreadsheets/d/%s" % sid if sid else ""


# --- the Allow ------------------------------------------------------------------
def _ask_once(ask, say=print, wait_s: int = WAIT_S) -> Tuple[str, Dict]:
    """("ok", token json) | ("unticked", {}) | ("declined", {}) | ("failed", {})."""
    cid, secret = GF._client()
    if not cid:
        return "failed", {}
    srv = http.server.HTTPServer(("127.0.0.1", 0), GF._Catch)
    srv.got, srv.timeout = None, 1
    redirect = "http://127.0.0.1:%d" % srv.server_address[1]
    state = secrets.token_urlsafe(16)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    stop = threading.Event()

    def serve():
        while not stop.is_set() and srv.got is None:
            srv.handle_request()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        GF._open(GF.AUTH_URL + "?" + urllib.parse.urlencode({
            "response_type": "code", "access_type": "offline", "prompt": "consent",
            "client_id": cid, "redirect_uri": redirect, "state": state,
            "scope": SCOPE, "code_challenge": challenge,
            "code_challenge_method": "S256"}), say)
        ask.message(ALLOW_STEPS)
        deadline = time.time() + wait_s
        hold = getattr(ask, "hold", None)
        while srv.got is None and time.time() < deadline:
            if hold:
                hold(GF.WAITING, 10)
            if srv.got is None:
                time.sleep(1)
    finally:
        stop.set()
        t.join(3)
        srv.server_close()
    got = srv.got or {}
    if got.get("state") != state or not got.get("code"):
        return "declined", {}
    code, tok = GF._call(GF.TOKEN_URL, data=urllib.parse.urlencode({
        "code": got["code"], "client_id": cid, "client_secret": secret,
        "redirect_uri": redirect, "grant_type": "authorization_code",
        "code_verifier": verifier}).encode("ascii"))
    if not tok.get("refresh_token"):
        return "failed", {}
    if SCOPE not in str(tok.get("scope") or "").split():
        GF._call(GF.REVOKE_URL, data=urllib.parse.urlencode(
            {"token": tok["refresh_token"]}).encode("ascii"))
        return "unticked", {}
    return "ok", tok


def allow(ask, say=print) -> bool:
    """The owner's one Allow. True = saved."""
    for _ in range(TRIES):
        word, tok = _ask_once(ask, say)
        if word == "unticked":
            ask.message(UNTICKED)
            continue
        if word != "ok":
            return False
        d = _read()
        d["refresh_token"] = tok["refresh_token"]
        _write(d)
        return True
    return False


# --- Sheets (with the saved permission) -------------------------------------------
class NoAccess(Exception):
    """The saved permission no longer works (he removed it in Google)."""


def _token() -> str:
    rt = _read().get("refresh_token")
    if not rt:
        raise NoAccess("no Allow saved")
    cid, secret = GF._client()
    code, tok = GF._call(GF.TOKEN_URL, data=urllib.parse.urlencode({
        "client_id": cid, "client_secret": secret, "refresh_token": rt,
        "grant_type": "refresh_token"}).encode("ascii"))
    if code in (400, 401):
        d = _read()
        d.pop("refresh_token", None)
        _write(d)
        raise NoAccess("Google said %s to the saved Allow" % code)
    if not tok.get("access_token"):
        raise RuntimeError("Google token: HTTP %s" % code)
    return tok["access_token"]


def _api(tok: str, path: str = "", body: Optional[Dict] = None,
         method: str = "") -> Dict:
    code, out = GF._call(SHEETS + path, token=tok, json_body=body, method=method)
    if code == 0 or code >= 400:
        raise RuntimeError("Sheets %s: HTTP %s %s" % (
            path or "create", code, str((out.get("error") or {}).get("message") or "")[:120]))
    return out


def ensure_sheet(tok: str, title: str) -> Tuple[str, Dict[str, int]]:
    """(spreadsheet id, {tab title: sheetId}). Makes it the first time, and
    again if he deleted it."""
    sid = sheet_id()
    if sid:
        code, out = GF._call(SHEETS + "/" + sid + "?fields=sheets.properties",
                             token=tok)
        if code == 200:
            return sid, {s["properties"]["title"]: s["properties"]["sheetId"]
                         for s in out.get("sheets") or []}
        if code not in (403, 404):
            raise RuntimeError("Sheets open: HTTP %s" % code)
    out = _api(tok, "", {"properties": {"title": title}})
    sid = out["spreadsheetId"]
    d = _read()
    d["sheet_id"] = sid
    _write(d)
    return sid, {s["properties"]["title"]: s["properties"]["sheetId"]
                 for s in out.get("sheets") or []}


def tab_name(we) -> str:
    return "WE %d.%d" % (we.month, we.day) if we.year == _this_year() else \
        "WE %d.%d.%02d" % (we.month, we.day, we.year % 100)


def _this_year() -> int:
    import datetime as dt
    return dt.date.today().year


def _rgb(r, g, b) -> Dict:
    return {"red": r, "green": g, "blue": b}


def format_requests(gid: int, n_rows: int, first_row: int, last_row: int) -> List[Dict]:
    """Bold title + header, money format on B:D, P/L green/red."""
    money = {"numberFormat": {"type": "CURRENCY", "pattern": "$#,##0.00;-$#,##0.00"}}
    pl = {"sheetId": gid, "startRowIndex": first_row, "endRowIndex": last_row,
          "startColumnIndex": 3, "endColumnIndex": 4}
    return [
        {"repeatCell": {"range": {"sheetId": gid, "startRowIndex": 0, "endRowIndex": 1},
                        "cell": {"userEnteredFormat": {"textFormat": {"bold": True, "fontSize": 14}}},
                        "fields": "userEnteredFormat.textFormat"}},
        {"repeatCell": {"range": {"sheetId": gid, "startRowIndex": 3, "endRowIndex": 4},
                        "cell": {"userEnteredFormat": {
                            "textFormat": {"bold": True},
                            "backgroundColor": _rgb(0.85, 0.85, 0.85)}},
                        "fields": "userEnteredFormat(textFormat,backgroundColor)"}},
        {"repeatCell": {"range": {"sheetId": gid, "startRowIndex": 4, "endRowIndex": n_rows,
                                  "startColumnIndex": 1, "endColumnIndex": 4},
                        "cell": {"userEnteredFormat": money},
                        "fields": "userEnteredFormat.numberFormat"}},
        {"repeatCell": {"range": {"sheetId": gid, "startRowIndex": n_rows - 4,
                                  "endRowIndex": n_rows, "startColumnIndex": 0,
                                  "endColumnIndex": 2},
                        "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                        "fields": "userEnteredFormat.textFormat"}},
        {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [pl], "booleanRule": {
            "condition": {"type": "NUMBER_GREATER", "values": [{"userEnteredValue": "0"}]},
            "format": {"backgroundColor": _rgb(0.82, 0.94, 0.82)}}}}},
        {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [pl], "booleanRule": {
            "condition": {"type": "NUMBER_LESS", "values": [{"userEnteredValue": "0"}]},
            "format": {"backgroundColor": _rgb(0.96, 0.80, 0.80)}}}}},
        {"autoResizeDimensions": {"dimensions": {"sheetId": gid, "dimension": "COLUMNS",
                                                 "startIndex": 0, "endIndex": 5}}},
    ]


def write_week(owner: str, week, rows: List[List]) -> str:
    """Put one week's grid on its tab. Returns the sheet's link."""
    tok = _token()
    title = "Lucy PNL - %s" % owner
    sid, tabs = ensure_sheet(tok, title)
    name = tab_name(week)
    # Always a fresh tab, so old rows and old colour rules never linger under
    # new numbers. Same week again: the new tab goes in first and the old one
    # out after (Google won't remove a document's only tab), in one go.
    gid = secrets.randbelow(2 ** 30) + 1
    reqs = [{"addSheet": {"properties": {"sheetId": gid, "index": 0,
                                         "title": name + " (new)"}}}]
    if name in tabs:
        reqs.append({"deleteSheet": {"sheetId": tabs.pop(name)}})
    reqs.append({"updateSheetProperties": {"properties": {"sheetId": gid, "title": name},
                                           "fields": "title"}})
    _api(tok, "/%s:batchUpdate" % sid, {"requests": reqs})
    _api(tok, "/%s/values/%s!A1?valueInputOption=RAW"
         % (sid, urllib.parse.quote("'%s'" % name)),
         {"values": rows}, method="PUT")
    n = len(rows)
    # grid(): 4 heading rows, the people, 1 blank, 4 totals.
    reqs = format_requests(gid, n, 4, max(4, n - 5))
    # The blank "Sheet1" a new spreadsheet comes with goes once a week is there.
    for t, g in tabs.items():
        if t in ("Sheet1", "Hoja 1", "Hoja1"):
            reqs.append({"deleteSheet": {"sheetId": g}})
    _api(tok, "/%s:batchUpdate" % sid, {"requests": reqs})
    return sheet_url(sid)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--allow", action="store_true", help="the owner's one Allow")
    a = ap.parse_args(argv)
    if not a.allow:
        ap.print_help()
        return 2
    from automations.icd_alerts import dialogs as D
    if allowed():
        return 0
    ok = allow(D)
    try:
        from automations.icd_alerts import relay as R
        recs = [r for r in C.active_enrollments()]
        key = recs[0]["office_key"] if recs else ""
        R.report_fault("pnl-google", "PNL Google Allow: %s"
                       % ("SAVED" if ok else "not given"), office_key=key)
    except Exception:  # noqa: BLE001 -- the telling is never the work
        pass
    owner = ""
    try:
        from automations.icd_alerts import pnl as P
        owner = next((P._owner_name(r) for r in C.active_enrollments()
                      if P.wanted(r)), "")
    except Exception:  # noqa: BLE001
        pass
    D.message(DONE % ("Lucy PNL - %s" % owner) if ok else NOT_DONE)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
