"""The card each Indeed account pays with, as its last four (or "PayPal").

WHY (Carlos 2026-12-29). The billing-down texts on Slack were replaced by the
ad ranking picture, and on HIS Slack copy of that picture every account
carries the card it pays with in brackets -- "Raw (4242)" -- so he knows which
card to fix. The Morning Reports PDF that goes out by text never shows it
("In the morning files that gets sent via text i don't want my card number on
that screen shot").

WHERE IT COMES FROM. The account's own billing summary page
(billing.indeed.com/summary), read inside the 4 AM / 9 PM sweep's opening of
the account -- never an extra opening. Only the last four digits are kept
(the page shows no more than that). Read only: nothing on the page is
clicked, a wall is waited out and never touched, no payment form is opened.

WHEN. An account is read when Indeed shows it a billing alert in that sweep,
or when its card is unknown or older than CARD_MAX_AGE_DAYS -- so a held
account's card is always that sweep's, and the rest cost one page a week.

WHERE IT GOES. Local file output/ad_ledger/cards_<office>.json, and the
hidden 'Ad Cards' tab of the Vantura workbook (Account | Card | Read at), which
Lucy 2's ad ranking reads. Never in the repo: the repo is public.

    python -m automations.ad_ledger.cards --accounts "Raw Sales Group Marketing,Peak Sales Strategies"
        # read now (opens those accounts -- only when Carlos asks), write file + tab
    python -m automations.ad_ledger.cards --sheet-only    # rewrite the tab from the file

PAYPAL -> THE CARD PAYPAL CHARGED (Carlos 2027-01-02): "For the PayPal charges
you have access the see the invoice number and then you can cross reference
with all of my charges that way you can include the card next to where it says
PayPal." The same page lists each payment ("Payment of Invoice #USI26-...",
date, amount); his bank feed (Tiller's Transactions tab) has every charge and
the card it hit. A card paid straight carries the invoice number in the bank
line ("Indeed USI26-..."); PayPal's line does not ("PAYPAL *INDEED INC ..."),
so a PayPal payment is matched to the PayPal-to-Indeed charge with the SAME
AMOUNT to the cent, posted PAY_LAG_DAYS around the payment date, each charge
used once. The newest matched payment names the card: "PayPal 4242". The bank
feed runs a day or two behind, so a payment made today shows its card after
that; until then the last matched card stays (older than VIA_MAX_AGE_DAYS:
plain "PayPal").
"""
from __future__ import annotations  # the office machines run Python 3.9

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

SUMMARY_URL = "https://billing.indeed.com/summary"
CARD_MAX_AGE_DAYS = 7
TAB = "Ad Cards"
WAIT_S = 90

_BRANDS = r"visa|mastercard|master card|amex|american express|discover"
# "Visa ending in 4242", "VISA •••• 4242", "Visa ****4242", "Mastercard ending 4455"
_CARD = re.compile(r"\b(%s)\b[^\d\n]{0,24}?(\d{4})\b" % _BRANDS, re.I)
_ENDING = re.compile(r"(?:ending(?: in)?|[•*·x]{2,}\s*)\s*(\d{4})\b", re.I)
_PAYPAL = re.compile(r"\bpaypal\b", re.I)
_METHOD_HEAD = re.compile(r"payment method|payment information|billing method|pay with", re.I)

# The billing page's transaction history: a payment is three lines --
# "1/2/2027" / "Payment of Invoice #USI26-10000000" / "535.16" (an invoice's
# own row has its amount in brackets and is skipped).
_TX_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_TX_PAYMENT = re.compile(r"^payment of invoice\s*#\s*([A-Z]{2,4}\d{2}-\d{5,})$", re.I)
_TX_AMOUNT = re.compile(r"^\$?([\d,]+\.\d{2})$")
KEEP_PAYMENTS = 12
PAY_LAG_DAYS = (-1, 5)        # bank posting date minus Indeed's payment date
VIA_MAX_AGE_DAYS = 21
TILLER_TAB = "Transactions"


def _out_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "output" / "ad_ledger"


def _path(office_id: str) -> Path:
    return _out_dir() / ("cards_%s.json" % office_id)


def parse_card(text: str) -> Optional[str]:
    """The card the page says the account pays with: '4242', 'PayPal', or None.

    The payment-method part of the page wins; failing that, the newest
    payment in the transaction history (the first card named on the page).
    PayPal only counts when no card is named in the payment-method part."""
    t = str(text or "")
    if not t.strip():
        return None
    lines = [x.strip() for x in t.splitlines() if x.strip()]
    # 0) the page's own "Payment method" heading and the line under it
    #    (12/29 on Raw: "Payment method" / "VISA ending in 4242")
    for i, ln in enumerate(lines[:-1]):
        if ln.lower() in ("payment method", "payment methods"):
            nxt = lines[i + 1]
            m = _CARD.search(nxt) or _ENDING.search(nxt)
            if m:
                return m.group(m.lastindex)
            if _PAYPAL.search(nxt):
                return "PayPal"
    # 1) the payment-method block: its heading and the few lines after it
    for i, ln in enumerate(lines):
        if _METHOD_HEAD.search(ln):
            block = " \n".join(lines[i:i + 6])
            m = _CARD.search(block) or _ENDING.search(block)
            if m:
                return m.group(m.lastindex)
            if _PAYPAL.search(block):
                return "PayPal"
    # 2) anywhere: the first card named (newest transaction sits on top)
    m = _CARD.search(t)
    if m:
        return m.group(2)
    m = _ENDING.search(t)
    if m:
        return m.group(1)
    if _PAYPAL.search(t):
        return "PayPal"
    return None


def parse_payments(text: str) -> List[Dict]:
    """The payments in the page's transaction history, newest first:
    [{'date': 'YYYY-MM-DD', 'invoice': 'USI26-...', 'amount': 535.16}]."""
    lines = [x.strip() for x in str(text or "").splitlines() if x.strip()]
    out: List[Dict] = []
    for i in range(len(lines) - 2):
        d, p, a = _TX_DATE.match(lines[i]), _TX_PAYMENT.match(lines[i + 1]), _TX_AMOUNT.match(lines[i + 2])
        if d and p and a:
            try:
                day = dt.date(int(d.group(3)), int(d.group(1)), int(d.group(2)))
            except ValueError:
                continue
            out.append({"date": day.isoformat(), "invoice": p.group(1).upper(),
                        "amount": round(float(a.group(1).replace(",", "")), 2)})
    return out


def bank_charges(rows: List[List[str]]) -> List[Dict]:
    """Indeed charges from Tiller's Transactions tab (header row first):
    [{'date': date, 'amount': 535.16, 'card': '4242', 'text': 'PAYPAL *INDEED ...'}].
    Refunds and the $1 card checks are left out."""
    if not rows:
        return []
    h = [str(c).strip() for c in rows[0]]
    need = ("Date", "Amount", "Account #", "Full Description")
    if any(n not in h for n in need):
        return []
    ix = {n: h.index(n) for n in need}
    out = []
    for r in rows[1:]:
        g = lambda n: str(r[ix[n]]).strip() if ix[n] < len(r) else ""  # noqa: E731
        text = g("Full Description").upper()
        if "INDEED" not in text:
            continue
        d = _TX_DATE.match(g("Date"))
        try:
            amount = -float(g("Amount").replace("$", "").replace(",", ""))
            day = dt.date(int(d.group(3)), int(d.group(1)), int(d.group(2))) if d else None
        except ValueError:
            continue
        if day is None or amount <= 1.0 or not re.fullmatch(r"\d{4}", g("Account #")):
            continue
        out.append({"date": day, "amount": round(amount, 2), "card": g("Account #"), "text": text})
    return out


def match_paypal(cards: Dict[str, Dict], charges: List[Dict]) -> Dict[str, Dict]:
    """For every account that pays with PayPal: the card of its newest PayPal
    payment found in the bank feed -> {account: {'card', 'paid', 'invoice'}}.
    A payment whose invoice number is on a bank line was paid straight by a
    card (not PayPal) and is not used; every other payment takes the closest
    unused PAYPAL *INDEED charge of the same amount. Oldest payments first, so
    two accounts paying the same amount split the two charges."""
    todo = []
    for acct, rec in cards.items():
        if (rec or {}).get("card") != "PayPal":
            continue
        for p in rec.get("payments") or []:
            try:
                todo.append((dt.date.fromisoformat(p["date"]), acct, p["invoice"], float(p["amount"])))
            except (KeyError, TypeError, ValueError):
                continue
    todo.sort()
    used, found = set(), {}
    lo, hi = PAY_LAG_DAYS
    for day, acct, inv, amount in todo:
        if any(inv in c["text"] for c in charges):
            continue                                     # a card paid it straight
        cand = [i for i, c in enumerate(charges) if i not in used and "PAYPAL" in c["text"]
                and abs(c["amount"] - amount) < 0.005 and lo <= (c["date"] - day).days <= hi]
        if not cand:
            continue
        cand.sort(key=lambda i: (abs((charges[i]["date"] - day).days), i))
        used.add(cand[0])
        prev = found.get(acct)
        if not prev or day.isoformat() >= prev["paid"]:
            found[acct] = {"card": charges[cand[0]]["card"], "paid": day.isoformat(), "invoice": inv}
    return found


def tab_card(rec: Optional[Dict], today: Optional[dt.date] = None) -> str:
    """What the 'Ad Cards' tab shows: '4242', 'PayPal 4242' (PayPal and the card
    it charged last), or 'PayPal' when that card is unknown or old."""
    rec = rec or {}
    card = str(rec.get("card") or "")
    via = rec.get("via") or {}
    if card == "PayPal" and via.get("card"):
        try:
            age = ((today or dt.date.today()) - dt.date.fromisoformat(via["paid"])).days
        except (KeyError, TypeError, ValueError):
            age = VIA_MAX_AGE_DAYS + 1
        if age <= VIA_MAX_AGE_DAYS:
            return "PayPal %s" % via["card"]
    return card


def add_paypal_cards(cards: Dict[str, Dict], log=print) -> None:
    """Match the PayPal accounts' payments to the bank feed and keep the card
    on each record ('via'). A feed that cannot be read changes nothing."""
    if not any((r or {}).get("card") == "PayPal" and r.get("payments") for r in cards.values()):
        return
    try:
        from automations.carlos_finance.tiller_sync import TILLER
        from automations.recruiting_report.fill import open_by_key, _retry
        rows = _retry(open_by_key(TILLER).worksheet(TILLER_TAB).get_all_values)
    except Exception as e:  # noqa: BLE001 -- the last matched card stays
        log("cards: bank feed not read (%s) -- PayPal cards unchanged" % str(e).split("\n")[0][:100])
        return
    found = match_paypal(cards, bank_charges(rows))
    for acct, via in found.items():
        cards[acct]["via"] = via
    log("cards: PayPal card found for %d of %d PayPal account(s)" % (
        len(found), sum(1 for r in cards.values() if (r or {}).get("card") == "PayPal")))


def load(office_id: str) -> Dict[str, Dict]:
    try:
        d = json.loads(_path(office_id).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(office_id: str, cards: Dict[str, Dict]) -> None:
    p = _path(office_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cards, indent=1, sort_keys=True))
    try:
        p.chmod(0o600)
    except OSError:
        pass


def due(rec: Optional[Dict], alert: bool, now: Optional[dt.datetime] = None) -> bool:
    """Read this account's card in this opening? Always on a billing alert,
    and on the sweep after one (a fixed hold is often a new card); else when
    never read or older than CARD_MAX_AGE_DAYS."""
    if alert or (rec or {}).get("alert"):
        return True
    if not rec or not rec.get("card") or not rec.get("read"):
        return True
    try:
        read = dt.datetime.strptime(rec["read"], "%Y-%m-%d %H:%M")
    except ValueError:
        return True
    return (now or dt.datetime.now()) - read > dt.timedelta(days=CARD_MAX_AGE_DAYS)


def read_card(ctx, title: str, log=print) -> Dict:
    """One account's billing summary page on a profile already open (`ctx` =
    its browser context), on its own tab: {'card': '4242' | 'PayPal' | None,
    'status': 'ok' | 'not shown' | 'walled' | 'signed out' | 'error'}. Never
    raises, never clicks."""
    from automations.oat_processing import octo_lookup as O
    rec: Dict = {"card": None, "status": "error"}
    page = None
    try:
        page = ctx.new_page()
        page.goto(SUMMARY_URL, wait_until="domcontentloaded", timeout=60000)
        t, deadline = "", time.time() + WAIT_S
        while time.time() < deadline:
            time.sleep(6)
            t = O.body_text(page)
            if O.walled(page):
                continue
            if parse_card(t) or "transaction" in t.lower():
                break
        time.sleep(2)
        t = O.body_text(page) or t
        if O.signed_out(page):
            rec["status"] = "signed out"
        elif O.walled(page):
            rec["status"] = "walled"
        else:
            rec["card"] = parse_card(t)
            rec["payments"] = parse_payments(t)[:KEEP_PAYMENTS]
            rec["status"] = "ok" if rec["card"] else "not shown"
    except Exception as e:  # noqa: BLE001 -- the card is extra; the sweep goes on
        rec["error"] = "%s: %s" % (type(e).__name__, str(e).split("\n")[0][:100])
    finally:
        try:
            if page:
                page.close()
        except Exception:  # noqa: BLE001
            pass
    log("    %-28s card: %s" % (title, rec["card"] or rec["status"]))
    return rec


def remember(cards: Dict[str, Dict], account: str, rec: Dict, now: Optional[dt.datetime] = None) -> bool:
    """Keep a good read; a failed read leaves the last good card in place."""
    if not rec.get("card"):
        return False
    cur = cards.setdefault(account, {})
    if cur.get("card") and cur.get("card") != rec["card"]:
        cur.pop("via", None)                             # a new way to pay: the old card no longer says
    cur.update(card=rec["card"], read=(now or dt.datetime.now()).strftime("%Y-%m-%d %H:%M"))
    if rec.get("payments"):
        cur["payments"] = rec["payments"]
    return True


def to_sheet(cards: Dict[str, Dict], log=print) -> None:
    """Rewrite the hidden 'Ad Cards' tab of the Vantura workbook (PayPal
    accounts matched to the bank feed first)."""
    add_paypal_cards(cards, log)
    from automations.ad_ledger import store
    from automations.recruiting_report.fill import open_by_key, _retry
    book = open_by_key(store.BOOK_ID)
    try:
        ws = book.worksheet(TAB)
    except Exception:  # noqa: BLE001 -- first time: make it, hidden
        ws = book.add_worksheet(TAB, rows=60, cols=3)
        try:
            book.batch_update({"requests": [{"updateSheetProperties": {
                "properties": {"sheetId": ws.id, "hidden": True}, "fields": "hidden"}}]})
        except Exception:  # noqa: BLE001
            pass
    rows = [["Account", "Card", "Read at"]] + [
        [a, tab_card(cards[a]), cards[a].get("read", "")] for a in sorted(cards) if cards[a].get("card")]
    _retry(ws.clear)
    _retry(ws.update, "A1", rows, value_input_option="RAW")
    log("cards: %d account(s) on '%s'" % (len(rows) - 1, TAB))


def read_sheet(book) -> Dict[str, str]:
    """{full account name: card} from the 'Ad Cards' tab of an open workbook;
    {} when there is no tab yet."""
    try:
        rows = book.worksheet(TAB).get_all_values()
    except Exception:  # noqa: BLE001
        return {}
    return {r[0].strip(): r[1].strip() for r in rows[1:] if len(r) > 1 and r[0].strip() and r[1].strip()}


def label(card: Optional[str]) -> str:
    """'4242' -> '4242'; 'PayPal' / 'PayPal 4242' -> itself; anything else -> ''."""
    c = str(card or "").strip()
    if re.fullmatch(r"\d{4}", c) or re.fullmatch(r"PayPal( \d{4})?", c):
        return c
    return ""


def read_now(office_id: str, accounts: List[str], log=print) -> Dict[str, Dict]:
    """Open the named accounts (only when Carlos asks) and read their cards.
    Shares the Octo run's lock; a profile open on another computer is skipped."""
    from automations.ad_ledger import store
    from automations.oat_processing import indeed_signin as S
    from automations.oat_processing import octo_lookup as O
    if O._lock_held():
        raise SystemExit("the sweep / Octo run holds the lock right now -- try after it")
    ok, why, _ = O.ensure_octo(log)
    if not ok:
        raise SystemExit("Octo: " + why)
    pick = {a.strip().lower() for a in accounts if a.strip()}
    profs = [x for x in O.profiles(office_id)
             if not pick or x["title"].lower() in pick or store.account_name(x["title"]).lower() in pick]
    cards = load(office_id)
    guard = O._focus_guard()
    O._write_lock()
    try:
        with O._sync_playwright()() as p:
            for prof in profs:
                O._write_lock()
                ws = O.octo_start(prof["uuid"], log)
                if not ws:
                    log("    %-28s card: skipped (%s)" % (prof["title"], O.last_start_error()))
                    continue
                browser = None
                try:
                    browser = p.chromium.connect_over_cdp(ws, timeout=60000)
                    if str(office_id) in S.AUTO_SIGNIN_OFFICES:
                        S.ensure_signed_in(browser.contexts[0], prof, log, O)
                    rec = read_card(browser.contexts[0], prof["title"], log)
                    remember(cards, store.account_name(prof["title"]), rec)
                    save(office_id, cards)
                except Exception as e:  # noqa: BLE001
                    log("    %-28s card: error (%s)" % (prof["title"], type(e).__name__))
                finally:
                    O.octo_close(prof["uuid"], browser, log)
                time.sleep(2)
    finally:
        O._clear_lock()
        try:
            if guard:
                guard.stop()
        except Exception:  # noqa: BLE001
            pass
    return cards


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--office", default="11580")
    ap.add_argument("--accounts", default="", help="comma-separated; default every profile")
    ap.add_argument("--sheet-only", action="store_true")
    ap.add_argument("--no-sheet", action="store_true")
    a = ap.parse_args(argv)
    cards = load(a.office) if a.sheet_only else read_now(a.office, a.accounts.split(","))
    if not a.no_sheet:
        to_sheet(cards)
    return 0


if __name__ == "__main__":
    sys.exit(main())
