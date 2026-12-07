/**
 * Owner commission sheets — instant % sync (Maud 2026-12-01).
 *
 * Typing a % on "Reps Name & Commission Payout" (column B) moves it to B2 of
 * the rep's own tab and puts the link formula back, so the rep tab always
 * holds the % and both places stay in step. (Typing on the rep tab already
 * updates the payout tab by formula — no script needed for that way.)
 * A bonus typed in the Training or Regular Bonus column (F, or E on
 * Option 2) adds "Training or Regular Bonus" + "Final Pay"
 * rows to the top of the rep's tab (and takes them off when cleared).
 *
 * ONE standalone Apps Script, set up once (script.google.com → New project →
 * paste this → Run "setup" → allow). Every 10 minutes it finds owner sheets
 * named "<INITIALS> M.D.YY" in any "Commission Sheets" folder (made in the last
 * 21 days) and attaches the onEdit trigger to the new ones; old ones are let
 * go. Raf's "RH …" sheets are never touched (different layout).
 * Mirror of owner_pct.refresh() — the Python refresh still does the same
 * thing on its schedule, so nothing breaks if this script isn't running.
 */
const PAYOUT = 'Reps Name & Commission Payout';
const NAME_RE = /^[A-Z]{1,4} \d{1,2}\.\d{1,2}\.\d{2}( - Option 2)?$/;
const KEEP_DAYS = 21;
const BONUS = 'Training or Regular Bonus';

function setup() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'attachNew')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('attachNew').timeBased().everyMinutes(10).create();
  attachNew();
}

function attachNew() {
  const triggers = ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === 'syncPct');
  const have = new Set(triggers.map(t => t.getTriggerSourceId()));
  const keep = new Set();
  const folders = DriveApp.getFoldersByName('Commission Sheets');
  const scan = [];                     // Commission Sheets + one level of sub-folders
  while (folders.hasNext()) {          // (Hammad / Salik share one folder — Maud 12/7)
    const cf = folders.next();
    scan.push(cf);
    const subs = cf.getFolders();
    while (subs.hasNext()) scan.push(subs.next());
  }
  for (const fo of scan) {
    const files = fo.getFilesByType(MimeType.GOOGLE_SHEETS);
    while (files.hasNext()) {
      const f = files.next();
      const name = f.getName().trim();
      if (!NAME_RE.test(name) || name.startsWith('RH ')) continue;
      if (Date.now() - f.getDateCreated().getTime() > KEEP_DAYS * 864e5) continue;
      keep.add(f.getId());
      if (!have.has(f.getId())) {
        ScriptApp.newTrigger('syncPct').forSpreadsheet(f.getId()).onEdit().create();
        Logger.log('attached: ' + name);
      }
    }
  }
  triggers.filter(t => !keep.has(t.getTriggerSourceId())).forEach(t => ScriptApp.deleteTrigger(t));
}

function syncPct(e) {
  const sh = e.range.getSheet();
  if (sh.getName() !== PAYOUT) return;
  const head = sh.getRange(1, 1, 1, 8).getValues()[0].map(h => String(h).trim());
  if (head[1] !== 'Commission %' || head[2] !== 'Revenue Brought In') return;  // not an owner sheet
  // columns found by header: Option 1 bonus = F / Final Pay = G, Option 2 = E / F
  const bcol = head.indexOf(BONUS) + 1, fcol = head.indexOf('Final Pay') + 1;
  const c1 = e.range.getColumn(), c2 = e.range.getLastColumn();
  const doPct = c1 <= 2 && c2 >= 2;                         // B  Commission %
  const doBonus = bcol > 0 && c1 <= bcol && c2 >= bcol;     // Training or Regular Bonus
  if (!doPct && !doBonus) return;
  const ss = e.source;
  const tabs = {};                                   // rep name (B1) -> sheet
  ss.getSheets().forEach(t => {
    if (t.getName() === PAYOUT) return;
    const ab = t.getRange('A1:B1').getValues()[0];
    if (ab[0] === 'Rep') tabs[String(ab[1]).trim()] = t;
  });
  for (let r = Math.max(2, e.range.getRow()); r <= e.range.getLastRow(); r++) {
    const name = String(sh.getRange(r, 1).getValue()).trim();
    if (!name || name.toUpperCase() === 'TOTAL') break;
    const tab = tabs[name];
    if (!tab) continue;
    if (doPct) movePct(sh, r, tab);
    if (doBonus) bonusRows(tab, sh.getRange(r, bcol).getValue(), bcol, fcol);
  }
}

/** % typed on the payout tab -> rep tab B2, link formula put back. */
function movePct(sh, r, tab) {
  const cell = sh.getRange(r, 2);
  if (cell.getFormula()) return;                  // still linked — nothing typed
  let v = cell.getValue();
  if (typeof v === 'number' && v > 1) v = v / 100;  // "45" -> 45%
  tab.getRange('B2').setValue(v);
  const ref = "'" + tab.getName().replace(/'/g, "''") + "'";
  cell.setFormula('=IF(' + ref + '!$B$2="","",' + ref + '!$B$2)');
}

/** Bonus typed in F (Maud 12/7): the rep tab's top block gets
 *  "Training or Regular Bonus" + "Final Pay" rows; cleared -> rows go away.
 *  Same rows/formulas as owner_pct.top_rows() (Python refresh does it too). */
function bonusRows(tab, bonus, bcol, fcol) {
  const want = bonus !== '' && bonus !== 0 && bonus !== null;
  const a = tab.getRange(1, 1, 12, 1).getValues().map(x => String(x[0]).trim());
  let top = 0;
  while (top < a.length && a[top]) top++;
  const at = a.indexOf(BONUS);                       // 0-based row of the bonus label
  const p = "'" + PAYOUT + "'!";
  const letter = n => String.fromCharCode(64 + n);
  const look = col => '=IFERROR(INDEX(' + p + '$' + col + ':$' + col + ',MATCH($B$1,' + p + '$A:$A,0)),"")';
  if (want && at < 0) {
    tab.insertRowsAfter(top, 2);
    const rows = tab.getRange(top + 1, 1, 2, 2);
    tab.getRange(3, 1, 1, 2).copyTo(tab.getRange(top + 1, 1, 1, 2), {formatOnly: true});   // plain money row
    tab.getRange(4, 1, 1, 2).copyTo(tab.getRange(top + 2, 1, 1, 2), {formatOnly: true});   // cyan like Total Payout
    rows.setValues([[BONUS, look(letter(bcol))], ['Final Pay', look(letter(fcol))]]);
    if (tab.getColumnWidth(1) < BONUS.length * 8 + 24) tab.setColumnWidth(1, BONUS.length * 8 + 24);
  } else if (!want && at >= 0) {
    const n = a[at + 1] === 'Final Pay' ? 2 : 1;
    tab.deleteRows(at + 1, n);
  }
}
