"""Sort Raf's Tiller lines into his Monthly PNL sections, the same way the weekly PNL does.

Port of the laptop-only weekly scripts (raf_hist / raf_classify / raf_rules / delink) so the
daily build can run on a Lucy. Every rule here is generic: anything person-specific (Maud's
manual moves / renames) lives in the hidden "Daily Expenses (memory)" tab, never in this
public repo.

history()  -> every past line from the month tabs: (account, section, name) + Local Office list
              categories. A new Tiller line takes the section most often used for the same
              description on the same account (then: same main word, then: any account).
classify() -> list of dicts: date, acct, desc, name, amt, cat (section), lcat (Local Office
              category), conf, full.
"""
from __future__ import annotations

import collections
import datetime as dt
import re

MONTH_TAB = re.compile(r'(January|February|March|April|May|June|July|August|September|October|November|December) 202[5-9]$')
ACCT = {'1096': 'B1096', '1909': 'CC 1909', '0586': 'CC 0586', '0049': 'BOFA', '1009': 'AMEX', '5289': 'CC 5289',
        '5180': 'P5180', '3966': 'B3966', '5719': 'CC 5719', '0339': 'P0339', '6468': 'CC 6468', '3227': 'P3227'}
SKIP = ('PAYMENT THANK YOU', 'PAYMENT TO CHASE CARD', 'MOBILE PAYMENT - THANK', 'ONLINE PAYMENT - THANK',
        'ORIG CO NAME:AMERICAN EXPRESS', 'ORIG CO NAME:CAPITAL ONE', 'ONLINE/MOBILE PAYMENT', 'APPLECARD GSBANK',
        'BANK OF AMERICA PAYMENT', 'AUTOPAY PAYMENT', 'PAYMENT RECEIVED', 'AMEX EPAYMENT', 'CHASE CREDIT CRD',
        'BA ELECTRONIC PAYMENT')
OWNER_ACH = ('Ambient', 'Bradford', 'Elevate', 'Kaizen', 'Logan', 'Luxe', 'Omnia', 'Peak', 'Rockstar', 'Sapphire', 'Zora',
             'Cyrion', 'LegacySpecialized', 'MissionIII', 'Newbern', 'NextHorizon', 'Azul', 'LegacyShore',
             'AeonSpecialized', 'AlphaleteMarketingGroup', 'SparkApproach', 'LMGConsulting', 'Indelible')
SHOP = ('AMAZON', 'WALMART', 'WM SUPERCENTER', 'SAMS CLUB', 'AT&T BRANDSHOP', 'ONKRON', 'TARGET', 'COSTCO',
        'HOME DEPOT', 'LOWES', 'BEST BUY', 'STAPLES', 'OFFICE DEPOT')

GENERIC = {'PAYMENT', 'PAYMENTS', 'ONLINE', 'TRANSFER', 'DEPOSIT', 'PURCHASE', 'DEBIT', 'CREDIT', 'CHECK',
           'ORIG', 'NAME', 'DESCR', 'ENTRY', 'RECURRING', 'MOBILE', 'BILL', 'AUTOPAY'}
_TLD = r'(?:com|net|org|co|us|ai|io|app|me|tv|biz|info|ly)'


def delink(s):
    """Remove web links: 'WWW.CVS.COM' -> 'CVS', 'ZOOM.COM ZOOM.US' -> 'ZOOM'."""
    out = []
    for tok in str(s).split():
        t = re.sub(r'^(https?://)', '', tok, flags=re.I).split('/')[0]
        m = re.match(r'^(?:[A-Za-z0-9\-]+\.)*?([A-Za-z0-9&\'\-]+)\.' + _TLD + r'$', t, flags=re.I)
        if m:
            base = m.group(1)
            if base.lower() in ('www', 'help', 'g', 'amzn', 'cc'): continue
            if any(o.upper().startswith(base.upper()) or base.upper().startswith(o.upper()) for o in out): continue
            out.append(base.upper() if tok.isupper() else base); continue
        out.append(tok)
    r = ' '.join(out).strip(' -*')
    return r or str(s)


def history(sh):
    """sh = gspread Spreadsheet of Raf's Monthly PNL."""
    tabs = [w.title for w in sh.worksheets() if MONTH_TAB.match(w.title)]
    res = sh.values_batch_get([f"'{t}'!A1:F5000" for t in tabs], params={'valueRenderOption': 'FORMULA'})['valueRanges']
    sec, lst = [], []
    for t, vr in zip(tabs, res):
        acct = cat = ''; inlist = False
        for row in vr.get('values', []):
            a, b, c, d, e = [str(x).strip() for x in (row + [''] * 6)[:5]]
            if b.upper() == 'LOCAL OFFICE EXPENSES' or a.upper() == 'LOCAL OFFICE EXPENSES': inlist = True; continue
            if inlist:
                if b and b != 'Description' and e: lst.append([t, b, c, d, e])
                continue
            if a: acct = a.replace('\n', ' ')
            if d.upper().startswith('=SUBTOTAL'): cat = b; continue
            if b and c: sec.append([t, acct, cat, b, c, d, e])
    return {'sec': sec, 'lst': lst}


def clean(f):
    f = re.sub(r'\s+', ' ', f).strip()
    m = re.match(r'ORIG CO NAME:(.*?)\s+ORIG ID', f)
    if m:
        n = m.group(1).strip()
        return 'SCI DD' if re.search(r'SCILL|SMARTCIRCLE|SMART CIRCLE', n, re.I) else n
    m = re.match(r'(Zelle payment (?:to|from)) (.*?)(?: JPM\w+| \d{6,}| [A-Z0-9]{10,}|$).*', f, re.I)
    if m:
        nm = m.group(2).strip(); nm = nm.title() if nm.isupper() else nm
        return f'{m.group(1).capitalize()} {nm}'
    m = re.search(r'ONLINE DOMESTIC WIRE TRANSFER.*?BEN:\s*(.*?)\s+(?:[A-Z]+ TX|FRISCO|DALLAS)', f)
    if m: return f'ONLINE DOMESTIC WIRE TRANSFER to {m.group(1).strip()}'
    m = re.match(r'(Online ACH Payment|Same-Day ACH Payment)\s*\d*\s*[Tt]o\s+(\S+)', f)
    if m: return f'{m.group(1)} {"To" if m.group(1).startswith("Online") else "to"} {m.group(2)}'
    m = re.search(r'FROM: (.*?)(?:,? INC\.?| LLC)?\s+REF:', f)
    if f.upper().startswith('REAL TIME TRANSFER') and m: return m.group(1).strip().upper()
    m = re.match(r'(Online Transfer (?:to|from)\s+(?:CHK|SAV))\s*\.\.\.(\d+)', f)
    if m: return f'{m.group(1)} ...{m.group(2)}'
    u = f.upper()
    for k, v in (('PAYPAL *INDEED', 'PAYPAL INDEED'), ('INDEED USI', 'Indeed'), ('INDEED JOBS', 'INDEED JOBS'),
                 ('AMAZON', 'AMAZON'), ('AMZN', 'AMAZON'), ('UBER *EATS', 'UBER EATS'), ('UBER EATS', 'UBER EATS'),
                 ('UBER *TRIP', 'UBER TRIP'), ('UBER TRIP', 'UBER TRIP'), ('DOORDASH', 'DOORDASH'),
                 ('APPLE.COM/BILL', 'APPLE BILL'), ('SQSP* INV', 'SQSP INV'), ('SQSP* DOMAIN', 'SQSP DOMAIN'),
                 ('SQSP* WEBSIT', 'SQSP WEBSIT'), ('SQSP* WORKSP', 'SQSP WORKSP'), ('ANTHROPIC', 'ANTHROPIC CLAUDE'),
                 ('JOBS2ME', 'JOBS2ME'), ('RUBIX', 'RUBIX'), ('ESTREAM', 'ESTREAM INC'), ('AIRBNB', 'AIRBNB'),
                 ('WALMART', 'WALMART'), ('KROGER', 'KROGER'), ('WHOLEFDS', 'WHOLEFDS'), ('CHICK-FIL-A', 'CHICK-FIL-A'),
                 ('RINGOVER', 'RINGOVER'), ('VENDING', 'Vending Machine'), ('CANTALOUPE', 'Vending Machine')):
        if k in u: return v
    f = re.sub(r'^(AplPay|TST\*|SQ \*|SP |PY \*|PAYPAL \*|IC\* |DD \*|BT\*DD \*)\s*', '', f, flags=re.I)
    f = re.sub(r'[#*]\S*', '', f); f = re.sub(r'\b\d[\d\-/]*\b', '', f)
    return re.sub(r'\s+[A-Z]{2}$', '', f.strip()).strip().upper()


def key(s):
    s = re.split(r' - ', s)[0].upper(); s = re.sub(r'[^A-Z0-9 ]', ' ', s); w = s.split()
    if w[:2] == ['ZELLE', 'PAYMENT']: return ' '.join(w[:5])
    if w[:1] in (['ONLINE'], ['SAME']): return ' '.join(w[:6])
    return ' '.join(w[:2])


def rules(x):
    """Standing rules from the weekly reviews (raf_rules.py), generic ones only."""
    d, a = x['desc'], x['acct']
    if re.match(r'Online Transfer (to|from) (CHK|SAV)', d) and not (a == 'P0339' and 'to SAV' in d) \
            and not (a == 'B1096' and '3966' in d) and not (a == 'B3966' and '1096' in d):
        return dict(sec='REMOVE', cat='')
    if a == 'B1096' and re.match(r'Online Transfer to CHK \S*3966', d) and round(abs(x['amt']), 2) in (2395.0, 3245.0):
        return dict(sec='OFFICE EXPENSES', cat='Recruiting', name=re.sub(r'\s*-\s*ARS.*$', '', d) + ' - ARS Interviewers')
    if 'APTEL' in d.upper() and a == 'B1096':
        mm = re.search(r'CO ENTRY DESCR:\s*(\w+)', x.get('full', '')); c = (mm.group(1) if mm else '').upper()
        if c in ('APX', 'APE'): return dict(sec='PAYROLL', cat='', name='APEX PAYROLL FEE')
        if c == 'BIS': return dict(sec='OFFICE EXPENSES', cat='Recruiting', name='BETTER IMAGE SOLUTIONS - CAM')
    if a == 'CC 0586' and 'AMAZON' in d.upper(): return dict(sec='SHOPPING', cat='')
    if a == 'CC 1909' and 'INDEED' in d.upper(): return dict(sec='OFFICE EXPENSES', cat='Inv. Owner')
    if a == 'P0339' and 'to SAV' in d: return dict(sec='SAVINGS', cat='')
    if re.match(r'Zelle payment from', d, re.I) and a in ('B1096', 'P5180') and abs(x['amt']) <= 500:
        return dict(sec='OFFICE EXPENSES', cat='Fixed Exp')
    if re.match(r'(Online|Same-Day) ACH Payment', d) and a == 'B1096' and any(k.lower() in d.lower() for k in OWNER_ACH):
        return dict(sec='OFFICE EXPENSES', cat='Inv. Owner')
    if a == 'B3966' and x['conf'] != 'acct': return dict(sec='ARS', cat='')
    if 'FEDWIRE' in d.upper() or 'SMART CIRCLE' in d.upper(): return dict(sec='REMOVE', cat='')
    return None


def classify(tiller, hist, lo: dt.date, hi: dt.date):
    """tiller = list of dicts with date (date), acct4, desc, full, amt."""
    sec = collections.defaultdict(collections.Counter); secany = collections.defaultdict(collections.Counter); names = {}
    for r in hist['sec']:
        a = r[1].split('(')[0].strip(); k = key(r[3])
        sec[(a, k)][r[2]] += 1; secany[k][(a, r[2])] += 1; names.setdefault((a, k), r[3])
    lst = collections.defaultdict(collections.Counter)
    for r in hist['lst']: lst[key(r[1])][r[4]] += 1
    out = []
    for r in tiller:
        if not (lo <= r['date'] <= hi) or r['acct4'] not in ACCT: continue
        f = r['full'] or r['desc']
        if any(s in f.upper() for s in SKIP): continue
        c = clean(f); k = key(c); a = ACCT[r['acct4']]
        s = sec.get((a, k)); conf = 'acct' if s else ''
        if not s:   # a past description on this account whose main word is inside the bank text
            U = re.sub(r'[^A-Z0-9 ]', ' ', f.upper()); best = None
            for (aa, kk), cnt in sec.items():
                if aa != a: continue
                if kk.split()[0] in ('ZELLE', 'ONLINE', 'SAME', 'CHECK', 'DEPOSIT', 'ALPHALETE', 'DOORDASH', 'UBER',
                                     'GOOGLE', 'IRVING', 'SOUTH', 'FLOWERS', 'PAYPAL'): continue
                if re.match(r'(FEDWIRE|CHECK|REAL TIME|ZELLE|ONLINE|SAME-DAY)', f.upper()): continue
                # generic words would tie unrelated lines together ('ATT ... ENTRY DESCR:PAYMENT' matched
                # 'ACH Payment To LMGConsultingInc'), so the matching word must be a real name
                w = [x for x in kk.split() if len(x) >= 4 and x not in GENERIC]
                if w and re.search(r'\b' + re.escape(w[0]) + r'\b', U):
                    if not best or sum(cnt.values()) > sum(best[1].values()): best = (kk, cnt)
            if best: s = best[1]; conf = 'acct~'; k = best[0]
        if not s:
            alt = secany.get(k)
            if alt: conf = 'other-acct'; s = collections.Counter({x[1]: n for x, n in alt.items()})
        lc = lst.get(k)
        out.append(dict(tid=r.get('tid', ''), date=r['date'].isoformat(), acct=a, desc=delink(c), name=names.get((a, k), c), amt=r['amt'],
                        cat=s.most_common(1)[0][0] if s else '', conf=conf,
                        lcat=lc.most_common(1)[0][0] if lc else '', full=f[:90]))
    return out


def settle(x):
    """Rules on top of the history guess (raf_prep.py order). Returns x with cat / lcat final."""
    if x['conf'] != 'acct':
        r = rules(x)
        if r: x.update(cat=r['sec'], lcat=r['cat'], conf='rule'); x['name'] = r.get('name', x['name'])
    if x['conf'] in ('', 'other-acct', 'acct~'):
        if re.search(r'TURKISH|COPA|AMERICAN AIR|UNITED AIR|SOUTHWEST|SPIRIT AIR|DELTA AIR', x['desc'].upper()):
            x.update(cat='OFFICE EXPENSES', lcat='RT', conf='rule')
        elif x['acct'] == 'P0339' and x['desc'].upper().startswith('ZELLE PAYMENT TO'):
            x.update(cat='PERSONAL EXPENSES', lcat='', conf='rule')
    if x['lcat'] == 'R&R': x['lcat'] = 'RT'
    if x['acct'] == 'CC 5719' and x['lcat'] == 'Fixed Exp' and any(s in x['desc'].upper() for s in SHOP):
        x['lcat'] = 'Inv. Owner'
    x['cat'] = re.sub(r'\s*-\s*(personal|to share)\s*$', '', x['cat'], flags=re.I)
    return x
