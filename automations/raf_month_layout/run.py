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
       ('Raf MISC / Personal','RAF MISC / PERSONAL'),('AT&T Gear','AT&T GEAR'),('Claude/AI/Lucy','CLAUDE/AI/LUCY'),('Org','ORG'),
       ('Payroll','PAYROLL'),('Fees','BANK FEES'),('Direct Deposits','DIRECT DEPOSITS'),('Overrides','OVERRIDES'),
       ('STR Carrollton','*STR C'),('ARS','ARS')]
PARENTS='Parents (info, not in TOTAL)'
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
    end=next(i for i,r in enumerate(v) if i>2 and (norm(r[3]) in ('TOTAL LOSS','CATEGORY') or norm(r[1])=='LOCAL OFFICE EXPENSES'))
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
    bh=next((i for i,r in enumerate(v) if str(r[4]).strip()=='Profits' and norm(r[13])=='#WEEKS'),None)
    WEEKS=[str(x).strip() for x in v[bh][7:12]] if bh is not None else []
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
                if 'BONUS CHECK' in norm(t['b']): t['e']='=IF(G{MT}<0,0,G{MT})'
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
    WKV[PARENTS]=[-2016]*latest
    WKV['TOTAL']=[round(sum(WKV[lab][j] for lab,_ in BOARD),2) for j in range(latest)]
    def wk5(lab,row):
        L=rowcol_to_a1(1,8+latest)[:-1]
        cols=WKV[lab]+[f'=G{row}'+''.join(f'-{rowcol_to_a1(1,8+j)[:-1]}{row}' for j in range(latest))]
        return (cols+['']*5)[:5]
    hb=end+3; br=hb+1; R={}
    board=[(hb,['','','','Category','Profits','Expenses','TOTAL']+(WEEKS+['']*5)[:5]+['','#Weeks',NWEEKS])]
    for lab,key in BOARD:
        R[lab]=br; board.append((br,['','','',lab,f'=SUMIF({B},"{key}",$D$3:$D${end})',f'=SUMIF({B},"{key}",$E$3:$E${end})',f'=E{br}-F{br}']+wk5(lab,br)+['']*3)); br+=1
    first_cat,last_cat=hb+1,br-1
    R['Parents']=br; board.append((br,['','','','Parents (info, not in TOTAL)','-',f'=O{br}',f'=-F{br}']+wk5(PARENTS,br)+['']+[2016,f'=N{br}*O{hb}'])); br+=1
    R['TOTAL']=br; board.append((br,['','','','TOTAL',f'=SUM(E{first_cat}:E{last_cat})',f'=SUM(F{first_cat}:F{last_cat})',f'=SUM(G{first_cat}:G{last_cat})']+wk5('TOTAL',br)+['']*3))
    # Maudy block (unchanged math, fed by the hidden block)
    m0=br+3; L0=m0+11
    maud=[(m0,['','','','LOCAL OFFICE & ORG (Monthly)']),(m0+1,['','','','Local Office PNL Total','','',f'=G{L0+1}']),
          (m0+2,['','','','Maudy - Bonus %','','',0.025]),(m0+3,['','','','Maudy - Pay','','',f'=(G{m0+1})*G{m0+2}']),
          (m0+4,['','','','Maudy - Payroll Tax','','',0]),(m0+5,['','','','Maudy - Total','','',f'=SUM(G{m0+3}:G{m0+4})']),
          (m0+6,['','','',"Parents' Pay",'','',f"=O{R['Parents']}"]),(m0+7,['','','','TOTAL NET PROFIT after paying Parents','','',f'=G{m0+1}-G{m0+6}'])]
    P=R['Parents']; G=lambda lab: f'G{R[lab]}'
    leg=[(L0,['','','','Running TOTALS feed (old categories, hidden)']),
         (L0+1,['','','','Local Office/ORG','','',f"={G('TOTAL')}-{G('Raf MISC / Personal')}-{G('STR Carrollton')}-{G('ARS')}+F{P}"]),
         (L0+2,['','','','Parents','','',f'=-F{P}']),(L0+3,['','','','LTD','','',0]),(L0+4,['','','','STR- Carrollton','','',f"={G('STR Carrollton')}"]),
         (L0+5,['','','','Personal','','',f"={G('Raf MISC / Personal')}"]),(L0+6,['','','','ARS','','',f"={G('ARS')}"]),(L0+7,['','','','Donations','','',0]),
         (L0+8,['','','','Totals','','',f'=SUM(G{L0+1}:G{L0+7})']),
         (L0+10,['','','','Total Loss',f'=SUBTOTAL(9,E3:E{end})']),(L0+11,['','','','Total Profit',f'=SUBTOTAL(9,D3:D{end}){sub}']),(L0+12,['','','','TOTAL',f'=E{L0+11}-E{L0+10}'])]
    LAST=L0+12
    rows=[(n,[c.replace('{MT}',str(m0+5)) if isinstance(c,str) else c for c in x]) for n,x in rows]
    print(f'items {len(items)}  data rows 3..{end}  board {hb}..{br}  maudy {m0}  legacy {L0}..{LAST}  captains {caps}')
    print('sections:',collections.Counter((t['acct'],t['sec']) for t in items))
    print('placed without a Daily Expenses category:'); [print('  ',*f) for f in flags]
    newlay=bh is not None and norm(v[bh][3])=='CATEGORY'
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
    if bh is not None:
        lab={norm(r[3]):i+1 for i,r in enumerate(v) if i>=bh}
        tpl.update(bhdr=bh+1,brow=bh+2,btot=lab.get('TOTALS',lab.get('TOTAL')),**{f'mr{j}':lab['LOCAL OFFICE & ORG (MONTHLY)']+j for j in range(8)})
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
    if 'bhdr' in keys:
        reqs+=[pf('bhdr',hb,hb),pf('brow',hb+1,br-1),pf('btot',br,br)]+[pf(f'mr{j}',x,x) for j,(x,_) in enumerate(maud)]+[pf('brow',x,x) for x,_ in leg]
    reqs.append({'unmergeCells':{'range':{'sheetId':sid,'startRowIndex':hb-1,'endRowIndex':LAST,'startColumnIndex':0,'endColumnIndex':ws.col_count}}})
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


def rt_feed(sh, TAB, GO=True):
    """Point 'Running TOTALS <year>' at the tab (rows move on every rebuild).
    2026: row 3 <- hidden old-categories block, row 11 <- Total Loss/Profit/TOTAL, PERIODS CAPTAIN cell <- captain rows.
    2027+ (Maud 2026-12-17: new categories): 'BUSINESS OVERVIEW (by category)' block <- board G column."""
    MON,YEAR=TAB.split(); ws=sh.worksheet(TAB)
    v=[(r+['']*6) for r in ws.get('A1:F3000',value_render_option='FORMULA')]
    L0=next(i+1 for i,r in enumerate(v) if str(r[3]).startswith('Running TOTALS feed'))
    hb=next(i+1 for i,r in enumerate(v) if str(r[3])=='Category')
    tot=next(i+1 for i,r in enumerate(v) if i+1>hb and str(r[3])=='TOTAL')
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
    if nb: upd.append({'range':f'{C}{nb+1}','values':[[f"={{{q(f'G{hb+1}:G{tot}')}}}"]]})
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
        if any(r and len(r)>3 and r[3]=='Category' for r in ws.get('A1:D3000')): out.append(t)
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
