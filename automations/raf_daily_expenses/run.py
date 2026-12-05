"""Raf Daily Expenses — the "Daily Expenses" tab in Raf's Monthly PNL, fed from Raf's Tiller.

Maud 2026-12-04 (2nd Loom, replaces the first per-day matrix; mock = 'Sheet12'):
  LEFT  (A:H) one row per expense, newest first, like scrolling the bank app:
        Card used | Card Ending | What was spent | Amount | Category | Date | Who Purchased? | Notes
        Who Purchased? / Notes stay empty (people fill them). CATEGORY IS THE ULTIMATE TELL:
        the weekly totals go by the Category column, not by which card was used -- a card
        that doesn't match its category only means someone used the wrong card.
  RIGHT (M:U) one box per week (WE = Sunday), newest on top: each category's Total + Monday..
        Sunday, all SUMIFS formulas over the list, so a category changed by hand moves the money.
  Left out: ARS account 3966, Airbnb account 3227 (money sent INTO 3966 from other accounts
  stays), card payments, transfers between Raf's own accounts, money coming in.

NEW ROWS ONLY: each run appends the Tiller lines it hasn't written yet (Tiller transaction id,
hidden col I) and re-sorts A:K; rows already there are never rewritten, so hand edits stay.
LEARNS: hidden col J keeps the category the script gave; when a person changed a row's
category, the next charge from the same card + merchant (hidden col K) gets the person's
category. Private data stays in the Sheet, never in this public repo.

Lucy 4: LaunchAgent com.alphalete.raf-daily-expenses, 5:00 PM + 9:00 PM CT, `--if-new`.

    python -m automations.raf_daily_expenses.run [--if-new] [--since YYYY-MM-DD] [--dry-run] [--reset]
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
CARDS = {'1909': ('CC 1909', 'Perso Office CC'), '1009': ('AMEX', 'Amex - Perso Office'),
         '5719': ('CC 5719', 'ORG CC'), '5289': ('CC 5289', 'Split Office CC'),
         '0586': ('CC 0586', 'Hidalgo Lifestyle CC'), '6468': ('CC 6468', 'Personal CC'),
         '0049': ('BOFA', 'BofA - LTD'), '1096': ('B1096', 'Local Office bank'),
         '0339': ('P0339', 'Personal bank'), '5180': ('P5180', 'LTD bank')}
BANKS = {'B1096', 'P0339', 'P5180'}
LO, REC, PROMO, OWN, OWN_SEC = ('Local Office', 'Recruiting', 'Promotion', 'Money Sent to owners Not Security',
                                'Money sent to owners from Security')
MISC_CAT, PAY_CAT, UNS = 'Raf MISC / Personal', 'Payroll & Fees', 'Unsorted (check)'
# Maud's mock rows first (same order), then the extra ones so the day total adds up
CATS = [REC, LO, PROMO, OWN, OWN_SEC, MISC_CAT, PAY_CAT, UNS]
MISC = {'FOOD', 'SHOPPING', 'CAR & GAS', 'GROCERY STORES', 'PERSONAL EXPENSES', 'AMEX PERSONAL EXPENSES'}
PAY = {'PAYROLL', 'DIRECT DEPOSITS', 'BANK FEES', 'LTD'}
DROP = {'REMOVE', 'SAVINGS', 'OVERRIDES', 'ARS', 'REVENUE - STR C', 'EXPENSES - STR C'}
OLD_NAMES = {'Org (Inv. Owners)': OWN, 'Raf MISC': MISC_CAT, 'Personal': MISC_CAT}   # 1st-layout categories


def pkey(s):
    # full name (not cut short): 'ONLINE DOMESTIC WIRE TRANSFER to <payee>' must keep the payee
    return ' '.join(re.sub(r'[^A-Z ]', '', re.sub(r'\d', '', str(s).upper())).split())[:80].strip()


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


def learned(rows):
    """card|merchant -> category a PERSON set (Category differs from the script's), newest row wins."""
    out = {}
    for r in sorted(rows, key=lambda r: r[5] if isinstance(r[5], (int, float)) else 0):
        cat, auto, mk = str(r[4]).strip(), str(r[9]).strip(), str(r[10]).strip()
        if mk and cat and cat != auto: out[mk] = cat
    return out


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


def week_boxes(weeks):
    """Rows for col M.. : one box per week (newest first). Returns (values, style rows)."""
    out, sty = [], []
    D, E, F = '$D$2:$D$5000', '$E$2:$E$5000', '$F$2:$F$5000'
    for we in weeks:
        days = [we - dt.timedelta(days=6 - i) for i in range(7)]
        r0 = len(out) + 1                                     # 1-based sheet row of this box's title
        out.append([f'WE {we.month}.{we.day}'] + [''] * 8); sty.append(('title', r0))
        out.append(['', 'Total'] + [f'{d:%A} {d.month}.{d.day}' for d in days]); sty.append(('hdr', r0 + 1))
        first = r0 + 2
        for i, cat in enumerate(CATS):
            r = first + i
            dcells = [f'=SUMIFS({D},{E},$M{r},{F},DATE({d.year},{d.month},{d.day}))' for d in days]
            out.append([cat, f'=SUM(O{r}:U{r})'] + dcells)
        r = first + len(CATS)                                 # anything typed into Category that isn't listed
        out.append(['Other (category typed by hand)', f'=SUM(O{r}:U{r})'] +
                   [f'=ROUND(SUMIFS({D},{F},DATE({d.year},{d.month},{d.day}))-SUM({col(BOX + 2 + i)}{first}:{col(BOX + 2 + i)}{r - 1}),2)'
                    for i, d in enumerate(days)])
        r += 1
        out.append(['Total for the Day / Weekly', f'=SUM(O{r}:U{r})'] +
                   [f'=SUMIFS({D},{F},DATE({d.year},{d.month},{d.day}))' for d in days]); sty.append(('total', r))
        out.append([''] * 9)
    return out, sty


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    since = dt.date.fromisoformat(a[a.index('--since') + 1] if '--since' in a else START)
    dry = '--dry-run' in a
    gc = _client()
    sh = gc.open_by_key(RAF)
    tiller, newest = pull_tiller(gc)
    mem = mem_read(sh)
    ws = sh.worksheet(TAB)
    rows = None if '--reset' in a else read_list(ws)
    if '--if-new' in a and rows is not None and newest <= mem['stamp']:
        print(f'no new Tiller rows since last build (last added {mem["stamp"]}) — nothing to do')
        if not dry:
            _delivered()                     # the tab already holds everything Tiller has
        return 0
    have = {str(r[8]) for r in (rows or []) if str(r[8]).strip()} | (set() if rows is None else mem['tids'])
    teach = learned(rows or [])
    old = {k: OLD_NAMES.get(v, v) for k, v in mem['cat'].items()}          # keys cut at 30 chars (1st layout)          # 1st-layout moves, e.g. 0339|ZELLE PAYMENT TO SOSA
    cards4 = set(CARDS)
    last = max(r['date'] for r in tiller if r['acct4'] in cards4)
    o = C.classify(tiller, C.history(sh), since, last)
    acct2card = {v[0]: k for k, v in CARDS.items()}
    new, uns = [], []
    for x in o:
        if x['acct'] not in acct2card or not x.get('tid') or x['tid'] in have: continue
        cat = category(C.settle(x))
        if not cat: continue
        card = acct2card[x['acct']]; m = merchant(x); mk = f'{card}|{pkey(m)}'
        auto = cat
        cat = teach.get(mk) or old.get(f'{card}|{pkey(m)[:30].strip()}') or cat
        d = dt.date.fromisoformat(x['date'])
        new.append([CARDS[card][1], card, m, round(-x['amt'], 2), cat, to_serial(d), '', '', x['tid'], auto, mk])
        if cat == UNS: uns.append((x['date'], card, m, -x['amt']))
    allrows = (rows or []) + new
    dates = [serial_date(r[5]) for r in allrows if isinstance(r[5], (int, float))]
    first = min(dates + [since]); lastd = max(dates + [last])
    we_last = lastd + dt.timedelta(days=(6 - lastd.weekday()))
    weeks, we = [], we_last
    while we >= min(first, since):
        weeks.append(we); we -= dt.timedelta(days=7)
    box, sty = week_boxes(weeks)
    print(f'{len(new)} new row(s), {len(rows or [])} already on the tab; weeks {", ".join(f"{w.month}/{w.day}" for w in weeks)}')
    if dry:
        for r in new[:15]: print('  ', r[:6])
        return 0

    if rows is None: init_tab(sh, ws)
    n_list = len(allrows)
    if new:
        ws.update(range_name=f'A{len(rows or []) + 2}', values=new, value_input_option='RAW')
    gid = ws.id
    req = [{'sortRange': {'range': {'sheetId': gid, 'startRowIndex': 1, 'endRowIndex': n_list + 1, 'startColumnIndex': 0, 'endColumnIndex': NCOL},
                          'sortSpecs': [{'dimensionIndex': 5, 'sortOrder': 'DESCENDING'}, {'dimensionIndex': 1, 'sortOrder': 'ASCENDING'},
                                        {'dimensionIndex': 3, 'sortOrder': 'DESCENDING'}]}},
           # weekly boxes: clear M:U and rewrite
           {'updateCells': {'range': {'sheetId': gid, 'startColumnIndex': BOX, 'endColumnIndex': BOX + 9},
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
           {'setDataValidation': {'range': rc(1, 5000, 4, 5), 'rule': {
               'condition': {'type': 'ONE_OF_LIST', 'values': [{'userEnteredValue': c} for c in CATS]},
               'showCustomUi': True, 'strict': False}}},
           fmt(rc(0, len(box) + 1, BOX + 1, BOX + 9), {'numberFormat': {'type': 'CURRENCY', 'pattern': '$#,##0.00;[Red]-$#,##0.00'}}, 'numberFormat'),
           {'updateDimensionProperties': {'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': 8, 'endIndex': 11},
                                          'properties': {'hiddenByUser': True}, 'fields': 'hiddenByUser'}}]
    for c0, c1, px in ((0, 1, 150), (1, 2, 90), (2, 3, 300), (3, 4, 100), (4, 5, 230), (5, 6, 85), (6, 7, 120), (7, 8, 220),
                       (11, 12, 30), (BOX, BOX + 1, 260), (BOX + 1, BOX + 9, 120)):
        req.append({'updateDimensionProperties': {'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': c0, 'endIndex': c1},
                                                  'properties': {'pixelSize': px}, 'fields': 'pixelSize'}})
    for kind, r in sty:
        if kind == 'title':
            req.append(fmt(rc(r - 1, r, BOX, BOX + 9), {'backgroundColor': rgb(.13, .23, .38), 'textFormat': {'bold': True, 'fontSize': 11, 'foregroundColor': rgb(1, 1, 1)}},
                           'backgroundColor,textFormat'))
        elif kind == 'hdr':
            req.append(fmt(rc(r - 1, r, BOX, BOX + 9), {'backgroundColor': rgb(.85, .89, .95), 'textFormat': {'bold': True}, 'horizontalAlignment': 'CENTER'},
                           'backgroundColor,textFormat,horizontalAlignment'))
        else:
            req.append(fmt(rc(r - 1, r, BOX, BOX + 9), {'backgroundColor': rgb(1, .85, .4), 'textFormat': {'bold': True}}, 'backgroundColor,textFormat'))
    sh.batch_update({'requests': req})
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
