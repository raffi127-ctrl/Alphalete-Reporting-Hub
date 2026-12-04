/**
 * Owner commission sheets — instant % sync (Maud 2026-12-01).
 *
 * Typing a % on "Reps Name & Commission Payout" (column B) moves it to B2 of
 * the rep's own tab and puts the link formula back, so the rep tab always
 * holds the % and both places stay in step. (Typing on the rep tab already
 * updates the payout tab by formula — no script needed for that way.)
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
const NAME_RE = /^[A-Z]{1,4} \d{1,2}\.\d{1,2}\.\d{2}$/;
const KEEP_DAYS = 21;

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
  while (folders.hasNext()) {
    const files = folders.next().getFilesByType(MimeType.GOOGLE_SHEETS);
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
  if (e.range.getColumn() > 2 || e.range.getLastColumn() < 2) return;
  const head = sh.getRange(1, 1, 1, 3).getValues()[0];
  if (head[1] !== 'Commission %' || head[2] !== 'Revenue Brought In') return;  // not an owner sheet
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
    const cell = sh.getRange(r, 2);
    if (cell.getFormula()) continue;                // still linked — nothing typed
    const tab = tabs[name];
    if (!tab) continue;
    let v = cell.getValue();
    if (typeof v === 'number' && v > 1) v = v / 100;  // "45" -> 45%
    tab.getRange('B2').setValue(v);
    const ref = "'" + tab.getName().replace(/'/g, "''") + "'";
    cell.setFormula('=IF(' + ref + '!$B$2="","",' + ref + '!$B$2)');
  }
}
