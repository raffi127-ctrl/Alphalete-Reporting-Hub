// The onboarding board, inside the icon.
//
// Megan, 2026-11-08: "a little drop down that happens. We see the progress
// board, the roadmap of onboarding ... and then they're able to terminate from
// there. So click them off, and then we should have a show or hide terminated
// reps for this week. They should be able to pick the week that they are
// seeing." And: "They just don't need to go to that sheet. They just want the
// preview of the board."
//
// Everything here is a view of the office's own Onboarding tab. The relay
// reads and writes it; this never holds the board, so two people looking at
// once see the same thing.
(function () {
  'use strict';

  const ask = (call, extra) => new Promise(r =>
    chrome.runtime.sendMessage({type: 'relay', call, extra}, r));
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c =>
    ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  // The steps, in the order somebody works through them. Kept in step
  // with automations/icd_onboarding/board.py — if they drift, the board shows
  // the wrong thing rather than erroring, so they are listed once here.
  // OV BG Status SITS BESIDE BG Status (Megan, 2026-12-10: "move the ov bg
  // status to the right of BG status"). It used to sit next to Owner Submit,
  // which put the two background-check columns at opposite ends of the row --
  // the comparison the second column exists for was a scroll apart. Same
  // order as board.py's STEPS, so the screen and the printed sheet agree.
  const STEPS = ['Contact Added', 'BG Status', 'OV BG Status', 'Digi Docs',
                 'Onboarding Quizzes',
                 'Blue Ink', 'Headshot Photo', 'UID Request',
                 'ID Uploaded', 'BG Report Uploaded', 'Privacy Notice Signed',
                 'Phone Verify', 'Email Verify', 'Charter D2D Course',
                 'Data Security Course',
                 'Owner Submit', 'Added to APEX'];
  // WHICH OF THEM THIS PERSON ACTUALLY HAS. AT&T's two and Charter's seven are
  // campaign-scoped: a Spectrum rep never does the quizzes or the UID request,
  // and an AT&T rep never does any of Charter's boxes, so counting either
  // against them reads as somebody behind instead of somebody on the other
  // campaign. Kept in step with shared/campaign.py — NA_STEPS and
  // CHARTER_STEPS, and the same rule that a BLANK campaign changes nothing.
  const ATT_ONLY = ['Onboarding Quizzes', 'UID Request'];
  const CHARTER_ONLY = ['ID Uploaded', 'BG Report Uploaded',
                        'Privacy Notice Signed', 'Phone Verify', 'Email Verify',
                        'Charter D2D Course', 'Data Security Course'];
  const isSpectrum = p => {
    const v = String((p && p['Campaign']) || '').trim().toLowerCase();
    if (!v) return null;               // nobody has picked — not AT&T
    return v.indexOf('spectrum') === 0 || v.indexOf('charter') === 0;
  };
  const stepsFor = p => {
    const drop = isSpectrum(p) === true ? ATT_ONLY : CHARTER_ONLY;
    return STEPS.filter(s => drop.indexOf(s) < 0);
  };
  // What each step is CALLED on screen. The key is the sheet's column, which
  // every tick is looked up by; the label is what a person reads. Spelled out,
  // never abbreviated (Megan, 2026-11-09). Same wording as the printed sheet,
  // so the panel and the paper in the leader's hand say the same thing.
  const LABEL = {'UID Request': 'UID Requested', 'Added to APEX': 'Added to Apex'};
  const label = s => LABEL[s] || s;
  const UNASSIGNED = 'No classroom yet';
  // DID THEY TURN UP. Not a step and not in STEPS: the board is seeded from
  // who is SCHEDULED to start that week, so showing up is a fact about a row
  // rather than what creates one, and it is no part of "4 of 10 done".
  const SHOWED_UP = 'Showed Up';
  // Our own last step, after the office has signed off. Named here so the
  // chart can single it out; it is the sheet's column, not the label.
  const APEX_STEP = 'Added to APEX';
  // WHY SOMEBODY CAME OFF THE BOARD (Megan, 2026-11-11: "when it's clicked we
  // make them have a reason why" -- Terminated / Failed BG / No Show / Left
  // Classroom). Four buttons, not a text box: four words everybody spells the
  // same beat fifty spellings of "quit" that nothing can count later. Kept in
  // step with icd_onboarding.board.REMOVAL_REASONS.
  const REASONS = ['Terminated', 'Failed BG', 'DECLINED Before Start',
                   'No Show', 'Did not show to day 1 Classroom',
                   'Left Classroom'];
  const WHY = 'Removed Because';

  // NO GENDER COLUMN ON THIS BOARD (Megan, 2026-11-24: "gender now is just
  // assumed based on name and does not belong on the OBCL. It'll only come
  // into play on the Apex fill"; again 2026-12-07). The Apex fill guesses it
  // from the name at the moment it is needed, so an ICD was being asked to
  // pick a value nothing on this board reads -- and the picker sat blank on
  // every row, which read as a step nobody had done.

  // WHICH CAMPAIGN THIS PERSON IS BEING ONBOARDED FOR (Megan, 2026-12-05:
  // "there should be like a campaign column on the OBCL extension that they
  // then can have a drop down to select which campaign a person is being
  // onboarded for").
  //
  // A DROPDOWN AND NOT A TEXT BOX, unlike Classroom and Location. Those are
  // an office's own words and nobody else reads them. This one DECIDES THINGS:
  // which OwnerVille campaign the person's Owner Submit is pressed on, and
  // which steps apply to them at all. Two spellings of one campaign would
  // quietly be two campaigns, so the words are picked, not typed.
  //
  // THE SPELLING IS OWNERVILLE'S. `shared/campaign.py` reads the first word,
  // so "Spectrum" and "Charter" both mean Charter -- but what gets stored is
  // the one word everybody in the office says.
  //
  // BLANK IS A REAL CHOICE AND THE DEFAULT. Nothing guesses a campaign: an
  // unpicked row is onboarded the way every row was before this column, and
  // the gap is visible rather than assumed.
  const CAMPAIGNS = [{value: '', label: '— campaign —'},
                     {value: 'AT&T', label: 'AT&T'},
                     {value: 'Spectrum', label: 'Spectrum'}];

  // WHAT A FILLED CELL SHOWS. A date or a TRUE is just "done", so it becomes a
  // tick; anything else is a word that matters (BG Status says Passed / Sent /
  // Taken - Pending) and is shown as written. The chart and the printed sheet
  // share this, so paper and screen never disagree about a cell.
  const cell = v => {
    const t = String(v == null ? '' : v).trim();
    if (!t) return '';
    const dated = t.length === 10 && t[2] === '/' && t[5] === '/';
    return (dated || t.toUpperCase() === 'TRUE') ? '\u2713' : t;
  };

  // BG STATUS IS A CODE AND A COLOUR (Megan, 2026-11-11: "P=Pending - column
  // is yellow / S=Sent - ... let's make it blue / R=in review should be orange
  // / PA=Passed - column is green / F=failed dark red / NA=not avail -should
  // be light red"). The column is one
  // cell wide, so the word does not fit -- the full status is on hover.
  //
  // The keys are the Sterling vocabulary exactly as bg_check_sync.parse writes
  // it into the sheet. Review and Complete are real statuses on the way
  // through, so they get their own letter and the in-progress yellow -- and
  // COMPLETE IS NOT A PASS: it is the plain "is complete" email with no score,
  // and calling it a pass is the thing Raf said must never happen.
  // BOTH background-check columns read the same way: Sterling's answer and
  // OwnerVille's answer, coloured identically so the eye can compare them
  // (Megan, 2026-11-11: "color code that column like the other BG status
  // column"). They disagree while OwnerVille catches up, and seeing that is
  // the point of having two columns.
  const BG_STEPS = ['BG Status', 'OV BG Status'];
  const BG = {
    'sent':            {code: 'S',  cls: 'bg-sent', name: 'Sent',
                        means: 'The check has gone out. They have not taken it yet.'},
    'taken - pending': {code: 'P',  cls: 'bg-pend', name: 'Taken - Pending',
                        means: 'They have taken it. The result is not back yet.'},
    'review':          {code: 'R',  cls: 'bg-rev',  name: 'Review',
                        means: 'The result is back and is being looked at. No verdict yet.'},
    'complete':        {code: 'C',  cls: 'bg-pend', name: 'Complete',
                        means: 'The check finished, but no pass or fail came with it. '
                             + 'This is NOT a pass \u2014 do not treat it as one.'},
    'passed':          {code: 'PA', cls: 'bg-pass', name: 'Passed',
                        means: 'Came back clean. Onboarding carries on.'},
    'failed':          {code: 'F',  cls: 'bg-fail', name: 'Failed', stop: true,
                        means: 'Came back failed. They do not continue.'},
    // SCORE FAIL IS A FAIL AND SHOWS RED (Megan, 2026-12-10: "if they fail
    // BG then it should be red"). bg_check_sync made it its own status in
    // ee9ae53b ("score fail is its own status, not review"), and the sheet
    // has written the words "Score FAIL" ever since -- but this map only
    // knew 'failed', so every one of them fell through to bg-unknown and
    // showed as pale grey-blue text. A fail that does not look like a fail
    // is the one colour on this column that matters.
    'score fail':      {code: 'SF', cls: 'bg-fail', name: 'Score FAIL', stop: true,
                        means: 'The check came back below the score Charter '
                             + 'accepts. Treated as a fail \u2014 they do not '
                             + 'continue.'},
    // UP, IN ORANGE (Megan, 2026-12-14: "should be marked UP in the BG
    // status and highlighted orange so we can submit documets"). It read
    // 'NA' in the same pale pink as a fail, which says "this one is over"
    // -- and an unperformable check is the opposite: it is the one state
    // that asks somebody to go and submit the documents by hand. Orange is
    // the board's only colour that means act, and UP is what she calls it.
    'unperformable':   {code: 'UP', cls: 'bg-na',   name: 'Unperformable', stop: true,
                        means: 'The check could not be run at all.'},
  };

  // The whole key, for hovering the column heading itself.
  function bgKey(st) {
    const what = st === 'OV BG Status'
      ? 'What OwnerVille says about the background check. It follows Sterling, '
        + 'just later -- and it is what un-greys the Owner Submit button.'
      : 'What Sterling says. This one is the truth: onboarding carries on '
        + 'from its Passed.';
    return '<b>' + esc(label(st)) + '</b>' + esc(what) + '<i>' +
      Object.keys(BG).map(k => esc(BG[k].code + ' = ' + BG[k].name))
            .join('  ·  ') +
      '</i>';
  }

  // OUR OWN TOOLTIP, not the browser's. A native title waits about a second
  // before it shows and often never shows at all, so the two-letter codes
  // stayed unexplained in practice. This one appears the moment the pointer
  // lands on the cell.
  let tipEl = null;
  function tipFor(root) {
    if (!tipEl) {
      tipEl = document.createElement('div');
      tipEl.className = 'bd-tip';
      tipEl.hidden = true;
      document.body.appendChild(tipEl);
    }
    const show = el => {
      tipEl.innerHTML = el.getAttribute('data-tip');
      tipEl.hidden = false;
      const r = el.getBoundingClientRect(), t = tipEl.getBoundingClientRect();
      // Above the cell, or below it when there is no room up there.
      let top = r.top - t.height - 8;
      if (top < 4) top = r.bottom + 8;
      let left = r.left + r.width / 2 - t.width / 2;
      left = Math.max(6, Math.min(left, window.innerWidth - t.width - 6));
      tipEl.style.top = top + 'px';
      tipEl.style.left = left + 'px';
    };
    root.querySelectorAll('[data-tip]').forEach(el => {
      el.onmouseenter = () => show(el);
      el.onmouseleave = () => { tipEl.hidden = true; };
    });
  }

  const who = p => ((p['Name'] || '') + ' ' + (p['Last Name'] || '')).trim();
  // Has their start day arrived? Somebody due later is not a no-show.
  const dueAlready = p => {
    const m = String(p['Start'] || '').trim()
      .match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
    if (!m) return false;
    const today = new Date(); today.setHours(0, 0, 0, 0);
    return new Date(+m[3], +m[1] - 1, +m[2]) <= today;
  };
  // NOT ON THE BOARD UNTIL THEIR OWN START DAY (Megan, 2026-12-14: "let's
  // hide them until their actual start day of that week", after finding
  // somebody on Monday's board whose start is the Wednesday).
  //
  // The ROW still has to exist from the moment AppStream schedules them:
  // Contact Added, the background checks and Digi Docs all happen BEFORE
  // the day they walk in -- Digi Docs 45 minutes before their start time.
  // So this hides, and only hides, and only here. Nothing is written, and
  // they appear on their own morning with every tick already on them.
  //
  // A row with no readable start date is SHOWN. A blank cell cannot prove
  // somebody is later, and a person hidden by a missing date would be
  // hidden every day of the week with nobody able to see why.
  const hasStart = p => /^\d{1,2}\/\d{1,2}\/\d{4}$/
    .test(String(p['Start'] || '').trim());
  const startsLater = p => hasStart(p) && !dueAlready(p);

  // ONLY ON THE WEEK WE ARE ACTUALLY IN. Open next week's board and every
  // single person starts later, so this would draw an empty board and the
  // week would read as "nobody is coming" -- the one thing a board must
  // never say when it has rows. Past weeks are unaffected either way:
  // everybody on them is long since due.
  const viewingThisWeek = () => {
    const m = String(state.week || '').trim()
      .match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
    if (!m) return false;
    const sun = new Date(+m[3], +m[1] - 1, +m[2]);
    sun.setHours(0, 0, 0, 0);
    const sat = new Date(sun); sat.setDate(sat.getDate() + 6);
    const today = new Date(); today.setHours(0, 0, 0, 0);
    return sun <= today && today <= sat;
  };
  const notYet = p => viewingThisWeek() && !isOff(p) && startsLater(p);

  // A NO-SHOW IS NOT ON THE BOARD (Megan, 2026-12-09: "it should only show
  // those marked as yes to showed up in app stream. the no shows should be
  // collapsed in the 'show removed' section"). AppStream is what says they
  // turned up; without that, every step on their line is a step nobody is
  // going to do, and 43 of them buried the 38 people who did turn up.
  //
  // Nothing is written to the sheet for this -- their row is untouched and
  // they reappear the moment AppStream fills Showed Up. It only decides where
  // they are DRAWN, which is why it lives here and not in the seed.
  const isNoShow = p => !String(p['Terminated'] || '').trim()
    && dueAlready(p) && !String(p[SHOWED_UP] || '').trim();
  const isOff = p => !!String(p['Terminated'] || '').trim() || isNoShow(p);
  // Why they are in the removed drawer. A no-show lands under the same
  // 'No Show' heading people pick by hand, so there is one group, not two.
  const whyOf = p => String(p[WHY] || '').trim()
    || (isNoShow(p) ? 'No Show' : '');
  // AN ASK IS NOT AN ANSWER. A step waiting on somebody carries NEEDS: and a
  // step that has been asked for carries QUEUED:, and both mean "still
  // outstanding" -- the real date lands on top when the step runs. Without
  // this the panel reads a request as a finished step, turns the line green
  // and drops the person off the outstanding list, which is the one thing a
  // request must not do. Same rule as board.answered in Python; the prefixes
  // are held in step by test_panel.
  // The columns beside the steps: pick, #, Name, Campaign, Classroom,
  // Location, Remove from onboarding. Named because two rows span the whole
  // grid and a miscount there silently shears the table -- which is what
  // `test_the_grid_rows_span_every_column` caught the moment Campaign was
  // added here and this was left at 7 (2026-12-05). Back to 7 when Gender
  // came off (2026-12-07).
  const SIDE_COLS = 7;
  const ASK_PREFIXES = ['NEEDS: ', 'QUEUED: '];
  const isAsk = v => ASK_PREFIXES.some(
    p => String(v == null ? '' : v).trim().indexOf(p) === 0);
  const answered = v => {
    const s = String(v == null ? '' : v).trim();
    return !!s && !isAsk(s);
  };
  const remaining = p => stepsFor(p).filter(s => !answered(p[s]));
  // APEX IS NOT A STEP ANYBODY CAN DO TODAY. Adding new starts to Apex is an
  // admin pressing "Add New Starts to Apex", which Megan does Thursday or
  // Friday (2026-12-09: "Apex doesn't happen until Thursday or Friday, so they
  // wouldn't have been sent yet or checked"). Counted against the band it is
  // outstanding for EVERY person EVERY week until that button is pressed, so
  // nobody could ever read green on a Mon-Wed -- which is exactly how a board
  // of finished people came to say "0 fully done". It stays in `remaining`, so
  // the column still shows it and "steps still to do" still counts it; it is
  // only kept from deciding whether somebody is FINISHED.
  const APEX = 'Added to APEX';
  const actionable = p => remaining(p).filter(s => s !== APEX);

  // done / close / behind — the same bands the printout uses, and the word is
  // always there as well as the colour.
  function band(p) {
    const left = actionable(p).length;
    return left === 0 ? 'done' : left <= 2 ? 'close' : 'behind';
  }

  // The picker's labels are MM/DD/YYYY of the SUNDAY that ends the week
  // (_boardWeekLabels in the relay builds them that way, from a tab named
  // for the Monday). The Apex job is keyed on the MONDAY, so this is the
  // one place that conversion lives.
  function mondayOf(label) {
    const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(String(label || '').trim());
    if (!m) return '';
    const d = new Date(Number(m[3]), Number(m[1]) - 1, Number(m[2]));
    if (isNaN(d.getTime())) return '';
    d.setDate(d.getDate() + 1);
    return d.getFullYear() + '-' +
           ('0' + (d.getMonth() + 1)).slice(-2) + '-' +
           ('0' + d.getDate()).slice(-2);
  }

  const state = {office: '', week: '', weeks: [], people: [], showOff: false,
                 showLater: false, printRoom: '', sort: null};

  async function load(office, week) {
    state.office = office;
    const got = await ask('board_week', {office, week: week || ''});
    if (!got || !got.ok) return got || {ok: false, error: 'No answer from Lucy.'};
    state.week = got.week;
    state.weeks = got.weeks || [];
    state.people = got.people || [];
    return got;
  }

  function counts() {
    // THE SUMMARY DESCRIBES WHAT IS DRAWN. Someone who has not started yet
    // is not on the board, so their steps are not "still to do" today --
    // counting them would put a number in the header that no visible row
    // adds up to, which is the same complaint as the 348 below.
    const live = state.people.filter(p => !isOff(p) && !notYet(p));
    return {
      live: live.length,
      off: state.people.filter(isOff).length,
      later: state.people.filter(notYet).length,
      outstanding: live.reduce((n, p) => n + remaining(p).length, 0),
      done: live.filter(p => !actionable(p).length).length,
    };
  }

  // Grouped the way it prints: a sheet per classroom, no-classroom last.
  // What makes two typed classrooms the SAME ROOM. Free typing means one room
  // is typed several ways in a week — "Tuesday AM", "tuesday am",
  // " Tuesday  AM " — and grouping on the raw string prints a separate sheet
  // for each, every one holding part of the register. Case and spacing are
  // ignored for grouping; the spelling is NOT changed, because the ICD's own
  // wording is the heading the leader recognises. Same rule as
  // icd_onboarding.board.room_key — if one changes, change both.
  const roomKey = s => String(s == null ? '' : s).trim().replace(/\s+/g, ' ').toLowerCase();

  // ---- SORTING. Click a heading to sort by it, click again to flip it,
  // click a third time to go back to the classroom grouping. Megan,
  // 2026-12-09: "I want to be able to sort this obcl ext by any column".
  //
  // A sort REPLACES the classroom grouping rather than reordering inside it:
  // sorting by Blue Ink is a question about the whole week ("who still has
  // not signed?"), and an answer split into four classroom blocks is the
  // question asked four times. The grouping is still what you get back by
  // clicking off, and it stays the default.
  const SORT_NAME = 'name', SORT_LEFT = 'left';
  const sortVal = (p, key) => {
    if (key === SORT_NAME) return who(p).toLowerCase();
    if (key === SORT_LEFT) return actionable(p).length;
    if (key === 'Campaign' || key === 'Classroom' || key === 'Location')
      return String(p[key] || '').trim().toLowerCase();
    // A STEP COLUMN SORTS BY WHETHER IT IS DONE, not by the text in it: the
    // cells hold dates, 'PA', 'RQ' and NEEDS:/QUEUED: notes, and sorting
    // those as words puts a date before a tick for no reason anybody could
    // read. Done is 1, outstanding is 0, and a step this person does not do
    // at all is -1 so the N/A rows settle at one end instead of mixing in.
    if (STEPS.indexOf(key) < 0) return 0;
    if (stepsFor(p).indexOf(key) < 0) return -1;
    return answered(p[key]) ? 1 : 0;
  };
  const sorted = people => {
    const {key, dir} = state.sort;
    return people.slice().sort((a, b) => {
      const x = sortVal(a, key), y = sortVal(b, key);
      if (x < y) return -dir;
      if (x > y) return dir;
      return who(a).localeCompare(who(b));   // a stable, readable tie-break
    });
  };

  // A LINE IS SETTLED WHEN THE OFFICE HAS SUBMITTED IT AND NO CHECK SAYS
  // STOP. Owner Submit is the attestation that everything passed, but a row
  // carrying Failed, Score FAIL or Unperformable is never settled however
  // that box came to be ticked. Shared by the row's green tint and by the
  // Owner Submitted section, so a line cannot be green in one and absent
  // from the other.
  // WHICH CAMPAIGN ASKS FOR THIS COLUMN, as a class on its heading (Megan,
  // 2026-12-10: Spectrum-only dark green, AT&T-only the same blue, needed by
  // both gold). The heading says who a column is for before anybody reads a
  // single row, and it is the same three colours as the Owner Submitted bars
  // so the two halves of the board agree. Read off ATT_ONLY/CHARTER_ONLY --
  // the same two lists stepsFor filters by -- so a column added to either
  // list is coloured without anybody remembering to come back here.
  // The short list: everybody still owing something, worst first. Owner
  // Submitted rows are gone from it by definition -- they owe nothing but
  // Apex, which is ours and runs Thursday.
  // WHAT THIS PERSON IS STILL MISSING, ON A CLICK (Megan, 2026-12-10:
  // "I don't like the names on the top. Maybe if we click their name on the
  // list a box can pop up like that square of what they are missing").
  //
  // The same square that sat in a panel above the board, now reached from the
  // name itself. The panel answered "who needs chasing" for everybody at once
  // and cost the top of the screen to do it; most of the time the question is
  // about one person, and that person is already being looked at.
  function missingBox(p) {
    const left = actionable(p);
    const stop = stoppedOf(p);
    const sub = isSubmitted(p);
    const meta = esc(campaignOf(p)) +
      (String(p['Classroom'] || '').trim()
        ? ' \u00b7 ' + esc(String(p['Classroom']).trim()) : '');
    let body;
    if (!left.length) {
      body = '<div class="fc-none">' +
        (sub ? 'Owner submitted \u2014 nothing outstanding.'
             : 'Nothing outstanding.') + '</div>';
    } else {
      body = '<div class="fc-chips">' +
        left.map(st => '<i' + (BG_STEPS.indexOf(st) >= 0 && stop
                                 ? ' class="chip-bad"' : '') + '>' +
                       esc(label(st)) + '</i>').join('') +
      '</div>';
    }
    return '<div class="fc' + (stop ? ' fc-stop' : '') + '">' +
      '<div class="fc-top">' +
        '<b>' + esc(who(p)) + '</b>' +
        '<span class="fc-meta">' + meta + '</span>' +
        (left.length ? '<span class="fc-n">' + left.length + ' left</span>'
                     : '<span class="fc-n fc-ok">done</span>') +
      '</div>' + body +
      '<button class="fc-x" type="button" aria-label="Close">\u00d7</button>' +
    '</div>';
  }

  const whoNeeds = s => ATT_ONLY.indexOf(s) >= 0 ? 'h-att'
                      : CHARTER_ONLY.indexOf(s) >= 0 ? 'h-spec' : 'h-both';

  const stoppedOf = p => BG_STEPS.some(st => {
    const g = BG[String(p[st] || '').trim().toLowerCase()];
    return !!g && g.stop;
  });
  const isSubmitted = p => !stoppedOf(p) && answered(p['Owner Submit']);
  const campaignOf = p => String((p && p['Campaign']) || '').trim()
                            || 'No campaign yet';

  function grouped(people) {
    const by = {}, shown = {};
    people.forEach(p => {
      const c = String(p['Classroom'] || '').trim() || UNASSIGNED;
      const k = roomKey(c);
      if (!(k in shown)) shown[k] = c;
      (by[k] = by[k] || []).push(p);
    });
    const nokey = roomKey(UNASSIGNED);
    const named = Object.keys(by).filter(k => k !== nokey)
      .sort((a, b) => shown[a].toLowerCase().localeCompare(shown[b].toLowerCase()));
    if (by[nokey]) named.push(nokey);
    return named.map(c => ({
      classroom: shown[c],
      people: by[c].sort((a, b) => remaining(b).length - remaining(a).length
                                   || who(a).localeCompare(who(b))),
    }));
  }

  // THE CHART. Megan, 2026-11-11: "The extension should show me the OBCL like
  // Raf's ... We want a chart that we can have a Week of drop down to select so
  // we can see all names." So the panel IS the board: a row per person, a
  // column per step, the whole week on one screen -- not a stack of cards you
  // scroll through, and not something you have to print to see as a grid.
  //
  // Classroom and Location are columns like any other, except a person fills
  // them: typed straight in the chart, saved on change. Rows are
  // ordered by classroom (same grouping as the printout) so a room reads as a
  // block even though every name is on the one chart.
  function render(root) {
    const c = counts();
    const live = state.people.filter(p => !isOff(p) && !notYet(p));
    const later = state.showLater ? state.people.filter(notYet) : [];
    const gone = state.showOff ? state.people.filter(isOff) : [];
    const shown = live.concat(later, gone);
    const weekPicker = '<select id="bd-week">' + state.weeks.map(w =>
      '<option' + (w === state.week ? ' selected' : '') + '>' + esc(w) + '</option>'
    ).join('') + '</select>';

    let html = '<div class="bd-top">' +
      '<label class="bd-wk">Week of ' + weekPicker + '</label>' +
      // ADD THIS WEEK'S GROUP TO APEX, WHICHEVER WEEK IS PICKED (Megan,
      // 2026-12-14: "we should be able to pick the WE on the obcl ext and
      // add to apex that group at any time"). The week picker has been
      // here since 2026-11-08 and the relay has always taken any week --
      // there was simply no button, so the only way in was a command line.
      // It is the picked week that goes, never "today": that is the whole
      // point, and it is how last week's group gets finished on a Monday.
      '<button id="bd-apex" class="bd-apex" type="button">' +
      'Add New Starts to Apex</button>' +
      // STEPS, and it has to say so. Beside "64 on the board" a bare "348
      // still to do" reads as people, and 348 people on a 64-person week is
      // alarming nonsense (Megan 2026-11-21: "where is this 348 coming
      // from?"). It is the sum of what every row still owes -- the same
      // number the per-row 0/10 counters break down.
      '<div class="bd-sum">' + c.live + ' on the board · ' + c.outstanding +
      ' steps still to do · ' + c.done + ' fully done</div>' +
      (c.later ? '<label class="bd-showoff"><input type="checkbox" ' +
               'id="bd-later"' + (state.showLater ? ' checked' : '') +
               '> show ' + c.later + ' starting later this week</label>' : '') +
      (c.off ? '<label class="bd-showoff"><input type="checkbox" id="bd-off"' +
               (state.showOff ? ' checked' : '') + '> show ' + c.off +
               ' removed</label>' : '') +
      // THE KEY, IN WORDS. Four colours do all the work on this board, and
      // until now the only way to learn them was to be told. Spelling them
      // out costs one line and means somebody opening this for the first
      // time can read a row without asking anybody what the shading means
      // (Megan, 2026-12-10: "where you think a 7-year-old could look at it,
      // understand it, and use it").
      '<div class="bd-key">' +
        '<span><i class="k-need"></i>still to do</span>' +
        '<span><i class="k-on"></i>done</span>' +
        '<span><i class="k-bad"></i>problem</span>' +
        '<span><i class="k-na"></i>not needed</span>' +
      '</div>' +
      // WHO TO CHASE, AND FOR WHAT, IN WORDS (Megan, 2026-12-10: "it's still
      // just not easy to look at who I need to focus on ... it's just not
      // enjoyable to look at").
      //
      // Five rounds of recolouring did not fix that, because the colours
      // were not the problem. A seventeen-column tick matrix answers "what
      // is the state of everything" -- which is not the question anybody
      // opens this to ask. Reading "who needs chasing" off it means decoding
      // ninety rows of boxes and remembering what each column was.
      //
      // So the answer is written out: the people furthest behind, named,
      // with the steps they owe spelled out beside them. The grid stays
      // underneath, unchanged, for when the detail is wanted.

      '</div>' +
      // THE SEND BAR. Hidden until somebody is picked, so the board does not
      // carry a dead button, and it says the COUNT because the thing being
      // confirmed is "how many people am I sending to".
      '<div class="bd-send" id="bd-sendbar" hidden>' +
      '<span class="bd-sendn"></span>' +
      '<button id="bd-senddd" class="bd-go">Send digi docs</button>' +
      // The same checks, writing nothing. A send cannot be undone, so the
      // only other way to find out whether this works is to send somebody
      // their documents (Megan, 2026-11-22: "I don't want to send them to a
      // real person"). Says what it is on the button, not in a tooltip.
      '<button id="bd-testdd" class="bd-try">Test — sends nothing</button>' +
      '<button id="bd-sendclear" class="bd-nvm2">clear</button>' +
      '<span class="bd-sendsaid"></span>' +
      '</div>';

    if (!shown.length) {
      html += '<p class="bd-none">Nobody on the board for that week yet.</p>';
    } else {
      // Step headings stand on end so all nine fit beside the names without
      // being shortened -- the words stay the words (Megan, 2026-11-09:
      // spelled out, never abbreviated), and they match the printed sheet.
      // The arrow is the only thing that says a sort is on, so it is drawn
      // in the heading itself rather than anywhere else on the page.
      const sortable = k => ' data-sort="' + esc(k) + '"';
      const arrow = k => (state.sort && state.sort.key === k)
        ? '<i class="bd-arrow">' + (state.sort.dir > 0 ? '\u25b2' : '\u25bc')
          + '</i>'
        : '';
      html += '<div class="bd-wrap"><table class="bd-grid"><thead><tr>' +
        // Numbered down the left, like Raf's OBCL. The number is the
        // POSITION on this chart, not anything stored -- it is there so two
        // people on the phone can say "number 7" and mean the same row.
        // Tick people off to send their digi docs. Only the rows that can be
        // sent get a box, so an empty one is never a question.
        // THE COLUMN SAYS WHAT THE TICK DOES (Megan, 2026-12-09: "it's
        // unclear what the checkbox is for"). It used to carry the words in a
        // hover tip, which is the same as not carrying them -- nobody hovers
        // a blank column to find out whether it is safe to tick.
        '<th class="h-pick" data-tip="Pick who to send digi docs to">' +
        '<span>Send Digi Docs</span></th>' +
        // EVERY HEADING SORTS. `sortable` only adds the attribute and the
        // arrow; one handler on the table does the work, so a column added
        // later is sortable without anybody remembering to wire it.
        '<th class="h-no">#</th>' +
        '<th class="h-nm"' + sortable(SORT_NAME) + '>Name' + arrow(SORT_NAME) +
        '</th>' +
        '<th class="h-camp"' + sortable('Campaign') + '>Campaign' +
        arrow('Campaign') + '</th>' +
        '<th class="h-cls"' + sortable('Classroom') + '>Classroom' +
        arrow('Classroom') + '</th>' +
        '<th class="h-loc"' + sortable('Location') + '>Location' +
        arrow('Location') + '</th>' +
        STEPS.map(s => '<th class="h-st ' + whoNeeds(s) + '"' + sortable(s) +
          (BG_STEPS.indexOf(s) >= 0 ? ' data-tip="' + esc(bgKey(s)) + '"' : '') +
          '><span>' + esc(label(s)) + arrow(s) + '</span></th>').join('') +
        // Labelled like the rest: an unlabelled column is one every ICD has
        // to click to find out what it does (Megan, 2026-11-11: "what is the
        // last unlabeled column?" / "let's call it 'Remove from onboarding'").
        '<th class="h-st h-off" title="Remove from onboarding">' +
        '<span>Remove from onboarding</span></th>' +
        '</tr></thead><tbody>';

      // Has their first day been and gone? Read off the row's own Start,
      // because the board holds people due later in the week.
      // `grp` tags every <tr> a person owns (their row AND their hidden reason
      // editor) with one class, so a removed group collapses as a unit and
      // nothing of theirs is left behind on screen.
      const rowFor = (p, no, grp) => {
        const G = grp ? ' ' + grp : '';
          let out = '';
          const left = remaining(p), b = band(p), name = who(p);
          // OWNER SUBMITTED -> THE WHOLE LINE GOES GREEN (Megan, 2026-11-11:
          // "once owner submitted their whole line should go green"). Owner
          // Submit is the attestation that every check passed, so the line is
          // settled at a glance -- it does not wait for Added to Apex, which
          // is our own step afterwards, not the office's.
          // A FAILED CHECK NEVER READS AS A GOOD LINE. Owner Submit is an
          // attestation that the checks passed, so a row carrying Failed or
          // Unperformable is not green however that box came to be ticked --
          // it is a stop, and it has to look like one. Without this, a
          // background check that came back Failed sits inside a green "all
          // good" line, which is the one way this board could do real harm.
          const stopped = stoppedOf(p);
          const sub = isSubmitted(p);
          out += '<tr class="b-' + b + (sub ? ' b-sub' : '') +
            (stopped ? ' b-stop' : '') + (isOff(p) ? ' b-gone' : '') + G +
            '" data-who="' + esc(name) + '">' +
            // Numbered: the week's register runs 1..n, and each removal
            // group counts from 1 again (Megan, 2026-11-11: "in the removals-
            // they should also be numbered"). Restarting per group is what
            // makes the heading's own count readable -- "No Show (2)" with a
            // 1 and a 2 under it, rather than a 18 and a 19 that mean nothing.
            // A box only where sending is possible: on the board for this
            // week, not removed, and the documents not already gone or
            // already asked for. Everyone else gets an empty cell, because a
            // box that refuses when you click it is worse than no box.
            '<td class="pick">' +
            // `answered`, not "non-empty": somebody already QUEUED: keeps
            // their box, because the job can still fail and then a person has
            // to be able to ask again. A second ask for somebody genuinely
            // waiting is refused on the far side, not here -- a refusal is
            // cheap, a lost retry is not.
            (!isOff(p) && !answered(p['Digi Docs'])
              ? '<input type="checkbox" class="bd-pick" data-who="' +
                esc(name) + '" title="Send digi docs to ' + esc(name) + '">'
              : '') +
            '</td>' +
            '<td class="no">' + (no == null ? '' : no) + '</td>' +
            '<td class="nm" title="What is ' + esc(name) + ' still missing?"' +
            ' data-open="' + esc(name) + '" tabindex="0">' + esc(name) +
            // Scheduled, and not in yet. Only once their start day has
            // actually arrived -- before that there is nothing to report,
            // and "not in yet" on somebody due Thursday reads as a problem.
            (!isOff(p) && dueAlready(p) && !String(p[SHOWED_UP] || '').trim()
              ? '<span class="nyet">not in yet</span>' : '') +
            // The WORD as well as the colour -- a stripe nobody can name is
            // not a status. Same wording as the printed sheet: "done" when
            // there is nothing left, otherwise how far through they are.
            (isOff(p) ? '' : '<span class="cnt">' + (b === 'done' ? 'done'
              : (stepsFor(p).length - left.length) + '/' + stepsFor(p).length) + '</span>') +
            '</td>' +
            (isOff(p)
              // Classroom and Location are things you fill in for somebody
              // who is coming. For somebody who is not, that space is where
              // the answer belongs: when they came off, and why.
              ? '<td class="gonewhy" colspan="3">' +
                // A no-show was never "removed" on a date -- nobody took them
                // off, they just never turned up -- so it says so plainly.
                (String(p['Terminated'] || '').trim()
                  ? 'Removed ' + esc(String(p['Terminated']).trim()) + ' \u00b7 '
                  : 'Did not show \u00b7 ') + '<b>' +
                esc(whyOf(p) || 'no reason recorded') +
                '</b></td>'
              : '<td class="camp"><select class="bd-camp" data-who="' + esc(name) + '">' +
            CAMPAIGNS.map(x => '<option value="' + esc(x.value) + '"' +
              (String(p['Campaign'] || '').trim() === x.value ? ' selected' : '') +
              '>' + esc(x.label) + '</option>').join('') + '</select></td>' +
            '<td class="cls"><input class="bd-cls" data-who="' + esc(name) +
            '" placeholder="—" value="' + esc(p['Classroom'] || '') + '"></td>' +
            // Where they are working from. Typed, like the classroom:
            // nothing we read holds an office's locations (Megan, 2026-11-11).
            '<td class="loc"><input class="bd-loc" data-who="' + esc(name) +
            '" placeholder="—" value="' + esc(p['Location'] || '') + '"></td>') +
            STEPS.map(st => {
              // A STEP THIS CAMPAIGN NEVER ASKS FOR IS GREYED, NOT LEFT BLANK
              // (Megan, 2026-12-10: "if the campaign doesn't require some of
              // these boxes then they should be grayed out"). An AT&T line
              // left the seven Charter columns white and a Spectrum line left
              // the two AT&T ones, and a white cell on this grid already
              // means "nobody has done this yet" -- so a finished AT&T line
              // read as though it had seven steps outstanding. The badge has
              // counted per campaign since 12/09; this makes the row agree
              // with its own badge.
              if (stepsFor(p).indexOf(st) < 0) {
                const camp = String(p['Campaign'] || '').trim();
                return '<td class="na" title="' +
                  esc(label(st) + ' \u2014 not part of ' +
                      (camp || 'this campaign')) + '"></td>';
              }
              const raw = String(p[st] == null ? '' : p[st]).trim();
              let txt = cell(raw);
              // A BLANK BOX ON A STEP THIS PERSON OWES IS THE WHOLE POINT OF
              // THE BOARD, so it is the thing with colour on it. It used to
              // be plain white -- the emptiest cell on screen -- while DONE
              // was a filled green block, which is backwards for the only
              // question anybody opens this to ask: who still needs
              // something, and what. Now the work left is what the eye
              // lands on, and a finished row is quiet.
              let k = txt === '✓' ? 'on' : (txt ? 'on val' : 'need');
              // AN ASK IS A MARK, NOT A PARAGRAPH. These columns are one
              // cell wide -- the BG codes are single letters for exactly
              // that reason -- so a NEEDS:/QUEUED: sentence dropped in raw
              // triples the row height and shoves the grid about. It gets a
              // glyph and keeps its words on hover, like every other code
              // here, and an amber that cannot be mistaken for a tick.
              if (isAsk(raw)) {
                const queued = raw.indexOf('QUEUED: ') === 0;
                txt = queued ? '⧖' : '!';
                k = 'ask' + (queued ? ' ask-q' : ' ask-n');
              }
              // HOVERING A CODE SAYS WHAT IT MEANS (Megan, 2026-11-11: "when I
              // hover over a BG status it should say what it means"). Two
              // letters are only readable to somebody who already knows the
              // list, and the list is the thing a new ICD does not have.
              let tip = label(st) + (raw ? ': ' + raw : ' \u2014 not yet');
              if (BG_STEPS.indexOf(st) >= 0) {
                const g = raw ? BG[raw.toLowerCase()] : null;
                if (g) {
                  txt = g.code; k = 'bg ' + g.cls;
                  tip = '<b>' + esc(g.code) + ' = ' + esc(g.name) +
                        '</b>' + esc(g.means);
                } else if (raw) {
                  // An unknown status keeps its own words and gets no colour.
                  // Guessing which band a status nobody has seen belongs to is
                  // how a Failed check ends up looking like progress.
                  txt = raw; k = 'bg bg-unknown';
                  tip = '<b>' + esc(raw) + '</b>Not a status we recognise ' +
                        '\u2014 shown exactly as the sheet has it.';
                } else {
                  tip = '<b>' + esc(label(st)) + ' \u2014 blank</b>' +
                    (st === 'OV BG Status'
                      ? 'OwnerVille has not relayed a result yet. It '
                        + 'follows Sterling, just later.'
                      : 'Nothing has been sent yet.');
                }
              }
              // THE ONE THING LEFT ON A GREEN LINE (Megan, 2026-11-11: "when
              // the whole line is green because they were ownersubmitted then
              // the apex column should still be yellow if not done and go
              // green when done"). Owner Submit is the office's last step;
              // Added to Apex is OURS, afterwards. Greening the whole line
              // would hide it, so it stands out amber until it is in.
              if (sub && !raw && st === APEX_STEP) k = 'todo';
              // A BG cell uses OUR tooltip (data-tip); every other cell
              // keeps the browser's plain title.
              if (BG_STEPS.indexOf(st) >= 0) {
                return '<td class="' + k + '" data-tip="' + esc(tip) +
                       '">' + esc(txt) + '</td>';
              }
              return '<td class="' + k + '" title="' + esc(tip) + '">' +
                     esc(txt) + '</td>';
            }).join('') +
            '<td class="off"><button class="' +
            (isOff(p) ? 'bd-back' : 'bd-ask') + '" data-who="' + esc(name) +
            '" title="' + (isOff(p)
              ? 'Put ' + esc(name) + ' back on onboarding'
              : 'Remove ' + esc(name) + ' from onboarding') +
            '">' + (isOff(p) ? '↩' : '×') + '</button></td>' +
            '</tr>';
        // THE REASON PICKER, under the person it is about. Hidden until the
        // remove button is pressed. Four buttons and a way out -- no typing,
        // nothing to spell, and the name is in the question so nobody removes
        // the wrong person from a row of near-identical buttons.
        if (!isOff(p)) {
          out += '<tr class="whyrow' + G + '" data-for="' + esc(name) + '" hidden>' +
            '<td colspan="' + (STEPS.length + SIDE_COLS) + '">' +
            '<span class="whyq">Remove <b>' + esc(name) +
            '</b> from onboarding \u2014 why?</span>' +
            '<span class="whypick">' +
            REASONS.map(r => '<button class="bd-why" data-who="' + esc(name) +
              '" data-why="' + esc(r) + '">' + esc(r) + '</button>').join('') +
            // OTHER, for the reason nobody thought of (Megan, 2026-11-11).
            // Last, after the five that cover most weeks, so it is the way
            // out rather than the easy first click -- a typed reason is one
            // nothing can count later.
            '<button class="bd-other" data-who="' + esc(name) +
            '">Other\u2026</button>' +
            '</span>' +
            '<span class="whytype" hidden>' +
            '<input class="bd-whytext" data-who="' + esc(name) +
            '" placeholder="Why are they coming off?" maxlength="60">' +
            '<button class="bd-whysave" data-who="' + esc(name) + '">Save</button>' +
            '</span>' +
            '<button class="bd-nvm" data-who="' + esc(name) + '">Cancel</button>' +
            '</td></tr>';
        }
        return out;
      };

      // Live first, grouped the way they print. Anyone removed goes at the
      // BOTTOM behind their own heading (Megan, 2026-11-11: "in the 'show
      // terminiated' it should populate them at the bottom and have a reason
      // why") -- they are not part of the week's work any more, and mixed in
      // among it they just make the register look longer than it is.
      //
      // OWNER SUBMITTED COMES OUT OF THE WORKING LIST (Megan, 2026-12-10:
      // "once someone has been ownersubmitted, we should move them to a
      // section called 'Owner Submitted' so that the focus is on who still
      // needs something"). They used to sit in their classroom with a green
      // tint, which is readable one row at a time but not down a register of
      // ninety: the eye still has to check every line to find the ones with
      // work left. Lifting them out means the top of the board is exactly
      // the people somebody has to do something about.
      //
      // Split by campaign and NOT collapsed ("can be split by campaign and
      // not collapsed because we still want to see it") -- unlike the removed
      // drawer, these are this week's wins and stay on screen.
      let n = 0;
      const working = live.filter(p => !isSubmitted(p));
      const settled = live.filter(isSubmitted);
      if (state.sort) {
        // An explicit sort is a deliberate override: one flat list, the way
        // the person asked for it, settled rows included.
        sorted(live).forEach(p => { html += rowFor(p, ++n); });
      } else {
        grouped(working).forEach(g => {
          g.people.forEach(p => { html += rowFor(p, ++n); });
        });
        if (settled.length) {
          const byCamp = {};
          settled.forEach(p => {
            const c = campaignOf(p);
            (byCamp[c] = byCamp[c] || []).push(p);
          });
          Object.keys(byCamp).sort().forEach(c => {
            // THE BAR CARRIES THE CAMPAIGN'S OWN COLOUR (Megan,
            // 2026-12-10: AT&T blue, Spectrum "a dark green, like hunter
            // green"). Matched the way isSpectrum matches -- Charter counts
            // as Spectrum -- so a campaign spelt "Charter" does not fall
            // through to the neutral bar and read as a third thing.
            const cl = /^(spectrum|charter)/i.test(c) ? ' sub-spec'
                     : /^at&?t/i.test(c) ? ' sub-att' : '';
            html += '<tr class="sep sep-sub' + cl + '"><td colspan="' +
              (STEPS.length + SIDE_COLS) + '">Owner Submitted \u00b7 ' +
              esc(c) + ' (' + byCamp[c].length + ')</td></tr>';
            let m = 0;
            byCamp[c].sort((a, z) => who(a).localeCompare(who(z)))
                     .forEach(p => { html += rowFor(p, ++m); });
          });
        }
      }
      // Removed people GROUPED BY REASON (Megan, 2026-11-11: "same reasons
      // should be grouped together"). Four No Shows under one No Show heading
      // is a fact about the week; the same four scattered through a list is
      // something you have to count by hand. Reason order is the pick list's,
      // so the headings do not shuffle about week to week, and anything with
      // no reason on it sits last where it is obvious.
      if (gone.length) {
        const byWhy = {};
        gone.forEach(p => {
          const w = whyOf(p) || 'No reason recorded';
          (byWhy[w] = byWhy[w] || []).push(p);
        });
        const order = REASONS.filter(r => byWhy[r])
          .concat(Object.keys(byWhy).filter(w => REASONS.indexOf(w) < 0).sort());
        // Collapsed, and each heading opens its own group (Megan, 2026-11-19:
        // "no shows ... arent collapsed", and "if they don't show they should
        // remain in the removal area as they aren't going to start more
        // onboarding"). They stay removed -- the heading's count is the fact
        // worth seeing; the names under it are only wanted on purpose.
        order.forEach((w, i) => {
          const gc = 'og' + i;
          html += '<tr class="sep sep-off off-head" data-grp="' + gc + '">' +
            '<td colspan="' + (STEPS.length + SIDE_COLS) + '">' +
            '<span class="off-caret">\u25b8</span> Removed \u00b7 ' + esc(w) +
            ' (' + byWhy[w].length + ')</td></tr>';
          let m = 0;
          byWhy[w].sort((a, z) => who(a).localeCompare(who(z)))
                  .forEach(p => { html += rowFor(p, ++m, gc + ' og-hid'); });
        });
      }
      html += '</tbody></table></div>';
    }

    // Print ONE classroom at a time (Megan, 2026-11-09: "a print option where
    // I can just pick a classroom to print - one at a time if I want"). The
    // leader running Tuesday AM wants Tuesday AM, not the whole week's stack
    // with theirs somewhere in it. "All classrooms" is still there for the
    // ICD who prints the lot on a Sunday night.
    const rooms = grouped(live).map(g => g.classroom);
    html += '<div class="bd-print"><select id="bd-which">' +
      '<option value="">All classrooms</option>' +
      rooms.map(r => '<option' + (r === state.printRoom ? ' selected' : '') +
                     ' value="' + esc(r) + '">' + esc(r) + '</option>').join('') +
      '</select><button id="bd-print" class="bd-primary">Print</button></div>';
    root.innerHTML = html;
    wire(root);
    tipFor(root);
  }

  function wire(root) {
    const el = id => root.querySelector('#' + id);

    // Clicking a name opens that person's missing-steps box beside the row,
    // and anything else shuts it. One box at a time, on purpose: it answers
    // "what does THIS person still owe", which is a question about one row.
    // document, NOT root: the box is appended to the body so it can float
    // over the grid, which means it is not inside root to be found there.
    const shutBox = () => {
      const open = document.querySelector('.bd-pop');
      if (open) open.remove();
    };
    root.querySelectorAll('td.nm[data-open]').forEach(td => {
      const show = ev => {
        ev.stopPropagation();
        const was = document.querySelector('.bd-pop');
        shutBox();
        if (was && was.dataset.for === td.dataset.open) return;  // click = toggle
        const p = (state.people || []).find(x => who(x) === td.dataset.open);
        if (!p) return;
        const box = document.createElement('div');
        box.className = 'bd-pop';
        box.dataset.for = td.dataset.open;
        box.innerHTML = missingBox(p);
        document.body.appendChild(box);
        const r = td.getBoundingClientRect();
        // Below the name, nudged left if it would run off the right edge.
        const w = box.offsetWidth || 300;
        box.style.top = (window.scrollY + r.bottom + 6) + 'px';
        box.style.left = (window.scrollX +
          Math.max(8, Math.min(r.left, window.innerWidth - w - 12))) + 'px';
        const x = box.querySelector('.fc-x');
        if (x) x.onclick = e => { e.stopPropagation(); shutBox(); };
      };
      td.onclick = show;
      td.onkeydown = e => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); show(e); }
        if (e.key === 'Escape') shutBox();
      };
    });
    document.addEventListener('click', shutBox);
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') shutBox();
    });
    if (el('bd-week')) el('bd-week').onchange = async e => {
      await load(state.office, e.target.value);
      render(root);
    };
    // TWO PRESSES, because this CREATES PAYROLL RECORDS. The first press
    // says which week and how many people; the second sends it. Same
    // reasoning as Remove below -- one small button in a row of them, and
    // this one cannot be undone from here.
    if (el('bd-apex')) el('bd-apex').onclick = async () => {
      const b = el('bd-apex');
      const start = mondayOf(state.week);
      if (!start) {
        b.textContent = "Can't read that week";
        return;
      }
      const live = state.people.filter(p => !isOff(p)).length;
      if (b.dataset.armed !== '1') {
        b.dataset.armed = '1';
        b.classList.add('bd-apex-armed');
        b.textContent = 'Send ' + live + ' to Apex for ' + state.week + '?';
        // One press only: wandering off must not leave it armed.
        setTimeout(() => {
          if (b.dataset.armed === '1') {
            b.dataset.armed = '';
            b.classList.remove('bd-apex-armed');
            b.textContent = 'Add New Starts to Apex';
          }
        }, 12000);
        return;
      }
      b.dataset.armed = '';
      b.classList.remove('bd-apex-armed');
      b.disabled = true;
      b.textContent = 'Sending…';
      // GENDER IS NOT ASKED FOR HERE. Lucy guesses it from the first name
      // on the office's own machine (Megan, 2026-11-24), so nothing about
      // who is in the week travels in -- the office computer reads that
      // off its own board when the job runs.
      const got = await ask('apex_week', {office: state.office,
                                          week_start: start});
      if (got && got.ok) {
        b.textContent = got.already_running
          ? 'Already running for that week'
          : 'Sent — Added to Apex fills in as it goes';
      } else {
        b.textContent = (got && got.error) || 'No answer from Lucy';
      }
    };
    if (el('bd-off')) el('bd-off').onchange = e => {
      state.showOff = e.target.checked;
      render(root);
    };
    if (el('bd-later')) el('bd-later').onchange = e => {
      state.showLater = e.target.checked;
      render(root);
    };
    // Remove is TWO steps on purpose: press x, then say why. It is a small
    // button in a column of small buttons, and a mis-click would take somebody
    // off the register the classroom leader prints. The second press is both
    // the confirmation and the reason, so it is one extra click, not two.
    const shut = () => root.querySelectorAll('.whyrow')
      .forEach(r => { r.hidden = true; });
    root.querySelectorAll('.bd-ask').forEach(b => {
      b.onclick = () => {
        const open = root.querySelector('.whyrow[data-for="' +
          (b.dataset.who || '').replace(/"/g, '\\"') + '"]');
        const was = open && !open.hidden;
        shut();                       // only ever one question on screen
        if (open) open.hidden = was;
      };
    });
    const mark = async (who, action, reason) => {
      await ask('board_mark', {office: state.office, week: state.week,
                               names: [who], action: action, reason: reason || ''});
      await load(state.office, state.week);
      render(root);
    };
    root.querySelectorAll('.bd-nvm').forEach(b => { b.onclick = shut; });

    // ---- send digi docs to the people ticked off
    const picked = () => [...root.querySelectorAll('.bd-pick:checked')]
      .map(b => b.dataset.who);
    const bar = root.querySelector('#bd-sendbar');
    const said = root.querySelector('.bd-sendsaid');
    const refresh = () => {
      const n = picked().length;
      if (!bar) return;
      bar.hidden = !n;
      const lbl = root.querySelector('.bd-sendn');
      if (lbl) lbl.textContent = n === 1 ? '1 person picked'
                                         : n + ' people picked';
    };
    // ONE HANDLER FOR EVERY HEADING. Click sorts, click again flips, click a
    // third time drops back to the classroom grouping -- so there is always a
    // way back to the default without reloading, and nothing to read a manual
    // about (Megan's 7-year-old-simple rule).
    root.querySelectorAll('.bd-grid thead [data-sort]').forEach(th => {
      th.onclick = () => {
        const k = th.dataset.sort;
        const cur = state.sort;
        state.sort = !cur || cur.key !== k ? {key: k, dir: 1}
                   : cur.dir > 0 ? {key: k, dir: -1}
                   : null;
        render(root);
      };
    });
    root.querySelectorAll('.bd-pick').forEach(b => { b.onchange = refresh; });
    const clear = root.querySelector('#bd-sendclear');
    if (clear) clear.onclick = () => {
      root.querySelectorAll('.bd-pick').forEach(b => { b.checked = false; });
      if (said) said.textContent = '';
      refresh();
    };
    const go = root.querySelector('#bd-senddd');
    const try_ = root.querySelector('#bd-testdd');
    const run = async dry => {
      const names = picked();
      if (!names.length) return;
      // SENDING CANNOT BE UNDONE. Generating the bundle IS the send, so the
      // names are read back before it happens -- this is the last point at
      // which somebody can notice they ticked the wrong line. A dry run
      // writes nothing, so it does not ask: a confirm on something harmless
      // only teaches people to click through confirms.
      if (!dry) {
        const who = names.length <= 6 ? names.join(', ')
                                      : names.slice(0, 6).join(', ') +
                                        ' and ' + (names.length - 6) + ' more';
        if (!confirm('Send digi docs to ' + names.length +
                     (names.length === 1 ? ' person' : ' people') + '?\n\n' +
                     who + '\n\nThis also creates their AT&T courses. ' +
                     'It cannot be undone.')) return;
      }
      if (go) go.disabled = true;
      if (try_) try_.disabled = true;
      if (said) said.textContent = dry ? 'checking…' : 'asking Lucy…';
      const got = await ask('board_digi_docs',
                            {office: state.office, week: state.week,
                             names: names, dry: !!dry});
      if (go) go.disabled = false;
      if (try_) try_.disabled = false;
      if (!got || !got.ok) {
        if (said) said.textContent = (got && got.error) || 'No answer from Lucy.';
        return;
      }
      // Say what happened to WHOM. A bare "done" after a send that refused
      // half the selection is how somebody comes back tomorrow and asks
      // again for the people who never went.
      const bits = [];
      if ((got.queued || []).length) {
        bits.push(dry
          ? 'would send to ' + got.queued.length + ' (' +
            got.queued.join(', ') + ') on ' + (got.machine || 'Lucy')
          : got.queued.length + ' queued on ' + (got.machine || 'Lucy'));
      }
      (got.refused || []).forEach(r => { bits.push(r.name + ': ' + r.why); });
      if (said) {
        said.textContent = (dry ? 'TEST — nothing sent · ' : '') +
          (bits.join(' · ') || 'nothing to send');
      }
      if (!dry) {
        await load(state.office, state.week);
        render(root);
      }
    };
    if (go) go.onclick = () => run(false);
    if (try_) try_.onclick = () => run(true);
    refresh();

    // Open or shut one removed group. Toggling a CSS class rather than the
    // `hidden` attribute on purpose: the reason-editor row carries its own
    // `hidden`, and reusing it here would pop every editor open on expand.
    root.querySelectorAll('.off-head').forEach(h => {
      h.onclick = () => {
        const gc = h.dataset.grp;
        const shutNow = root.querySelector('.' + gc + '.og-hid');
        root.querySelectorAll('.' + gc).forEach(
          r => r.classList.toggle('og-hid', !shutNow));
        const c = h.querySelector('.off-caret');
        if (c) c.textContent = shutNow ? '▾' : '▸';
      };
    });
    // "Other" swaps the pick list for a box. The question stays on screen, so
    // it is still obvious who is being removed while they type.
    root.querySelectorAll('.bd-other').forEach(b => {
      b.onclick = () => {
        const row = b.closest('tr');
        row.querySelector('.whypick').hidden = true;
        const box = row.querySelector('.whytype');
        box.hidden = false;
        box.querySelector('.bd-whytext').focus();
      };
    });
    const typed = async i => {
      const why = i.value.trim();
      // A blank "Other" is not a reason. Saying nothing would record a
      // removal nobody can explain later, which is the whole point of asking.
      if (!why) { i.focus(); return; }
      i.disabled = true;
      await mark(i.dataset.who, 'terminate', why);
    };
    root.querySelectorAll('.bd-whytext').forEach(i => {
      i.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); typed(i); } };
    });
    root.querySelectorAll('.bd-whysave').forEach(b => {
      b.onclick = () => typed(b.closest('tr').querySelector('.bd-whytext'));
    });
    root.querySelectorAll('.bd-why').forEach(b => {
      b.onclick = async () => {
        b.disabled = true;
        await mark(b.dataset.who, 'terminate', b.dataset.why);
      };
    });
    root.querySelectorAll('.bd-back').forEach(b => {
      // Putting somebody back asks nothing: it undoes a removal, and the
      // reason is cleared with it.
      b.onclick = async () => { b.disabled = true; await mark(b.dataset.who, 'restore'); };
    });
    root.querySelectorAll('.bd-camp').forEach(i => {
      i.onchange = async () => {
        const a = {}; a[i.dataset.who] = i.value;
        await ask('board_campaign', {office: state.office, week: state.week,
                                     assignments: a});
        await load(state.office, state.week);
        render(root);
      };
    });
    root.querySelectorAll('.bd-cls').forEach(i => {
      i.onchange = async () => {
        const a = {}; a[i.dataset.who] = i.value.trim();
        await ask('board_classroom', {office: state.office, week: state.week,
                                      assignments: a});
        await load(state.office, state.week);
        render(root);
      };
    });
    root.querySelectorAll('.bd-loc').forEach(i => {
      i.onchange = async () => {
        const a = {}; a[i.dataset.who] = i.value.trim();
        await ask('board_location', {office: state.office, week: state.week,
                                     assignments: a});
        await load(state.office, state.week);
        render(root);
      };
    });
    if (el('bd-which')) el('bd-which').onchange = e => { state.printRoom = e.target.value; };
    if (el('bd-print')) el('bd-print').onclick = () => printSheets(state.printRoom);
  }

  // One printed sheet per classroom, laid out like Raf's OBCL: a row per
  // person, a column per step, ticks shaded and blanks left open for the
  // leader's pen. Mirrors icd_onboarding.board.print_html so paper and screen
  // agree -- if one changes, change both.
  //
  // `room` prints that classroom alone; empty prints them all.
  function printSheets(room) {
    // PAPER MATCHES THE SCREEN. The leader carries this sheet into the room,
    // so somebody who starts on the Wednesday has no line on Monday's
    // register -- printing them would hand the room a list of people who
    // are not in it (Megan, 2026-12-14).
    //
    // A REGISTER LISTS EVERYONE EXPECTED, not everyone already confirmed
    // present (Megan, 2026-12-14: "when I go to print Bas' classroom only 3
    // show but our OBCL shows 5"). `isOff` folds away an un-ticked no-show,
    // which is right on screen -- but AppStream's Showed Up is ticked DURING
    // the session, off this very sheet, so filtering by it hands the leader
    // a register with the people they are about to tick already missing.
    // Somebody terminated is still dropped: they are not coming.
    const isGone = p => !!String(p['Terminated'] || '').trim();
    const live = state.people.filter(p => !isGone(p) && !notYet(p));
    const pages = grouped(live).filter(g => !room || g.classroom === room);
    if (!pages.length) { alert('Nothing to print for that classroom.'); return; }
    let html = '<!doctype html><meta charset="utf-8"><title>Onboarding</title>' +
      '<style>@page{margin:10mm;size:landscape}' +
      'body{font:10pt/1.3 -apple-system,Helvetica,Arial,sans-serif;color:#111}' +
      '.sheet{page-break-after:always}.sheet:last-child{page-break-after:auto}' +
      'h1{font-size:18pt;margin:0 0 2pt}.sub{color:#555;font-size:9.5pt;margin-bottom:9pt}' +
      'table{border-collapse:collapse;width:100%}th,td{border:.8pt solid #999;padding:4pt 5pt}' +
      'thead th{background:#0f5c4d;color:#fff;font-size:8.5pt;text-align:center;vertical-align:bottom}' +
      'thead th.nm{text-align:left;width:22%}' +
      'tbody td{height:20pt;text-align:center;font-size:10pt}' +
      'tbody td.nm{text-align:left;font-weight:600;white-space:nowrap}' +
      'tbody tr:nth-child(even) td{background:#FAFAFA}' +
      'td.on{background:#E6F4EA!important;color:#1e6b34;font-weight:700}' +
      'td.val{font-size:8.5pt}' +
      'td.nm span{font-weight:400;font-size:8pt;text-transform:uppercase;margin-left:5pt}' +
      '.b-done td.nm{border-left:4pt solid #1e6b34}' +
      '.b-close td.nm{border-left:4pt solid #7a5a00}' +
      '.b-behind td.nm{border-left:4pt solid #8a1c13}' +
      '.key{font-size:8.5pt;color:#555;margin-top:8pt}</style>';
    // NOT EVERY COLUMN IS THE LEADER'S TO TICK. Added to Apex happens after
    // the room, on a machine, by us -- the person holding this sheet cannot
    // do it and should not be looking at an empty box asking them to
    // (Megan, 2026-12-14). Screen keeps it: there it is a thing we track.
    const MINE = STEPS.filter(c => label(c) !== 'Added to Apex');
    // AND NOT EVERY COLUMN BELONGS TO THE ROOM. `stepsFor` already knows a
    // Charter course is not an AT&T person's to do -- the screen blacks
    // those boxes out -- but paper was printing the whole of STEPS, so an
    // all-AT&T classroom went in carrying Charter D2D Course and Data
    // Security Course as blank boxes, which reads as work owed (Megan,
    // 2026-12-14: "Bass also shouldn't be being told to get these items
    // done if they're not for his campaign").
    //
    // The UNION over the page's own people, not the first person's steps: a
    // room with both campaigns in it still needs both sets of columns, and
    // dropping one would hide real work from whoever is in that half.
    const stepsOf = people =>
      MINE.filter(c => people.some(p => stepsFor(p).indexOf(c) >= 0));

    pages.forEach(g => {
      const PRINT_STEPS = stepsOf(g.people);
      const out = g.people.reduce((n, p) => n + remaining(p).length, 0);
      html += '<div class="sheet"><h1>' + esc(g.classroom) + '</h1>' +
        '<div class="sub">Week of ' + esc(state.week) + ' · ' + g.people.length +
        ' people · ' + (out ? out + ' still to do' : 'everything done') + '</div>' +
        '<table><thead><tr><th class="nm">Name</th>' +
        PRINT_STEPS.map(c => '<th>' + esc(label(c)) + '</th>').join('') +
        '</tr></thead><tbody>';
      g.people.forEach(p => {
        const b = band(p), left = remaining(p);
        html += '<tr class="b-' + b + '"><td class="nm">' + esc(who(p)) +
          '<span>' + (b === 'done' ? 'done'
                      : (stepsFor(p).length - left.length) + '/' + stepsFor(p).length) +
          '</span></td>' +
          PRINT_STEPS.map(c => {
            const t = cell(p[c]);
            const k = t === '\u2713' ? 'on' : (t ? 'on val' : '');
            return '<td class="' + k + '">' + esc(t) + '</td>';
          }).join('') + '</tr>';
      });
      html += '</tbody></table><div class="key">A blank cell is one to tick off ' +
        'here.</div></div>';
    });
    const w = window.open('', '_blank');
    w.document.write(html);
    w.document.close();
    w.focus();
    w.print();
  }

  window.LucyBoard = {load, render, state, remaining, stepsFor, band, grouped, counts,
                      BG, REASONS,
                      // Exported so a test can hold these in step with
                      // board.NOT_ANSWERS: two lists of the same prefixes,
                      // and if they drift the panel and the sheet disagree
                      // about who still owes a step.
                      askPrefixes: () => ASK_PREFIXES.slice(),
                      answered, isAsk,
                      printSheets};
})();
