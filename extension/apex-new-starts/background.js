// Every relay call goes through here (the popup and the calendar page ask by
// message), so the sign-in token lives in ONE place: chrome.storage.local.
importScripts('config.js');

async function relay(call, extra) {
  const st = await chrome.storage.local.get(['token']);
  const body = {office_admin: Object.assign({call: call, token: st.token || ''}, extra || {})};
  let out;
  try {
    const res = await fetch(LUCY_RELAY_URL, {
      method: 'POST',
      // text/plain keeps it a "simple" request; Apps Script reads the body either way
      headers: {'Content-Type': 'text/plain;charset=utf-8'},
      body: JSON.stringify(body),
      redirect: 'follow'
    });
    const text = await res.text();
    try { out = JSON.parse(text); } catch (e) {
      // SAY WHAT IT ACTUALLY ANSWERED. "a web page" on its own has sent us
      // round the houses twice: the relay was healthy both times and the
      // page was Google's, not ours. The status and the first line of the
      // body tell those apart at a glance.
      // ONE STRING, not an object: chrome://extensions' Errors page
      // stringifies what it is given, and an object arrives there as
      // "[object Object]" -- which is how this cost another round.
      console.error('[lucy] relay did not answer JSON | status=' + res.status +
                    ' | url=' + res.url + ' | body=' +
                    text.slice(0, 300).replace(/\s+/g, ' '));
      out = {ok: false, error: "Lucy's relay answered a web page (HTTP " +
             res.status + ") -- open the service worker console for what it said."};
    }
  } catch (e) {
    out = {ok: false, error: "Couldn't reach Lucy (" + e.message + ')'};
  }
  if (out.signed_out) await chrome.storage.local.remove(['token', 'me']);
  if (call === 'login' && out.ok && out.token) {
    await chrome.storage.local.set({token: out.token, me: out});
  }
  if (call === 'whoami' && out.ok) await chrome.storage.local.set({me: out});
  return out;
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.type === 'relay') {
    relay(msg.call, msg.extra).then(reply);
    return true;   // async reply
  }
  if (msg && msg.type === 'signout') {
    chrome.storage.local.remove(['token', 'me', 'lastSend']).then(() => reply({ok: true}));
    return true;
  }
  return false;
});

// ---------------------------------------------------------------------------
// UPDATES ITSELF (Megan, 2026-12-10: "we need to make it where any updates
// automatically go on without the user having to update").
//
// Two halves. This computer's copy of the folder is kept current by a quiet
// `git pull` every 5 minutes (auto_update_mac.sh, set up once by the install
// command). But Chrome keeps running what it loaded -- this background and
// the scripts on the Apex page -- so every 5 minutes the files on disk are
// compared with the ones this copy loaded, and when they differ the
// extension reloads itself onto them. Proven in a test Chrome 2026-12-10:
// the files read back fresh off disk, and the reload comes up on them.
//
// NEVER UNDER SOMEONE'S HANDS: not while the icon (or its full-tab page) is
// open, and not while an Apex tab is open -- a reload cuts the Fill Apex
// panel off from the extension mid-run. It just waits for the next check.
// ---------------------------------------------------------------------------
// EVERY file the extension runs. A file left off this list could change
// without the reload ever happening; test_extension_self_update holds the
// list against the folder.
const OWN_FILES = ['manifest.json', 'background.js', 'config.js', 'popup.html',
  'popup.js', 'board.js', 'engine.js', 'main.js', 'setup.js', 'loader.js',
  'content.css'];
const UPDATE_ALARM = 'lucy-self-update';

async function filesPrint() {
  let all = '';
  for (const f of OWN_FILES) {
    let body = '(missing)';
    try {
      const res = await fetch(chrome.runtime.getURL(f), {cache: 'no-store'});
      if (res.ok) body = await res.text();
    } catch (e) { /* a missing file is part of the print, not an error */ }
    all += f + '\n' + body + '\n';
  }
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(all));
  return Array.from(new Uint8Array(buf), b => b.toString(16).padStart(2, '0')).join('');
}

// What this copy LOADED. storage.session lasts exactly as long as this load
// of the extension (a reload empties it), so the first look after a load is
// the files it loaded; every later wake of this worker reads it back.
const loadedPrint = chrome.storage.session.get('loadedPrint').then(async r => {
  if (r.loadedPrint) return r.loadedPrint;
  const p = await filesPrint();
  await chrome.storage.session.set({loadedPrint: p});
  return p;
}).catch(() => '');

async function updateWaiting() {
  try {
    const was = await loadedPrint;
    return !!was && (await filesPrint()) !== was;
  } catch (e) {
    return false;   // can't tell -> leave it running
  }
}

async function apexOpen() {
  try {
    return (await chrome.tabs.query({url: 'https://apex.herbjoyent.com/*'})).length > 0;
  } catch (e) {
    return true;    // can't tell -> assume someone is in it
  }
}

async function selfUpdate() {
  if (!(await updateWaiting())) return;
  let pages = [];
  try {
    pages = await chrome.runtime.getContexts({contextTypes: ['POPUP', 'TAB']});
  } catch (e) { pages = [1]; }
  if (pages.length) { console.log('[lucy] update waiting -- the icon is open'); return; }
  if (await apexOpen()) { console.log('[lucy] update waiting -- Apex is open'); return; }
  console.log('[lucy] new files on disk -- reloading onto them');
  chrome.runtime.reload();
}

// get-then-create: creating it on every wake would push the 5 minutes back
// each time this worker woke for something else.
chrome.alarms.get(UPDATE_ALARM).then(a => {
  if (!a) chrome.alarms.create(UPDATE_ALARM, {periodInMinutes: 5});
});
chrome.alarms.onAlarm.addListener(a => { if (a.name === UPDATE_ALARM) selfUpdate(); });

// The icon asks on open: is newer code waiting, and is Apex open?
chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.type === 'update_waiting') {
    Promise.all([updateWaiting(), apexOpen()])
      .then(([waiting, apex]) => reply({waiting: waiting, apex: apex}));
    return true;
  }
  return false;
});
