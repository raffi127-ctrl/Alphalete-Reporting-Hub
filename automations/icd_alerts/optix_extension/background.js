// Lucy Optix — reads the Lead Details tab the office already has open in its
// OWN Chrome and sends per-rep COUNTS to the Lucy relay.
// Megan 2026-11-06: Optix refuses data to any browser a program launches, so
// Lucy reads it from the office's everyday Chrome instead.
//
// THE ONE EXCEPTION TO "NEVER AN ADDRESS" (Megan's yes, 2026-12-02, asked by
// Carlos): the houses marked SALE MADE today also go out, with the Verizon
// order number Optix writes into the disposition, so the Verizon Order Log
// (verizon_office/order_log_tab) can show where each sale is -- Credico's
// daily file has the customer's name and nothing else to find them by. A
// house that was knocked and not sold still leaves this computer as a count
// and nothing more. See saleLeads() below for exactly which fields travel.
const RELAY = "https://script.google.com/macros/s/AKfycbwl4YR_SsJyWWRFV3cEQrNGq3vzqFDMUBGm4v692ZBJnfHVFMvnTfFm9vxG_r5cE4Wn/exec";
const LEAD_DETAILS = "optixtogo.verizon.com/SimplexMS/Web/LeadListWeb/";
const EVERY_MIN = 10;
const AGENT = "lucy-optix-ext/1.0.4";   // 1.0.4 = the 10-minute timer re-arms itself

// THE TIMER IS CHECKED EVERY TIME THIS FILE WAKES UP, not only when the
// add-on is installed or Chrome starts. Chrome does not promise to keep an
// alarm: it can be gone after a restart or an update, and neither of those
// two events is guaranteed to run again. On Saturday 2026-12-05 Nico's reps
// knocked from 10:49 AM and nothing reached Lucy until he pressed "Send my
// knocks now" himself at 2:25 PM -- the button worked, the timer was simply
// not there, and nothing said so. So: if the alarm is missing, make it, with
// the first read one minute out so a missed morning is caught up at once.
function ensureAlarm() {
  chrome.alarms.get("read", a => {
    if (!a) chrome.alarms.create("read", {delayInMinutes: 1, periodInMinutes: EVERY_MIN});
  });
}
ensureAlarm();
chrome.runtime.onInstalled.addListener(ensureAlarm);
chrome.runtime.onStartup.addListener(ensureAlarm);
chrome.alarms.onAlarm.addListener(a => {
  if (a.name !== "read") return;
  // Stamped BEFORE the read, so the popup can show that the timer is alive
  // even on a read that fails.
  chrome.storage.local.set({auto: new Date().toLocaleTimeString()});
  readNow("timer");
});
chrome.runtime.onMessage.addListener((m, _s, reply) => {
  if (m && m.readNow) { ensureAlarm(); readNow("button").then(reply); return true; }
});

function todayLocal(tz) {
  const p = new Intl.DateTimeFormat("en-US", {timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit"})
    .formatToParts(new Date()).reduce((o, x) => (o[x.type] = x.value, o), {});
  return {mdy: `${p.month}/${p.day}/${p.year}`, iso: `${p.year}-${p.month}-${p.day}`};
}
function hourLocal(tz) {
  return Number(new Intl.DateTimeFormat("en-US", {timeZone: tz, hour: "2-digit", hour12: false}).format(new Date()));
}

async function status(text, ok) {
  await chrome.storage.local.set({last: {text, ok, at: new Date().toLocaleTimeString()}});
}

// Runs IN THE PAGE (world MAIN) so it can see Optix's own Angular data.
// Sets the Disposition Date to today, presses Apply, waits for the result,
// and returns ONLY {agent, latestDisposition, totalDisposition} per row.
async function pageRead(mdy) {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  // THE FILTER PANEL IS REMOVED, not hidden, once results show (Angular
  // ng-if on showFilter). Its toggle is the options icon beside "Details" --
  // NOT the back button next to it, which leaves for the dashboard.
  const hasApply = () => [...document.querySelectorAll("button")].some(b => /^\s*apply\s*$/i.test(b.textContent || ""));
  if (!hasApply()) {
    const t = document.querySelector('span.vzicon.icon-options[ng-click*="showFilter"]');
    if (t) { t.click(); await sleep(1500); }
  }
  const boxes = [...document.querySelectorAll("input")].filter(i => /MM\/DD\/YYYY/i.test(i.placeholder || ""));
  if (boxes.length < 2) return {error: "Open Smart Leads → Lead Details in this tab (the date boxes were not found)."};
  for (const b of boxes.slice(0, 2)) {
    b.value = mdy;
    if (window.angular) { try { angular.element(b).val(mdy).triggerHandler("input"); angular.element(b).triggerHandler("change"); } catch (e) {} }
    b.dispatchEvent(new Event("input", {bubbles: true})); b.dispatchEvent(new Event("change", {bubbles: true}));
  }
  // textContent, not innerText: after an Apply the filter panel FOLDS AWAY and a
  // hidden button's innerText is "" (Megan's first real test, 2026-11-07).
  const apply = [...document.querySelectorAll("button")].find(b => /^\s*apply\s*$/i.test(b.textContent || ""));
  if (!apply) return {error: "No Apply button on this tab."};
  const before = document.body.innerText.match(/(\d+) dispositions from (\d+) unique leads/);
  apply.click();
  for (let i = 0; i < 60; i++) {           // up to ~60 s for Optix to answer
    await sleep(1000);
    // OPTIX'S OWN "NOTHING YET" is a real answer, not a wait: before the
    // first knock of the day the grid says exactly this (Saturday 2026-11-07
    // 9:20am) and has no count line at all.
    if (i > 2 && /No data found matching the given filter criteria/i.test(document.body.innerText)) {
      return {rows: [], page: 0, none: true};
    }
    const m = document.body.innerText.match(/(\d+) dispositions from (\d+) unique leads/);
    if (m && (!before || i > 3)) {
      const tr = [...document.querySelectorAll("tr")].find(t => t.querySelector("td"));
      let s = tr && window.angular ? angular.element(tr).scope() : null;
      while (s && !s.summaryList) s = s.$parent;
      if (!s) { if (m[1] === "0") return {rows: [], page: 0}; continue; }
      // A TIME, IF OPTIX KEEPS ONE (Megan 2026-11-07: fill First/Last Knock
      // now, not tomorrow). Only fields whose value carries a clock time
      // (h:mm) and whose NAME says date or time -- never an address field.
      const timeKey = (x) => Object.keys(x).find(k => /date|time/i.test(k) && !/addr|cust|name/i.test(k)
        && /\d{1,2}:\d{2}/.test(String(x[k] || "")));
      const sample = s.summaryList.find(x => timeKey(x));
      const tk = sample ? timeKey(sample) : "";
      // SOLD HOUSES ONLY (Megan 2026-12-02): the rows whose latest
      // disposition is "Sale Made - ... - <order number>". From each, the
      // fields that say WHERE the house is or HOW to reach the customer
      // (address, city, state, zip, phone, customer name) -- plain values,
      // no nested objects, never Angular's own $$hashKey. The row's field
      // NAMES (no values) ride along once, so the Python side can see what
      // Optix actually has -- whether a phone exists is unknown until then.
      const WANT = /addr|street|city|state|zip|postal|phone|mobile|mtn|\btn\b|cust|name|first|last/i;
      const SKIP = /^\$\$|^agent$|disposition|^total/i;
      const sales = [];
      for (const x of s.summaryList) {
        const d = String(x.latestDisposition || "");
        if (!/^\s*sale made/i.test(d)) continue;
        const om = /(\d{8,12})/.exec(d);
        const fields = {};
        for (const k of Object.keys(x)) {
          if (SKIP.test(k) || !WANT.test(k)) continue;
          const v = x[k];
          if (v === null || v === undefined || typeof v === "object") continue;
          const sv = String(v).replace(/\s+/g, " ").trim();
          if (sv) fields[k] = sv;
        }
        sales.push({agent: x.agent, order: om ? om[1] : "", disposition: d.trim(), fields});
      }
      const fieldNames = sales.length ? Object.keys(s.summaryList.find(x => /^\s*sale made/i.test(String(x.latestDisposition || ""))))
        .filter(k => !/^\$\$/.test(k)) : [];
      return {page: Number(m[1]), timeField: tk, sales, fieldNames, rows: s.summaryList.map(x => ({agent: x.agent,
        latestDisposition: x.latestDisposition, totalDisposition: x.totalDisposition,
        when: tk ? String(x[tk] || "") : ""}))};
    }
  }
  return {error: "Optix did not answer within a minute."};
}

function tally(rows, rules) {
  const keys = ["Doors", "Knocks", "Talk To", ...rules.rules.map(r => r[1]), "Other", "Do Not Knock"];
  const talk = new Set(["No Interest", "Declined", "Stop Back", "Appointment", "Sale Started", "Sale", "Canceled", "Existing Customer"]);
  const reps = {}, unknown = [];
  for (const r of rows) {
    const n = Math.floor(Number(r.totalDisposition || 0)), d = (r.latestDisposition || "").trim();
    if (n <= 0 && !d) continue;
    const rep = (r.agent || "").replace(/\s+/g, " ").trim() || "(unassigned)";
    const c = reps[rep] || (reps[rep] = Object.fromEntries([...new Set(keys)].map(k => [k, 0])));
    c.Doors += 1; c.Knocks += Math.max(n, 1);
    if (!d) continue;
    const hit = rules.rules.find(([rx]) => new RegExp(rx, "i").test(d));
    const b = hit ? hit[1] : "Other";
    c[b] += 1; if (talk.has(b)) c["Talk To"] += 1;
    if (new RegExp(rules.dnk, "i").test(d)) c["Do Not Knock"] += 1;
    if (b === "Other" && !unknown.includes(d)) unknown.push(d);
  }
  return {reps, unknown};
}

function boardRow(rep, c, cols) {
  const row = {Rep: rep, "Do Not Knock": c["Do Not Knock"] || 0, "First Knock": "", "Last Knock": "", "Gaps": "", "Total Gaps (min)": ""};
  for (const [b, col] of Object.entries(cols)) row[col] = (Number(row[col]) || 0) + (c[b] || 0);
  row["Inaccessible"] = Number(row["Inaccessible"]) - (c["Do Not Knock"] || 0);
  for (const k of Object.keys(row)) if (k !== "Rep") row[k] = String(row[k]);
  return row;
}

// FIRST / LAST KNOCK, TIMED HERE (Megan 2026-11-07: the time columns were
// empty). Optix keeps no time per knock, but this reads every EVERY_MIN
// minutes, so: First Knock = the read where a rep's knocks first went above 0
// today, Last Knock = the latest read where they went up. Good to about
// EVERY_MIN minutes. Kept per day in this Chrome; a rep already knocking when
// the extension first runs gets that read as their first knock.
function clock(tz) {
  return new Intl.DateTimeFormat("en-US", {timeZone: tz, hour: "numeric", minute: "2-digit", hour12: true})
    .format(new Date()).replace(/\u202f|\s+/g, " ");
}
async function stampTimes(reps, tz, dayIso) {
  const k = "times:" + dayIso;
  const all = (await chrome.storage.local.get(k))[k] || {};
  const now = clock(tz);
  for (const [rep, c] of Object.entries(reps)) {
    const t = all[rep] || {n: 0, first: "", last: ""};
    if (c.Knocks > 0 && !t.first) t.first = now;
    if (c.Knocks > t.n) t.last = now;
    t.n = Math.max(t.n, c.Knocks);
    all[rep] = t;
  }
  // only today's key stays; older days go
  const old = Object.keys(await chrome.storage.local.get(null)).filter(x => x.startsWith("times:") && x !== k);
  if (old.length) await chrome.storage.local.remove(old);
  await chrome.storage.local.set({[k]: all});
  return all;
}

async function post(body) {
  const r = await fetch(RELAY, {method: "POST", body: JSON.stringify(body), redirect: "follow"});
  try { return await r.json(); } catch (e) { return {ok: r.ok}; }
}

// SIGNED OUT -> a "signin-optix" fault, which Lucy 1 turns into a DM to the
// owner, Megan and Eve (post.SYSTEMS["optix"], once a day). Megan 2026-11-07:
// "build out a DM to go to the ICD if the sign in is expired". Never in test
// mode, and only in selling hours.
async function reportSignedOut(cfg, day, why) {
  if (cfg.dry || !cfg.key) return;
  await post({office_key: cfg.office, key: cfg.key, local_time: new Date().toISOString(),
              fault: {day: day.iso, stage: "signin-optix",
                      summary: "Verizon Optix is signed out on this computer",
                      detail: why, agent: AGENT, platform: "chrome-extension"}});
}

// A TIMER READ THAT FAILED, AND NOT BECAUSE OPTIX IS SIGNED OUT. The reason
// used to live only in this add-on's popup, which nobody opens while it is
// failing -- so the office's board went quiet and we could not see why. A
// "probe" note: it shows on our side and never messages the office.
async function reportReadFailed(cfg, day, why) {
  if (cfg.dry || !cfg.key) return;
  try {
    await post({office_key: cfg.office, key: cfg.key, local_time: new Date().toISOString(),
                fault: {day: day.iso, stage: "probe-optix-read",
                        summary: "Lucy Optix could not read the Lead Details tab: " + String(why).slice(0, 120),
                        detail: String(why), agent: AGENT, platform: "chrome-extension"}});
  } catch (e) {}
}

async function signedOut() {
  // An Optix tab sitting on Verizon's sign-in page, or no Optix tab at all.
  const login = await chrome.tabs.query({url: "https://ilogin.verizon.com/*"});
  const optix = await chrome.tabs.query({url: "https://optixtogo.verizon.com/*"});
  return login.length > 0 || optix.length === 0;
}

// PRE-FILLED BY THE LUCY ECO INSTALLER: setup.py writes config.json (office
// code + Lucy key) into this folder, so the owner never types a key. Used
// only until the popup saves its own settings.
async function loadCfg() {
  let cfg = (await chrome.storage.local.get("cfg")).cfg;
  if (cfg && cfg.office) return cfg;
  try {
    const pre = await (await fetch(chrome.runtime.getURL("config.json"))).json();
    if (pre && pre.office) { cfg = {office: String(pre.office).toLowerCase(), key: pre.key || "",
                                    tz: pre.tz, start: pre.start, end: pre.end, dry: !!pre.dry};
                             await chrome.storage.local.set({cfg}); return cfg; }
  } catch (e) {}
  return cfg || {};
}

async function readNow(why) {
  const cfg = await loadCfg();
  // Test mode needs no key: it reads and counts, and sends nothing.
  if (!cfg.office || (!cfg.key && !cfg.dry)) return status("Not set up yet — click the Lucy icon and enter your office code (and key, unless Test mode).", false);
  const tz = cfg.tz || "America/Chicago";
  const h = hourLocal(tz);
  if (why === "timer" && (h < (cfg.start ?? 10) || h >= (cfg.end ?? 22))) return;
  const all = await chrome.tabs.query({url: "https://" + LEAD_DETAILS + "*"});
  // The Lead Details tab, not the Smart Leads dashboard tab (same address, different #!/ page).
  const tabs = all.filter(t => /leaddetails/i.test(t.url || ""));
  if (!tabs.length) {
    if (why === "timer" && await signedOut()) await reportSignedOut(cfg, todayLocal(tz), "no Lead Details tab; Optix is on the sign-in page or closed");
    return status("Open Optix → Smart Leads → Lead Details and leave that tab open.", false);
  }
  const rules = await (await fetch(chrome.runtime.getURL("rules.json"))).json();
  const day = todayLocal(tz);
  const [res] = await chrome.scripting.executeScript({target: {tabId: tabs[0].id}, world: "MAIN", func: pageRead, args: [day.mdy]});
  const out = res && res.result;
  if (!out || out.error) {
    const why2 = (out && out.error) || "could not read the tab";
    if (why === "timer" && await signedOut()) await reportSignedOut(cfg, day, why2);
    else if (why === "timer") await reportReadFailed(cfg, day, why2);
    return status((out && out.error) || "Could not read the tab.", false);
  }
  if (out.none) return status(`Optix: no knocks logged yet today (${day.mdy}) — Lucy will check again in ${EVERY_MIN} min.`, true);
  const {reps, unknown} = tally(out.rows, rules);
  const knocks = Object.values(reps).reduce((a, c) => a + c.Knocks, 0);
  if (out.page && knocks !== out.page) await status(`Optix says ${out.page} dispositions, counted ${knocks} — check before trusting.`, false);
  const times = cfg.dry ? {} : await stampTimes(reps, cfg.tz || "America/Chicago", day.iso);
  // OPTIX'S OWN TIMES WIN when it has them: earliest / latest disposition per
  // rep today. The 10-minute stamps above stay as the fallback.
  const optixTimes = {};
  for (const r of out.rows) {
    let w = String(r.when || "");
    if (!(Number(r.totalDisposition || 0) > 0 || (r.latestDisposition || "").trim())) continue;
    // ISO with a zone ("2026-11-07T15:42:13Z") is UTC: turn it into the
    // office's own clock first, or every time is hours off.
    if (/\d{4}-\d{2}-\d{2}T\d{2}:\d{2}.*(Z|[+-]\d{2}:?\d{2})$/.test(w)) {
      const d = new Date(w);
      if (!isNaN(d)) w = new Intl.DateTimeFormat("en-US", {timeZone: cfg.tz || "America/Chicago",
        hour: "numeric", minute: "2-digit", hour12: true}).format(d).replace(/\u202f|\s+/g, " ");
    }
    const m = /(\d{1,2}):(\d{2})(?::\d{2})?\s*([AP]M)?/i.exec(w);
    if (!m) continue;
    let h = Number(m[1]) % 12; if ((m[3] || "").toUpperCase() === "PM") h += 12;
    if (!m[3]) h = Number(m[1]);
    const mins = h * 60 + Number(m[2]);
    const rep = (r.agent || "").replace(/\s+/g, " ").trim() || "(unassigned)";
    const t = optixTimes[rep] || (optixTimes[rep] = {lo: mins, hi: mins});
    t.lo = Math.min(t.lo, mins); t.hi = Math.max(t.hi, mins);
  }
  const hm = v => `${(Math.floor(v / 60) % 12) || 12}:${String(v % 60).padStart(2, "0")} ${v >= 720 ? "PM" : "AM"}`;
  for (const [rep, t] of Object.entries(optixTimes)) times[rep] = {first: hm(t.lo), last: hm(t.hi)};
  const rows = Object.keys(reps).sort().map(rep => {
    const r = boardRow(rep, reps[rep], rules.board_columns), t = times[rep];
    if (t) { r["First Knock"] = t.first || ""; r["Last Knock"] = t.last || ""; }
    return r;
  });
  const sales = Object.fromEntries(Object.entries(reps).filter(([, c]) => c.Sale).map(([rep, c]) => [rep, {Sales: c.Sale}]));
  const sold = (out.sales || []).filter(x => x.order);
  if (cfg.dry) return status(`Test mode: ${rows.length} reps, ${knocks} knocks, ${sold.length} sold house(s) — nothing sent.`, true);
  const base = {office_key: cfg.office, key: cfg.key, day: day.iso, agent: AGENT, local_time: new Date().toISOString()};
  const a = await post({...base, knocks_rows: rows, knocks_time_tracker: []});
  // NO SALES COUNTS FROM HERE: an office's sales row has ONE writer. Verizon
  // counts APPS (lines) off the room's Slack tally (verizon_office/slack_tally);
  // Optix only knows houses. "Sale Made" still shows on the knock board (Sale column).
  const soldNote = await saleLeads(cfg, day, sold, out.fieldNames || []);
  const note = (unknown.length ? ` · new outcomes: ${unknown.join(", ")}` : "")
    + (Object.keys(optixTimes).length ? ` · times from Optix (${out.timeField})` : " · times from Lucy's reads")
    + soldNote;
  return status(a && a.ok ? `Sent ${rows.length} reps, ${knocks} knocks${note}` : `Relay said: ${JSON.stringify(a)}`, !!(a && a.ok));
}

// THE SOLD HOUSES, ITS OWN CALL (never inside knocks_rows, which every knock
// board reads). Deliberately NO top-level day: a relay still running the old
// script answers "bad day" and writes nothing at all, instead of treating
// this as a records hand-over. The new script reads sale_leads.day itself
// (resources/icd-alerts-relay.gs, 'VZ Sale Leads').
async function saleLeads(cfg, day, sold, fieldNames) {
  if (!sold.length) return "";
  const r = await post({office_key: cfg.office, key: cfg.key, agent: AGENT, local_time: new Date().toISOString(),
                        sale_leads: {day: day.iso, leads: sold, field_names: fieldNames}});
  if (r && r.ok && r.sale_leads !== undefined) return ` · ${sold.length} sold house(s) → Order Log`;
  return ` · ${sold.length} sold house(s) NOT taken (relay needs the 2026-12 script)`;
}
