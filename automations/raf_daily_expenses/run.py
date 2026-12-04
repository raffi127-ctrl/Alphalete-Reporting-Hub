"""Raf Daily Expenses — rebuilds the "Daily Expenses" tab in Raf's Monthly PNL from his Tiller.

Maud 2026-12-04 (Loom): a DAILY view of every expense on Raf's cards / accounts.
  - One column per day, NEWEST DAY ON THE LEFT (col C), back to START.
  - Row 3 = TOTAL SPENT. Then per card ending -> category (Local Office / Recruiting /
    Org (Inv. Owners) / Raf MISC / Payroll & Fees / Unsorted) -> exact merchant lines
    (row groups, collapsed). Personal is folded into Raf MISC (Maud 2026-12-04).
  - Left out: ARS account 3966 and Airbnb account 3227 (money sent INTO 3966 from other
    accounts stays), card payments, transfers between Raf's own accounts, money coming in
    to the bank accounts.
  - Charges are sorted like the weekly PNL (classify.py: month-tab history + standing rules).
  - The whole tab is rewritten each run, so late-posting Tiller lines get picked up.

LEARNS MANUAL CHANGES: every merchant cell in col B carries a note
"auto: <card> | <original name> | <category>". Before rebuilding, the tab is read as left: a
line moved under another category, or renamed, is stored in the hidden tab
"Daily Expenses (memory)" (same card + merchant) and applied on every later run. A category
label typed by hand becomes a category. Private data stays in the Sheet, never in this repo.

Lucy 4 card raf_daily_expenses runs `--if-new` daily at 5:00 PM CT + a 9:00 PM catch-up
(Tiller's daily sync lands ~12-4 PM CT; Tiller's sheet clock is GMT): it only rebuilds when
Tiller has rows added since the last build.

    python -m automations.raf_daily_expenses.run [--if-new] [--since YYYY-MM-DD] [--dry-run] [--no-learn]
"""
from __future__ import annotations

import collections
import datetime as dt
import re
import sys

from automations.recruiting_report.fill import _client
from automations.raf_daily_expenses import classify as C

RAF = '1M2Vy2qo3N1AND1tVuKugtT_FizYw_6lBD3t2tcRLFYg'
TILLER = '10J8XiLg3HOEPuvd788wopPf-1fJlFCFkCo9B6CXck1Q'
TAB = 'Daily Expenses'
MEM = 'Daily Expenses (memory)'
START = '2026-11-30'
# card ending -> (classify account code, label). ARS 3966 + Airbnb 3227 left out on purpose.
CARDS = [('1909', 'CC 1909', 'Chase CC – Office'), ('1009', 'AMEX', 'Amex Platinum – Office'),
         ('5719', 'CC 5719', 'Chase CC – Org / Inv. Owners'), ('5289', 'CC 5289', 'Chase CC – Other'),
         ('0586', 'CC 0586', 'Chase CC – Raf (business)'), ('6468', 'CC 6468', 'Personal CC'),
         ('0049', 'BOFA', 'BofA Visa'), ('1096', 'B1096', 'Local Office bank'),
         ('0339', 'P0339', 'Personal bank'), ('5180', 'P5180', 'LTD bank')]
BANKS = {'B1096', 'P0339', 'P5180'}
CATS = ['Local Office', 'Recruiting', 'Org (Inv. Owners)', 'Raf MISC', 'Payroll & Fees', 'Unsorted (check)']
MISC = {'FOOD', 'SHOPPING', 'CAR & GAS', 'GROCERY STORES', 'PERSONAL EXPENSES', 'AMEX PERSONAL EXPENSES'}
PAY = {'PAYROLL', 'DIRECT DEPOSITS', 'BANK FEES', 'LTD'}
DROP = {'REMOVE', 'SAVINGS', 'OVERRIDES', 'ARS', 'REVENUE - STR C', 'EXPENSES - STR C'}


def pkey(s):
    return ' '.join(re.sub(r'[^A-Z ]', '', re.sub(r'\d', '', str(s).upper())).split())[:30].strip()


def okey(card, name):
    return f'{card}|{pkey(name)}'


def serial_date(v):
    return dt.date(1899, 12, 30) + dt.timedelta(days=int(v))


# ---------- memory tab (hidden) ----------
def mem_ws(sh):
    try:
        return sh.worksheet(MEM)
    except Exception:
        ws = sh.add_worksheet(MEM, rows=500, cols=3)
        sh.batch_update({'requests': [{'updateSheetProperties': {'properties': {'sheetId': ws.id, 'hidden': True}, 'fields': 'hidden'}}]})
        return ws


def mem_read(sh):
    v = mem_ws(sh).get('A1:C500')
    m = {'stamp': 0.0, 'cat': {}, 'name': {}}
    if v and len(v[0]) > 1:
        try: m['stamp'] = float(v[0][1])
        except ValueError: pass
    for r in v[3:]:
        r = (r + ['', '', ''])[:3]
        if r[0] in ('cat', 'name') and r[1]: m[r[0]][r[1]] = r[2]
    return m


def mem_write(sh, m):
    rows = [['Tiller last added (serial)', m['stamp'], 'Do not edit — Daily Expenses script memory (hidden tab).'],
            ['', '', ''], ['Type', 'Card|merchant', 'Value']]
    rows += [[t, kk, v] for t in ('cat', 'name') for kk, v in sorted(m[t].items())]
    ws = mem_ws(sh); ws.batch_clear(['A1:C500'])
    ws.update(range_name='A1', values=rows, value_input_option='RAW')


# ---------- data ----------
def pull_tiller(gc):
    v = gc.open_by_key(TILLER).worksheet('Transactions').get('B1:O20000', value_render_option='UNFORMATTED_VALUE')
    H = v[0]; I = {k: H.index(k) for k in ('Date', 'Description', 'Amount', 'Account #', 'Full Description', 'Date Added')}
    rows, newest = [], 0.0
    for r in v[1:]:
        r = r + [''] * (len(H) - len(r))
        if not isinstance(r[I['Date']], (int, float)): continue
        if isinstance(r[I['Date Added']], (int, float)): newest = max(newest, float(r[I['Date Added']]))
        try: amt = float(r[I['Amount']])
        except (TypeError, ValueError): continue
        rows.append(dict(date=serial_date(r[I['Date']]), acct4=str(r[I['Account #']]).zfill(4), desc=str(r[I['Description']]),
                         full=str(r[I['Full Description']]), amt=amt))
    return rows, newest


def bucket(x):
    sec = x['cat'].upper()
    if x['desc'] == 'SCI DD' or sec in DROP: return None
    if x['acct'] in BANKS and x['amt'] > 0: return None          # money coming in
    if sec.startswith('OFFICE EXPENSES'):
        return {'Fixed Exp': 'Local Office', 'RT': 'Local Office', 'Recruiting': 'Recruiting',
                'Inv. Owner': 'Org (Inv. Owners)'}.get(x['lcat'], 'Local Office')
    if sec in MISC or 'PERSONAL' in sec: return 'Raf MISC'
    if sec in PAY: return 'Payroll & Fees'
    return 'Unsorted (check)'


def detail(x):
    # exact merchant name; history names only add a memo (Zelle). Amazon keeps the plain bank name,
    # since a past month's 'AMAZON - <items>' name describes a different order.
    name = x['desc'] if 'AMAZON' in x['desc'].upper() else (x['name'] or x['desc'])
    return re.sub(r'\s+', ' ', str(name)).strip()[:60]


def build(gc, sh, tiller, since, mem):
    cards4 = {c for c, _, _ in CARDS}
    last = max(r['date'] for r in tiller if r['acct4'] in cards4)
    o = C.classify(tiller, C.history(sh), since, last)
    acct2card = {a: c for c, a, _ in CARDS}
    data = collections.defaultdict(float)     # (card, cat, detail, date) -> spend (+ = money out)
    names, unsorted = {}, []
    for x in o:
        if x['acct'] not in acct2card: continue
        cat = bucket(C.settle(x))
        if not cat: continue
        card = acct2card[x['acct']]; d = detail(x); kk = okey(card, d)
        cat = mem['cat'].get(kk, cat)
        data[(card, cat, d, x['date'])] += -x['amt']
        names[(card, d)] = mem['name'].get(kk, d)
        if cat == 'Unsorted (check)': unsorted.append((x['date'], card, d, x['amt']))
    for kk in [kk for kk, v in data.items() if abs(v) < .005]: del data[kk]   # refunds that cancel the same day
    days = [last - dt.timedelta(days=i) for i in range((last - since).days + 1)]   # newest first
    return data, days, names, unsorted


# ---------- learn ----------
def learn(sh, mem):
    g = sh.fetch_sheet_metadata({'ranges': f"'{TAB}'!A1:B1000", 'includeGridData': 'true',
                                 'fields': 'sheets.data.rowData.values(formattedValue,note)'})
    rows = g['sheets'][0]['data'][0].get('rowData', [])
    cat = None; found = []
    for r in rows[4:]:
        v = (r.get('values', []) + [{}, {}])[:2]
        a, b = (v[0].get('formattedValue') or '').strip(), (v[1].get('formattedValue') or '').strip()
        note = (v[1].get('note') or '').strip()
        if a: cat = None; continue
        if not b: continue
        m = re.match(r'auto:\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*)$', note)
        if not m: cat = b; continue                    # a category row (standard or typed by hand)
        c0, n0, cat0 = m.groups(); kk = okey(c0, n0)
        if cat and cat != cat0 and mem['cat'].get(kk) != cat:
            mem['cat'][kk] = cat; found.append(f'{c0} {n0}: {cat0} -> {cat}')
        if b != n0 and b != mem['name'].get(kk, n0):
            mem['name'][kk] = b; found.append(f'{c0} {n0}: renamed -> {b}')
    return found


# ---------- write ----------
def write(sh, data, days, names):
    D = [d.isoformat() for d in days]; n = len(D)
    rows, fmt, notes, groups = [], [], [], []

    def val(f):
        return [round(f(d), 2) if abs(f(d)) > .004 else '' for d in D]

    rows.append(['Date', ''] + [f"{x:%a} {x.month}/{x.day}" for x in days]); fmt.append('date')
    rows.append(['Card Ending', 'Expenses category'] + ['Amount'] * n); fmt.append('hdr')
    rows.append(['TOTAL SPENT', 'All cards (no ARS 3966, no Airbnb 3227)'] + val(lambda d: sum(v for kk, v in data.items() if kk[3] == d))); fmt.append('total')
    rows.append([''] * (n + 2)); fmt.append('')
    for card, _, label in CARDS:
        keys = [kk for kk in data if kk[0] == card]
        if not keys: continue
        c0 = len(rows)
        rows.append([card, label] + val(lambda d: sum(v for kk, v in data.items() if kk[0] == card and kk[3] == d))); fmt.append('card')
        for cat in CATS + sorted({kk[1] for kk in keys} - set(CATS)):
            dets = sorted({kk[2] for kk in keys if kk[1] == cat},
                          key=lambda t: -sum(v for kk, v in data.items() if kk[:3] == (card, cat, t)))
            if not dets: continue
            rows.append(['', cat] + val(lambda d: sum(v for kk, v in data.items() if kk[:2] == (card, cat) and kk[3] == d))); fmt.append('cat')
            s = len(rows)
            for t in dets:
                rows.append(['', '      ' + names.get((card, t), t)] + val(lambda d: data.get((card, cat, t, d), 0.0))); fmt.append('det')
                notes.append((len(rows) - 1, f'auto: {card} | {t} | {cat}'))
            groups.append((s, len(rows) - 1, 2))
        groups.append((c0 + 1, len(rows) - 1, 1))
        rows.append([''] * (n + 2)); fmt.append('')

    ws = sh.worksheet(TAB); gid = ws.id
    meta = sh.fetch_sheet_metadata({'includeGridData': False})
    old = next(s for s in meta['sheets'] if s['properties']['sheetId'] == gid)
    gp = old['properties']['gridProperties']
    req = [{'deleteDimensionGroup': {'range': {'sheetId': gid, 'dimension': 'ROWS', 'startIndex': g['range']['startIndex'], 'endIndex': g['range']['endIndex']}}}
           for g in sorted(old.get('rowGroups', []), key=lambda g: -g['depth'])]
    req += [{'updateCells': {'range': {'sheetId': gid}, 'fields': 'userEnteredValue,userEnteredFormat,note'}},
            {'unmergeCells': {'range': {'sheetId': gid}}},
            # rows inside collapsed groups stay hidden after the group is deleted and the layout shifts
            # between runs -> unhide everything before regrouping
            {'updateDimensionProperties': {'range': {'sheetId': gid, 'dimension': 'ROWS', 'startIndex': 0, 'endIndex': gp['rowCount']},
                                           'properties': {'hiddenByUser': False}, 'fields': 'hiddenByUser'}},
            {'updateSheetProperties': {'properties': {'sheetId': gid, 'gridProperties': {
                'rowCount': max(len(rows) + 20, 200, gp['rowCount']), 'columnCount': max(n + 4, gp['columnCount']),
                'frozenRowCount': 3, 'frozenColumnCount': 2}}, 'fields': 'gridProperties'}}]
    sh.batch_update({'requests': req})
    ws.update(range_name='A1', values=rows, value_input_option='RAW')

    rgb = lambda r, g, b: {'red': r, 'green': g, 'blue': b}
    STY = {'date': (rgb(.13, .23, .38), rgb(1, 1, 1), True), 'hdr': (rgb(.85, .89, .95), rgb(0, 0, 0), True),
           'total': (rgb(1, .85, .4), rgb(0, 0, 0), True), 'card': (rgb(.82, .91, .84), rgb(0, 0, 0), True),
           'cat': (rgb(.95, .95, .95), rgb(0, 0, 0), True), 'det': (None, rgb(.25, .25, .25), False)}
    req = [{'updateCells': {'range': {'sheetId': gid, 'startRowIndex': i, 'endRowIndex': i + 1, 'startColumnIndex': 1, 'endColumnIndex': 2},
                            'rows': [{'values': [{'note': t}]}], 'fields': 'note'}} for i, t in notes]
    for i, f in enumerate(fmt):
        if f not in STY: continue
        bg, fg, bold = STY[f]
        cell = {'textFormat': {'bold': bold, 'foregroundColor': fg, 'fontSize': 11 if f == 'total' else 10}}
        if bg: cell['backgroundColor'] = bg
        req.append({'repeatCell': {'range': {'sheetId': gid, 'startRowIndex': i, 'endRowIndex': i + 1, 'startColumnIndex': 0, 'endColumnIndex': n + 2},
                                   'cell': {'userEnteredFormat': cell}, 'fields': 'userEnteredFormat(backgroundColor,textFormat)'}})
    req += [{'repeatCell': {'range': {'sheetId': gid, 'startRowIndex': 2, 'endRowIndex': len(rows), 'startColumnIndex': 2, 'endColumnIndex': n + 2},
                            'cell': {'userEnteredFormat': {'numberFormat': {'type': 'CURRENCY', 'pattern': '$#,##0.00;[Red]-$#,##0.00'}, 'horizontalAlignment': 'RIGHT'}},
                            'fields': 'userEnteredFormat(numberFormat,horizontalAlignment)'}},
            {'repeatCell': {'range': {'sheetId': gid, 'startRowIndex': 0, 'endRowIndex': 2, 'startColumnIndex': 2, 'endColumnIndex': n + 2},
                            'cell': {'userEnteredFormat': {'horizontalAlignment': 'CENTER'}}, 'fields': 'userEnteredFormat.horizontalAlignment'}}]
    for a, b, px in ((0, 1, 95), (1, 2, 330), (2, n + 2, 110)):
        req.append({'updateDimensionProperties': {'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': a, 'endIndex': b},
                                                  'properties': {'pixelSize': px}, 'fields': 'pixelSize'}})
    for s, e, _ in sorted(groups, key=lambda g: g[2]):
        if e >= s: req.append({'addDimensionGroup': {'range': {'sheetId': gid, 'dimension': 'ROWS', 'startIndex': s, 'endIndex': e + 1}}})
    sh.batch_update({'requests': req})
    meta = sh.fetch_sheet_metadata({'includeGridData': False})
    cur = next(s for s in meta['sheets'] if s['properties']['sheetId'] == gid).get('rowGroups', [])
    req = [{'updateDimensionGroup': {'dimensionGroup': {'range': g['range'], 'depth': g['depth'], 'collapsed': g['depth'] == 2},
                                     'fields': 'collapsed'}} for g in cur]
    if req: sh.batch_update({'requests': req})


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    since = dt.date.fromisoformat(a[a.index('--since') + 1] if '--since' in a else START)
    dry = '--dry-run' in a
    gc = _client()
    if '--whoami' in a:
        # which Google account this box's Sheets token is (the token stores no email): a new protected
        # range lists its creator as editor. Makes one empty "whoami probe" sheet in this account's Drive.
        new = gc.http_client.request('post', 'https://sheets.googleapis.com/v4/spreadsheets',
                                     json={'properties': {'title': 'Sheets token whoami probe (safe to delete)'}}).json()
        r = gc.http_client.request('post', f"https://sheets.googleapis.com/v4/spreadsheets/{new['spreadsheetId']}:batchUpdate",
                                   json={'requests': [{'addProtectedRange': {'protectedRange': {'range': {'sheetId': 0}}}}]}).json()
        g = gc.http_client.request('get', f"https://sheets.googleapis.com/v4/spreadsheets/{new['spreadsheetId']}",
                                   params={'fields': 'sheets.protectedRanges.editors'}).json()
        print('SHEETS TOKEN ACCOUNT:', g)
        return 0
    sh = gc.open_by_key(RAF)
    tiller, newest = pull_tiller(gc)
    mem = mem_read(sh)
    if '--if-new' in a and newest <= mem['stamp']:
        print(f'no new Tiller rows since last build (last added {mem["stamp"]}) — nothing to do')
        return 0
    learned = [] if '--no-learn' in a else learn(sh, mem)
    data, days, names, unsorted = build(gc, sh, tiller, since, mem)
    if dry:
        for d in days[:7]: print(f'{d:%a %m/%d}  ${sum(v for kk, v in data.items() if kk[3] == d.isoformat()):,.2f}')
        print('learned (not saved):', learned); return 0
    write(sh, data, days, names)
    mem['stamp'] = newest; mem_write(sh, mem)
    if learned:
        print('LEARNED from manual changes:'); [print('  ', x) for x in learned]
    for d in days[:3]:
        print(f'{d:%a %m/%d}  ${sum(v for kk, v in data.items() if kk[3] == d.isoformat()):,.2f}')
    if unsorted:
        print(f'UNSORTED: {len(unsorted)} line(s) in "Unsorted (check)" — ask Maud where they go')
        for u in unsorted: print('  ', *u)
    return 0


if __name__ == '__main__':
    sys.exit(main())
