"""Raf month tab, new layout (Maud 2026-12-17, December 2026 on) -- re-sort by Daily Expenses category.

Each account's sections = the 'Daily Expenses' categories, looked up per row (card + date + amount; ledger
lines by 'SEC'). Kept apart: PAYROLL / BANK FEES (DE 'Payroll & Fees' split by the row's old section),
DIRECT DEPOSITS, OVERRIDES, ARS (3966), STR C (3227). LTD accounts (0049, 5180) + Food / Car & Gas /
Shopping / Grocery / Personal / Savings -> RAF MISC / PERSONAL. One board at the bottom (a row per
category, WE columns), Maudy bonus block, and a hidden block with the old 7 numbers for Running TOTALS 2026.
Hidden column M = week tag of each row ('WE 12.13'); the WE columns are rebuilt from it (latest week =
month total minus earlier weeks, live), so moving a row to another category keeps the weeks right.

    python -m automations.raf_month_layout.run                       # scheduled: every new-layout month tab
                                                                     # (this + last month), rewrite only if changed
    python -m automations.raf_month_layout.run --tab "December 2026" --add wk.json --week "WE 12.20"   # weekly fill
    flags: --dry-run (print only)   --force (rewrite even if nothing changed)   --open (leave groups open)

Runs right after automations.raf_daily_expenses.run in deploy/raf_daily_expenses.sh (Lucy 4, 5 PM + 9 PM CT),
so Maud's category changes on Daily Expenses show on the month tab the same evening.
Private data (names, amounts) only ever lives in the Sheet, never in this repo.
"""
import sys, re, json, datetime, collections
from automations.recruiting_report.fill import _client
from gspread.utils import rowcol_to_a1
RAF='1M2Vy2qo3N1AND1tVuKugtT_FizYw_6lBD3t2tcRLFYg'
MONTHS=['January','February','March','April','May','June','July','August','September','October','November','December']
norm=lambda s: re.sub(r'\s+',' ',str(s)).strip().upper()
num=lambda s: round(float(s),2) if isinstance(s,(int,float)) and not isinstance(s,bool) else None
serial=lambda iso:(datetime.date(*map(int,iso.split('-')))-datetime.date(1899,12,30)).days
ORDER=['DIRECT DEPOSITS','OVERRIDES','RECRUITING','LOCAL OFFICE','PROMOTION','ORG','CLAUDE/AI/LUCY','AT&T GEAR',
       'MONEY SENT TO OWNERS NOT SECURITY','MONEY SENT TO OWNERS FROM SECURITY','PAYROLL','BANK FEES','RAF MISC / PERSONAL',
       'ARS','REVENUE - STR C','EXPENSES - STR C']
KEEP={'DIRECT DEPOSITS','OVERRIDES','ARS','REVENUE - STR C','EXPENSES - STR C'}
PERSONAL={'LTD','FOOD','CAR & GAS','SHOPPING','GROCERY STORES','PERSONAL EXPENSES','SAVINGS','RAF MISC / PERSONAL'}
REQ={'1096':['DIRECT DEPOSITS','OVERRIDES','PAYROLL','BANK FEES'],'3966':['ARS'],'3227':['REVENUE - STR C','EXPENSES - STR C']}
LTD={'0049','5180'}
SHOW={'REVENUE - STR C':'Revenue - STR C','EXPENSES - STR C':'Expenses - STR C'}
BOARD=[('Recruiting','RECRUITING'),('Local Office','LOCAL OFFICE'),('Promotion','PROMOTION'),
       ('Money Sent to owners Not Security','MONEY SENT TO OWNERS NOT SECURITY'),('Money sent to owners from Security','MONEY SENT TO OWNERS FROM SECURITY'),
       ('AT&T Gear','AT&T GEAR'),('Claude/AI/Lucy','CLAUDE/AI/LUCY'),('Org','ORG'),
       ('Payroll','PAYROLL'),('Fees','BANK FEES'),('Direct Deposits','DIRECT DEPOSITS'),('Overrides','OVERRIDES'),
       ('Raf MISC / Personal','RAF MISC / PERSONAL'),('STR Carrollton','*STR C'),('ARS','ARS')]
NBUS=12          # first 12 = Business (Maud's bonus categories + AT&T Gear) -> 'Business Subtotal' row after them (Maud 2026-12-17)
SUBT='BUSINESS TOTAL'
PARENTS='Parents (info, not in TOTAL)'
# Maud's bonus base (Maud 2026-12-17): these board categories only (not Raf MISC / Personal, AT&T Gear, STR, ARS)
BONUS=['Recruiting','Local Office','Promotion','Money Sent to owners Not Security','Money sent to owners from Security',
       'Claude/AI/Lucy','Org','Payroll','Fees','Direct Deposits','Overrides']
grab=lambda w,rng,n,how='FORMULA': [(r+['']*n)[:n] for r in w.get(rng,value_render_option=how)]
cardof=lambda lab: (lambda m: {'AMEX':'1009','BOFA':'0049'}.get(m.group(),m.group()) if m else None)(re.search(r'\d{4}|AMEX|BOFA',str(lab)))
def same(a,b):
    if isinstance(a,str) and isinstance(b,str): a,b=(re.sub(r'([A-Z]+)(\d+):\1\2\b',r'\1\2',x) for x in (a,b))
    fa,fb=num(a),num(b)
    if fa is not None or fb is not None:
        try: return round(float(a or 0),2)==round(float(b or 0),2)
        except Exception: return False
    return str(a).strip()==str(b).strip()


def build(sh, TAB, ADD=(), WEEK=None, DEST=None, GO=True, FORCE=False, OPEN=False, D=None):
    DEST=DEST or TAB
    src=sh.worksheet(TAB)
    grab=lambda w,rng,n,how='FORMULA': [(r+['']*n)[:n] for r in w.get(rng,value_render_option=how)]
    v=grab(src,f'A1:P{src.row_count}',16); vu=grab(src,f'A1:P{src.row_count}',16,'UNFORMATTED_VALUE')
    cardof=lambda lab: (lambda m: {'AMEX':'1009','BOFA':'0049'}.get(m.group(),m.group()) if m else None)(re.search(r'\d{4}|AMEX|BOFA',str(lab)))

    # ---------- parse (old or new layout) ----------
    end=next(i for i,r in enumerate(v) if i>2 and (norm(r[3]) in ('TOTAL LOSS','CATEGORY') or norm(r[1]) in ('LOCAL OFFICE EXPENSES','CATEGORY') or norm(r[2]) in ('CATEGORY','TOTAL LOSS')))
    accts=[]; items=[]; acct=None
    for i,r in enumerate(v[:end]):
        row=i+1
        if row<3: continue
        if str(r[0]).strip(): acct=dict(label=r[0],card=cardof(r[0])); accts.append(acct)
        f=str(r[3])
        if f.upper().startswith('=SUBTOTAL'):
            m=re.search(r'D(\d+)(?::D(\d+))?',f,re.I); s=int(m.group(1)); e=int(m.group(2) or s)
            for x in range(s,e+1):
                q=v[x-1]
                if str(q[1]).strip(): items.append(dict(acct=acct['card'],old=norm(r[1]),b=q[1],c=q[2],d=q[3],e=q[4],rest=q[5:12],row=x,tag=str(q[12]).strip(),ud=vu[x-1][3],ue=vu[x-1][4]))
    # old board header (weeks + #weeks)
    bh=next((i for i,r in enumerate(v) if (str(r[4]).strip()=='Profits' and norm(r[13])=='#WEEKS') or ('CATEGORY' in (norm(r[1]),norm(r[2])) and norm(r[4])=='TOTAL')),None)
    WEEKS=([str(x).strip() for x in (v[bh][6:11] if 'CATEGORY' in (norm(v[bh][1]),norm(v[bh][2])) else v[bh][7:12])] if bh is not None else [])
    mm=re.match(r'([A-Za-z]+) (\d{4})$',DEST)
    if mm and mm.group(1) in MONTHS:     # weeks of the month = its Sundays ('WE 12.6' ...), not whatever the header says
        d0=datetime.date(int(mm.group(2)),MONTHS.index(mm.group(1))+1,1)
        WEEKS=[f'WE {d.month}.{d.day}' for d in (d0+datetime.timedelta(k) for k in range(31)) if d.month==d0.month and d.weekday()==6]
    NWEEKS=v[bh][14] if bh is not None else 1
    OLDWK={}
    if bh is not None and norm(v[bh][3])=='CATEGORY':
        for r in v[bh+1:bh+40]:
            OLDWK[str(r[3]).strip()]=list(r[7:12])
            if norm(r[3])=='TOTAL': break
    wk5=lambda lab: (OLDWK.get(lab,[])+['']*5)[:5]
    for t in ADD:
        items.append(dict(acct=cardof(t['acct']),old=norm(t['sec']),b=t['name'],c=serial(t['date']),
                          d=t['amt'] if t['amt']>0 else '',e=-t['amt'] if t['amt']<0 else '',rest=['']*7,row=None,tag=WEEK or '',ud=t['amt'] if t['amt']>0 else 0,ue=-t['amt'] if t['amt']<0 else 0))

    # ---------- Daily Expenses categories ----------
    if D is None: D=grab(sh.worksheet('Daily Expenses'),'A2:K6000',11,'UNFORMATTED_VALUE')
    idx=collections.defaultdict(list)
    for k,x in enumerate(D):
        if isinstance(x[5],(int,float)) and num(x[3]) is not None: idx[(str(x[1]).zfill(4) if str(x[1]).isdigit() else str(x[1]),num(x[3]))].append(k)
    used=set()
    def amt(t):
        d,e=num(t['d']),num(t['e'])
        if e is not None and e!=0: return e
        if d is not None: return -d
        try: return round(eval(str(t['e']).lstrip('=')),2) if str(t['e']).startswith('=') else (-round(eval(str(t['d']).lstrip('=')),2) if str(t['d']).startswith('=') else None)
        except Exception: return None
    def lookup(t):
        a=amt(t); c=t['c']
        if a is None or not isinstance(c,(int,float)): return None
        for card,tol in ((t['acct'],0),('SEC',0),(t['acct'],3),('SEC',7)):
            hit=[k for k in idx.get((card,a),[]) if k not in used and abs(int(D[k][5])-int(c))<=tol]
            if card=='SEC' and tol: hit=[k for k in hit if norm(D[k][2]).split(' - ')[0]==norm(t['b']).split(' - ')[0]]
            if hit: used.add(hit[0]); return D[hit[0]][4]
        return None
    flags=[]
    for t in items:
        o=t['old']; cat=None if o in KEEP else lookup(t)
        if o in KEEP: s=o
        elif norm(t['b']).startswith('ZELLE PAYMENT FROM') and (amt(t) or 0)<0 and -amt(t)<=500:
            s='AT&T GEAR'          # reps paying Raf back for gear, usually $15/$30 (Maud 2026-12-17)
        elif t['acct'] in LTD: s='RAF MISC / PERSONAL'
        elif cat and cat not in ('To Delete','Unsorted (check)'):
            s=('BANK FEES' if o=='BANK FEES' else 'PAYROLL') if cat=='Payroll & Fees' else norm(cat)
        elif o in PERSONAL: s='RAF MISC / PERSONAL'
        elif o in ('PAYROLL','BANK FEES') or o in ORDER: s=o
        else:
            n=norm(t['b'])
            s=('PAYROLL' if "BONUS CHECK" in n else 'MONEY SENT TO OWNERS NOT SECURITY' if n.startswith('CHECK #') else 'LOCAL OFFICE')
            flags.append((t['acct'],t['b'],t['c'],amt(t),o,'->',s,'(not on Daily Expenses)' if not cat else f'(Daily Expenses says {cat})'))
        t['sec']=s
    # ---------- layout ----------
    rows=[]; groups=[]; merges=[]; caps=[]; fmt=collections.defaultdict(list)
    r=3
    order_acct=[a['card'] for a in accts]
    for a in accts:
        mine=[t for t in items if t['acct']==a['card']]
        secs=list(dict.fromkeys(REQ.get(a['card'],[])+[t['sec'] for t in mine]))
        secs.sort(key=lambda s: ORDER.index(s) if s in ORDER else 99)
        if not secs: secs=['LOCAL OFFICE']
        first=r
        for s in secs:
            its=[t for t in mine if t['sec']==s]
            if s!='OVERRIDES': its.sort(key=lambda t: -(t['c'] if isinstance(t['c'],(int,float)) else -1))
            h=r; si=h+1; ei=h+len(its)+1   # + one spare row
            rows.append((h,[a['label'] if h==first else '',SHOW.get(s,s),'',f'=SUBTOTAL(9,D{si}:D{ei})',f'=SUBTOTAL(9,E{si}:E{ei})']+['']*7))
            fmt['acct' if h==first else 'sec'].append(h)
            for k,t in enumerate(its):
                if 'BONUS CHECK' in norm(t['b']): t['e']='=IF(E{MT}<0,0,E{MT})'
                rows.append((si+k,['',t['b'],t['c'],t['d'],t['e']]+list(t['rest'])+[t['tag']]))
                if s=='OVERRIDES' and norm(t['b']).startswith('CAPTAIN OVERRIDES'): caps.append(si+k); t['cap']=True
            fmt['item']+=list(range(si,ei+1))
            groups.append((si,ei)); r=ei+1
            if s=='DIRECT DEPOSITS': dd=h
        merges.append((first,r-1))
    end=r-1
    sub=''.join(f'-D{c}' for c in caps)
    rows=[(n,(x[:3]+[x[3]+sub]+x[4:5]+['took off Captain Overrides']+x[6:]) if n==dd else x) for n,x in rows]
    B=f'$B$3:$B${end}'
    # ---------- week columns from the hidden week tags (col M) ----------
    fv=lambda x: x if isinstance(x,(int,float)) and not isinstance(x,bool) else 0
    tagged=[WEEKS.index(t['tag']) for t in items if t['tag'] and t['tag'] in WEEKS]
    latest=max(tagged) if tagged else 0
    NWEEKS=latest+1
    for t in items: t['wk']=WEEKS.index(t['tag']) if t['tag'] and t['tag'] in WEEKS else latest
    def wsum(key,j):
        secs={x for x in ORDER if x.endswith('STR C')} if key=='*STR C' else {key}
        tot=sum(fv(t['ud'])-fv(t['ue']) for t in items if t['sec'] in secs and t['wk']==j)
        if key=='DIRECT DEPOSITS': tot-=sum(fv(t['ud']) for t in items if t.get('cap') and t['wk']==j)
        return round(tot,2)
    WKV={lab:[wsum(key,j) for j in range(latest)] for lab,key in BOARD}
    WKV['TOTAL']=[round(sum(WKV[lab][j] for lab,_ in BOARD),2) for j in range(latest)]
    col=lambda j: rowcol_to_a1(1,7+j)[:-1]          # week j -> G, H, I ...
    def wk5(lab,row):
        cols=WKV[lab]+[f'=E{row}'+''.join(f'-{col(j)}{row}' for j in range(latest))]
        return (cols+['']*5)[:5]
    # board (Maud 2026-12-17): category merged B:D | TOTAL | Weekly AVG | one column per week. No Profits/Expenses, no Parents.
    b0=end+3; hb=b0+4; br=hb+1; R={}      # b0 = Total Loss / Profit / TOTAL box, on top of the board (Maud 2026-12-17)
    m0=hb+len(BOARD)+5; L0=m0+10; NW=f'$G${L0+13}'
    board=[(hb,['','','Category','','TOTAL','Weekly AVG']+(WEEKS+['']*5)[:5])]
    WKV[SUBT]=[round(sum(WKV[lab][j] for lab,_ in BOARD[:NBUS]),2) for j in range(latest)]
    for k,(lab,key) in enumerate(BOARD):
        R[lab]=br; board.append((br,['','',lab,'',f'=SUMIF({B},"{key}",$D$3:$D${end})-SUMIF({B},"{key}",$E$3:$E${end})',f'=IFERROR(E{br}/{NW},0)']+wk5(lab,br))); br+=1
        if k==NBUS-1:
            R[SUBT]=br; board.append((br,['','',SUBT,'',f'=SUM(E{hb+1}:E{br-1})',f'=IFERROR(E{br}/{NW},0)']+wk5(SUBT,br))); br+=1
    cats=','.join(f'E{R[lab]}' for lab,_ in BOARD)
    R['TOTAL']=br; board.append((br,['','','OVERALL TOTAL','',f'=SUM({cats})',f'=IFERROR(E{br}/{NW},0)']+wk5('TOTAL',br)))
    # Maud's bonus block (same math as before, fed by the hidden block)
    maud=[(m0,['','',"MAUDY'S BONUS"]),
          (m0+1,['','',SUBT,'',f'=E{R[SUBT]}']),(m0+2,['','','Maudy - Bonus %','',0.025]),   # base = Business Total (Maud 2026-12-17)
          (m0+3,['','','Maudy - Pay','',f'=E{m0+1}*E{m0+2}']),(m0+4,['','','Maudy - Payroll Tax','',0]),
          (m0+5,['','','Maudy - Total','',f'=SUM(E{m0+3}:E{m0+4})']),
          (b0,['','','Total Loss','',f'=E{L0+10}']),(b0+1,['','','Total Profit','',f'=E{L0+11}']),(b0+2,['','','TOTAL','',f'=E{L0+12}'])]
    E_=lambda lab: f'E{R[lab]}'; PP=f'G{L0+15}'
    leg=[(L0,['','','','Running TOTALS feed (old categories, hidden)']),
         (L0+1,['','','','Local Office/ORG','','',f"={E_('TOTAL')}-{E_('Raf MISC / Personal')}-{E_('STR Carrollton')}-{E_('ARS')}+{PP}"]),
         (L0+2,['','','','Parents','','',f'=-{PP}']),(L0+3,['','','','LTD','','',0]),(L0+4,['','','','STR- Carrollton','','',f"={E_('STR Carrollton')}"]),
         (L0+5,['','','','Personal','','',f"={E_('Raf MISC / Personal')}"]),(L0+6,['','','','ARS','','',f"={E_('ARS')}"]),(L0+7,['','','','Donations','','',0]),
         (L0+8,['','','','Totals','','',f'=SUM(G{L0+1}:G{L0+7})']),
         (L0+10,['','','','Total Loss',f'=SUBTOTAL(9,E3:E{end})']),(L0+11,['','','','Total Profit',f'=SUBTOTAL(9,D3:D{end}){sub}']),(L0+12,['','','','TOTAL',f'=E{L0+11}-E{L0+10}']),
         (L0+13,['','','','# Weeks','','',NWEEKS]),(L0+14,['','','','Parents weekly','','',2016]),(L0+15,['','','','Parents pay','','',f'=G{L0+13}*G{L0+14}'])]
    LAST=L0+15
    rows=[(n,[c.replace('{MT}',str(m0+5)) if isinstance(c,str) else c for c in x]) for n,x in rows]
    print(f'items {len(items)}  data rows 3..{end}  board {hb}..{br}  maudy {m0}  legacy {L0}..{LAST}  captains {caps}')
    print('sections:',collections.Counter((t['acct'],t['sec']) for t in items))
    print('placed without a Daily Expenses category:'); [print('  ',*f) for f in flags]
    newlay=bh is not None and 'CATEGORY' in (norm(v[bh][1]),norm(v[bh][2]))
    if newlay and not FORCE and DEST==TAB:
        want=rows+board
        diff=[(n,j) for n,x in want for j,c in enumerate(x) if not same(c,v[n-1][j] if n-1<len(v) else '')]
        diff+=[(n,0) for n in range(end+1,hb) if any(str(c).strip() for c in v[n-1][:13])]
        if not diff:
            print(TAB,': no change'); return False
        print(TAB,': cells that change',len(diff),diff[:8])
    if not GO: return False

    # ---------- write ----------
    if DEST!=TAB:
        names=[w.title for w in sh.worksheets()]
        if DEST in names: raise SystemExit(f'{DEST} exists')
        ws=src.duplicate(insert_sheet_index=names.index(TAB),new_sheet_name=DEST)
    else: ws=src
    sid=ws.id; OLDN=ws.row_count
    def T(r0): return {'sheetId':sid,'startRowIndex':r0-1,'endRowIndex':r0}
    # templates: old row formats parked below everything
    tpl={'acct':3,'sec':next(t['row'] for t in items if t['row'] and t['old']=='DIRECT DEPOSITS')-1,'item':4}
    need=max(LAST+20,OLDN); park=need+1; keys=list(tpl)
    reqs=[{'appendDimension':{'sheetId':sid,'dimension':'ROWS','length':need-OLDN+len(keys)}}] if need-OLDN+len(keys)>0 else []
    reqs+=[{'copyPaste':{'source':{**T(tpl[k]),'startColumnIndex':0,'endColumnIndex':16},'destination':{**T(park+j),'startColumnIndex':0,'endColumnIndex':16},'pasteType':'PASTE_FORMAT'}} for j,k in enumerate(keys)]
    sh.batch_update({'requests':reqs})
    md=sh.fetch_sheet_metadata(params={'fields':'sheets(properties(sheetId),rowGroups,merges)'})
    s=[x for x in md['sheets'] if x['properties']['sheetId']==sid][0]
    reqs=[{'unmergeCells':{'range':m}} for m in s.get('merges',[]) if m['startRowIndex']>=2 and m['startRowIndex']<park-1]
    reqs+=[{'deleteDimensionGroup':{'range':g['range']}} for g in sorted(s.get('rowGroups',[]),key=lambda g:-g['depth'])]
    reqs+=[{'updateCells':{'range':{'sheetId':sid,'startRowIndex':2,'endRowIndex':park-1,'startColumnIndex':0,'endColumnIndex':ws.col_count},'fields':'userEnteredValue,userEnteredFormat,note'}},
           {'updateDimensionProperties':{'range':{'sheetId':sid,'dimension':'ROWS','startIndex':2,'endIndex':park-1},'properties':{'hiddenByUser':False},'fields':'hiddenByUser'}}]
    sh.batch_update({'requests':reqs})
    def pf(k,a,b,c0=0,c1=16): return {'copyPaste':{'source':{**T(park+keys.index(k)),'startColumnIndex':c0,'endColumnIndex':c1},'destination':{'sheetId':sid,'startRowIndex':a-1,'endRowIndex':b,'startColumnIndex':c0,'endColumnIndex':c1},'pasteType':'PASTE_FORMAT'}}
    reqs=[pf(k,n,n) for k in ('acct','sec','item') for n in fmt[k]]
    for a,b in merges: reqs+=[pf('acct',a,b,0,1),{'mergeCells':{'range':{'sheetId':sid,'startRowIndex':a-1,'endRowIndex':b,'startColumnIndex':0,'endColumnIndex':1},'mergeType':'MERGE_ALL'}}]
    reqs.append({'unmergeCells':{'range':{'sheetId':sid,'startRowIndex':b0-1,'endRowIndex':LAST,'startColumnIndex':0,'endColumnIndex':ws.col_count}}})
    reqs+=style(sid,hb,br,m0,len([w for w in WEEKS if w]),R.get(SUBT),b0)
    sh.batch_update({'requests':reqs})
    W=[{'range':f'A{n}:{rowcol_to_a1(1,len(x))[:-1]}{n}','values':[x]} for n,x in rows+board+maud+leg]
    ws.batch_update(W,value_input_option='USER_ENTERED')
    sh.batch_update({'requests':[{'repeatCell':{'range':{'sheetId':sid,'startRowIndex':2,'endRowIndex':end,'startColumnIndex':2,'endColumnIndex':3},'cell':{'userEnteredFormat':{'numberFormat':{'type':'DATE','pattern':'m/d/yy'}}},'fields':'userEnteredFormat.numberFormat'}}]})
    chk=ws.get(f'A1:O{LAST}',value_render_option='FORMULA'); chk=[(q+['']*15) for q in chk]+[['']*15]*LAST
    miss=[(n,j) for n,x in board+maud+leg for j,c in enumerate(x) if str(c)!='' and str(chk[n-1][j])=='' ]
    print('cells missing after write:',miss)
    reqs=[{'addDimensionGroup':{'range':{'sheetId':sid,'dimension':'ROWS','startIndex':a-1,'endIndex':b}}} for a,b in groups]
    reqs+=[{'updateDimensionProperties':{'range':{'sheetId':sid,'dimension':'ROWS','startIndex':b-1,'endIndex':b},'properties':{'hiddenByUser':True},'fields':'hiddenByUser'}} for a,b in groups]  # spare row
    reqs+=[{'updateDimensionProperties':{'range':{'sheetId':sid,'dimension':'ROWS','startIndex':L0-1,'endIndex':LAST},'properties':{'hiddenByUser':True},'fields':'hiddenByUser'}},
           {'deleteDimension':{'range':{'sheetId':sid,'dimension':'ROWS','startIndex':LAST+20,'endIndex':park-1+len(keys)}}}]
    sh.batch_update({'requests':reqs})
    md=sh.fetch_sheet_metadata(params={'fields':'sheets(properties(sheetId),rowGroups)'})
    g=[x for q in md['sheets'] if q['properties']['sheetId']==sid for x in q.get('rowGroups',[])]
    if g and not OPEN: sh.batch_update({'requests':[{'updateDimensionGroup':{'dimensionGroup':{**x,'collapsed':True},'fields':'collapsed'}} for x in g]})
    sh.batch_update({'requests':[{'updateDimensionProperties':{'range':{'sheetId':sid,'dimension':'COLUMNS','startIndex':12,'endIndex':13},'properties':{'hiddenByUser':True},'fields':'hiddenByUser'}}]})
    print('built',DEST)
    return True


def _rgb(h): h=h.lstrip('#'); return {'red':int(h[0:2],16)/255,'green':int(h[2:4],16)/255,'blue':int(h[4:6],16)/255}
MONEY='"$"#,##0.00;[Red]-"$"#,##0.00'
def style(sid, hb, tot, m0, nweeks, sub=None, b0=None):
    b0=b0 or hb-4
    """Look of the category board + Maud's bonus block (Maud 2026-12-17). Labels sit in C:D (next to the
    numbers, not in the wide description column B); E = TOTAL (bold, blue), F = Weekly AVG (italic, amber)."""
    c1=6+max(nweeks,1)                       # C..F + one column per week
    rng=lambda r0,r1,a,b: {'sheetId':sid,'startRowIndex':r0-1,'endRowIndex':r1,'startColumnIndex':a,'endColumnIndex':b}
    def cell(r0,r1,a,b,fmt,fields): return {'repeatCell':{'range':rng(r0,r1,a,b),'cell':{'userEnteredFormat':fmt},'fields':'userEnteredFormat('+fields+')'}}
    bd=lambda c,st='SOLID': {'style':st,'color':_rgb(c)}
    thin=bd('#d0d7e2'); med=bd('#1f3864','SOLID_MEDIUM')
    W={'foregroundColor':_rgb('#ffffff'),'bold':True,'fontSize':10}
    q=[{'updateDimensionProperties':{'range':{'sheetId':sid,'dimension':'COLUMNS','startIndex':2,'endIndex':3},'properties':{'pixelSize':125},'fields':'pixelSize'}}]   # C:D fits the longest label
    # wipe the old look of the whole area first (old board was B:K)
    q.append(cell(b0,m0+9,1,12,{},'backgroundColor,textFormat,borders,horizontalAlignment'))
    q.append({'updateBorders':{'range':rng(b0,m0+9,1,12),'top':{'style':'NONE'},'bottom':{'style':'NONE'},'left':{'style':'NONE'},'right':{'style':'NONE'},'innerHorizontal':{'style':'NONE'},'innerVertical':{'style':'NONE'}}})
    # ---- category board ----
    q+=[{'mergeCells':{'range':rng(r,r,2,4),'mergeType':'MERGE_ALL'}} for r in range(hb,tot+1)]
    q.append(cell(hb,tot,2,c1,{'verticalAlignment':'MIDDLE','textFormat':{'fontSize':10}},'verticalAlignment,textFormat'))
    q.append(cell(hb,hb,2,c1,{'backgroundColor':_rgb('#44546a'),'horizontalAlignment':'CENTER','textFormat':W},'backgroundColor,horizontalAlignment,textFormat'))
    q.append(cell(hb,hb,2,4,{'backgroundColor':_rgb('#1f3864'),'horizontalAlignment':'LEFT','padding':{'left':8},'textFormat':W},'backgroundColor,horizontalAlignment,padding,textFormat'))
    q.append(cell(hb,hb,4,5,{'backgroundColor':_rgb('#1f3864')},'backgroundColor'))
    q.append(cell(hb,hb,5,6,{'backgroundColor':_rgb('#b45f06')},'backgroundColor'))
    for k,r in enumerate(range(hb+1,tot)):
        q.append(cell(r,r,2,c1,{'backgroundColor':_rgb('#f5f7fa' if k%2 else '#ffffff')},'backgroundColor'))
    q.append(cell(hb+1,tot,2,4,{'horizontalAlignment':'LEFT','padding':{'left':8},'wrapStrategy':'CLIP'},'horizontalAlignment,padding,wrapStrategy'))
    q.append(cell(hb+1,tot,4,c1,{'numberFormat':{'type':'NUMBER','pattern':MONEY},'horizontalAlignment':'RIGHT'},'numberFormat,horizontalAlignment'))
    q.append(cell(hb+1,tot,4,5,{'backgroundColor':_rgb('#e3ebf7'),'textFormat':{'bold':True,'fontSize':10}},'backgroundColor,textFormat'))
    q.append(cell(hb+1,tot,5,6,{'backgroundColor':_rgb('#fdf1e3'),'textFormat':{'italic':True,'fontSize':10,'foregroundColor':_rgb('#7f4a00')}},'backgroundColor,textFormat'))
    if sub:
        q.append(cell(sub,sub,2,c1,{'backgroundColor':_rgb('#1f3864'),'textFormat':W},'backgroundColor,textFormat'))
        q.append(cell(sub,sub,5,6,{'textFormat':{**W,'italic':True}},'textFormat'))
    q.append(cell(tot,tot,2,c1,{'backgroundColor':_rgb('#1f3864'),'textFormat':W},'backgroundColor,textFormat'))
    q.append(cell(tot,tot,5,6,{'textFormat':{**W,'italic':True}},'textFormat'))
    q.append({'updateBorders':{'range':rng(hb,tot,2,c1),'top':med,'bottom':med,'left':med,'right':med,'innerHorizontal':thin}})
    q.append({'updateBorders':{'range':rng(hb,tot,4,5),'left':med}})
    q.append({'updateBorders':{'range':rng(hb,tot,6,7),'left':med}})       # weeks start after Weekly AVG
    if sub: q.append({'updateBorders':{'range':rng(sub,sub,2,c1),'top':med,'bottom':med}})
    # ---- Maud's bonus ----
    q.append({'mergeCells':{'range':rng(m0,m0,2,5),'mergeType':'MERGE_ALL'}})
    q+=[{'mergeCells':{'range':rng(r,r,2,4),'mergeType':'MERGE_ALL'}} for r in range(m0+1,m0+6)]
    q.append(cell(m0,m0+5,2,5,{'verticalAlignment':'MIDDLE','backgroundColor':_rgb('#ffffff'),'textFormat':{'fontSize':10}},'verticalAlignment,backgroundColor,textFormat'))
    q.append(cell(m0,m0,2,5,{'backgroundColor':_rgb('#274e13'),'horizontalAlignment':'CENTER','textFormat':W},'backgroundColor,horizontalAlignment,textFormat'))
    q.append(cell(m0+1,m0+5,2,4,{'horizontalAlignment':'LEFT','padding':{'left':8},'wrapStrategy':'CLIP'},'horizontalAlignment,padding,wrapStrategy'))
    q.append(cell(m0+1,m0+5,4,5,{'numberFormat':{'type':'NUMBER','pattern':MONEY},'horizontalAlignment':'RIGHT'},'numberFormat,horizontalAlignment'))
    q.append(cell(m0+2,m0+2,4,5,{'numberFormat':{'type':'PERCENT','pattern':'0.0%'}},'numberFormat'))
    q.append(cell(m0+1,m0+1,2,5,{'backgroundColor':_rgb('#f5f7fa'),'textFormat':{'bold':True,'fontSize':10}},'backgroundColor,textFormat'))
    q.append(cell(m0+5,m0+5,2,5,{'backgroundColor':_rgb('#b6d7a8'),'textFormat':{'bold':True,'fontSize':11}},'backgroundColor,textFormat'))
    q.append({'updateBorders':{'range':rng(m0,m0+5,2,5),'top':med,'bottom':med,'left':med,'right':med,'innerHorizontal':thin}})
    q.append({'updateBorders':{'range':rng(m0+5,m0+5,2,5),'top':med,'bottom':med}})
    # ---- Total Loss / Total Profit / TOTAL ----
    q+=[{'mergeCells':{'range':rng(r,r,2,4),'mergeType':'MERGE_ALL'}} for r in range(b0,b0+3)]
    q.append(cell(b0,b0+2,2,4,{'backgroundColor':_rgb('#d9d9d9'),'horizontalAlignment':'CENTER','verticalAlignment':'MIDDLE','textFormat':{'fontSize':11,'bold':False}},'backgroundColor,horizontalAlignment,verticalAlignment,textFormat'))
    q.append(cell(b0,b0+2,4,5,{'backgroundColor':_rgb('#ffffff'),'numberFormat':{'type':'NUMBER','pattern':MONEY},'horizontalAlignment':'CENTER','verticalAlignment':'MIDDLE','textFormat':{'fontSize':11,'bold':False}},'backgroundColor,numberFormat,horizontalAlignment,verticalAlignment,textFormat'))
    q.append(cell(b0+2,b0+2,2,5,{'textFormat':{'fontSize':11,'bold':True}},'textFormat'))
    q.append(cell(b0+2,b0+2,4,5,{'backgroundColor':_rgb('#76f55a')},'backgroundColor'))
    q.append({'updateBorders':{'range':rng(b0,b0+2,2,5),'top':med,'bottom':med,'left':med,'right':med,'innerHorizontal':bd('#000000'),'innerVertical':bd('#000000')}})
    return q

def rt_feed(sh, TAB, GO=True):
    """Point 'Running TOTALS <year>' at the tab (rows move on every rebuild).
    2026: row 3 <- hidden old-categories block, row 11 <- Total Loss/Profit/TOTAL, PERIODS CAPTAIN cell <- captain rows.
    2027+ (Maud 2026-12-17: new categories): 'BUSINESS OVERVIEW (by category)' block <- board G column."""
    MON,YEAR=TAB.split(); ws=sh.worksheet(TAB)
    v=[(r+['']*6) for r in ws.get('A1:F3000',value_render_option='FORMULA')]
    L0=next(i+1 for i,r in enumerate(v) if str(r[3]).startswith('Running TOTALS feed'))
    hb=next(i+1 for i,r in enumerate(v) if 'Category' in (str(r[1]),str(r[2])))
    tot=next(i+1 for i,r in enumerate(v) if i+1>hb and {'TOTAL','OVERALL TOTAL'}&{str(r[1]),str(r[2])})
    ov=next(i for i,r in enumerate(v) if str(r[1]).strip().upper()=='OVERRIDES')
    caps=[i+1 for i,r in enumerate(v) if i>ov and i+1<hb and str(r[1]).startswith('Captain Overrides')]
    q=lambda a: f"'{TAB}'!{a}"
    names=[w.title for w in sh.worksheets()]
    if f'Running TOTALS {YEAR}' not in names: print('no Running TOTALS',YEAR); return
    rt=sh.worksheet(f'Running TOTALS {YEAR}'); R=[(r+['']*16) for r in rt.get('A1:P200',value_render_option='FORMULA')]
    c=next(j for j,x in enumerate(R[0]) if str(x).upper().startswith(MON[:3].upper()))
    C=rowcol_to_a1(1,c+1)[:-1]
    upd=[{'range':f'{C}11','values':[[f"={{{q(f'E{L0+10}:E{L0+12}')}}}"]]}]
    nb=next((i+1 for i,r in enumerate(R) if str(r[0]).startswith('BUSINESS OVERVIEW (by category)')),None)
    if nb: upd.append({'range':f'{C}{nb+1}','values':[[f"={{{q(f'E{hb+1}:E{tot}')}}}"]]})
    else: upd.append({'range':f'{C}3','values':[[f"={{{q(f'G{L0+1}:G{L0+8}')}}}"]]})
    pt=next(i for i,r in enumerate(R) if str(r[0]).strip().upper()==f'{YEAR} PERIODS')
    cc=[str(x).strip().upper() for x in R[pt]].index('CAPTAIN')
    for h in [i+1 for i,r in enumerate(R[pt+1:pt+14],pt+1) if MON in str(r[cc]) and YEAR in str(r[cc])]:
        upd.append({'range':f'{rowcol_to_a1(1,cc+1)[:-1]}{h}','values':[['='+'+'.join(q(f'D{x}') for x in caps) if caps else 0]]})
    old={u['range']:str((R[int(re.sub(r'[A-Z]','',u['range']))-1][ord(re.sub(r'\d','',u['range']))-65])) for u in upd}
    upd=[u for u in upd if old[u['range']]!=u['values'][0][0]]
    print('Running TOTALS',YEAR,'updates:',[(u['range'],u['values'][0][0]) for u in upd])
    if GO and upd: rt.batch_update(upd,value_input_option='USER_ENTERED')


def new_layout_tabs(sh, today=None):
    """New-layout month tabs for this month and last month (board header 'Category')."""
    today=today or datetime.date.today(); out=[]
    for d in (today, today.replace(day=1)-datetime.timedelta(days=1)):
        t=f'{MONTHS[d.month-1]} {d.year}'
        try: ws=sh.worksheet(t)
        except Exception: continue
        if any(r and 'Category' in r[1:3] for r in ws.get('A1:D3000')): out.append(t)
    return out


def main(argv=None):
    A=list(sys.argv[1:] if argv is None else argv)
    val=lambda k: A[A.index(k)+1] if k in A else None
    GO='--dry-run' not in A; FORCE='--force' in A; OPEN='--open' in A
    sh=_client().open_by_key(RAF)
    if val('--tab'):
        tabs=[val('--tab')]
    else:
        tabs=new_layout_tabs(sh)
    ADD=json.load(open(val('--add'))) if val('--add') else []
    if ADD and not val('--week'): raise SystemExit('--add needs --week "WE x.y"')
    D=None; changed=[]
    for t in tabs:
        if build(sh,t,ADD=ADD if t==tabs[0] else [],WEEK=val('--week'),DEST=val('--dest'),GO=GO,FORCE=FORCE or bool(ADD),OPEN=OPEN,D=D):
            changed.append(t)
        rt_feed(sh, val('--dest') or t, GO=GO)
    print('raf_month_layout done; rebuilt:',changed or 'none')


if __name__=='__main__':
    main()
