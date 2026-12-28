"""Raf Daily Expenses — the "Daily Expenses" tab in Raf's Monthly PNL, fed from Raf's Tiller.

Maud 2026-12-04 (2nd Loom, replaces the first per-day matrix; mock = 'Sheet12'):
  LEFT  (A:H) one row per expense, newest first, like scrolling the bank app:
        Card used | Card Ending | What was spent | Amount | Category | Date | Who Purchased? | Notes
        Who Purchased? / Notes stay empty (people fill them). CATEGORY IS THE ULTIMATE TELL:
        the weekly totals go by the Category column, not by which card was used -- a card
        that doesn't match its category only means someone used the wrong card.
  RIGHT (M..) the weeks side by side (Maud 2026-12-08), newest first: Category | WE 12.6 | Mon..Sun |
        WE 11.29 | Mon..Sun ... The 'WE' column is the week total; its 7 days are a column group (new
        weeks: newest open, older folded; a fold someone sets is kept). All SUMIFS over the list, so
        a category changed by hand moves the money. Saturday 10:30 the newest week goes to Raf + Maud
        on Slack (slack_send.py).
  SECURITY LEDGER (Maud 2026-12-07): Raf's Business Security ledger from Tableau (NETSUITE SECURITY
  LEDGER SFDC) is listed too, card ending 'SEC': security transfers / burns to owners =
  'Money sent to owners from Security'; owners paid from Raf's own accounts (Tiller) = 'Money Sent
  to owners Not Security'. Overrides, bonuses, profit sharing and security payments to the bank are
  not expenses and are left off. Needs Raf's Tableau login (Lucy 1/3/4); if the pull fails the run
  goes on without it and picks the lines up next time.
  UNSORTED rows are colored (conditional format) until someone picks a category.
  Left out: ARS account 3966, Airbnb account 3227 (money sent INTO 3966 from other accounts
  stays), card payments, transfers between Raf's own accounts, money coming in.

NEW ROWS ONLY: each run appends the Tiller lines it hasn't written yet (Tiller transaction id,
hidden col I) and re-sorts A:K; rows already there are never rewritten, so hand edits stay.
LEARNS: hidden col J keeps the category the script gave; when a person changed a row's
category, the next charge from the same card + merchant (hidden col K) gets the person's
category. Same for a 'What was spent' name typed by hand. Merchant RULES (any card / several bank
names) sit in G:I of the hidden memory tab. Private data stays in the Sheet, never in this public repo.

Lucy 4: LaunchAgent com.alphalete.raf-daily-expenses, 5:00 PM + 9:00 PM CT, `--if-new`.

    python -m automations.raf_daily_expenses.run [--if-new] [--since YYYY-MM-DD] [--dry-run] [--reset] [--no-ledger]
"""
from __future__ import annotations

import datetime as dt
import re
import sys

from automations.recruiting_report.fill import _client
from automations.raf_daily_expenses import classify as C

RAF = '1M2Vy2qo3N1AND1tVuKugtT_FizYw_6lBD3t2tcRLFYg'
TILLER = '10J8XiLg3HOEPuvd788wopPf-1fJlFCFkCo9B6CXck1Q'
TAB = 'Daily Expenses'
MEM = 'Daily Expenses (memory)'
START = '2026-11-23'
HEAD = ['Card used', 'Card Ending', 'What was spent', 'Amount', 'Category', 'Date', 'Who Purchased?', 'Notes',
        'tiller id (auto)', 'auto category', 'merchant key']
NCOL = len(HEAD)                     # A:K ; I:K hidden
BOX = 12                             # col M (0-based) = weekly boxes
# card ending -> (classify account code, "Card used" title). ARS 3966 + Airbnb 3227 left out on purpose.
CARDS = {'1909': ('CC 1909', 'Local Office CC'), '1009': ('AMEX', 'Amex - Perso Office'),
         '5719': ('CC 5719', 'ORG CC'), '5289': ('CC 5289', 'Split Office CC'),
         '0586': ('CC 0586', 'Hidalgo Lifestyle CC'), '6468': ('CC 6468', 'Personal CC'),
         '0049': ('BOFA', 'BofA - LTD'), '1096': ('B1096', 'Local Office bank'),
         '0339': ('P0339', 'Personal bank'), '5180': ('P5180', 'LTD bank')}
RENAMED = {'Perso Office CC': 'Local Office CC'}   # Maud 2026-12-08: old 'Card used' titles fixed on the tab
PROMO_CARD = '5719'
BANKS = {'B1096', 'P0339', 'P5180'}
LO, REC, PROMO, OWN, OWN_SEC = ('Local Office', 'Recruiting', 'Promotion', 'Money Sent to owners Not Security',
                                'Money sent to owners from Security')
MISC_CAT, PAY_CAT, UNS = 'Raf MISC / Personal', 'Payroll & Fees', 'Unsorted (check)'
DEL = 'To Delete'      # Maud 2026-12-15: rows she checks, then deletes by hand (red, like Unsorted)
# Maud's mock rows first (same order), then the extra ones so the day total adds up
CATS = [REC, LO, PROMO, OWN, OWN_SEC, MISC_CAT, PAY_CAT, UNS]
BELOW = (PAY_CAT, DEL, UNS)      # Maud 2026-12-28: listed UNDER the weekly Total and not counted in it
MISC = {'FOOD', 'SHOPPING', 'CAR & GAS', 'GROCERY STORES', 'PERSONAL EXPENSES', 'AMEX PERSONAL EXPENSES'}
PAY = {'PAYROLL', 'DIRECT DEPOSITS', 'BANK FEES', 'LTD'}
DROP = {'REMOVE', 'SAVINGS', 'OVERRIDES', 'ARS', 'REVENUE - STR C', 'EXPENSES - STR C'}
OLD_NAMES = {'Org (Inv. Owners)': OWN, 'Raf MISC': MISC_CAT, 'Personal': MISC_CAT}   # 1st-layout categories


def pkey(s, cut=80):
    # full name (not cut short): 'ONLINE DOMESTIC WIRE TRANSFER to <payee>' must keep the payee
    return ' '.join(re.sub(r'[^A-Z ]', '', re.sub(r'\d', '', str(s).upper())).split())[:cut].strip()


def serial_date(v):
    return dt.date(1899, 12, 30) + dt.timedelta(days=int(v))


def to_serial(d):
    return (d - dt.date(1899, 12, 30)).days


def col(i):
    s = ''; i += 1
    while i: i, r = divmod(i - 1, 26); s = chr(65 + r) + s
    return s


# ---------- memory tab (hidden): Tiller stamp + first-layout manual moves ----------
def mem_ws(sh):
    try:
        return sh.worksheet(MEM)
    except Exception:
        ws = sh.add_worksheet(MEM, rows=500, cols=3)
        sh.batch_update({'requests': [{'updateSheetProperties': {'properties': {'sheetId': ws.id, 'hidden': True}, 'fields': 'hidden'}}]})
        return ws


def mem_read(sh):
    v = mem_ws(sh).get('A1:C500')
    # col E = every Tiller id ever written to the tab (a row a person deletes stays deleted)
    m = {'stamp': 0.0, 'cat': {}, 'name': {}, 'tids': set()}
    if v and len(v[0]) > 1:
        try: m['stamp'] = float(v[0][1])
        except ValueError: pass
    for r in v[3:]:
        r = (r + ['', '', ''])[:3]
        if r[0] in ('cat', 'name') and r[1]: m[r[0]][r[1]] = r[2]
    ws = mem_ws(sh)
    m['tids'] = {x[0] for x in ws.get(f'E2:E{ws.row_count}') if x and x[0]} if ws.col_count >= 5 else set()
    return m


def mem_write(sh, m):
    rows = [['Tiller last added (serial)', m['stamp'], 'Do not edit — Daily Expenses script memory (hidden tab).'],
            ['', '', ''], ['Type', 'Card|merchant', 'Value']]
    rows += [[t, kk, v] for t in ('cat', 'name') for kk, v in sorted(m[t].items())]
    ws = mem_ws(sh)
    if ws.row_count < 20000: ws.add_rows(20000 - ws.row_count)
    if ws.col_count < 5: ws.add_cols(5 - ws.col_count)
    ws.batch_clear(['A1:C500', 'E1:E20000'])
    ws.update(range_name='A1', values=rows, value_input_option='RAW')
    ws.update(range_name='E1', values=[['Tiller ids written']] + [[t] for t in sorted(m['tids'])], value_input_option='RAW')


def mem_rules(sh):
    """Merchant rules (Maud 2026-12-14), hidden memory tab G:I = Card ('*' = any) | Merchant text | Category.
    For a merchant that shows up under several bank names or cards. A hand change on the tab still wins.
    Kept in the Sheet (public repo); mem_write never touches these columns."""
    ws = mem_ws(sh)
    if ws.col_count < 9: return []
    return [(str(r[0]).strip(), pkey(r[1]), str(r[2]).strip()) for r in ws.get('G2:I200') if len(r) > 2 and pkey(r[1]) and r[2]]


def mem_name_rules(sh):
    """Name rules (Maud 2026-12-15), hidden memory tab K:N = Card ('*' = any) | Merchant text | Amount (blank = any)
    | Name. For one merchant that bills several things (Apple Bill $9.99 = iCloud, $16.23 = Apple TV ...)."""
    ws = mem_ws(sh)
    if ws.col_count < 14: return []
    out = []
    for r in ws.get('K2:N200'):
        r = (list(r) + [''] * 4)[:4]
        try: amt = round(float(str(r[2]).replace('$', '').replace(',', '')), 2) if str(r[2]).strip() else None
        except ValueError: continue
        if pkey(r[1]) and str(r[3]).strip(): out.append((str(r[0]).strip(), pkey(r[1]), amt, str(r[3]).strip()))
    return out


def rule_name(nrules, card, amt, *texts):
    """(has rules, name): a merchant with name rules gets the rule's name for that amount; any other amount keeps
    the bank's name (one typed name must not spread to the merchant's other bills)."""
    hit = [x for x in nrules if rule_cat([(x[0], x[1], x[3])], card, *texts)]
    exact = [x for x in hit if x[2] is not None and abs(x[2] - round(amt, 2)) < .005] or [x for x in hit if x[2] is None]
    return bool(hit), (exact[0][3] if exact else None)


def rule_cat(rules, card, *texts):
    """Category of the first rule whose merchant text is in one of the names (whole word; 6+ letters may also
    just start a word, so 'CANVA' does not catch 'CANVAS' but 'ERENTERPLAN' catches 'ERENTERPLANCOM')."""
    for c, t, cat in rules:
        if c in ('*', card) and any(re.search(rf"\b{t}{'' if len(t) >= 6 else r'(?![A-Z])'}", pkey(x, None)) for x in texts): return cat
    return None


# ---------- Tiller ----------
def pull_tiller(gc):
    v = gc.open_by_key(TILLER).worksheet('Transactions').get('B1:O20000', value_render_option='UNFORMATTED_VALUE')
    H = v[0]; I = {k: H.index(k) for k in ('Date', 'Description', 'Amount', 'Account #', 'Full Description',
                                           'Date Added', 'Transaction ID')}
    rows, newest = [], 0.0
    for r in v[1:]:
        r = r + [''] * (len(H) - len(r))
        if not isinstance(r[I['Date']], (int, float)): continue
        if isinstance(r[I['Date Added']], (int, float)): newest = max(newest, float(r[I['Date Added']]))
        try: amt = float(r[I['Amount']])
        except (TypeError, ValueError): continue
        rows.append(dict(date=serial_date(r[I['Date']]), acct4=str(r[I['Account #']]).zfill(4), desc=str(r[I['Description']]),
                         full=str(r[I['Full Description']]), amt=amt, tid=str(r[I['Transaction ID']])))
    return rows, newest


LEDGER_VIEW = 'https://us-east-1.online.tableau.com/#/site/sci/views/OverridesICDView/NETSUITESECURITYLEDGERSFDC'
LEDGER_OWNER = 'rafael hidalgo'
SEC_CARD, SEC_TITLE = 'SEC', 'Business Security (ledger)'


def pull_ledger(since):
    """Raf's Business Security ledger (Tableau, NETSUITE SECURITY LEDGER SFDC -> Transaction Details).
    Maud 2026-12-07: money sent to owners FROM SECURITY = 'Money sent to owners from Security'; money
    from Raf's own accounts (Tiller) = 'Money Sent to owners Not Security'. Needs a box whose Tableau
    login is Raf's (Lucy 1/3/4 = rhidalgo). Returns list of dicts, or None if the pull failed."""
    import os, tempfile
    from pathlib import Path
    try:
        from automations.shared.tableau_patchright import download_crosstab_patchright
        from automations.override_bulletin.pulls import read_crosstab
        from automations.carlos_security_ledger.run import money
        det = Path(tempfile.mkdtemp()) / 'Transaction_Details.csv'
        os.environ['ALPHALETE_SKIP_FRESHNESS'] = '1'   # one ICD's slice: its newest date is his last line, not the feed's
        try:
            download_crosstab_patchright(LEDGER_VIEW, 'Transaction Details', det, verbose=False)
        finally:
            os.environ.pop('ALPHALETE_SKIP_FRESHNESS', None)
        rows = read_crosstab(det)
    except Exception as e:  # noqa: BLE001
        print(f'LEDGER: Tableau pull failed, ledger lines skipped this run: {str(e)[:200]}')
        return None
    ix = {h: i for i, h in enumerate(rows[0])}
    out = []
    for r in rows[1:]:
        if LEDGER_OWNER not in str(r[ix['ICD Owner Name and OFFICE NAME']]).lower() or r[ix['Date']] == 'Total': continue
        d = dt.datetime.strptime(r[ix['Date']], '%m/%d/%Y').date()
        if d < since: continue
        expl = re.sub(r'\s+', ' ', str(r[ix['NS_Explanation__c']])).strip()
        amt = money(r[ix['Transaction Amount']])
        out.append(dict(date=d, expl=expl, amt=amt,
                        tid=f"ledger|{r[ix['NS_Document_Number__c']]}|{d.isoformat()}|{amt:.2f}|{pkey(expl)[:40]}"))
    return out


def ledger_name(expl):
    """'Security Transfer From Rafael Hidalgo (...) to X (Co)' -> 'Security Transfer to X (Co)'."""
    m = re.match(r'Security Transfer From (.+?) to (.+)$', expl, re.I)
    if not m:                                                  # also written 'Security transfer <owner> (Co)/<other> (Co)'
        m = re.match(r'Security Transfer (.+?\))\s*/\s*(.+)$', expl, re.I)
    if m:
        if LEDGER_OWNER in m.group(1).lower(): return f'Security Transfer to {m.group(2).strip()}'
        if LEDGER_OWNER in m.group(2).lower(): return f'Security Transfer from {m.group(1).strip()} (money back)'
    return expl


def ledger_category(expl, amt):
    """Which ledger lines are spending, and where they go. None = not an expense (overrides, bonuses,
    profit sharing, security payments to the bank, other credits)."""
    e = expl.lower()
    if 'wire fee' in e or 'ach fee' in e or e.endswith(' fee'): return PAY_CAT
    if 'override' in e or 'profit sharing' in e or 'security payment' in e or 'sec draw' in e or 'credico' in e: return None
    if 'r&r' in e or 'cancun' in e: return PROMO
    if 'security transfer' in e or 'burn' in e or 'balance transfe' in e: return OWN_SEC   # out = spend, back in = minus
    if amt < 0: return UNS
    return None


def category(x):
    sec = x['cat'].upper()
    if x['desc'] == 'SCI DD' or sec in DROP: return None
    if x['acct'] in BANKS and x['amt'] > 0: return None          # money coming in
    if sec.startswith('OFFICE EXPENSES'):
        return {'Fixed Exp': LO, 'RT': PROMO, 'Recruiting': REC, 'Inv. Owner': OWN}.get(x['lcat'], LO)
    if sec in MISC or 'PERSONAL' in sec: return MISC_CAT
    if sec in PAY: return PAY_CAT
    return UNS


def merchant(x):
    # exact merchant name; history names only add a memo (Zelle). Amazon keeps the plain bank name,
    # since a past month's 'AMAZON - <items>' name describes a different order.
    name = x['desc'] if 'AMAZON' in x['desc'].upper() else (x['name'] or x['desc'])
    return re.sub(r'\s+', ' ', str(name)).strip()[:80]


# ---------- the tab ----------
def read_list(ws):
    v = ws.get(f'A1:{col(NCOL - 1)}5000', value_render_option='UNFORMATTED_VALUE')
    if not v or [str(x).strip() for x in v[0][:3]] != HEAD[:3]:
        return None
    return [(list(r) + [''] * NCOL)[:NCOL] for r in v[1:] if any(str(x).strip() for x in r[:NCOL])]


def amazon_names(hist, rows):
    """Maud 2026-12-07: show what each Amazon order was for. The Thursday PNL run writes
    'AMAZON - <items>' into the month tabs (from the Amazon Business order pages); copy that onto
    plain 'AMAZON' rows here with the same card ending + amount, closest date (Tiller can post
    0-3 days apart). Each month-tab line is used once. Changes rows in place; returns [(index, name)]."""
    src = []
    for t, acct, _cat, desc, d, cr, db in hist['sec']:
        m4 = re.search(r'\d{4}', acct)
        if not m4 or not desc.upper().startswith('AMAZON -'): continue
        try: amt = round(float(db) if db else -float(cr), 2); day = float(d)
        except ValueError: continue
        src.append([m4.group(), amt, day, desc.strip()])
    out = []
    for i, r in enumerate(rows):
        if str(r[2]).strip().upper() != 'AMAZON' or not isinstance(r[5], (int, float)): continue
        try: amt = round(float(r[3]), 2)
        except (TypeError, ValueError): continue
        hits = [s for s in src if s[0] == str(r[1]) and s[1] == amt and abs(s[2] - r[5]) <= 4]
        if not hits: continue
        best = min(hits, key=lambda s: abs(s[2] - r[5]))
        src.remove(best); r[2] = best[3]; out.append((i, best[3]))
    return out


def _by_date(rows):
    """Oldest first; on the same day, rows a person changed come last (so they win)."""
    return sorted(rows, key=lambda r: (r[5] if isinstance(r[5], (int, float)) else 0, str(r[4]).strip() != str(r[9]).strip()))


def _teaches(mk):
    """Transfers between accounts carry no merchant (the same text is used for different things), so one
    hand change there must not move the next transfer."""
    return bool(mk) and not mk.split('|', 1)[-1].startswith('ONLINE TRANSFER')


def _keys(r, raw):
    """The keys a row teaches: its stored merchant key + the bank's own text for that Tiller line. The stored
    one is built from the PNL's name, which can change as the PNL is filled (APPLE BILL -> APPLE)."""
    return [k for k in {str(r[10]).strip(), raw.get(str(r[8]).strip(), '')} if _teaches(k)]


def zelle_key(card, name):
    """card|person for a Zelle, without the memo ('... to Jo Doe - uber' -> '... TO JO DOE'); '' if not a Zelle."""
    return f"{card}|{pkey(name.split(' - ')[0])}" if name.upper().startswith('ZELLE PAYMENT TO') else ''


def learned(rows, raw=None):
    """card|merchant -> category a PERSON set (Category differs from the script's). The newest row
    decides: changing it back to the script's category un-learns it."""
    out = {}
    for r in _by_date(rows):
        cat, auto = str(r[4]).strip(), str(r[9]).strip()
        zk = zelle_key(r[1], str(r[2]))                      # a Zelle goes by person, whatever the memo
        for k in {*_keys(r, raw or {}), *([zk] if zk else [])} if cat else []:
            if cat != auto: out[k] = cat
            else: out.pop(k, None)
    return out


def learned_names(rows, raw=None):
    """card|merchant -> 'What was spent' text (Maud 2026-12-11: remember the names too). A name a PERSON
    typed wins (newest first); else a merchant keeps the one name it already has on the tab.
    Amazon rows are named per order, so they teach nothing."""
    typed, plain = {}, {}
    for r in _by_date(rows):
        name, key = re.sub(r'\s+', ' ', str(r[2])).strip(), str(r[10]).strip().split('|', 1)[-1]
        if not name or re.search(r'AMAZON|AMZN', f'{key} {name}'.upper()): continue
        for k in _keys(r, raw or {}):
            if pkey(name) != key: typed[k] = name
            else: plain.setdefault(k, set()).add(name)
    return {**{k: next(iter(v)) for k, v in plain.items() if len(v) == 1}, **typed}


def realign(ws, tiller):
    """Maud 2026-12-15: a sort from the filter moved only A:H, so the hidden I:K (Tiller id, auto category,
    merchant key) no longer sat with their rows. Each I:K belongs to the row with the same card + date +
    amount (the id says which). Puts every I:K back with its row; returns how many rows it moved."""
    T = {str(x['tid']): x for x in tiller}
    v = ws.get(f'A2:{col(NCOL - 1)}5000', value_render_option='UNFORMATTED_VALUE')
    v = [(list(r) + [''] * NCOL)[:NCOL] for r in v]

    def says(r):                       # what the hidden id says the row is
        tid = str(r[8]).strip()
        try:
            if tid.startswith('ledger|'):
                p = tid.split('|'); return (SEC_CARD, to_serial(dt.date.fromisoformat(p[2])), round(-float(p[3]), 2))
            x = T.get(tid)
            return x and (x['acct4'], to_serial(x['date']), round(-x['amt'], 2))
        except (ValueError, IndexError):
            return None

    def shows(r):                      # what the visible columns say
        try: return (str(r[1]).strip() if str(r[1]).strip() == SEC_CARD else str(r[1]).strip().zfill(4), int(r[5]), round(float(r[3]), 2))
        except (TypeError, ValueError): return None

    ids = [r for r in v if str(r[8]).strip()]
    if all(says(r) in (None, shows(r)) for r in ids): return 0
    pool = {}
    for r in ids: pool.setdefault(says(r) or ('?',), []).append(r[8:NCOL])
    out, moved, left = [], 0, []
    for i, r in enumerate(v):
        c = pool.get(shows(r)) if any(str(x).strip() for x in r[:8]) else None
        if not c: out.append(None); left.append(i); continue
        name = pkey(r[2]).split(' ')[0]   # same day + card + amount: prefer the one whose merchant key starts like the name
        best = max(c, key=lambda t: str(t[2]).split('|', 1)[-1].startswith(name))
        c.remove(best); out.append(best); moved += best[0] != r[8]
    rest = [t for c in pool.values() for t in c]
    for i in left:                      # no match (amount/date changed by hand): blank, rather than a wrong id
        out[i] = ['', '', '']
    if rest: print(f'REALIGN: {len(rest)} hidden id(s) had no row (row deleted by hand); dropped')
    ws.update(range_name='I2', values=[list(t) for t in out], value_input_option='RAW')
    print(f'REALIGN: hidden I:K put back with their rows ({moved} moved, {len(left)} without a match)')
    return moved


def init_tab(sh, ws):
    meta = sh.fetch_sheet_metadata({'includeGridData': False})
    old = next(s for s in meta['sheets'] if s['properties']['sheetId'] == ws.id)
    gp = old['properties']['gridProperties']
    req = [{'deleteDimensionGroup': {'range': {'sheetId': ws.id, 'dimension': 'ROWS', 'startIndex': g['range']['startIndex'], 'endIndex': g['range']['endIndex']}}}
           for g in sorted(old.get('rowGroups', []), key=lambda g: -g['depth'])]
    req += [{'updateCells': {'range': {'sheetId': ws.id}, 'fields': 'userEnteredValue,userEnteredFormat,note,dataValidation'}},
            {'unmergeCells': {'range': {'sheetId': ws.id}}},
            {'updateDimensionProperties': {'range': {'sheetId': ws.id, 'dimension': 'ROWS', 'startIndex': 0, 'endIndex': gp['rowCount']},
                                           'properties': {'hiddenByUser': False, 'pixelSize': 21}, 'fields': 'hiddenByUser,pixelSize'}},
            {'updateSheetProperties': {'properties': {'sheetId': ws.id, 'gridProperties': {
                'rowCount': max(2000, gp['rowCount']), 'columnCount': max(24, gp['columnCount']),
                'frozenRowCount': 1, 'frozenColumnCount': 0}}, 'fields': 'gridProperties'}}]
    sh.batch_update({'requests': req})
    ws.update(range_name='A1', values=[HEAD], value_input_option='RAW')


def week_table(weeks, show_uns, cats_all=CATS):
    """Maud 2026-12-08: the weeks sit SIDE BY SIDE from col M: Category | WE 12.6 | Mon..Sun | WE 11.29 |
    Mon..Sun ... (newest week first). The 'WE m.d' column is the week total; its 7 days right after it
    are a column group, so a week folds to just its total. All SUMIFS over the list.
    Maud 2026-12-28: Total = the rows above it only; the BELOW rows come after it, with no total of their own.
    Returns (values, number of columns, number of rows, sheet row of the Total)."""
    cats = cats_all if show_uns else [c for c in cats_all if c != UNS]
    above = [c for c in cats if c not in BELOW]
    tr = len(above) + 2
    D, E, F = '$D$2:$D$5000', '$E$2:$E$5000', '$F$2:$F$5000'
    hdr = ['Category']
    body = [[c] for c in above] + [['Total']] + [[c] for c in cats if c in BELOW]
    for k, we in enumerate(weeks):
        tc = BOX + 1 + 8 * k
        days = [we - dt.timedelta(days=6 - i) for i in range(7)]
        hdr += [f'WE {we.month}.{we.day}'] + [f'{d:%A} {d.month}.{d.day}' for d in days]
        for r, row in enumerate(body, start=2):
            row.append(f'=SUM({col(tc + 1)}{r}:{col(tc + 7)}{r})')
            if r == tr:
                row += [f'=SUM({col(tc + 1 + i)}2:{col(tc + 1 + i)}{tr - 1})' for i in range(7)]
                continue
            for d in days:
                on = f'{F},DATE({d.year},{d.month},{d.day})'
                # a row with no category yet counts as Unsorted, so it can't drop out of the table unseen
                row.append(f'=SUMIFS({D},{E},$M{r},{on})' + (f'+SUMIFS({D},{E},"",{on})' if row[0] == UNS else ''))
    vals = [hdr] + body
    return vals, len(hdr), len(vals), tr


GRAY, WHITE = {'red': .93, 'green': .93, 'blue': .93}, {'red': 1, 'green': 1, 'blue': 1}


def _ours(bg):
    """True for a background the day bands set (white / light gray) or none; anything else a person colored."""
    c = [round(bg.get(k, 0), 2) for k in ('red', 'green', 'blue')] if bg else None
    return c is None or c in ([1, 1, 1], [.93, .93, .93])


def shade_days(sh, ws):
    """Maud 2026-12-07: one day light gray, the next white, so each day stands apart (list is newest
    first, sorted by Date). Unsorted rows keep their own color (conditional format wins).
    Maud 2026-12-17: a cell someone colored by hand keeps that color (only white / gray cells are repainted)."""
    f = ws.get('F2:F5000', value_render_option='UNFORMATTED_VALUE')
    n = len(f)
    if not n: return
    d = sh.fetch_sheet_metadata({'ranges': [f"'{ws.title}'!A2:H{n + 1}"], 'includeGridData': True,
                                 'fields': 'sheets(data(rowData(values(userEnteredFormat(backgroundColor)))))'})
    cur = [[(v.get('userEnteredFormat') or {}).get('backgroundColor') for v in row.get('values', [])]
           for row in d['sheets'][0]['data'][0].get('rowData', [])]
    out, band, prev = [], 1, object()
    for i in range(n):
        v = f[i][0] if f[i] else None
        if v != prev: band ^= 1; prev = v
        have = (cur[i] if i < len(cur) else []) + [None] * 8
        out.append({'values': [{'userEnteredFormat': {'backgroundColor': (GRAY if band else WHITE) if _ours(have[c]) else have[c]}}
                               for c in range(8)]})
    sh.batch_update({'requests': [{'updateCells': {'range': {'sheetId': ws.id, 'startRowIndex': 1, 'endRowIndex': n + 1,
                                                             'startColumnIndex': 0, 'endColumnIndex': 8},
                                                   'rows': out, 'fields': 'userEnteredFormat.backgroundColor'}}]})


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    since = dt.date.fromisoformat(a[a.index('--since') + 1] if '--since' in a else START)
    dry = '--dry-run' in a
    gc = _client()
    sh = gc.open_by_key(RAF)
    tiller, newest = pull_tiller(gc)
    mem = mem_read(sh)
    ws = sh.worksheet(TAB)
    if '--reset' not in a and not dry and read_list(ws) is not None: realign(ws, tiller)
    rows = None if '--reset' in a else read_list(ws)
    if '--if-new' in a and rows is not None and newest <= mem['stamp']:
        print(f'no new Tiller rows since last build (last added {mem["stamp"]}) — nothing to do')
        if not dry:
            _delivered()                     # the tab already holds everything Tiller has
        return 0
    have = {str(r[8]) for r in (rows or []) if str(r[8]).strip()} | (set() if rows is None else mem['tids'])
    raw = {str(r['tid']): f"{r['acct4']}|{pkey(r['full'], None)}" for r in tiller if r['tid'] and pkey(r['full'], None)}   # whole text: a wire's payee comes late
    teach, names = learned(rows or [], raw), learned_names(rows or [], raw)
    rules, nrules, full = mem_rules(sh), mem_name_rules(sh), {str(r['tid']): r['full'] for r in tiller if r['tid']}
    seen = {k for r in rows or [] for k in [*_keys(r, raw), zelle_key(r[1], str(r[2]))] if k}
    old = {k: OLD_NAMES.get(v, v) for k, v in mem['cat'].items()}          # keys cut at 30 chars (1st layout)          # 1st-layout moves, e.g. 0339|ZELLE PAYMENT TO SOSA
    cards4 = set(CARDS)
    last = max(r['date'] for r in tiller if r['acct4'] in cards4)
    hist = C.history(sh)
    o = C.classify(tiller, hist, since, last)
    acct2card = {v[0]: k for k, v in CARDS.items()}
    new, uns = [], []
    for x in o:
        if x['acct'] not in acct2card or not x.get('tid') or x['tid'] in have: continue
        cat = category(C.settle(x))
        if not cat: continue
        card = acct2card[x['acct']]; m = merchant(x)
        # a name rule also gives the charge its own key: one company billing several things (Aptel: recruiting,
        # Rubix, Apex ...) must not share one remembered category (Maud 2026-12-21)
        has, nm = rule_name(nrules, card, -x['amt'], m, x['desc'], full.get(str(x['tid']), ''))
        mk = f'{card}|{pkey(nm or m)}'
        auto = cat
        # Maud 2026-12-11: 5719 is usually Promotion now -> a merchant not on the tab yet starts there
        # (recruiting and payroll/fees stay). 'auto' keeps the script's own answer, so the choice is remembered.
        rk = raw.get(str(x['tid']), '')
        if card == PROMO_CARD and mk not in seen and rk not in seen and cat not in (REC, PAY_CAT): cat = PROMO
        cat = teach.get(rk) or teach.get(mk) or teach.get(zelle_key(card, m)) \
            or old.get(f'{card}|{pkey(m)[:30].strip()}') or cat
        # a merchant RULE only for a merchant not on the tab yet (one already there keeps how it's sorted);
        # e.g. a Zelle to someone new -> 'To Delete' (Maud 2026-12-15), while Megan's weekly Zelle stays put
        if not {mk, rk, zelle_key(card, m)} & seen:
            cat = rule_cat(rules, card, m, x['desc'], full.get(str(x['tid']), '')) or cat
        m = nm or (m if has else names.get(mk) or names.get(rk) or m)
        d = dt.date.fromisoformat(x['date'])
        new.append([CARDS[card][1], card, m, round(-x['amt'], 2), cat, to_serial(d), '', '', x['tid'], auto, mk])
        if cat == UNS: uns.append((x['date'], card, m, -x['amt']))
    ledger = None if '--no-ledger' in a else pull_ledger(since)
    print('ledger: skipped' if '--no-ledger' in a else 'ledger: PULL FAILED' if ledger is None else f'ledger: {len(ledger)} line(s) since {since}')
    for L in ledger or []:
        if L['tid'] in have: continue
        cat = ledger_category(L['expl'], L['amt'])
        if not cat: continue
        mk = f'{SEC_CARD}|{pkey(ledger_name(L["expl"]))}'
        auto = cat
        cat = teach.get(mk) or cat
        shown = names.get(mk, ledger_name(L['expl'])[:120])
        new.append([SEC_TITLE, SEC_CARD, shown, round(-L['amt'], 2), cat, to_serial(L['date']), '', '', L['tid'], auto, mk])
        if cat == UNS: uns.append((L['date'].isoformat(), SEC_CARD, ledger_name(L['expl']), -L['amt']))
    allrows = (rows or []) + new
    named = amazon_names(hist, allrows)
    fix_old = [(i, n) for i, n in named if i < len(rows or [])]
    if named: print(f'amazon: {len(named)} row(s) got the item names from the month tabs')
    dates = [serial_date(r[5]) for r in allrows if isinstance(r[5], (int, float))]
    first = min(dates + [since]); lastd = max(dates + [last])
    we_last = lastd + dt.timedelta(days=(6 - lastd.weekday()))
    weeks, we = [], we_last
    while we >= min(first, since):
        weeks.append(we); we -= dt.timedelta(days=7)
    uns_weeks = {d + dt.timedelta(days=6 - d.weekday()) for d in
                 (serial_date(r[5]) for r in allrows if str(r[4]).strip() in ('', UNS) and isinstance(r[5], (int, float)))}
    # a category someone typed by hand (e.g. Maud's 'Zelles to Reps') gets its own row, so the Total counts it
    known = {c.lower() for c in CATS}; extra = []
    for r in allrows:
        c = str(r[4]).strip()
        if c and c.lower() not in known: known.add(c.lower()); extra.append(c)
    extra = [c for c in extra if c != DEL]
    cats_all = [c for c in CATS if c not in (PAY_CAT, UNS)] + sorted(extra) + [PAY_CAT, DEL, UNS]
    if not any(str(r[4]).strip() == DEL for r in allrows): cats_all.remove(DEL)   # its weekly row only when there are some
    box, ncols, nrows, tr = week_table(weeks, bool(uns_weeks), cats_all)
    print(f'{len(new)} new row(s), {len(rows or [])} already on the tab; weeks {", ".join(f"{w.month}/{w.day}" for w in weeks)}')
    if dry:
        for r in new[:15]: print('  ', r[:6])
        return 0

    if rows is None: init_tab(sh, ws)
    n_list = len(allrows)
    if new:
        ws.update(range_name=f'A{len(rows or []) + 2}', values=new, value_input_option='RAW')
    fixes = [{'range': f'C{i + 2}', 'values': [[n]]} for i, n in fix_old]
    fixes += [{'range': f'A{i + 2}', 'values': [[RENAMED[r[0]]]]} for i, r in enumerate(rows or []) if r[0] in RENAMED]
    if fixes:                                                   # before the sort, rows are still where we read them
        ws.batch_update(fixes, value_input_option='RAW')
    gid = ws.id
    # weekly table: remember which weeks were folded (by their 'WE m.d' label), then rebuild it
    meta = sh.fetch_sheet_metadata({'fields': 'sheets(properties(sheetId,gridProperties),columnGroups)'})
    me = next(x for x in meta['sheets'] if x['properties']['sheetId'] == gid)
    ncol_grid = me['properties']['gridProperties']['columnCount']
    groups = me.get('columnGroups', [])
    top = (ws.get('1:1') or [[]])[0]
    folded = {}
    for g in groups:
        c = g['range'].get('startIndex', 0) - 1
        if BOX <= c < len(top) and str(top[c]).startswith('WE '): folded[str(top[c])] = bool(g.get('collapsed'))
    pre = [{'deleteDimensionGroup': {'range': g['range']}} for g in sorted(groups, key=lambda g: -g.get('depth', 1))]
    if ncol_grid < BOX + ncols:
        pre.append({'appendDimension': {'sheetId': gid, 'dimension': 'COLUMNS', 'length': BOX + ncols - ncol_grid}})
        ncol_grid = BOX + ncols
    pre.append({'updateDimensionProperties': {'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': BOX, 'endIndex': ncol_grid},
                                              'properties': {'hiddenByUser': False}, 'fields': 'hiddenByUser'}})
    sh.batch_update({'requests': pre})
    # Maud 2026-12-15: she filters the list (hides charges already reviewed). Lift the filter, sort, then put it
    # back over the whole list (new rows included) with her settings, so it keeps hiding what she hid.
    bf = next((x for x in sh.fetch_sheet_metadata({'fields': 'sheets(properties.sheetId,basicFilter)'})['sheets']
               if x['properties']['sheetId'] == gid), {}).get('basicFilter')
    if bf:
        bf = {**bf, 'range': {**bf['range'], 'sheetId': gid, 'startRowIndex': 0, 'endRowIndex': n_list + 1,
                              'startColumnIndex': 0, 'endColumnIndex': NCOL}}   # A:K: a sort from it moves the hidden columns too
        bf.pop('sortSpecs', None)                               # the list keeps its own order, newest first
        sh.batch_update({'requests': [{'clearBasicFilter': {'sheetId': gid}}]})
    req = [{'sortRange': {'range': {'sheetId': gid, 'startRowIndex': 1, 'endRowIndex': n_list + 1, 'startColumnIndex': 0, 'endColumnIndex': NCOL},
                          'sortSpecs': [{'dimensionIndex': 5, 'sortOrder': 'DESCENDING'}, {'dimensionIndex': 1, 'sortOrder': 'ASCENDING'},
                                        {'dimensionIndex': 3, 'sortOrder': 'DESCENDING'}]}},
           # weekly table: clear M.. and rewrite
           {'updateCells': {'range': {'sheetId': gid, 'startColumnIndex': BOX, 'endColumnIndex': ncol_grid},
                            'fields': 'userEnteredValue,userEnteredFormat'}}]
    sh.batch_update({'requests': req})
    ws.update(range_name=f'{col(BOX)}1', values=box, value_input_option='USER_ENTERED')

    rgb = lambda r, g, b: {'red': r, 'green': g, 'blue': b}
    rc = lambda r0, r1, c0, c1: {'sheetId': gid, 'startRowIndex': r0, 'endRowIndex': r1, 'startColumnIndex': c0, 'endColumnIndex': c1}
    fmt = lambda rng, f, fields: {'repeatCell': {'range': rng, 'cell': {'userEnteredFormat': f}, 'fields': f'userEnteredFormat({fields})'}}
    req = [fmt(rc(0, 1, 0, 8), {'backgroundColor': rgb(.13, .23, .38), 'textFormat': {'bold': True, 'foregroundColor': rgb(1, 1, 1)},
                                'horizontalAlignment': 'CENTER'}, 'backgroundColor,textFormat,horizontalAlignment'),
           fmt(rc(1, 5000, 3, 4), {'numberFormat': {'type': 'CURRENCY', 'pattern': '$#,##0.00;[Red]-$#,##0.00'}}, 'numberFormat'),
           fmt(rc(1, 5000, 5, 6), {'numberFormat': {'type': 'DATE', 'pattern': 'mm/dd/yy'}, 'horizontalAlignment': 'CENTER'}, 'numberFormat,horizontalAlignment'),
           fmt(rc(1, 5000, 1, 2), {'horizontalAlignment': 'CENTER'}, 'horizontalAlignment'),
           {'addConditionalFormatRule': {'index': 0, 'rule': {'ranges': [rc(1, 5000, 0, 8)], 'booleanRule': {
               'condition': {'type': 'CUSTOM_FORMULA', 'values': [{'userEnteredValue': f'=$E2="{DEL}"'}]},
               'format': {'backgroundColor': rgb(.96, .45, .45), 'textFormat': {'bold': True}}}}}},
           {'addConditionalFormatRule': {'index': 1, 'rule': {'ranges': [rc(1, 5000, 0, 8)], 'booleanRule': {
               'condition': {'type': 'CUSTOM_FORMULA', 'values': [{'userEnteredValue': f'=$E2="{UNS}"'}]},
               'format': {'backgroundColor': rgb(1, .8, .6), 'textFormat': {'bold': True}}}}}},
           {'setDataValidation': {'range': rc(1, 5000, 4, 5), 'rule': {
               'condition': {'type': 'ONE_OF_LIST', 'values': [{'userEnteredValue': c} for c in cats_all + [DEL] * (DEL not in cats_all)]},
               'showCustomUi': True, 'strict': False}}},
           fmt(rc(1, nrows, BOX + 1, BOX + ncols), {'numberFormat': {'type': 'CURRENCY', 'pattern': '$#,##0.00;[Red]-$#,##0.00'}}, 'numberFormat'),
           {'updateDimensionProperties': {'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': 8, 'endIndex': 11},
                                          'properties': {'hiddenByUser': True}, 'fields': 'hiddenByUser'}}]
    for c0, c1, px in ((0, 1, 150), (1, 2, 90), (2, 3, 300), (3, 4, 100), (4, 5, 230), (5, 6, 85), (6, 7, 120), (7, 8, 220),
                       (11, 12, 30), (BOX, BOX + 1, 260), (BOX + 1, BOX + ncols, 110)):
        req.append({'updateDimensionProperties': {'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': c0, 'endIndex': c1},
                                                  'properties': {'pixelSize': px}, 'fields': 'pixelSize'}})
    navy, light, wk, yel = rgb(.13, .23, .38), rgb(.85, .89, .95), rgb(1, .95, .8), rgb(1, .85, .4)
    req.append(fmt(rc(0, 1, BOX, BOX + ncols), {'backgroundColor': light, 'textFormat': {'bold': True}, 'horizontalAlignment': 'CENTER',
                                                'wrapStrategy': 'WRAP'}, 'backgroundColor,textFormat,horizontalAlignment,wrapStrategy'))
    req.append(fmt(rc(0, nrows, BOX, BOX + 1), {'textFormat': {'bold': True}}, 'textFormat'))
    req.append(fmt(rc(0, 1, BOX, BOX + 1), {'backgroundColor': navy, 'textFormat': {'bold': True, 'foregroundColor': rgb(1, 1, 1)}}, 'backgroundColor,textFormat'))
    req.append({'updateSheetProperties': {'properties': {'sheetId': gid, 'gridProperties': {'columnGroupControlAfter': False}},
                                          'fields': 'gridProperties.columnGroupControlAfter'}})
    # Maud 2026-12-07: borders on the list and on every weekly box
    ln = {'style': 'SOLID', 'color': rgb(.6, .6, .6)}
    no = {'style': 'NONE'}
    box_border = lambda rng, b: {'updateBorders': {'range': rng, 'top': b, 'bottom': b, 'left': b, 'right': b,
                                                    'innerHorizontal': b, 'innerVertical': b}}
    req.append(box_border(rc(0, n_list + 1, 0, 8), ln))
    req.append(box_border(rc(n_list + 1, 5000, 0, 8), no))          # rows deleted by hand leave no stray lines
    req.append(box_border(rc(0, nrows, BOX, BOX + ncols), ln))
    for k, we in enumerate(weeks):
        tc = BOX + 1 + 8 * k
        req.append(fmt(rc(0, 1, tc, tc + 1), {'backgroundColor': navy, 'textFormat': {'bold': True, 'fontSize': 11, 'foregroundColor': rgb(1, 1, 1)}},
                       'backgroundColor,textFormat'))
        req.append(fmt(rc(1, nrows, tc, tc + 1), {'backgroundColor': wk, 'textFormat': {'bold': True}}, 'backgroundColor,textFormat'))
        req.append({'updateBorders': {'range': rc(0, nrows, tc, tc + 1), 'left': {'style': 'SOLID_MEDIUM', 'color': navy}}})
        rng = {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': tc + 1, 'endIndex': tc + 8}
        req.append({'addDimensionGroup': {'range': rng}})
        label = f'WE {we.month}.{we.day}'
        shut = False if (k == 0 and '--expand-newest' in a) else folded.get(label, k > 0)   # new weeks: newest open, older folded
        if shut:
            req.append({'updateDimensionGroup': {'dimensionGroup': {'range': rng, 'depth': 1, 'collapsed': True}, 'fields': 'collapsed'}})
    req.append(fmt(rc(tr - 1, tr, BOX, BOX + ncols), {'backgroundColor': yel, 'textFormat': {'bold': True}}, 'backgroundColor,textFormat'))
    meta = sh.fetch_sheet_metadata({'fields': 'sheets(properties.sheetId,conditionalFormats)'})
    n_cf = len(next(x for x in meta['sheets'] if x['properties']['sheetId'] == gid).get('conditionalFormats', []))
    req = [{'deleteConditionalFormatRule': {'sheetId': gid, 'index': 0}} for _ in range(n_cf)] + req   # one rule, not one per run
    sh.batch_update({'requests': req})
    if bf: sh.batch_update({'requests': [{'setBasicFilter': {'filter': bf}}]})
    shade_days(sh, ws)
    mem['stamp'] = newest; mem['tids'] |= {r[8] for r in allrows if r[8]}; mem_write(sh, mem)
    if uns:
        print(f'UNSORTED: {len(uns)} row(s) with Category "{UNS}" — ask Maud where they go')
        for u in uns: print('  ', *u)
    _delivered()
    return 0


def _delivered():
    """The manifest schedule_config's verify reads (12/5: a clean 9 PM run sat
    open in #claudecorrections because nothing could confirm it delivered).
    Written only after the tab is current -- never on --dry-run."""
    from automations.shared import run_manifest
    run_manifest.mark_clean('raf_daily_expenses', kind='report')


if __name__ == '__main__':
    sys.exit(main())
