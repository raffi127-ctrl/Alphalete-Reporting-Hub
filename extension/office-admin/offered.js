// Who gets a background check: ApplicantStream calendar -> SECOND INTERVIEWS
// -> "Offer Position?" = Yes (Megan 2026-11-03). Same rules as the Python
// reader automations/office_admin/offered.py, which was proved on Omar's and
// Raf's real calendars 11/03-11/04:
//   * the dropdown is <select id="sOfferPosition" class="offerPosition"> --
//     an id, not a name; only rows that SHOWED have it
//   * columns by HEADER TEXT, rows only under the SECOND INTERVIEWS banner
//   * V2 calendar (p=1511): click the "2nd Interview" tab, one Name column
//   * can't find the section/dropdown = an ERROR, never "nobody offered"
/* exported LucyOffered */
var LucyOffered = (function () {
  'use strict';
  var norm = function (s) { return (s || '').replace(/\s+/g, ' ').trim(); };
  var OFFER_SEL = 'select[id="sOfferPosition"], select.offerPosition, select[name="sOfferPosition"]';
  var BANNER = /^([A-Z0-9 &]*?(INTERVIEWS?|ORIENTATIONS?|TRAINING))\b/;
  // The page being read: this tab, or another account's calendar loaded in a
  // hidden frame (several accounts, one send -- Megan 2026-11-06).
  var doc = document;
  var on = function (d) { doc = d || document; };

  function isV2(d) {
    on(d);
    var t = doc.body.innerText || '';
    return /Applicant Interview Calendar/i.test(t) && /2nd Interview/.test(t) && /First Day of Sales/.test(t);
  }

  function isCalendar(d) {
    on(d);
    var t = doc.body.innerText || '';
    return isV2(doc) || /SECOND INTERVIEWS|FIRST INTERVIEWS/.test(t) || /Calendars for \d/.test(t);
  }

  // The office the page is showing: V1 "Office ID: 24153", V2 picker "(#11280 - ...)".
  function officeId(d) {
    on(d);
    var t = doc.body.innerText || '';
    // "Office ID: 11280" (call-center login), "(Account No: 21151)" (the
    // owner's own login -- Cody 11/09), or the V2 picker "(#11280 - ...)".
    var m = t.match(/Office ID:\s*(\d+)/) || t.match(/Account No:\s*(\d+)/i) || t.match(/\(#(\d+)\s*-/);
    return m ? m[1] : '';
  }

  // TWO V1 LAYOUTS. The call-center login has First Name / Last Name / Phone /
  // Email columns. An owner's OWN login (Cody, account 21151, 11/30) puts the
  // name, "Phone: ..." and "Email: ..." in ONE cell, with no such header --
  // the old reader skipped every row there and said "Nobody marked Yes".
  // So the reader keys on the Offer Position dropdown itself, and reads the
  // person from the header columns or, failing that, from the "Phone:" cell.

  // The Offer Position dropdown: the known id/class/name, or a Yes/No select
  // that sits right after the words "Offer Position?" (not "Done By").
  var isEmail = function (s) { return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(s || ''); };
  function isOfferSel(s) {
    if (s.matches(OFFER_SEL)) return true;
    var opts = Array.prototype.map.call(s.options, function (o) { return norm(o.text).toLowerCase(); })
      .filter(Boolean);
    if (!opts.length || !opts.every(function (t) { return /^(yes|no|select\b.*|-+)$/.test(t); })) return false;
    for (var el = s, up = 0; el && up < 3; el = el.parentElement, up++) {
      var before = '';
      for (var p = el.previousSibling; p && before.length < 80; p = p.previousSibling) {
        before = (p.textContent || '') + ' ' + before;
      }
      if (norm(before)) return /offer position\s*\??\s*:?$/i.test(norm(before));
    }
    return false;
  }

  // The person on the dropdown's row, from the cell that says "Phone:".
  // Walks up through nested tables (an icon strip, a Show Up box) to the row
  // that has that cell; the cell must not be the one holding the dropdown.
  function personFromPhoneCell(sel) {
    var tr = sel.closest('tr');
    for (var up = 0; tr && up < 4; up++) {
      var cell = Array.prototype.find.call(tr.children, function (c) {
        return !c.contains(sel) && /Phone:/i.test(c.innerText || '');
      });
      if (cell) {
        var t = cell.innerText || '';
        var name = norm((t.split('\n').map(norm).filter(Boolean)[0] || ''));
        if (/^(phone|email):/i.test(name)) name = '';
        var ph = t.match(/Phone:\s*([+\d()\-. ]{7,})/i);
        var em = t.match(/[^\s@:]+@[^\s@]+\.[^\s@]+/);
        var parts = name.split(' ');
        return {first: parts[0] || '', last: parts.slice(1).join(' '),
                phone: ph ? norm(ph[1]) : '', email: em ? em[0] : ''};
      }
      tr = tr.parentElement && tr.parentElement.closest('tr');
    }
    return null;
  }

  function readV1() {
    var rows = [], section = '', header = null, sawSection = false, offerWords = false;
    var inSecond = function () { return section.indexOf('SECOND INTERVIEWS') === 0; };
    var nodes = doc.querySelectorAll('tr, td, th, div, span, h1, h2, h3, h4, b, strong, select');
    for (var i = 0; i < nodes.length; i++) {
      var n = nodes[i];
      if (n.tagName === 'SELECT') {
        if (!isOfferSel(n)) continue;
        var opt = n.options[n.selectedIndex];
        var who = null;
        var tr = n.closest('tr');
        if (header && tr && !tr.querySelector('tr')) {
          var texts = Array.prototype.map.call(tr.children, function (c) { return norm(c.innerText); });
          var at = function (k) { return (k in header && header[k] < texts.length) ? texts[header[k]] : ''; };
          if (at('first name') && (!at('email') || isEmail(at('email')))) {
            who = {first: at('first name'), last: at('last name'), phone: at('phone'), email: at('email')};
          }
        }
        who = who || personFromPhoneCell(n) || {first: '', last: '', phone: '', email: ''};
        rows.push({first: who.first, last: who.last, phone: who.phone, email: who.email,
                   offer: opt ? norm(opt.text) : '', section: section});
        continue;
      }
      if (n.tagName !== 'TR') {
        if (n.querySelector('tr')) continue;
        var txt = norm(n.innerText);
        var m = txt.match(BANNER);
        if (m && m[1] !== section) {
          section = m[1]; header = null;
          if (inSecond()) sawSection = true;
        }
        if (inSecond() && /offer position/i.test(txt)) offerWords = true;
        continue;
      }
      if (n.querySelector('tr')) continue;
      var low = Array.prototype.map.call(n.children, function (c) {
        return norm(c.innerText).toLowerCase().replace(/[^a-z ]/g, '').trim();
      });
      if (low.indexOf('first name') >= 0 && low.indexOf('email') >= 0) {
        if (header) section = '';
        header = {};
        ['first name', 'last name', 'phone', 'email'].forEach(function (k) {
          var j = low.indexOf(k); if (j >= 0) header[k] = j;
        });
      }
    }
    if (!sawSection) throw new Error('No "SECOND INTERVIEWS" section on this calendar page.');
    var second = rows.filter(function (r) { return r.section.indexOf('SECOND INTERVIEWS') === 0; });
    // Never a quiet "nobody": words on the page with no dropdown found, or a
    // Yes with no name read, means the page changed under us.
    if (offerWords && !second.length) {
      throw new Error('This calendar says "Offer Position" but Lucy couldn\'t find the dropdown -- the page changed? Send Megan a screenshot.');
    }
    var lost = second.filter(function (r) { return /^yes$/i.test(r.offer) && !r.first; }).length;
    if (lost) {
      throw new Error(lost + ' marked Yes but Lucy couldn\'t read ' + (lost === 1 ? 'their name' : 'the names') +
                      ' -- the page changed? Send Megan a screenshot.');
    }
    return second;
  }

  function clickV2Tab() {
    var els = doc.querySelectorAll('a, button, li, div, span');
    for (var i = 0; i < els.length; i++) {
      if (/^\s*2nd Interview\b/.test(els[i].innerText || '') && els[i].children.length <= 3) {
        els[i].click(); return true;
      }
    }
    return false;
  }

  function showAllV2() {
    var sel = Array.prototype.find.call(doc.querySelectorAll('select'), function (s) {
      return s.offsetParent && (/_length$/.test(s.name || '') ||
        /entries/i.test(((s.closest('label') || {}).innerText) || ''));
    });
    if (!sel) return;
    var best = null;
    Array.prototype.forEach.call(sel.options, function (o) {
      var v = parseInt(o.value, 10);
      if (v === -1 || !best || (parseInt(best.value, 10) !== -1 && v > parseInt(best.value, 10))) best = o;
    });
    if (best) { sel.value = best.value; sel.dispatchEvent(new Event('change', {bubbles: true})); }
  }

  function readV2Table() {
    var tables = Array.prototype.filter.call(doc.querySelectorAll('table'), function (t) { return t.offsetParent; });
    for (var i = 0; i < tables.length; i++) {
      var hdr = tables[i].querySelector('thead tr') || tables[i].querySelector('tr');
      if (!hdr) continue;
      var low = Array.prototype.map.call(hdr.children, function (c) {
        return norm(c.innerText).toLowerCase().replace(/[^a-z ]/g, '').trim();
      });
      if (low.indexOf('name') < 0 || low.indexOf('email') < 0) continue;
      var col = {name: low.indexOf('name'), phone: low.indexOf('phone'), email: low.indexOf('email'),
                 show: low.indexOf('show up')};
      var rows = [];
      tables[i].querySelectorAll('tbody tr').forEach(function (tr) {
        var cells = tr.children;
        if (cells.length < 3) return;
        var text = function (j) { return (j >= 0 && j < cells.length) ? norm(cells[j].innerText) : ''; };
        var sels = Array.prototype.slice.call(tr.querySelectorAll('select'));
        var offerSel = sels.find(function (x) {
          return x.id === 'sOfferPosition' || x.name === 'sOfferPosition' || x.classList.contains('offerPosition');
        }) || sels.find(function (x) { return /offer position/i.test(norm((x.closest('td') || {}).innerText)); });
        var opt = offerSel ? offerSel.options[offerSel.selectedIndex] : null;
        var parts = text(col.name).split(' ');
        rows.push({first: parts[0] || '', last: parts.slice(1).join(' '), phone: text(col.phone),
                   email: text(col.email), show: text(col.show), offer: opt ? norm(opt.text) : '',
                   hasOffer: !!offerSel, section: 'SECOND INTERVIEWS'});
      });
      var showed = rows.filter(function (r) { return /show/i.test(r.show) && !/not/i.test(r.show); });
      if (showed.length && !rows.some(function (r) { return r.hasOffer; })) {
        throw new Error('People showed up but no "Offer Position" dropdown was found -- the page changed?');
      }
      return rows;
    }
    throw new Error('No Name/Email table on the 2nd Interview tab.');
  }

  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  async function readV2() {
    if (!clickV2Tab()) throw new Error('Could not find the "2nd Interview" tab.');
    await sleep(2500);
    showAllV2();
    await sleep(2000);
    var all = readV2Table();
    // still paged? walk Next
    for (var guard = 0; guard < 40; guard++) {
      var info = norm((doc.querySelector('.dataTables_info') || {}).innerText);
      var m = info.match(/Showing\s+([\d,]+)\s+to\s+([\d,]+)\s+of\s+([\d,]+)/i);
      if (!m || +m[2].replace(/,/g, '') >= +m[3].replace(/,/g, '')) break;
      var next = doc.querySelector('.paginate_button.next:not(.disabled), a.next:not(.disabled)');
      if (!next) throw new Error('More rows than shown and no Next button.');
      next.click(); await sleep(1500);
      all = all.concat(readV2Table());
    }
    return all;
  }

  // -> [{first_name, last_name, email, phone}] of Offer Position = Yes, once each.
  async function read(d) {
    on(d);
    var rows = isV2(doc) ? await readV2() : readV1();
    var seen = {}, out = [];
    rows.forEach(function (r) {
      if ((r.offer || '').toLowerCase() !== 'yes' || !r.first) return;
      var phone = (r.phone || '').replace(/\D/g, '').slice(-10);
      var key = r.first.toLowerCase() + '|' + r.last.toLowerCase() + '|' + phone;
      if (seen[key]) return;
      seen[key] = 1;
      out.push({first_name: r.first, last_name: r.last, email: r.email, phone: phone});
    });
    return out;
  }

  // NEW STARTS on the calendar's day: every row whose last cell says "First
  // Day of Training" (raf_daily_update reads start times off the same rows).
  // -> [{first_name, last_name, email, phone}]
  var EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
  function readStarts(d) {
    on(d);
    var out = [];
    doc.querySelectorAll('tr').forEach(function (tr) {
      var cells = Array.prototype.map.call(tr.children, function (c) { return norm(c.innerText); });
      if (cells.length < 5 || !/First Day of Training/i.test(cells[cells.length - 1])) return;
      var email = cells.find(function (c) { return EMAIL.test(c); }) || '';
      out.push({first_name: cells[1] || '', last_name: cells[2] || '', email: email,
                phone: (cells[3] || '').replace(/\D/g, '').slice(-10)});
    });
    return out;
  }
  // Which day the calendar is showing: "Calendars for 11-09-2026".
  function shownDay(d) {
    on(d);
    var m = (doc.body.innerText || '').match(/Calendars for (\d{2}-\d{2}-\d{4})/);
    return m ? m[1] : '';
  }

  return {read: read, readStarts: readStarts, shownDay: shownDay,
          isCalendar: isCalendar, isV2: isV2, officeId: officeId};
})();
