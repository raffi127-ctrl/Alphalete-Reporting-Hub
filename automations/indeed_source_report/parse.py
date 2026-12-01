"""Turn an AppStream Source Report table into one row per REAL ad.

The report is one row per ad-title *variant*, plus a lot of non-ad noise. Indeed
splits a single posting several ways and every split has to be folded back
together or one ad shows up as several rows — the ", N locations" suffix alone
once fragmented 1,303 applicants across four rows.
"""
from __future__ import annotations

import io
import re
from collections import OrderedDict

import pandas as pd

FIELDS = ['apps', 'removed', 'scl', 'b1', 's1', 'b2', 's2', 'tb', 'ts', 'nb', 'ns']

# A REAL applicant, wearing Indeed's forwarded-notification subject: "[Action
# required] New application for <ad title>". The ad title is right there after
# the prefix — but NOISE's `action required` rule (written for Indeed's BILLING
# mail) matched the whole subject and threw the applicant away.
#
# ad_sales_board found this 2026-08-26 (37 of Carlos's 375 call-list names in one
# week wore it) and worked around it by scrubbing the wrapper out of the HTML
# before calling in here. The MONTHLY report had no such workaround and was
# silently dropping the same rows — 635 of them in the 2026-08-27 run. So the
# strip belongs in the parser, where both callers get it.
#
# Only this exact prefix comes off. Indeed's genuine billing mail ("[Action
# required] Update your payment method") does not say "new application for", so
# it never matches here and NOISE still junks it on the next line.
WRAPPER = re.compile(r"\[action\s+required\]\s*new\s+application\s+for\s*[:\-]?\s*",
                     re.I)

NOISE = re.compile(
    r'new message from|new contact form|contact page|feedback|recommend indeed|'
    r'action required|payment|invoice|billing|your .* job in |visibility|appeal|'
    r'sponsored|product update|survey|resumes - ziprecruiter|weekly job summary|'
    r'career fair|applicant list expires|instagram|google |privacy|welcome to |'
    r'^re:|^today\'s |thanks for your|our meeting|catch up on|see what|'
    r'recently added|new deals|talks ai|trust signal|headed to indeed|'
    r'register (by|today)|moments you|'
    # Indeed's own account / marketing mail lands in these inboxes too.
    r'indeed\s*[:|]|your indeed|employer account|what\'s new|impressions|'
    r'offer letter|digest ready|more replies|profiles like|client ask|'
    # 2026-08-23 sweep (Jamis's tab): transactional/marketing subjects that got
    # past the first net. \w\? catches mojibake-apostrophe sentences
    # ("you?ve") and marketing questions ("texts? Sona...") — a REAL title's
    # "?" separator is always space-padded, which this deliberately skips.
    r'indeed\.com|your account\b|\bpassword\b|apple account|missed calls|'
    r'agency partnership|white.?label|sports craft|promotional events|'
    r'\w\?|'
    # " @ Employer" is a resume-scooper artifact naming the candidate's CURRENT
    # job, never one of our own ad titles.
    r'\s@\s', re.I)

# Indeed appends ", N locations" to a posting that targets several cities. It
# sits exactly where "City, ST" normally goes, so it must come off FIRST.
LOCSUF = re.compile(r',\s*\d+\s*locations?\s*$', re.I)
QUAL = re.compile(r'\s*[|\-–]\s*(weekly pay|training provided|career growth|'
                  r'entry level(?: marketing)?)\s*$', re.I)
LANG = re.compile(r'\s*[\(\*\-]{0,2}\s*(spanish needed|bilingual spanish required|'
                  r'spanish necessary|arabic required|spanish required|bilingual)'
                  r'\s*[\)\*\-]{0,2}\s*', re.I)
# AppStream sometimes splits a word's first letter ("S ales", "E ntry"). Rejoin,
# but never the real words I / A.
SPLITCAP = re.compile(r'\b(?![IA]\b)([A-Z])\s+([a-z]{3,})')
CITY_ABBR = [(r'^Ft\.?\s+', 'Fort '), (r'^St\.?\s+', 'Saint '), (r'^Mt\.?\s+', 'Mount '),
             (r'^N\.?\s+', 'North '), (r'^S\.?\s+', 'South '), (r'^E\.?\s+', 'East '),
             (r'^W\.?\s+', 'West '), (r'\bHgts\.?\b', 'Heights')]


def blank():
    return dict.fromkeys(FIELDS, 0)


def num(v):
    try:
        f = float(v)
        return 0 if pd.isna(f) else int(f)
    except Exception:  # noqa: BLE001 — a blank or '—' cell is simply zero
        return 0


def clean(t):
    return re.sub(r'\s\?\s', ' – ', SPLITCAP.sub(r'\1\2', t))


def tidy(t):
    """Collapse whitespace and drop the punctuation a stripped qualifier leaves
    behind: "... Associate (Spanish Needed)." -> "... Associate ." would never
    match the plain title."""
    t = re.sub(r'\(\s*\)', ' ', t)
    return re.sub(r'\s+', ' ', t).strip().strip(' .,;:-–|').strip()


def norm_city(c):
    if not c or ',' not in c:
        return c
    name, st = c.rsplit(',', 1)
    name = ' '.join(name.split())
    for pat, rep in CITY_ABBR:
        name = re.sub(pat, rep, name, flags=re.I)
    return '%s, %s' % (name.strip(), st.strip().upper())


MULTILOC = re.compile(r'[\s,\-–]+\s*(multiple locations)\s*$', re.I)


def split_city(subject, keep_multi=False):
    raw = subject.strip()
    locsuf = LOCSUF.search(raw)
    s = LOCSUF.sub('', raw).strip().rstrip(',').strip()
    multi = MULTILOC.search(s)
    if multi:
        s = MULTILOC.sub('', s).strip().rstrip(',-–').strip()
    m = re.match(r"^(.*),\s*([A-Za-z .'-]+),\s*([A-Z]{2})$", s)
    if m:
        return m.group(1).strip(), norm_city('%s, %s' % (m.group(2).strip(), m.group(3)))
    if keep_multi:
        # Group-by-subject board mode (Carlos 2026-10-02): whatever location
        # text the subject carries IS the location — "3 locations",
        # "Multiple Locations" — shown as-is, never folded, never dropped.
        if multi:
            return s, 'Multiple Locations'
        if locsuf:
            return s, locsuf.group(0).strip(' ,')
    return s, ''


def base_role(t):
    return tidy(QUAL.sub('', LANG.sub(' ', LOCSUF.sub('', t))))


def core_title(t):
    t, prev = base_role(t), None
    while prev != t:
        prev = t
        t = tidy(QUAL.sub('', t))
    return t


def show(t):
    return re.sub(r'\s*\.\s*$', '', t).strip()


def account_name(inbox):
    dom = inbox.split('@')[-1].split('.')[0]
    return re.sub(r'(inc|llc|group|marketing)$', r' \1', dom).replace('-', ' ').title()


def load_table(html, keep_multi=False):
    """Parse one Source Report table into per-ad records."""
    # More than one table = the same report pulled in pieces (fetch splits a
    # month AppStream answers with a 500 for, 2026-11-12). Every field is a
    # count, so stacking the pieces' rows and letting merge() add them gives
    # the same numbers as one pull. Only tables that ARE a Source Report join.
    frames = [f for f in pd.read_html(io.StringIO(html))
              if 'Email Subject Line' in f.columns]
    if not frames:
        frames = pd.read_html(io.StringIO(html))[:1]
    d = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)

    # Column fallbacks must prefer the name that CARRIES DATA, not merely the
    # first name present. Carlos's office (2026-10-30): its report has a
    # 'First Day of Sales Booked' column that is always empty — the office
    # marks scheduled starts as 'Brought on Board' instead — so first-present
    # resolution read every new-start count as 0 while 'Brought on Board' held
    # the real counts. Resolved ONCE per table: the first candidate whose
    # column sums above zero wins; when every candidate is empty the old
    # first-present answer stands, so offices that genuinely populate the
    # primary name see no change.
    def best(*names):
        present = [n for n in names if n in d.columns]
        for n in present:
            if sum(num(v) for v in d[n]) > 0:
                return (n,)
        return tuple(present[:1])

    nb_src = best('First Day of Sales Booked', 'Brought on Board')
    ns_src = best('First Day of Sales Showed Up', 'Brought on Board Showed Up')
    ads = []
    for _, r in d.iterrows():
        subj, inbox = r.get('Email Subject Line'), r.get('Email Inbox')
        if not isinstance(subj, str) or not subj.strip():
            continue                       # subtotal / spacer row
        if not isinstance(inbox, str) or inbox.strip() in ('', '—'):
            continue
        # Unwrap BEFORE the noise filter — the wrapper is what NOISE trips on,
        # and the ad title underneath it is the thing we actually want.
        subj = WRAPPER.sub('', subj)
        if NOISE.search(subj):
            continue
        if not re.search(r'[A-Z]', subj):
            continue                       # all-lowercase = a sentence, not an ad title
        title, city = split_city(clean(subj), keep_multi=keep_multi)

        def col(*names):
            for n in names:
                if n in d.columns:
                    return num(r[n])
            return 0

        rec = blank()
        rec.update(apps=num(r['Process Emails']),
                   removed=num(r['Removed From Process Emails']),
                   scl=num(r['Sent to Call List']),
                   b1=num(r['First Interviews Booked']),
                   s1=num(r['First Interviews Marked Showed Up']),
                   b2=num(r['Second Interviews Booked']),
                   s2=num(r['Second Interviews Showed-up']),
                   # Column sets differ per office: some report a Training stage
                   # and First Day of Sales, others only Brought on Board.
                   tb=col('First Day of Training Booked'),
                   ts=col('First Day of Training Showed Up'),
                   nb=col(*nb_src),
                   ns=col(*ns_src))
        # Ad Scorecard funnel (Raf 11/12): BOB on its own; None = the office's
        # report has no such column. Not in FIELDS -- merge() never sums it.
        rec['bob'] = num(r['Brought on Board']) if 'Brought on Board' in d.columns else None
        ads.append(dict(inbox=inbox.strip(), title=title, city=city,
                        base=base_role(title), rec=rec))
    return ads


def merge(ads, keyfn, titlefn):
    out = OrderedDict()
    for a in ads:
        k = keyfn(a)
        g = out.setdefault(k, dict(a, rec=blank(), variants=0, titles=[]))
        for f in FIELDS:
            g['rec'][f] += a['rec'][f]
        g['variants'] += 1
        g['titles'].append(a['title'])
    for g in out.values():
        g['title'] = titlefn(g)
    return list(out.values())


def qualifier(titles):
    for t in titles:
        m = LANG.search(t)
        if m:
            return m.group(1).lower()
    return ''


def apply_city_rule(groups):
    """A multi-location posting arrives with no city. Fold it into the account's
    city ad when that account runs the role in exactly one city; with two or
    more, match the language wording; if that can't decide, leave it alone and
    flag it rather than guess."""
    by = OrderedDict()
    for g in groups:
        by.setdefault((g['inbox'], g['base'].lower()), []).append(g)
    out, flags = [], []
    for (inbox, base), gs in by.items():
        blanks = [g for g in gs if not g['city']]
        cities = [g for g in gs if g['city']]
        if not blanks or not cities:
            out.extend(gs)
            continue
        for b in blanks:
            target = None
            if len(cities) == 1:
                target = cities[0]
            else:
                q = qualifier(b['titles'])
                match = [c for c in cities if qualifier(c['titles']) == q]
                if len(match) == 1:
                    target = match[0]
            if target is None:
                flags.append((inbox, base, sorted(c['city'] for c in cities),
                              b['rec']['apps']))
                out.append(b)
            else:
                for f in FIELDS:
                    target['rec'][f] += b['rec'][f]
                target['variants'] += b['variants']
                target['titles'].extend(b['titles'])
                target['title'] = show(min(target['titles'], key=len))
        out.extend(cities)
    return out, flags


def merge_across_cities(groups):
    """One row per (inbox, base role) regardless of city — the cities are
    listed together in the City column instead. Carlos's rule for his own
    dashboard (2026-08-22): same account + same role = one ad, no matter
    where it runs; different accounts stay separate. Blank-city pieces fold
    in too, so nothing needs flagging."""
    out = OrderedDict()
    for g in groups:
        k = (g['inbox'], g['base'].lower())
        t = out.setdefault(k, dict(g, rec=blank(), variants=0, titles=[],
                                   cities=[]))
        for f in FIELDS:
            t['rec'][f] += g['rec'][f]
        t['variants'] += g['variants']
        t['titles'].extend(g['titles'])
        if g['city'] and g['city'] not in t['cities']:
            t['cities'].append(g['city'])
    res = []
    for t in out.values():
        t['title'] = show(min(t['titles'], key=len))
        t['city'] = ' + '.join(t.pop('cities'))
        res.append(t)
    res.sort(key=lambda g: -g['rec']['apps'])
    return res


def _canon_text(t):
    """Comparison form for registry matching: dashes unified, case and
    whitespace collapsed. Indeed mixes '-' and '–' in the same ad's subjects."""
    t = str(t or '').replace('–', '-').replace('—', '-').lower()
    return re.sub(r'\s+', ' ', t).strip()


def _canon_city(c):
    """City comparison form: _canon_text plus any trailing ', tx' dropped.
    The live-ads tab's Locations carry the state ('Fort Worth, TX 76116');
    stream groups and registry spellings may or may not — the closed-family
    X-out must match across both forms."""
    return re.sub(r',\s*tx$', '', _canon_text(c)).strip()


def _title_variant(a, b):
    """True when one title is the other plus a trailing qualifier — 'Sales
    Representative' vs 'Sales Representative - AT&T' (Magma Irving 2026-11-03:
    Indeed's application emails carried BOTH, most of them without the suffix
    and without any city). The prefix must end on a word boundary so 'Sales
    Rep' can never claim 'Sales Representative'."""
    a, b = _canon_text(a), _canon_text(b)
    if a == b:
        return True
    s, l = (a, b) if len(a) < len(b) else (b, a)
    return bool(s) and l.startswith(s) and not l[len(s)].isalnum()


def claim_registry_ad(title, city, registry):
    """The one registry ad (title, city) this stream group belongs to, or None.

    `registry` is a list of canonical (title, city) pairs — Carlos's live-ads
    tab, cities zip-stripped. A group that carries a city only matches that
    city; a cityless group may match any city. Exact-title matches outrank
    variant matches, and any ambiguity left after that (two registry ads could
    claim the group) returns None: unmatched-but-honest beats guessed. This is
    safe where apply_city_rule's window-local fold was not, because the
    registry does not change between a one-day and a seven-day window."""
    gt, gc = _canon_text(title), _canon_text(city)
    exact, variant = [], []
    for rt, rc in registry:
        if gc and gc != _canon_text(rc):
            continue
        if _canon_text(rt) == gt:
            exact.append((rt, rc))
        elif _title_variant(gt, rt):
            variant.append((rt, rc))
    for cands in (exact, variant):
        if len(cands) == 1:
            return cands[0]
        if cands:
            return None
    return None


def _squeeze(t):
    """Letters and digits only, lowercase -- 'W Edge' and 'wedgestrategies'
    then share a prefix, which is all an account match needs."""
    return re.sub(r'[^a-z0-9]', '', str(t or '').lower())


def match_account(inbox, accounts):
    """Which of `accounts` (the live-ads tab's Indeed Account names) this inbox
    belongs to, or None. Used ONLY for a title + city that runs on two or more
    accounts at once (Carlos 2026-11-30: Hawk and Revolt both ran 'AT&T Sales
    Representative' in Dallas and the board made one line of them). The inbox's
    domain and the tab's account name are spelled differently ('ironsalesteam'
    vs 'Iron Sales Group', 'New Ascendra' vs 'ascendraacquisitions'), so the
    account with the LONGEST shared prefix wins; under 4 shared characters, or
    a tie, is None -- unmatched but honest beats guessed."""
    dom = _squeeze(str(inbox or '').split('@')[-1].split('.')[0])
    best, score, tie = None, 0, False
    for a in accounts:
        q = _squeeze(a)
        if q.startswith('new') and len(q) > 6:
            q = q[3:]
        n = 0
        for x, y in zip(dom, q):
            if x != y:
                break
            n += 1
        if n > score:
            best, score, tie = a, n, False
        elif n == score and n:
            tie = True
    return best if score >= 4 and not tie else None


def fold_into_registry(groups, registry, split=None):
    """Relabel each group to the registry ad that claims it and merge pieces
    that land on the same ad; unclaimed groups pass through untouched. Returns
    (groups, fold log lines). Every consumer that keys on (title, city) — the
    board's since-live formulas, ad_key day carry, names.attach — then sees
    one canonical row instead of a located sliver plus a cityless orphan.

    `split` (optional) is a set of canonical (title, city) pairs that run on
    two or more accounts at once. For those, pieces only merge within one
    inbox, so each account keeps its own board row; every other ad folds
    exactly as before."""
    out, folded = OrderedDict(), []
    split = split or ()
    for g in groups:
        fam = claim_registry_ad(g['title'], g['city'], registry)
        if fam is None:
            out[('raw', id(g))] = g
            continue
        rt, rc = fam
        if _canon_text(g['title']) != _canon_text(rt) or \
                _canon_text(g['city']) != _canon_text(rc):
            folded.append('%s | %r -> %s | %s (%d apps)' % (
                g['title'][:48], g['city'], rt[:48], rc, g['rec']['apps']))
        key = (_canon_text(rt), _canon_text(rc))
        if key in split:
            key = key + (str(g.get('inbox') or '').strip().lower(),)
        t = out.get(key)
        if t is None:
            out[key] = dict(g, title=rt, city=rc, base=base_role(rt))
        else:
            for f in FIELDS:
                t['rec'][f] += g['rec'][f]
            t['variants'] += g.get('variants', 1)
            t['titles'].extend(g.get('titles', [g['title']]))
    res = list(out.values())
    res.sort(key=lambda g: -g['rec']['apps'])
    return res, folded


def ads_for_month(html, fold_cityless=True):
    """Merged, city-resolved ad rows for one office-month, plus any flags.

    fold_cityless=False (the board's group-by-subject mode): a subject with
    no location stays its own '?' row instead of being folded into a located
    ad. The fold guesses DIFFERENTLY on a one-day window than a weekly one
    (whichever cities happen to appear that day), which made the same emails
    land on different rows in the day grid vs the weekly pull — Iron's
    Arlington row showed day cells summing 47 against a weekly 5 (2026-10-02).
    Consistent-and-unattributed beats precise-looking-and-contradictory."""
    ads = load_table(html)
    # LONGEST variant for display (2026-10-02): subjects arrive with and
    # without the "(Spanish Required)" qualifier, and showing the shortest
    # made the same ad look like two differently-named ones on the board.
    # Keys are unaffected — they use base_role, which strips qualifiers.
    m = merge(ads, lambda a: (a['inbox'], a['base'].lower(), a['city'].lower()),
              lambda g: show(max(g['titles'], key=len)))
    if fold_cityless:
        m, flags = apply_city_rule(m)
    else:
        flags = []
    m.sort(key=lambda g: -g['rec']['apps'])
    return m, flags


def ytd_from(all_ads):
    """Roll a manager's months together purely by core ad title."""
    y = merge(all_ads, lambda a: core_title(a['title']).lower(),
              lambda g: show(core_title(min(g['titles'], key=len))))
    y.sort(key=lambda g: (-g['rec']['b2'], -g['rec']['apps']))
    return y


def ratio(n, d):
    return (n / d) if d else ''


def display(account, inbox, title, city, variants, r):
    """The 19 dashboard columns, in sheet order."""
    return [account, inbox, title, city, variants, r['apps'],
            ratio(r['removed'], r['apps']), r['scl'], r['b1'], r['s1'],
            ratio(r['s1'], r['b1']), r['b2'], r['s2'], ratio(r['s2'], r['b2']),
            r['tb'], r['ts'], r['nb'], r['ns'], ratio(r['b2'], r['scl'])]
