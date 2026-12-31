"""A button that fills the Apex form the person already has open.

WHY IT IS SHAPED LIKE THIS. Apex will only accept writes from a browser that is
already signed in, and this report cannot get one: a fresh sign-in on that
account ends on the change-password screen. The person's OWN browser is signed
in, so the filling has to happen in there.

A helper on the machine can't be reached either -- Chrome silently blocks a page
on apex.herbjoyent.com from calling 127.0.0.1 (tested 2026-09-09: the local
server never saw the request, no error, no console message). So the data can't
be fetched; it has to travel INSIDE the button.

Hence a bookmarklet. Drag it up once per computer, then on any Apex page:

    click it -> it fills whatever belongs to THAT page -> you check and Save

It is page-aware on purpose, because a new start spans three screens (Add Roster
Employee, User Profile & Account, Tax & Bank Information). One button that fills
"whatever is in front of you" is one thing to learn instead of three.

ON THE TAX SCREEN it also offers to open that person's own Blue Ink packet in a
second tab, so the Social can be read off their signed I-9 beside the box it
goes in, instead of hunted for. That link is Blue Ink's dashboard filtered by
their SURNAME -- deliberately not a link to the document itself. A signed
document URL embedded here would be a link to somebody's SSN sitting in a
bookmarks bar, which would undo the whole point of the paragraph below.

THE SOCIAL NEVER LEAVES THE PAGE. It is not in the button, not in this file, not
in the run's output. On the tax screen the panel shows two boxes; the person
types it there and it goes straight into Apex's own fields, in their browser.

Every value is matched to a box by the LABEL a person reads, the same rule the
Python side uses -- exact first, then contains, and never a checkbox or radio.
"""
from __future__ import annotations

import json
from typing import Dict, List

# semantic name -> the label as it reads on the Apex screen. Python does the
# mapping so the button stays dumb: it only ever looks for a label it is handed.
# Which of Apex's three pages each field lives on. Without this, every field
# is offered to every page and a caption that happens to repeat gets matched
# across screens: "State" (the home address, on the profile page) found the
# "State" caption under Additional Tax Amount Withheld on the TAX page and put
# "Texas" in the money box beside it. A field is only ever filled on its own
# page now.
PAGE_OF = {
    # The "+ Add Employee" form, for somebody who is not in Apex at all.
    # Everyone normally IS -- they sit on the Pending tab with an account
    # already -- so this page is only reached from "add the missing ones"
    # (Megan, 2026-09-17). Hire Date is typed HERE; on an existing Pending
    # record it is read-only.
    # STATUS IS ON THIS PAGE AND NOWHERE ELSE. Apex named it as one of the
    # three it would not accept on 2026-12-14 ("user name, status, rate of
    # pay") and it was never in this list, so nothing ever set it. The value
    # is not invented: `status` is in DEFAULTS as the option Apex's own list
    # offers, and a list that does not offer it says so rather than picking
    # the nearest thing -- same rule as Marital Status.
    "new": ("first", "middle", "last", "username", "account_email",
            "hire_date", "status", "position", "rate", "pay_state",
            "pay_basis", "pay_frequency", "department"),
    "employment": ("position", "rate", "pay_state", "pay_basis",
                   "pay_frequency", "department"),
    "profile": ("first", "middle", "last", "account_email", "dob", "gender",
                "address1", "apt", "address2", "city", "state", "zip",
                "country"),
    "tax": ("marital_status", "claim_dependents", "tax_state"),
}

LABEL_FOR = {
    "first": "First Name", "middle": "Middle Name", "last": "Last Name",
    "username": "User Name", "account_email": "Account Email",
    "hire_date": "Hire Date", "status": "Status",
    # Hire Date and User Name are READ-ONLY text on the Edit pages -- already
    # correct on the Pending record, and not ours to change.
    "country": "Country", "pay_frequency": "Pay Frequency",
    "position": "Position", "rate": "Rate of Pay",
    "pay_state": "State Working In", "pay_basis": "Basis of Pay",
    "department": "Department",
    "dob": "Date of Birth", "gender": "Gender",
    "address1": "Street Address", "apt": "Apt/PO Box",
    "address2": "Street Address 2", "city": "City", "state": "State",
    "zip": "Zip Code", "home_phone": "Home Phone",
    "mobile_phone": "Mobile Phone",
    "claim_dependents": "Claim Dependants",   # Apex spells it with an A
    "marital_status": "Marital Status",
    "tax_state": "State to be taxed in",
}

# Radio group, not a text box -- set separately by the button.
SECURITY_ROLE_LABEL = "Sales Rep"

_JS = r"""
(function(){
 var KEY='apexNewStarts.%(week)s', DKEY=KEY+'.data';
 /* Stamped when the button was generated. A saved bookmarklet freezes
    whatever was in it, so the only way to tell a fixed button from the one
    saved three fixes ago is to have it say so out loud. */
 var BUILD='%(build)s', BUILT_AT=%(built_at)s;
 var NOTICE=%(notice)s;
 var START='%(start)s';
 /* The week's people live in this browser, not inside the button. Carrying
    them meant a saved bookmark froze that week's data AND that day's code, so
    every change cost a delete, a copy and a re-drag. Saved once now; a new
    week is a paste. */
 var D=%(data)s;
 if(!D){ try{ D=JSON.parse(localStorage.getItem(DKEY)||'null'); }catch(e){} }
 if(!D||!D.length){
   var o0=document.getElementById('anspanel'); if(o0) o0.remove();
   var w0=document.createElement('div'); w0.id='anspanel';
   w0.style.cssText='position:fixed;top:14px;right:14px;z-index:2147483647;background:#fff;border:2px solid #0F766E;border-radius:10px;padding:14px 16px;font:14px -apple-system,Helvetica,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.25);max-width:340px';
   w0.innerHTML='<div style="font-weight:700">No list loaded for %(week)s</div>'+
     '<div style="color:#555;margin:4px 0 8px;font-size:12px">On the Fill Apex page click '+
     '<b>Copy this week\u0027s list</b>, then paste it here.</div>'+
     '<textarea id="anspaste" style="width:100%%;height:70px;font-size:11px"></textarea>'+
     '<div style="margin-top:8px"><button id="anssave" style="background:#0F766E;color:#fff;border:0;border-radius:6px;padding:7px 14px;cursor:pointer">Load it</button> '+
     '<span id="anspmsg" style="font-size:12px;color:#b00"></span></div>';
   document.body.appendChild(w0);
   document.getElementById('anssave').onclick=function(){
     try{
       var parsed=JSON.parse(document.getElementById('anspaste').value);
       if(!parsed||!parsed.length) throw 0;
       localStorage.setItem(DKEY,JSON.stringify(parsed));
       w0.remove();
       alert('Loaded '+parsed.length+' people for %(week)s.\nClick the button again.');
     }catch(e){ document.getElementById('anspmsg').textContent='That is not the list — copy it again.'; }
   };
   return;
 }
 var I=0; try{ I=parseInt(localStorage.getItem(KEY)||'0',10)||0; }catch(e){}
 /* The saved position also moves past people who FAILED, so it reaching the
    end does not mean anybody is done -- it said "All done" over a week where
    nobody had gone in (Megan, 2026-10-23). Pull it back to the first person
    not actually finished; the done list is the truth. */
 (function(){
   var dm={}; try{ dm=JSON.parse(localStorage.getItem(KEY+'.done')||'{}'); }catch(e){}
   var k;
   for(k=0;k<D.length;k++){
     if(!dm[norm(D[k].name)]){ if(I>k){ I=k; try{ localStorage.setItem(KEY,String(I)); }catch(e){} } return; }
   }
   alert('All '+D.length+' done for %(week)s.\nTo start again, click this and choose Reset.');
 })();
 function norm(t){ return (t||'').replace(/\*/g,'').replace(/\s+/g,' ').trim().toLowerCase(); }
 function kw(el){
   /* Apex's dropdowns are Kendo UI widgets on AngularJS, not <select>s. The
      <label for> points at a HIDDEN input holding the id, and the thing you
      see is a k-dropdown span beside it. Setting .value on that input changes
      nothing: Angular never hears about it and the widget keeps its own state.
      So anything Kendo-backed has to be driven through Kendo's own API. */
   var $=window.jQuery||window.$; if(!$||!el) return null;
   var e=$(el), w=e.data('kendoDropDownList')||e.data('kendoComboBox')||
          e.data('kendoNumericTextBox')||e.data('kendoDatePicker')||
          e.data('kendoMaskedTextBox')||null;
   if(w) return w;
   /* The NumericTextBox answers to .data(); the DropDownLists on this page do
      not -- kendo-angular can hang the widget somewhere else entirely. Ask
      Kendo itself, then look at the k-widget span sitting beside the hidden
      input, which is the thing the user actually sees. */
   /* The widget may live on the VISIBLE input Kendo created, not on the
      hidden one the <label> points at. Ask every element in the group before
      giving up: hidden input, visible input, wrapper span. */
   var sp0=el.parentElement?el.parentElement.querySelector('.k-widget'):null;
   var vis0=sp0?sp0.querySelector('input:not([type=hidden])'):null;
   if(vis0){ var ve=$(vis0);
     w=ve.data('kendoComboBox')||ve.data('kendoDropDownList')||
       ve.data('kendoNumericTextBox')||ve.data('kendoDatePicker')||null;
     if(w) return w; }
   if(window.kendo&&kendo.widgetInstance){
     try{ w=kendo.widgetInstance(e); }catch(x){}
     if(w&&w.value) return w;
     if(vis0){ try{ w=kendo.widgetInstance($(vis0)); }catch(xv){}
               if(w&&w.value) return w; }
     var box=el.parentElement, sp=box?box.querySelector('.k-widget'):null, hops=0;
     while(!sp&&box&&hops<2){ box=box.parentElement; sp=box?box.querySelector('.k-widget'):null; hops++; }
     if(sp){ try{ w=kendo.widgetInstance($(sp)); }catch(x2){}
             if(w&&w.value) return w; }
   }
   return null;
 }
 function settle(el){
   /* Apex wires these in TWO halves: the Kendo <select> holds the object
      (k-ng-model="vm.address.StateProvince") and a separate hidden input holds
      the id the form submits (ng-model="...StateProvince.StateProvinceID").
      What copies one into the other is ng-blur="vm.onChangeStateProvince()".
      Selecting without blurring leaves the widget showing Texas and
      StateProvinceID empty -- which is exactly the 400 Apex kept returning.
      So every set is followed by a blur on the control AND on the <select>
      inside its widget, then a digest. */
   var targets=[el], sp=el?widgetSpan(el):null, i;
   if(el&&el.tagName==='SELECT') targets.push(el);
   if(sp){ var sel=sp.querySelector('select'); if(sel) targets.push(sel);
           var vi=visibleInput(sp,el); if(vi) targets.push(vi); }
   if(el&&el.parentElement){ var s2=el.parentElement.querySelector('select');
     if(s2) targets.push(s2); }
   for(i=0;i<targets.length;i++){
     if(!targets[i]) continue;
     try{
       targets[i].dispatchEvent(new Event('change',{bubbles:true}));
       targets[i].dispatchEvent(new FocusEvent('blur',{bubbles:false}));
       targets[i].dispatchEvent(new Event('blur',{bubbles:true}));
       if(targets[i].blur) targets[i].blur();
     }catch(e){}
   }
   ngApply(el);
   runNgHooks(el);
 }
 function ngApply(el){
   if(!window.angular) return;
   try{ var sc=angular.element(el).scope();
        if(sc&&!sc.$$phase) sc.$applyAsync(); }catch(e){}
 }
 function runNgHooks(el){
   /* A blur SHOULD fire ng-blur, but which node carries it varies -- the
      hidden input, the <select>, or the widget span. Apex answered a set
      Marital Status with MaritalStatusID: "Marital Status is Required": the
      dropdown showed the words and the id the form submits was never copied
      across. So run the expression Apex put there, whichever node holds it.
      That is exactly the work ng-blur exists to do (Megan, 2026-09-10). */
   if(!window.angular||!el) return;
   var box=el, d=0;
   while(box&&d<4&&!(box.querySelector&&box.querySelector('[ng-blur],[ng-change]'))){
     box=box.parentElement; d++;
   }
   if(!box||!box.querySelectorAll) return;
   var hooks=box.querySelectorAll('[ng-blur],[ng-change]'), i, n, expr;
   for(i=0;i<hooks.length;i++){
     n=hooks[i];
     expr=n.getAttribute('ng-blur')||n.getAttribute('ng-change');
     if(!expr) continue;
     try{ var sc=angular.element(n).scope(); if(sc) sc.$eval(expr); }catch(e){}
   }
   ngApply(el);
 }
 function sleep(ms){ return new Promise(function(r){ setTimeout(r,ms); }); }
 function fire(el,type){
   el.dispatchEvent(new MouseEvent(type,{bubbles:true,cancelable:true,view:window}));
 }
 function widgetSpan(el){
   /* The thing a person actually clicks: the k-dropdown span sitting beside
      the hidden input the <label> points at -- in the SAME parent, and only
      there. Walking up the tree looked more forgiving and was wrong: it found
      a neighbouring field's dropdown and declared a plain text box
      Kendo-backed, so City stopped filling. */
   if(!el) return null;
   /* Two shapes, and only one was handled. On the profile page the hidden
      input sits BESIDE the k-widget span. On the tax page the <select> the
      label points at is INSIDE it -- so the widget is the element's own
      parent, and looking for a k-widget child of that parent finds nothing.
      That is why Marital Status opened its list and never got clicked. */
   var par=el.parentElement;
   if(par&&/(^|\s)k-widget(\s|$)/.test(par.className||'')) return par;
   if(par&&par.parentElement&&/(^|\s)k-widget(\s|$)/.test(par.parentElement.className||'')
      &&sameGroup(par.parentElement,el))
     return par.parentElement;
   return par?par.querySelector(':scope > .k-dropdown, :scope > .k-combobox, :scope > .k-widget'):null;
 }
 function popupLists(){
   /* Lists that are plainly a widget's popup, not the site's furniture. */
   var out=[], i, r, mine=document.getElementById('anspanel');
   var c=document.querySelectorAll('.k-animation-container ul, .k-list-container ul, '+
       '.k-popup ul, ul.k-list, ul.k-reset, [role="listbox"]');
   for(i=0;i<c.length;i++){ if(mine&&mine.contains(c[i])) continue;
     if(!c[i].querySelector('li,[role="option"]')) continue;
     r=c[i].getBoundingClientRect(); if(r.width>0&&r.height>0) out.push(c[i]); }
   return out;
 }
 function openLists(){
   /* Any visible list of options, however Kendo happened to class it. The
      first version demanded ul.k-list / ul.k-reset and the Gender dropdown
      opened and then sat there: the click had worked, the list was on screen,
      and nothing matched the selector. Take any visible <ul> with items, and
      anything wearing listbox/option roles, and never our own panel. */
   var mine=document.getElementById('anspanel'), out=[], i, r;
   var cands=document.querySelectorAll(
     'ul.k-list, ul.k-reset, .k-animation-container ul, .k-list-container ul, '+
     '[role="listbox"], .k-popup ul, ul');
   for(i=0;i<cands.length;i++){
     var c=cands[i];
     if(mine&&mine.contains(c)) continue;
     if(!c.querySelector('li,[role="option"]')) continue;
     r=c.getBoundingClientRect();
     if(r.width>0&&r.height>0&&out.indexOf(c)<0) out.push(c);
   }
   return out;
 }
 var TRACE=[];
 /* Apex answers a bad save with "The request is invalid" and nothing else,
    while the page itself reports no invalid field. The server knows which one
    it is -- ASP.NET model-state errors name it -- so listen for the failing
    response and show it. Installed once per page. */
 if(!window.__ansNet){
   window.__ansNet={last:null};
   var _f=window.fetch;
   if(_f) window.fetch=function(){
     var args=arguments;
     return _f.apply(this,args).then(function(r){
       if(!r.ok){ try{ r.clone().text().then(function(t){
         window.__ansNet.last={url:(args[0]&&args[0].url)||args[0],status:r.status,body:(t||'').slice(0,1200)};
       }); }catch(e){} }
       return r;
     });
   };
   var _o=XMLHttpRequest.prototype.open, _s=XMLHttpRequest.prototype.send;
   XMLHttpRequest.prototype.open=function(m,u){ this.__u=u; return _o.apply(this,arguments); };
   XMLHttpRequest.prototype.send=function(){
     var x=this;
     x.addEventListener('load',function(){
       if(x.status>=400) window.__ansNet.last={url:x.__u,status:x.status,
         body:(x.responseText||'').slice(0,1200)};
     });
     return _s.apply(this,arguments);
   };
 }
 function sameGroup(a,b){
   /* Two controls belong together only if they share a form-group. Without
      this, a widget span resolved one level too high reached into the NEXT
      field: "Texas" was typed into "Additional Tax Amount Withheld ->
      Federal", a money box on a tax record. Nothing may ever be written
      outside the field it was meant for. */
   if(!a||!b||!a.closest||!b.closest) return true;
   var ga=a.closest('.form-group'), gb=b.closest('.form-group');
   /* Only judge when BOTH sit in a real group -- that is the case on Apex's
      pages, and the case where reaching into a neighbour is possible. */
   if(!ga||!gb) return true;
   return ga===gb;
 }
 function visibleInput(sp,owner){
   var ins=sp.querySelectorAll('input'), i, r;
   for(i=0;i<ins.length;i++){
     if((ins[i].type||'text').toLowerCase()==='hidden') continue;
     if(ins[i].getAttribute('aria-hidden')==='true') continue;
     r=ins[i].getBoundingClientRect();
     if(r.width<=0||r.height<=0) continue;
     if(owner&&!sameGroup(ins[i],owner)) continue;   /* never a neighbour's box */
     return ins[i];
   }
   return null;
 }
 async function typeInto(sp,v,el){
   /* A Kendo ComboBox is a TEXT box with a list attached -- you type into it.
      Its popup never opened from a click on the wrapper (lists after 2500ms:
      0, twice), which is exactly how a combobox behaves. Typing is what it is
      for, and it is also what a person would do. */
   var inp=visibleInput(sp,el); if(!inp) return false;
   inp.focus();
   inp.value=v;
   ['input','keydown','keyup','change'].forEach(function(t){
     inp.dispatchEvent(t==='input'||t==='change'
       ? new Event(t,{bubbles:true})
       : new KeyboardEvent(t,{bubbles:true,key:'a'}));
   });
   await sleep(250);
   inp.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key:'Enter',keyCode:13}));
   inp.blur();
   inp.dispatchEvent(new Event('blur',{bubbles:true}));
   await sleep(200);
   ngApply(inp);
   /* A ComboBox will happily keep typed text as a CUSTOM value. The screen
      then reads "Male" while the model holds the word instead of the list
      item's id -- Angular is satisfied, and the SERVER answers "The request is
      invalid". So check what the bound field actually ended up holding. */
   var bound=null, grp=el&&el.closest?el.closest('.form-group'):null;
   var hid=(grp||sp.parentElement||sp).querySelector('input[type=hidden]');
   if(hid) bound=hid.value;
   TRACE.push('typed "'+inp.value+'" bound="'+(bound===null?'?':bound)+'"');
   if(norm(inp.value)!==norm(v)) return false;
   if(hid&&(!bound||norm(bound)===norm(v))) return false;   /* free text, not a real pick */
   return true;
 }
 async function keyboardPick(sp,el,v){
   /* Kendo dropdowns support type-ahead: focus the widget and type the first
      letters and it selects the matching item itself -- which means Kendo does
      the binding, not us. Worth trying when a click updates the display and
      leaves the id empty. */
   var target=visibleInput(sp,el)||sp;
   target.focus();
   var i, ch;
   for(i=0;i<v.length&&i<12;i++){
     ch=v.charAt(i);
     target.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key:ch}));
     target.dispatchEvent(new KeyboardEvent('keypress',{bubbles:true,key:ch}));
     target.dispatchEvent(new KeyboardEvent('keyup',{bubbles:true,key:ch}));
     await sleep(40);
   }
   target.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key:'Enter',keyCode:13}));
   target.dispatchEvent(new KeyboardEvent('keyup',{bubbles:true,key:'Enter',keyCode:13}));
   await sleep(200);
   settle(el);
   TRACE.push('typeahead -> bound "'+String(boundValue(el)).slice(0,20)+'"');
   return bindingLooksReal(el,v);
 }
 async function kendoClick(el,v){
   TRACE=[];
   /* Drive the dropdown the way a person does: click it, wait for the list,
      click the option. This is the ONLY approach that does not depend on how
      kendo-angular wired the widget -- .data() and kendo.widgetInstance both
      came back empty on the live page, while the NumericTextBox answered fine.
      A real click can't be wrong about that. */
   var sp=widgetSpan(el);
   TRACE.push('span: '+(sp?(sp.className||'').split(' ').slice(0,2).join('.'):'NONE'));
   if(!sp) return false;
   /* Snapshot BEFORE the click, or the popup it opens is already in the
      baseline and gets diffed straight back out again. */
   var before=openLists();
   /* A combobox takes typing; a dropdown list does not. Try typing first when
      the widget has a real text box inside it. */
   /* Typing into a ComboBox sets its TEXT and selects nothing -- dataItem()
      stays null and Apex copies the words into the ...ID, which is the whole
      "Marital Status is Required" saga (Megan, 2026-09-17). So a typed value
      only counts if something actually got selected; otherwise fall through
      and click the row like a person. */
   if(/k-combobox/.test(sp.className||'')&&await typeInto(sp,v,el)){
     var wt=kw(el), it=null;
     try{ it=(wt&&wt.dataItem)?wt.dataItem():null; }catch(e){}
     if(it) return true;
     TRACE.push('typed but nothing selected — clicking instead');
   }
   fire(sp,'mousedown'); fire(sp,'mouseup'); fire(sp,'click');
   /* Only lists that appeared BECAUSE of the click. Taking every visible <ul>
      swept up the site's own nav menus -- three of them, present at 0ms -- and
      the search for "male" went hunting through "log off" and "employees".
      Snapshot first, then diff; and a proper widget popup always wins. */
   var lists=[], waited=0, i;
   function fresh(){
     var now=popupLists();
     if(now.length) return now;
     now=openLists(); var out=[];
     for(i=0;i<now.length;i++) if(before.indexOf(now[i])<0) out.push(now[i]);
     return out;
   }
   while(waited<2500){ lists=fresh(); if(lists.length) break; await sleep(100); waited+=100; }
   TRACE.push('lists after '+waited+'ms: '+lists.length);
   if(!lists.length){
     /* Some widgets only open from the arrow, or from the input inside */
     var alt=sp.querySelector('.k-select,.k-icon,.k-input')||sp;
     fire(alt,'mousedown'); fire(alt,'mouseup'); fire(alt,'click');
     waited=0;
     while(waited<1500){ lists=fresh(); if(lists.length) break; await sleep(100); waited+=100; }
     TRACE.push('after arrow click: '+lists.length);
   }
   if(!lists.length){
     if(await typeInto(sp,v,el)) return true;
     if(await keyboardPick(sp,el,v)) return true;
     return false;
   }
   var want=norm(v), i, j, items, best=null;
   for(i=0;i<lists.length&&!best;i++){
     items=lists[i].querySelectorAll('li,[role="option"]');
     for(j=0;j<items.length;j++){
       var t=norm(items[j].textContent);
       if(t===want){ best=items[j]; break; }
     }
     if(!best) for(j=0;j<items.length;j++){
       var t2=norm(items[j].textContent);
       if(t2&&(t2.indexOf(want)===0||want.indexOf(t2)===0)){ best=items[j]; break; }
     }
     if(!best) for(j=0;j<items.length;j++){
       var t3=norm(items[j].textContent);
       if(t3&&t3.indexOf(want)>=0){ best=items[j]; break; }
     }
   }
   if(!best){
     var names=[], L, M;
     for(L=0;L<lists.length;L++){ var it=lists[L].querySelectorAll('li,[role="option"]');
       for(M=0;M<it.length&&M<8;M++) names.push(norm(it[M].textContent).slice(0,18)); }
     TRACE.push('wanted "'+want+'" — saw: '+(names.join(' | ')||'(no items)'));
     fire(sp,'mousedown'); fire(document.body,'click'); return false;
   }
   best.scrollIntoView({block:'nearest'});
   fire(best,'mouseover'); fire(best,'mousedown'); fire(best,'mouseup'); fire(best,'click');
   await sleep(150);
   settle(el);
   await sleep(250);
   if(!bindingLooksReal(el,v)){
     /* Apex repopulates some of these asynchronously after the blur -- State
        and Country both showed the right text while the check said otherwise.
        Look once more before calling it a miss. */
     await sleep(500);
   }
   if(!bindingLooksReal(el,v)){
     /* The option was clicked and the display changed, but the id behind it is
        still empty -- State did exactly this. Let Kendo make the selection
        itself via type-ahead, so the binding is its own doing. */
     TRACE.push('clicked but binding empty; trying type-ahead');
     if(await keyboardPick(sp,el,v)) return true;
     return false;
   }
   return true;
 }
 function boundValue(el){
   /* What the form will actually SEND for this control. Looked for only in the
      element's own parent at first, so a group shaped even slightly
      differently returned null -- and null means "nothing to check", which
      quietly turned the verification off for exactly the fields most likely to
      need it. Widen to the form-group, and prefer an input that carries an
      ng-model, which is the one Angular submits. */
   if(el&&(el.type||'').toLowerCase()==='hidden') return el.value;
   var box=el?(el.closest?el.closest('.form-group,.col-md-6,.col-lg-4'):null):null;
   box=box||(el?el.parentElement:null);
   if(!box) return null;
   var h=box.querySelector('input[type=hidden][ng-model]')||
         box.querySelector('input[type=hidden]');
   return h?h.value:null;
 }
 function shownText(el){
   /* What the person sees in the widget beside this input. */
   var sp=widgetSpan(el);
   if(!sp) return '';
   return norm((sp.innerText||sp.textContent||'').replace(/\s+/g,' '));
 }
 function bindingLooksReal(el,v){
   /* The screen said Texas and the server said
      request.HomeAddress.StateProvinceID: "An error has occurred." -- the
      display text was right and the id behind it was never set. So a widget
      that reports success is not believed until the bound field holds
      something, and something OTHER than the words we just put on screen.

      SINCE THE BETA REWRITE THE ID ARRIVES LATER. A probe on 2026-11-12
      drove Position, Basis of Pay and Pay Frequency with a real browser
      click: each one SHOWED the right value and each hidden ...ID was
      still empty straight afterwards -- Apex fills it on blur or on
      submit, which this file has said all along. The old check called all
      three a miss and the whole employment tab filled nothing.

      THAT FORGIVENESS IS GONE AGAIN, AND ON PURPOSE (2026-11-12). An empty
      id under a display showing the right words is EXACTLY the same thing in
      both cases -- an id Apex will fill at submit, and an id Apex will never
      fill -- and nothing readable on the page tells them apart. Forgiving it
      believed the lying widget too, which is the "display was right, the
      save was wrong" failure nobody can see.

      This file does not need the forgiveness any more: nothing here fills
      those dropdowns. The Beta rewrite ignores in-page clicks, so they are
      set by real browser clicks from drive.set_dropdowns, which checks the
      display itself, and the whole record is read back after the fact by
      probe_saved. `drive.fill_employment` keeps the dropdowns away from this
      code rather than asking it a question it cannot answer. */
   var b=boundValue(el);
   if(b===null) return true;              /* nothing bound: nothing to check */
   if(!String(b).trim()) return false;    /* the id was never set */
   return norm(b)!==norm(v);
 }
 function clearBadId(el){
   /* An ...ID left holding WORDS is garbage -- my own, from writing a
      ComboBox's text into it. It survives on the record and gets submitted
      again, so blank it before a fresh attempt (Megan, 2026-09-17). */
   var box=el, d=0;
   while(box&&d<5&&!(box.querySelector&&box.querySelector('input[ng-model]'))){
     box=box.parentElement; d++;
   }
   if(!box||!box.querySelectorAll) return;
   var ins=box.querySelectorAll('input[ng-model]'), i, m, val;
   for(i=0;i<ins.length;i++){
     m=ins[i].getAttribute('ng-model')||'';
     if(!/id$/i.test(m)) continue;
     val=String(ins[i].value||'');
     if(!val||/^[0-9]+$/.test(val)||/^[0-9a-f]{8}-/i.test(val)) continue;
     ins[i].value='';
     ins[i].dispatchEvent(new Event('input',{bubbles:true}));
     ins[i].dispatchEvent(new Event('change',{bubbles:true}));
     ngApply(ins[i]);
     TRACE.push('cleared junk out of '+m);
   }
 }
 function putIdBeside(el,id){
   /* Apex submits an ...ID, and the widget only holds the object. ng-blur is
      meant to copy one into the other; when it does not, the box reads
      "Married filing jointly" and the API answers
      MaritalStatusID: "Marital Status is Required" -- which is what stopped
      the run on Dylan Poston (Megan, 2026-09-17). So write the id in as well,
      into whichever input in this field is bound to a name ending ID. */
   if(id===undefined||id===null||id==='') return;
   /* An ...ID takes an ID. This wrote the WORDS in instead -- the live page
      showed MaritalStatusID value="Married filing jointly or..." -- because a
      ComboBox over a plain string list hands back the string as its "value".
      Writing that is worse than leaving it empty (Megan, 2026-09-17). */
   if(!/^[0-9]+$/.test(String(id))&&
      !/^[0-9a-f]{8}-[0-9a-f]{4}/i.test(String(id))){
     TRACE.push('refused to put '+JSON.stringify(String(id).slice(0,20))+
                ' in an ID box');
     return;
   }
   var box=el, d=0;
   while(box&&d<4&&!(box.querySelector&&box.querySelector('input[ng-model]'))){
     box=box.parentElement; d++;
   }
   if(!box||!box.querySelectorAll) return;
   var ins=box.querySelectorAll('input[ng-model]'), i, m;
   for(i=0;i<ins.length;i++){
     m=ins[i].getAttribute('ng-model')||'';
     if(!/id$/i.test(m)) continue;
     if(String(ins[i].value||'')===String(id)) return;   /* already right */
     ins[i].value=id;
     ins[i].dispatchEvent(new Event('input',{bubbles:true}));
     ins[i].dispatchEvent(new Event('change',{bubbles:true}));
     ngApply(ins[i]);
     TRACE.push('wrote id '+id+' into '+m);
     return;
   }
 }
 async function kendoSet(el,v){
   var w=kw(el); if(!w) return false;
   /* The list DOES carry ids -- dataTextField=Name,
      dataValueField=MaritalStatusID, item0={"MaritalStatusID":4,...}. What
      was wrong is that nothing was SELECTED: dataItem() came back null while
      the box showed text, so Apex copied the TEXT into the ...ID. Typing into
      a ComboBox sets its text; only picking sets the item.

      And a widget whose list has not arrived yet cannot be picked from -- the
      first pass lands before it does, which is why dataValueField read as
      undefined and the "value" was the words. Give the list a moment
      (Megan, 2026-09-17). */
   if(w.dataSource&&w.dataSource.data){
     var tries=0;
     while(tries<12&&!((w.dataSource.data()||[]).length)){
       await sleep(250); tries++;
     }
   }
   /* Clear any filter BEFORE reading the list. A ComboBox filters itself as
      text is typed into it, so a stale filter hides the very row being looked
      for -- and select(index) then counts rows in the filtered view, picking
      the wrong one or none. Twelve people went in and the two on "Married
      filing jointly" did not, which is what that looks like
      (Megan, 2026-09-17). */
   try{ if(w.dataSource&&w.dataSource.filter) w.dataSource.filter([]); }catch(e){}
   if(w.dataSource&&w.dataSource.data&&w.options&&w.value){
     var d=w.dataSource.data()||[], want=norm(v),
         tf=w.options.dataTextField, vf=w.options.dataValueField, i, t;
     for(i=0;i<d.length;i++){
       t=norm(tf&&d[i][tf]!==undefined?d[i][tf]:(d[i].Text||d[i].text||d[i]));
       if(t===want||(t&&(t.indexOf(want)===0||want.indexOf(t)===0))){
         var picked=(vf&&d[i][vf]!==undefined)?d[i][vf]
                    :(d[i].Value!==undefined?d[i].Value
                      :(d[i].value!==undefined?d[i].value:d[i]));
         /* SELECT the row, do not just set a value. On a Kendo ComboBox
            value() accepts free text and leaves dataItem() null -- which is
            the whole "Marital Status is Required" saga: the box showed the
            words, nothing was selected, and Apex copied the words into
            MaritalStatusID. select() is the call that picks a row
            (Megan, 2026-09-17). */
         var chose=false;
         if(w.select){
           /* By TEXT first: a predicate does not care what order the list is
              in, an index does. */
           try{
             w.select(function(di){
               var dt=(tf&&di[tf]!==undefined)?di[tf]:(di.Text||di.text||di);
               return norm(dt)===t;
             });
             chose=!!(w.dataItem&&w.dataItem());
           }catch(e){}
           if(!chose){ try{ w.select(i); chose=true; }catch(e){} }
         }
         if(!(w.dataItem&&w.dataItem())) w.value(picked);
         w.trigger('change'); settle(el); putIdBeside(el,picked);
         /* Text in the box is not a selection. If nothing got selected, say
            so and let the click path have it -- that is the path that makes
            Apex fill the id itself. */
         var item=null;
         try{ item=w.dataItem?w.dataItem():null; }catch(e){}
         if(!item&&!/^[0-9]+$/.test(String(picked))){
           TRACE.push('value set but dataItem is null');
           return false;
         }
         if(!bindingLooksReal(el,v)){ TRACE.push('widget set but binding empty'); return false; }
         return true;
       }
     }
     return false;
   }
   w.value(v); w.trigger('change'); settle(el);
   return bindingLooksReal(el,v);
 }
 function vis(el){ var r=el.getBoundingClientRect(); return r.width>0&&r.height>0&&!el.disabled&&!el.hasAttribute('readonly'); }
 var BAD={checkbox:1,radio:1,button:1,submit:1,reset:1,hidden:1,file:1,image:1};
 function usable(f){
   if(!f) return false;
   /* Kendo numeric boxes carry TWO inputs: a k-formatted-value one that is
      what you see, marked aria-hidden, and the real one that holds the model.
      Writing to the pretty one changes the display and nothing else. */
   if(f.getAttribute&&f.getAttribute('aria-hidden')==='true') return false;
   if(f.tagName==='INPUT'&&BAD[(f.type||'').toLowerCase()]) return false;
   return kw(f)||widgetSpan(f)||vis(f);
 }
 function bestInput(host){
   /* Prefer the input Angular is bound to; fall back to the first usable one. */
   var all=host.querySelectorAll?host.querySelectorAll('input,select,textarea'):[];
   var i, f=null;
   for(i=0;i<all.length;i++){ if(!usable(all[i])) continue;
     if(all[i].getAttribute('ng-model')||all[i].getAttribute('k-ng-model')) return all[i];
     if(!f) f=all[i]; }
   return f;
 }
 function fieldByCaptionText(want){
   /* Neither "Claim Dependants" nor "State to be taxed in" has a <label> at
      all -- the caption is a bare text node inside the form-group, with the
      control beside it. Every other lookup here starts from a <label>, so
      those two fields were never findable by any of them. */
   var mine=document.getElementById('anspanel'), out=[];
   var w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT,null), n;
   while((n=w.nextNode())){
     if(!n.nodeValue||norm(n.nodeValue)!==want) continue;
     var host=n.parentElement;
     if(!host||(mine&&mine.contains(host))) continue;
     var grp=host.closest?(host.closest('.form-group')||host):host;
     var f=bestInput(grp)||nearInput(host);
     if(f&&out.indexOf(f)<0) out.push(f);
   }
   return out.length===1?out[0]:null;
 }
 function nearInput(node){
   /* the box that belongs to a caption which is not a <label>: look inside the
      caption's own container, then its parent, then its grandparent. Apex's
      Employment Record writes 'Position *' as plain text beside a <select>,
      which the <label> passes cannot see at all. */
   var n=node, depth=0, f;
   while(n && depth<3){
     f=n.querySelector?n.querySelector('input,select,textarea'):null;
     if(f&&vis(f)&&!(f.tagName==='INPUT'&&BAD[(f.type||'').toLowerCase()])) return f;
     var sib=n.nextElementSibling, hops=0;
     while(sib&&hops<3){
       f=sib.matches&&sib.matches('input,select,textarea')?sib:(sib.querySelector?sib.querySelector('input,select,textarea'):null);
       if(f&&vis(f)&&!(f.tagName==='INPUT'&&BAD[(f.type||'').toLowerCase()])) return f;
       sib=sib.nextElementSibling; hops++;
     }
     n=n.parentElement; depth++;
   }
   return null;
 }
 function fieldFor(label){
   var want=norm(label), pass, i, labs=document.querySelectorAll('label'), out=[];
   for(pass=0;pass<2;pass++){
     out=[];
     for(i=0;i<labs.length;i++){
       var t=norm(labs[i].innerText); if(!t) continue;
       var hit = pass===0 ? (t===want) : (t.indexOf(want)>=0);
       if(!hit) continue;
       var f=labs[i].htmlFor?document.getElementById(labs[i].htmlFor):null;
       if(!f) f=labs[i].querySelector('input,select,textarea');
       if(!f){ var n=labs[i].nextElementSibling;
         for(var k=0;k<3&&n;k++,n=n.nextElementSibling){
           var c=n.matches&&n.matches('input,select,textarea')?n:(n.querySelector?n.querySelector('input,select,textarea'):null);
           if(c){ f=c; break; } } }
       /* A Kendo-backed input is legitimately hidden -- accept it anyway.
          Either it answers to the widget API, or there is a k-dropdown span
          beside it that a person would click. Both count; the plain rule
          ("never touch something invisible") holds everywhere else. */
       if(f && (kw(f) || widgetSpan(f) ||
                (vis(f) && !(f.tagName==='INPUT'&&BAD[(f.type||'').toLowerCase()])))) out.push(f);
     }
     if(out.length===1) return out[0];
   }
   var all=document.querySelectorAll('div,span,td,th,p,legend,strong,b'), cands=[];
   var mine=document.getElementById('anspanel');
   for(i=0;i<all.length;i++){
     if(mine&&mine.contains(all[i])) continue;   /* never match our own panel */
     if(all[i].children.length>2) continue;
     if(norm(all[i].textContent)!==want) continue;
     var f=nearInput(all[i]);
     if(f&&cands.indexOf(f)<0) cands.push(f);
   }
   if(cands.length===1) return cands[0];
   var byText=fieldByCaptionText(want);
   if(byText) return byText;
   return null;
 }
 async function setVal(el,v){
   clearBadId(el);
   if(await kendoSet(el,v)) return true;
   /* A <select> that Kendo has taken over is hidden and driven by the widget.
      Setting its .value directly moves the select and nothing else -- the
      widget never fires, so whatever ng-blur was supposed to copy across never
      runs. Only a select that is genuinely VISIBLE is a plain select. */
   if(widgetSpan(el)&&!(el.tagName==='SELECT'&&vis(el))){
     if(await kendoClick(el,v)) return true;
     /* A Kendo control that would not take the value must NOT fall through to
        el.value: that input is hidden and holds an id, so writing 'Astronaut'
        into it sets a value the widget disowns and the page still shows
        'Select' -- wrong, and invisible. An honest miss is reported instead. */
     return false;
   }
   if(el.tagName==='SELECT'){
     var o=el.options,w=norm(v),i,pick=null;
     for(i=0;i<o.length;i++){ if(norm(o[i].text)===w){pick=o[i];break;} }
     if(!pick) for(i=0;i<o.length;i++){ var t=norm(o[i].text); if(t&&(t.indexOf(w)===0||w.indexOf(t)===0)){pick=o[i];break;} }
     if(!pick) for(i=0;i<o.length;i++){ var t2=norm(o[i].text); if(t2&&(t2.indexOf(w)>=0||w.indexOf(t2)>=0)){pick=o[i];break;} }
     if(!pick) return false;
     el.value=pick.value;
   } else { el.value=v; }
   el.dispatchEvent(new Event('input',{bubbles:true}));
   el.dispatchEvent(new Event('change',{bubbles:true}));
   /* A plain box needs the blur and the ng hook just as much as a Kendo one:
      Apex copies the chosen item into the ...ID the form submits on ng-blur,
      and only the Kendo paths were doing it. */
   settle(el);
   return true;
 }
 function cleanRole(t){
   /* Every role in Apex is followed by a "?" help icon, and an exact match on
      the label text therefore matched nothing: Sales Rep was never ticked and
      page 1 refused to save with "At least one role must be assigned"
      (Megan, 2026-09-10). Compare on letters and digits only. */
   return norm(t).replace(/[^a-z0-9 ]+/g,' ').replace(/\s+/g,' ').trim();
 }
 function roleCaptions(el){
   /* The real radio is usually hidden behind a styled circle, so the caption
      can hang off any of these. Collect them all and compare each. */
   var out=[], l;
   if(el.id){ l=document.querySelector('label[for="'+CSS.escape(el.id)+'"]');
              if(l) out.push(l.innerText); }
   l=el.closest?el.closest('label'):null; if(l) out.push(l.innerText);
   if(el.getAttribute('aria-label')) out.push(el.getAttribute('aria-label'));
   if(el.value) out.push(el.value);
   if(el.nextElementSibling) out.push(el.nextElementSibling.innerText);
   if(el.parentElement) out.push(el.parentElement.innerText);
   return out;
 }
 function wantsRole(){
   return norm(document.body.innerText).indexOf('security roles')>=0;
 }
 function roleComplaint(){
   return norm(document.body.innerText)
     .indexOf('at least one role must be assigned')>=0;
 }
 function roleSection(){
   /* The container holding the Security Roles list, so a fallback click can
      never wander off into the rest of the page. */
   var els=document.querySelectorAll('h1,h2,h3,h4,h5,h6,legend,label,span,div'), i;
   for(i=0;i<els.length;i++){
     if(els[i].children.length) continue;
     if(cleanRole(els[i].textContent)!=='security roles') continue;
     /* The heading's parent is often the whole form, which would let a
        fallback click wander as far as a <option>Sales Rep</option> in the
        Position dropdown. Prefer the block that FOLLOWS the heading. */
     var after=els[i].nextElementSibling;
     if(after&&cleanRole(after.textContent).indexOf(%(role)s)>=0) return after;
     var par=els[i].parentElement;
     if(par&&par!==document.body&&par.tagName!=='HTML') return par;
     return after||par||els[i];
   }
   return null;
 }
 function ownText(el){
   /* The text of this element alone. "Sales Rep" sits beside a <b>?</b> help
      icon, so insisting on a childless element found nothing. */
   var t='', n;
   for(n=el.firstChild;n;n=n.nextSibling) if(n.nodeType===3) t+=n.nodeValue;
   return t;
 }
 function looksOn(el){
   if(!el) return false;
   if(el.getAttribute&&el.getAttribute('aria-checked')==='true') return true;
   return /(^|\s)(on|checked|selected|active|k-state-selected)(\s|$)/
     .test(String(el.className||''));
 }
 function roleTicked(){
   var rs=document.querySelectorAll('input[type=radio],input[type=checkbox]'), i, j, caps;
   for(i=0;i<rs.length;i++){
     if(!rs[i].checked) continue;
     caps=roleCaptions(rs[i]);
     for(j=0;j<caps.length;j++) if(cleanRole(caps[j])===%(role)s) return true;
   }
   return false;
 }
 function roleByClicking(){
   /* No input would take it, so click what a PERSON clicks. Apex draws each
      role as a styled circle; whether the real control underneath is an input
      at all is not something to guess at. Confined to the Security Roles
      section, and only elements that are their own leaf of text. */
   var sec=roleSection(); if(!sec) return false;
   var complained=roleComplaint();
   function won(el,before){
     /* Three ways to know it took, because which one Apex uses is not
        something to guess: a real input went checked, the control marked
        itself, or Apex stopped saying a role is missing. */
     if(roleTicked()) return true;
     if(looksOn(before)||looksOn(el)||looksOn(el.parentElement)) return true;
     if(complained&&!roleComplaint()) return true;
     return false;
   }
   var els=sec.querySelectorAll('*'), i, el, before;
   for(i=0;i<els.length;i++){
     el=els[i];
     if(cleanRole(ownText(el))!==%(role)s&&
        !(el.children.length===0&&cleanRole(el.textContent)===%(role)s)) continue;
     before=el.previousElementSibling;
     if(before){ try{ before.click(); }catch(e){} if(won(el,before)) return true; }
     try{ el.click(); }catch(e){} if(won(el,before)) return true;
     if(el.parentElement){ try{ el.parentElement.click(); }catch(e){}
       if(won(el,before)) return true; }
   }
   return false;
 }
 function fieldShape(label){
   /* What a control is actually MADE of, for when setting it looks fine and
      the save says the field is empty. Third round on Marital Status: the
      words go in, the API still answers MaritalStatusID is required, so stop
      guessing and read the page (Megan, 2026-09-17). */
   var el=fieldFor(label);
   if(!el) return label+': no box found';
   var bits=[label+': '+el.tagName.toLowerCase()+
             (el.id?'#'+el.id:'')+'[type='+(el.type||'')+']'];
   bits.push('kw='+(kw(el)?'yes':'NO'));
   var sp=widgetSpan(el);
   bits.push('widgetSpan='+(sp?(sp.className||'yes'):'no'));
   var w0=kw(el);
   if(w0){
     try{
       var ds=(w0.dataSource&&w0.dataSource.data)?w0.dataSource.data():null;
       bits.push('dataTextField='+(w0.options&&w0.options.dataTextField)+
                 ' dataValueField='+(w0.options&&w0.options.dataValueField));
       if(ds&&ds.length){
         /* EVERY option, not just the first. Two screenshots of this list
            showed different rows -- one was filtered by what had been typed
            into the box -- and picking a tax status off a partial list is not
            something to guess at (Megan, 2026-09-17). */
         var names=[], q, tfx=(w0.options&&w0.options.dataTextField);
         for(q=0;q<ds.length&&q<14;q++){
           names.push((tfx&&ds[q][tfx]!==undefined)?ds[q][tfx]
                      :(ds[q].Text||ds[q].text||ds[q]));
         }
         bits.push('options('+ds.length+'): '+names.join(' | '));
       }
       if(w0.dataItem) bits.push('dataItem='+
         JSON.stringify(w0.dataItem()||null).slice(0,90));
     }catch(e3){ bits.push('datasource unreadable: '+e3.message); }
   }
   var box=el, d=0;
   while(box&&d<5){
     if(box.querySelectorAll&&box.querySelectorAll('[ng-model]').length>1) break;
     box=box.parentElement; d++;
   }
   var ins=(box&&box.querySelectorAll)?box.querySelectorAll('[ng-model]'):[], i;
   bits.push('bound in '+d+' up: '+(ins.length||0));
   for(i=0;i<ins.length&&i<8;i++){
     bits.push('  '+ins[i].tagName.toLowerCase()+' ng-model='+
               (ins[i].getAttribute('ng-model')||'')+' value='+
               JSON.stringify(String(ins[i].value===undefined?'':ins[i].value).slice(0,24)));
   }
   if(el.parentElement){
     var sel=el.parentElement.querySelector('select');
     if(sel) bits.push('sibling select: '+(sel.getAttribute('k-ng-model')||
                       sel.getAttribute('ng-model')||'(no model)')+
                       ' value='+JSON.stringify(String(sel.value||'')));
   }
   return bits.join(' ;; ');
 }
 window.__ansShape=fieldShape;
 /* Exposed so a probe can ask WHY a label did not resolve, instead of
    guessing at the markup from outside (2026-11-12). */
 window.__ansFieldFor=fieldFor;
 /* kendoClick writes a TRACE as it goes -- which span it found, how long the
    list took, whether it fell back to the arrow. Exposed so a probe can read
    the reason instead of inferring it (2026-11-12). */
 window.__ansTrace=function(){ return TRACE.slice(); };
 window.__ansSetVal=setVal;
 window.__ansPutId=putIdBeside;
 window.__ansClearBadId=clearBadId;
 window.__ansSelected=function(){
   var el=fieldFor('Marital Status'), w=el?kw(el):null, d=null;
   try{ d=(w&&w.dataItem)?w.dataItem():null; }catch(e){}
   return d? (d.MaritalStatusID!==undefined?d.MaritalStatusID:d) : null;
 };
 window.__ansKendoSet=kendoSet;
 function roleShape(){
   /* What the Security Roles list is actually made of, for when none of the
      above works. One screenshot instead of another round of guessing. */
   var sec=roleSection();
   if(!sec) return 'no Security Roles section found';
   var els=sec.querySelectorAll('*'), i, out=[];
   for(i=0;i<els.length&&out.length<6;i++){
     if(els[i].children.length) continue;
     if(cleanRole(els[i].textContent).indexOf('sales')<0) continue;
     var e=els[i], chain=[], n=e, d=0;
     while(n&&n!==sec&&d<4){
       chain.push(n.tagName.toLowerCase()+
         (n.className?('.'+String(n.className).split(' ').slice(0,2).join('.')):''));
       n=n.parentElement; d++;
     }
     var sib=e.previousElementSibling;
     out.push(chain.join(' < ')+' | before: '+
       (sib? sib.tagName.toLowerCase()+
        (sib.className?('.'+String(sib.className).split(' ').slice(0,2).join('.')):'')+
        (sib.getAttribute&&sib.getAttribute('type')?'[type='+sib.getAttribute('type')+']':'')
        : '(none)'));
   }
   return out.length? out.join(' ;; ') : 'nothing reading "Sales Rep" in it';
 }
 function role(){
   var rs=document.querySelectorAll('input[type=radio],input[type=checkbox]');
   var i, j, caps;
   for(i=0;i<rs.length;i++){
     caps=roleCaptions(rs[i]);
     for(j=0;j<caps.length;j++){
       if(cleanRole(caps[j])!==%(role)s) continue;
       try{ rs[i].click(); }catch(e){}
       if(!rs[i].checked){
         /* click what a PERSON clicks -- the input itself may be hidden */
         var lab=(rs[i].id?document.querySelector('label[for="'+CSS.escape(rs[i].id)+'"]'):null)
                 ||(rs[i].closest?rs[i].closest('label'):null);
         if(lab) lab.click();
       }
       if(!rs[i].checked) rs[i].checked=true;
       rs[i].dispatchEvent(new Event('click',{bubbles:true}));
       rs[i].dispatchEvent(new Event('change',{bubbles:true}));
       ngApply(rs[i]);
       if(rs[i].checked) return true;
     }
   }
   /* Nothing that looks like an input took it. Apex still says the role is
      missing on a page it will not save, so try the visible control
      (Megan, 2026-09-10: "didn't pick role again" -- the first fix only ever
      met records TeleMapper had already ticked). */
   return roleByClicking();
 }
 function labelOf(el){
   /* the caption a person reads for this control, for naming it back */
   if(el.id){ var l=document.querySelector('label[for="'+CSS.escape(el.id)+'"]');
              if(l) return norm(l.textContent); }
   var box=el.closest?el.closest('.form-group,.col-md-6,div'):null;
   if(box){ var lb=box.querySelector('label'); if(lb) return norm(lb.textContent); }
   return (el.name||el.id||el.tagName).toLowerCase();
 }
 function invalidFields(detail){
   /* Apex answers a bad save with "The form is invalid" and names nothing.
      Angular knows exactly which controls it is unhappy with -- it stamps them
      ng-invalid -- so ask it, and hand back the captions.

      WITH `detail`, each one also carries WHAT IT IS and WHAT IS IN IT. Three
      fields came back as bare names on 2026-12-14 ("user name, status, rate
      of pay") and every answer about them after that was an inference: is the
      rate a Kendo pair whose pretty half we wrote, is the status a list we
      never set, is the user name waiting on its uniqueness check. One more
      round of guessing costs more than the few lines this takes. */
   var mine=document.getElementById('anspanel');
   var els=document.querySelectorAll('input.ng-invalid,select.ng-invalid,' +
     'textarea.ng-invalid,.ng-invalid > input,.has-error input,' +
     '.has-error select');
   var seen={}, out=[], i, el, n;
   for(i=0;i<els.length;i++){
     el=els[i];
     if(mine&&mine.contains(el)) continue;
     n=labelOf(el);
     if(!n||seen[n]) continue;
     seen[n]=1;
     if(!detail){ out.push(n); continue; }
     var bits=[String(el.tagName||'?').toLowerCase()];
     if(el.type) bits.push('type=' + el.type);
     if(el.getAttribute&&el.getAttribute('aria-hidden')==='true') {
       bits.push('ARIA-HIDDEN (a kendo pair: the pretty half)');
     }
     if(el.readOnly) bits.push('readonly');
     if(el.disabled) bits.push('disabled');
     bits.push('value=' + JSON.stringify(String(el.value==null?'':el.value)
                                        .slice(0,40)));
     if(el.tagName==='SELECT'){
       var opts=[], j;
       for(j=0;j<el.options.length&&j<10;j++) opts.push(el.options[j].text);
       bits.push('options=[' + opts.join('|') + ']');
     }
     out.push(n + ' (' + bits.join(', ') + ')');
   }
   return out;
 }
 function pageName(){
   var u=(location.pathname||'').toLowerCase();
   if(u.indexOf('employment-record')>=0) return 'employment';
   if(u.indexOf('user-profile')>=0||u.indexOf('employee-profile')>=0) return 'profile';
   if(u.indexOf('bank-info')>=0||u.indexOf('tax')>=0) return 'tax';
   return '';
 }
 function fieldsHere(p){
   /* On an Apex page, ONLY that page's fields. Anywhere else (a test page, or
      a screen we don't recognise) fall back to a flat list if one was given --
      the scoping exists to stop cross-page caption collisions on Apex, not to
      make the button useless everywhere else. */
   var pg=pageName();
   if(pg&&p.pages) return p.pages[pg]||{};
   if(p.pages) return null;
   return p.fields||null;
 }
 async function fill(p){
   var done=[],miss=[],found=0,k;
   var set=fieldsHere(p);
   if(!set) return {done:[],miss:[],found:0,offpage:true};
   for(k in set){ var el=fieldFor(k);
     if(el){ found++;
       if(await setVal(el,set[k])) done.push(k); else miss.push(k+' (no matching option)'); }
     else miss.push(k); }
   if(role()){ done.push('Sales Rep role'); found++; }
   else if(wantsRole()) miss.push('Sales Rep role \u2014 '+roleShape());
   /* The answers given once in the setup form belong to this person wherever
      they are used. Only the whole-week run was reading them, so landing on
      page 2 by hand and pressing "Just this page" left Gender empty and Apex
      refused the save (Megan, 2026-09-10). */
   if(pageName()==='profile'){
     var g2=window.__ansGender[norm(p.name)];
     if(g2){ var gb2=genderBox(p);
       if(gb2&&await setVal(gb2,g2)){ done.push('Gender'); found++; }
       else miss.push('Gender'); }
   }
   if(pageName()==='tax'){
     var s2=window.__ansSSN[norm(p.name)];
     if(s2){ var bx2=ssnBoxes();
       if(bx2&&await setVal(bx2[0],s2)&&await setVal(bx2[1],s2)){
         done.push('Social'); found++; } }
   }
   /* `found` is boxes we LOCATED, which is not the same as boxes we filled.
      Without the difference, a page where every field was found but one value
      would not match got reported as "not an Apex form". */
   return {done:done,miss:miss,found:found};
 }
 var IDKEY=KEY+'.ids';
 function knownIds(){
   try{ return JSON.parse(localStorage.getItem(IDKEY)||'{}'); }catch(e){ return {}; }
 }
 function learnIds(){
   /* On the Pending list every row's Edit link carries the employee's id.
      Harvest them once and the panel can jump straight to each person after
      that -- finding 23 people by hand in a list is the slowest part of the
      whole job. */
   var map=knownIds(), links=document.querySelectorAll('a[href*="/employees/"],a[href*="/EditUser/"]'), n=0, i;
   for(i=0;i<links.length;i++){
     /* roster rows link to User/EditUser/<id>, not /employees/<id> */
     var m=(links[i].getAttribute('href')||'').match(/(?:employees|User\/EditUser)\/(\d+)/);
     if(!m) continue;
     var row=links[i].closest('tr'); if(!row) continue;
     var cells=row.querySelectorAll('td'); if(cells.length<2) continue;
     var nm=norm(cells[0].textContent)+' '+norm(cells[1].textContent);
     if(!nm.trim()) continue;
     if(!map[nm.trim()]){ n++; }
     map[nm.trim()]=m[1];
   }
   try{ localStorage.setItem(IDKEY,JSON.stringify(map)); }catch(e){}
   return n;
 }
 function filterBoxes(){
   /* Tie each filter box to its COLUMN, through the table, instead of
      counting inputs in document order. Counting put the surname into the
      First Name box -- the screen showed "david" under First Name while the
      run reported David Silva as not found, with him sitting right there
      (Megan, 2026-09-10). */
   var heads=document.querySelectorAll('th'), lastTh=null, firstTh=null, i;
   for(i=0;i<heads.length;i++){
     var t=norm(heads[i].textContent);
     if(t==='last name'&&!lastTh) lastTh=heads[i];
     if(t==='first name'&&!firstTh) firstTh=heads[i];
   }
   if(!lastTh) return null;
   /* The column number has to be read off the header's OWN row. Its position
      in the page-wide list of th's is a different number the moment anything
      else on the screen uses a table. */
   function colOf(th){ var row=th.parentElement;
     return row? Array.prototype.indexOf.call(row.children,th) : -1; }
   var idx=colOf(lastTh), first=firstTh?colOf(firstTh):-1;
   if(idx<0) return null;
   var table=lastTh.closest?lastTh.closest('table'):null;
   if(!table) return null;
   var rows=table.querySelectorAll('tr'), r, cells, inp;
   for(r=0;r<rows.length;r++){
     cells=rows[r].querySelectorAll('th,td');
     if(cells.length<=idx) continue;
     inp=cells[idx].querySelector('input');
     if(!inp) continue;
     return {last: inp, lastIdx: idx, firstIdx: first,
             first: (first>=0&&cells.length>first)
                    ? cells[first].querySelector('input') : null,
             all: rows[r].querySelectorAll('input')};
   }
   return null;
 }
 function dataRows(){
   var rows=document.querySelectorAll('tr'), out=[], i, c;
   for(i=0;i<rows.length;i++){
     c=rows[i].querySelectorAll('td');
     if(c.length<2) continue;
     if(rows[i].querySelector('input')) continue;
     out.push(rows[i]);
   }
   return out;
 }
 function setBox(el,v){
   /* Write the value INTO the page's own model, not just onto the screen.
      Setting .value and firing 'input' only paints the box; when Apex's
      model never hears it, the next repaint wipes the box and Apply Filters
      searches with nothing -- the filters went blank before every search and
      everybody read "not on the Pending list" while sitting right there
      (Megan, 2026-10-23). So: focus, type, blur like a person, then hand the
      value to ngModel directly when the page has one. */
   if(!el) return;
   v=v||'';
   try{ el.focus(); }catch(e){}
   el.value=v;
   el.dispatchEvent(new Event('input',{bubbles:true}));
   el.dispatchEvent(new KeyboardEvent('keyup',{bubbles:true,key:'a'}));
   el.dispatchEvent(new Event('change',{bubbles:true}));
   if(window.angular){
     try{
       var ctl=angular.element(el).controller('ngModel');
       if(ctl){
         ctl.$setViewValue(v);
         if(ctl.$commitViewValue) ctl.$commitViewValue();
         ctl.$render();
       }
     }catch(e){}
   }
   el.dispatchEvent(new Event('blur'));
   ngApply(el);
 }
 async function settleFilter(f,given,surname){
   /* The rows repaint AFTER Apply Filters comes back. A fixed wait was reading
      the PREVIOUS person's rows: the screen showed "Russell" typed in the
      filter with Rosa Capel still listed underneath, so Russell was written
      down as absent while he was one repaint away (Megan, 2026-09-10).
      Wait until what is on screen agrees with what was typed. */
   var wantL=norm(surname), wantF=norm(given), waited=0, rows, i, c, ok;
   await sleep(500);
   while(waited<8000){
     rows=dataRows(); ok=true;
     for(i=0;i<rows.length;i++){
       c=rows[i].querySelectorAll('td');
       if(c.length<=f.lastIdx){ ok=false; break; }
       if(norm(c[f.lastIdx].textContent).indexOf(wantL)<0){ ok=false; break; }
       if(wantF&&f.firstIdx>=0&&c.length>f.firstIdx&&
          norm(c[f.firstIdx].textContent).indexOf(wantF)<0){ ok=false; break; }
     }
     /* An empty table settles too -- that is the answer "nobody by that name",
        and it is only reached after the first wait above. */
     if(ok) return true;
     await sleep(250); waited+=250;
   }
   return false;
 }
 function applyFilters(){
   var b=document.querySelectorAll('button,a'), i;
   for(i=0;i<b.length;i++){ if(norm(b[i].textContent).indexOf('apply filter')>=0){ b[i].click(); return true; } }
   return false;
 }
 function rowsById(){
   var out={}, links=document.querySelectorAll('a[href*="/employees/"],a[href*="/EditUser/"]'), i;
   for(i=0;i<links.length;i++){
     /* roster rows link to User/EditUser/<id>, not /employees/<id> */
     var m=(links[i].getAttribute('href')||'').match(/(?:employees|User\/EditUser)\/(\d+)/);
     if(!m) continue;
     var row=links[i].closest('tr'); if(!row) continue;
     var c=row.querySelectorAll('td'); if(c.length<2) continue;
     out[(norm(c[0].textContent)+' '+norm(c[1].textContent)).trim()]=m[1];
   }
   return out;
 }
 function clearOtherFilters(f){
   /* Every filter box that is not First or Last goes blank before a search.
      Chrome autofilled a saved email into the Status filter, Apex ANDed it
      with the name, and nobody matched -- everyone read "not on the Pending
      list" with the row sitting right there (Megan, 2026-10-23). autocomplete
      off so Chrome stops putting it back. */
   var i, el;
   for(i=0;f.all&&i<f.all.length;i++){
     el=f.all[i];
     if(el===f.first||el===f.last) continue;
     if(el.type==='checkbox'||el.type==='radio'||el.type==='hidden') continue;
     try{ el.setAttribute('autocomplete','off'); }catch(e){}
     if(el.value) setBox(el,'');
   }
 }
 async function filterTo(f,given,surname){
   clearOtherFilters(f);
   setBox(f.first,given); setBox(f.last,surname);
   await sleep(150);
   /* Check the boxes still say what was typed before searching. If the page
      wiped them, type again -- a search on blank boxes shows page one of
      everybody and calls the rest missing. */
   clearOtherFilters(f);
   if(norm(f.last.value)!==norm(surname)||
      (f.first&&norm(f.first.value)!==norm(given))){
     setBox(f.first,given); setBox(f.last,surname);
     await sleep(300);
   }
   applyFilters();
   await settleFilter(f,given,surname);
 }
 async function lookupRow(f,p){
   /* Type the FIRST name as well as the last, so the filter lands on the exact
      person instead of everybody who shares a surname (Megan, 2026-09-10).
      Apex can hold a different first name for somebody -- a nickname, or a
      middle name sitting in the box -- and that would be a false miss, so the
      surname on its own is still tried before giving up on them. */
   var parts=norm(p.name).split(' ');
   var surname=p.find||parts[parts.length-1], given=parts[0];
   await filterTo(f,given,surname);
   var row=rowFor(p);
   if(row) return row;
   await filterTo(f,'',surname);
   return rowFor(p);
 }
 function pickByText(words){
   /* The tightest clickable thing whose own text contains every word.

      Written 2026-10-02 for "The adding the people to apex if they aren't in
      pending isn't working" (Megan), on a THEORY that the exact-equality match
      was too strict.

      THAT THEORY WAS WRONG, and this says so rather than leaving a confident
      comment nobody re-checks. Read off the live roster 2026-11-08: the tab is
      <li class="uib-tab nav-item"> whose text is exactly "All Employees" -- no
      count, no badge -- and the control is <a class="btn btn-primary">
      "Add Employee", with no plus in the text. Exact equality would have
      matched both. Whatever broke the Add path that day, it was not this.

      The tolerant match is kept because it costs nothing and survives a label
      that gains a count later; it is NOT a fix for a known cause. If adding
      people fails again, the cause is still to be found -- start from what the
      panel now prints, not from here.

      Contains, then shortest, is what a person pointing at the screen does.
      Clicking a nested span is fine -- the handler sits on an ancestor and
      DOM events bubble to it. */
   var els=document.querySelectorAll(
       'a,button,li,span,td,div[role="tab"],[ng-click],[ui-sref]');
   var best=null, bestLen=1e9, i, t, j, ok, el;
   for(i=0;i<els.length;i++){
     el=els[i];
     if(el.closest&&el.closest('#anspanel')) continue;   /* never our own UI */
     if(el.offsetParent===null) continue;                /* hidden */
     t=cleanRole(el.textContent);
     if(!t||t.length>60) continue;
     ok=true;
     for(j=0;j<words.length;j++) if(t.indexOf(words[j])<0){ ok=false; break; }
     if(!ok) continue;
     if(t.length<bestLen){ best=el; bestLen=t.length; }
   }
   return best;
 }
 function clickableLabels(){
   /* What this page actually offers, for when a match fails. A failure that
      says only "could not find it" costs another whole round trip to Megan;
      one that lists what it saw is answerable from the screenshot. */
   var els=document.querySelectorAll('a,button,li,div[role="tab"]');
   var out=[], i, t;
   for(i=0;i<els.length&&out.length<25;i++){
     if(els[i].closest&&els[i].closest('#anspanel')) continue;
     if(els[i].offsetParent===null) continue;
     t=norm(els[i].textContent);
     if(t&&t.length<40&&out.indexOf(t)<0) out.push(t);
   }
   return out;
 }
 function allEmployeesTab(){
   /* The tab strip, so a name can be checked against EVERYBODY and not just
      the Pending list. */
   return pickByText(['all','employees']);
 }
 async function existsAnywhere(p){
   /* "Not on the Pending tab" is NOT "not in Apex" -- the lookup only ever
      searched Pending. Creating somebody who is already there would make a
      SECOND payroll record for a real employee, so look at All Employees
      before offering to add them (Megan, 2026-09-17).

      Returns true, false, or a STRING saying why it could not tell. A bare
      null made every failure read the same and none of them said what the
      page looked like. */
   var tab=allEmployeesTab();
   if(!tab){
     return 'no "All Employees" tab on this page. It offers: '+
            (clickableLabels().join(' \u00b7 ')||'nothing clickable');
   }
   tab.click();
   await sleep(1200);
   var f=filterBoxes();
   if(!f){
     return 'the All Employees tab opened but has no First/Last filter row to '+
            'search with';
   }
   var row=await lookupRow(f,p);
   return !!row;
 }
 function addButton(){
   /* "+ Add Employee", top left. Same tolerance as the tab: the plus, a
      nested span, or "Add New Employee" all have to match. */
   return pickByText(['add','employee']);
 }
 async function addMissing(people,say){
   /* Fill the "+ Add Employee" form for somebody Apex does not have. Stops
      before Save on the FIRST one so it can be looked at -- this is the only
      thing in here that CREATES a payroll record. */
   var made=0, i;
   for(i=0;i<people.length;i++){
     var p=people[i];
     say('<b>'+p.name+'</b>: checking All Employees first\u2026');
     var there=await existsAnywhere(p);
     if(typeof there==='string'){
       /* Say what stopped it, not that something did. Nothing is created
          without this check: a duplicate here is a second payroll record for
          a real person. */
       say('<span style="color:#b00">'+p.name+': cannot check All Employees '+
           '\u2014 '+there+'. Open Roster \u2192 Employees and press '+
           '<b>look again</b>. Nothing was created.</span>');
       return made;
     }
     if(there){
       say('<span style="color:#a56a00">'+p.name+': already in Apex, just not '+
           'on Pending. Nothing created \u2014 find them on All Employees.'+
           '</span>');
       continue;
     }
     var add=addButton();
     if(!add){
       say('<span style="color:#b00">No "Add Employee" button on this page. '+
           'It offers: '+(clickableLabels().join(' \u00b7 ')||'nothing')+
           '. Nothing was created.</span>');
       return made;
     }
     add.click();
     await sleep(1500);
     await waitLoaded();
     var r=await doPage(p,'new');
     /* The office block (Position, State Working In, Basis of Pay, Pay
        Frequency, Department) renders after the account fields, so a single
        pass called them missing on a form that had them a second later.
        Try again before saying anything (Megan, 2026-09-17). */
     if(r.miss.length){
       await sleep(1800);
       var again=await doPage(p,'new');
       r={done:r.done.concat(again.done), miss:again.miss};
     }
     say(p.name+': filled \u2014 '+(r.done.join(', ')||'nothing'));
     if(r.miss.length){
       /* NOT fatal. Apex sets the office block itself on a new record -- the
          one we watched saved clean with these untouched -- so say it and
          carry on rather than leaving half a form and stopping the lot. */
       say('<span style="color:#a56a00">'+p.name+': Apex filled these itself '+
           '\u2014 '+r.miss.join(', ')+'. Check them on the record.</span>');
     }
     var err=await saveHere();
     if(err){
       say('<span style="color:#b00">'+p.name+': Apex refused it \u2014 '+err+
           '. Nothing after this was touched.</span>');
       return made;
     }
     /* Saving is what moves them onto the Pending tab, which is how the run
        finds them later (Megan, 2026-09-17: "I had to hit save on Eric for
        him to then move to the pending tab"). */
     say('<b>'+p.name+': created and saved \u2014 now on Pending.</b>');
     made++;
     if(i+1<people.length){
       if(!(await goSpa('/roster'))) { say('Open Roster \u2192 Employees to '+
         'carry on with the rest.'); return made; }
       await sleep(1200);
     }
   }
   return made;
 }
 window.__ansAddMissing=addMissing;
 /* Reachable from a test. Nothing pinned it, and it was the one control
    the CREATE form could not find -- which stopped a whole week. */
 window.__ansSaveButton=saveButton;
 /* invalidFields lives once, further up: a second declaration in the
    same scope shadows it, so the detail it reports would have been
    written and never used (2026-12-14). */
 window.__ansInvalidFields=invalidFields;
 function formDump(){
   /* THE WHOLE FORM, ONCE. Apex named three fields it would not accept and
      each answer about them cost a round trip to an office machine and back
      -- roughly 25 minutes a field, with no way to look at the page from
      here (Megan, 2026-12-14: "this is taking way too long"). One pass that
      lists every control on the create form costs the same 25 minutes and
      answers all of them, including the ones it has not complained about
      yet.

      VALUES ARE REDACTED for anything that looks personal. This travels
      through a relay sheet and lands in a log; a date of birth or a social
      has no business in either, and the form's SHAPE is what is wanted. */
   var out=[], seen={}, i, el, lab, t, bits, j, opts;
   var els=document.querySelectorAll('input,select,textarea');
   var mine=document.getElementById('anspanel');
   var PRIVATE=/social|ssn|birth|dob|account number|routing/;
   for(i=0;i<els.length&&out.length<60;i++){
     el=els[i];
     if(mine&&mine.contains(el)) continue;
     if((el.type||'').toLowerCase()==='hidden') continue;
     lab='';
     try{ lab=labelOf(el)||''; }catch(_){ lab=''; }
     t=lab||el.getAttribute('name')||el.getAttribute('id')||'(no label)';
     if(seen[t]) continue;
     seen[t]=1;
     bits=[String(el.tagName||'?').toLowerCase()];
     if(el.type) bits.push(el.type);
     if(el.required||el.getAttribute('required')!==null) bits.push('REQUIRED');
     if(el.classList&&el.classList.contains('ng-invalid')) bits.push('INVALID');
     if(el.disabled) bits.push('disabled');
     if(el.readOnly) bits.push('readonly');
     if(el.getAttribute&&el.getAttribute('aria-hidden')==='true') bits.push('aria-hidden');
     if(el.offsetParent===null) bits.push('not-laid-out');
     if(PRIVATE.test(String(t).toLowerCase())){
       bits.push(String(el.value||'').length ? 'value=(set)' : 'value=(empty)');
     } else {
       bits.push('value=' + JSON.stringify(String(el.value==null?'':el.value).slice(0,24)));
     }
     if(el.tagName==='SELECT'){
       opts=[];
       for(j=0;j<el.options.length&&j<8;j++) opts.push(el.options[j].text);
       bits.push('opts=[' + opts.join('|') + ']');
     }
     out.push(t + ' <' + bits.join(' ') + '>');
   }
   return out;
 }
 window.__ansFormDump=formDump;
 function saveNearMisses(){
   /* Every element whose text looks like a save, with WHAT it is and why it
      was passed over. Two rounds were spent on "no Save button" against a
      page whose own label list contained the word. */
   var b=document.querySelectorAll('*'), out=[], i, el, t, r;
   for(i=0;i<b.length&&out.length<8;i++){
     el=b[i];
     t=norm(el.innerText||el.textContent||el.value||'');
     if(t!=='save'&&t!=='submit'&&t.indexOf('save ')!==0) continue;
     if(el.closest&&el.closest('#anspanel')) continue;
     if(el.querySelector&&el.querySelector('*')&&t!==norm(el.textContent)) continue;
     r=el.getBoundingClientRect();
     out.push('<'+String(el.tagName||'?').toLowerCase()+
              (el.type?(' type='+el.type):'')+'> '+t+
              ' [rect '+Math.round(r.width)+'x'+Math.round(r.height)+
              ', offsetParent '+(el.offsetParent?'yes':'NO')+
              (el.disabled?', disabled':'')+']');
   }
   return out;
 }
 /* WHICH OF THE TWO A PERSON NEEDS (Megan, 2026-11-11: "needs to be able
    to know if they need added or if they just need the user profile
    completed because they are already on the pending"). addMissing has
    always asked this question and kept the answer to itself, so a driven
    run could only guess from runPerson failing. Returns true, false, or a
    STRING saying why it could not tell -- and "could not tell" must never
    be read as "not there": creating somebody who is already in Apex makes
    a second payroll record for a real employee. */
 window.__ansSaveNearMisses=saveNearMisses;
 window.__ansExistsAnywhere=existsAnywhere;
 /* IN-APP NAVIGATION, the only kind that works from where Apex lands you.
    Every signed-in session starts on the change-password page, and that
    page has no roster on it at all -- a driven triage asked it for the
    All Employees tab and was told the page offers "log off, support,
    feedback" (2026-11-11). A page.goto would redirect straight back
    there, which is why the engine has always moved through $location
    rather than the address bar. */
 window.__ansGoSpa=goSpa;
 /* The two controls the Add path hangs on, reachable from a test. They
    were matched on exact text and silently found nothing on the real
    roster; nothing pinned either of them. */
 window.__ansRoster={tab:allEmployeesTab,add:addButton,
                     labels:clickableLabels,pick:pickByText};
 async function findEveryone(say){
   /* Clicking the button on each page of a five-page list to teach it where
      people are is exactly the kind of chore this is supposed to remove
      (Megan, 2026-09-09). The roster filters in-page, so it can look each
      person up itself. */
   var f=filterBoxes();
   if(!f){ say('No filter row on this page — open Roster then Employees, and the Pending tab.'); return; }
   var map=knownIds(), missing=[], present=0, absent=[], i;
   for(i=0;i<D.length;i++){ if(!idFor(D[i])) missing.push(D[i]); }
   if(!missing.length){ say('<b>All '+D.length+' found.</b> Ready to run the week.'); return; }
   for(i=0;i<missing.length;i++){
     var person=missing[i], want=norm(person.name);
     say('looking up '+person.name+' ('+(i+1)+' of '+missing.length+')…');
     var row=await lookupRow(f,person);
     var rows=rowsById(), key, hit=null;
     for(key in rows){ if(key===want){ hit=rows[key]; break; } }
     /* A real id if the row happens to carry a link, and otherwise nothing at
        all. Storing a placeholder here would have sent the run to
        /employees/?/edit -- the pre-flight is only allowed to REPORT. The run
        opens each person by clicking their Edit when it reaches them. */
     /* Decide presence HERE, while this person is the one being filtered for.
        Judging it afterwards against whatever rows happen to be on screen said
        22 of 23 were missing -- including Rosa, who was visible at the time. */
     if(hit){ map[want]=hit; try{ localStorage.setItem(IDKEY,JSON.stringify(map)); }catch(e){} }
     else if(row) present++;
     else absent.push(person.name);
   }
   setBox(f.first,''); setBox(f.last,''); applyFilters();
   await sleep(800);
   /* Name them. "5 not on the Pending tab" tells you there is a problem and
      nothing about which five, so it cannot be acted on (Megan, 2026-09-09).
      The list is what the loop actually failed to find, not a re-scan. */
   var still=absent;
   if(!still.length){ say('<b>All '+D.length+' found.</b> Ready to run the week.'); return; }
   say('<b style="color:#b00">Not on the Pending tab ('+still.length+'):</b><br>'+
       still.join('<br>')+
       /* A button, not a link. It is the thing to do next and it was a
          line of small blue text (Megan, 2026-09-17). */
       '<button id="ansaddmiss" style="background:#0F766E;color:#fff;border:0;'+
       'border-radius:6px;padding:10px 14px;font-size:14px;font-weight:700;'+
       'cursor:pointer;width:100%%;margin:8px 0 4px">Add '+
       (still.length===1?'this one':'these '+still.length)+' in Apex</button>'+
       '<div><a href="#" id="ansagain" style="font-size:11px;color:#888">'+
       'look again</a></div>');
   var again=document.getElementById('ansagain');
   if(again) again.onclick=function(e){ e.preventDefault(); findEveryone(say); };
   var addm=document.getElementById('ansaddmiss');
   if(addm) addm.onclick=async function(e){ e.preventDefault();
     var want=[], q;
     for(q=0;q<D.length;q++) if(still.indexOf(D[q].name)>=0) want.push(D[q]);
     await addMissing(want,say);
   };
 }
 function idFor(p){
   var map=knownIds(), want=norm(p.name);
   if(map[want]) return map[want];
   var k; for(k in map){ if(k===want||k.indexOf(want)>=0||want.indexOf(k)>=0) return map[k]; }
   return null;
 }
 function go(id,tab){ location.href='/employees/'+id+'/edit/'+tab; }
 function ssnBoxes(){ var a=fieldFor('SSN')||fieldFor('Change SSN'),
                      b=fieldFor('Confirm SSN'); return (a&&b)?[a,b]:null; }
 function needGender(p){
   /* Ask whenever we are on the PROFILE page and the board did not supply a
      gender. This used to depend on FINDING the control first, so a lookup
      miss quietly removed the prompt and the operator only discovered the
      required field was empty when Apex refused the save. The question is
      "does this page want one", not "can I find the box". */
   if(pageName()!=='profile') return false;
   if(window.__ansGender[norm(p.name)]) return false;   /* already answered */
   var set=fieldsHere(p);
   return !(set&&set['Gender']);
 }
 function genderBox(p){ return fieldFor('Gender'); }
 function blueink(p){ return 'https://secure.blueink.com/dashboard/wall?search='+encodeURIComponent(p.find||p.name); }
 /* ------------- walking the whole week in one pass ----------------------
    Apex is an Angular ui-router app, so moving between tabs and between
    people happens IN-PAGE -- no reload, and a script survives all of it.
    That is what makes one pass over the week possible instead of 69 rounds
    of click-fill-save. Filling every field but leaving 69 Saves to a person
    was not saving anybody meaningful time (Megan, 2026-09-09).

    The Socials live in memory for the length of the run and are never
    written anywhere. */
 window.__ansSSN=window.__ansSSN||{};
 window.__ansGender=window.__ansGender||{};
 /* What is half-typed, kept apart from what is complete. Only a full nine
    digits is ever handed to Apex; the draft exists so the table can be drawn
    again without anybody retyping. */
 window.__ansDraft=window.__ansDraft||{};
 /* A gender is not a secret and it is a chore to re-answer, so it is kept.
    A Social is neither kept nor written down anywhere -- it lives in this
    tab, for this run, and goes when the tab does. */
 var GKEY=KEY+'.gender', DONEKEY=KEY+'.done', SKIPKEY=KEY+'.skip';
 /* Who was unticked, remembered, so it survives the form being reopened. */
 var SKIP={};
 try{ SKIP=JSON.parse(localStorage.getItem(SKIPKEY)||'{}')||{}; }catch(e){}
 function setSkip(nm,off){
   if(off) SKIP[nm]=1; else delete SKIP[nm];
   try{ localStorage.setItem(SKIPKEY,JSON.stringify(SKIP)); }catch(e){}
 }
 function skipped(p){ return !!SKIP[norm(p.name)]; }
 /* WHO is finished, by name -- not "how far down the list we got". A count
    cannot survive picking somebody out of order, and it re-ran people who
    were already in (Megan, 2026-09-10: "It shouldn't try running an already
    successful entry again"). */
 function doneMap(){
   try{ return JSON.parse(localStorage.getItem(DONEKEY)||'{}'); }catch(e){ return {}; }
 }
 function isDone(p){ return !!doneMap()[norm(p.name)]; }
 function markDone(p){
   var m=doneMap(); m[norm(p.name)]=1;
   try{ localStorage.setItem(DONEKEY,JSON.stringify(m)); }catch(e){}
 }
 function doneCount(){
   var m=doneMap(), n=0, k;
   for(k in m) if(m[k]) n++;
   return n;
 }
 try{ var gsav=JSON.parse(localStorage.getItem(GKEY)||'{}'), gk;
      for(gk in gsav){ if(!window.__ansGender[gk]) window.__ansGender[gk]=gsav[gk]; }
 }catch(e){}
 function injector(){
   try{ return angular.element(document.body).injector(); }catch(e){ return null; }
 }
 async function waitLoaded(){
   /* THE TAB RENDERS, THEN FETCHES. Since the Beta rewrite
      (roster.separateEditPages) an employee tab draws its heading and
      only then goes for the data -- "Loading Employment Record data...".
      A probe on 2026-11-11 read the employment tab mid-flight and found
      ZERO fields on it, which is why every label came back missed and
      nothing was filled. A fixed sleep was always a guess; this waits for
      the page to stop saying it is loading. */
   for(var i=0;i<60;i++){
     var t=(document.body&&document.body.innerText)||'';
     if(!/loading .*data/i.test(t)) { await sleep(400); return true; }
     await sleep(500);
   }
   return false;
 }
 async function goSpa(path){
   if((location.pathname||'').indexOf(path)>=0) return true;
   /* THE ROUTER, WHEN THERE IS ONE. Apex used to be an AngularJS app and
      this moved through $location so a run never lost its page. A probe on
      2026-11-11 found angular absent on EVERY page -- the landing page, the
      roster and an employee record -- so this returned false everywhere and
      runPerson stopped at its first tab. Kept, because it costs nothing and
      a rollback would bring it straight back. */
   var inj=injector();
   if(inj){
     try{
       var $l=inj.get('$location'), $r=inj.get('$rootScope');
       $r.$apply(function(){ $l.path(path); });
       await sleep(900);
       if((location.pathname||'').indexOf(path)>=0) return true;
     }catch(e){}
   }
   /* THE REAL LINK. Every tab on a record is an ordinary anchor --
      Employment Record, User Profile & Account, Tax & Bank Information --
      and so is Roster. Clicking one is what a person does, and since the
      rewrite it is the only thing that works. It is a full page load, so
      whoever called this has to put the script back afterwards. */
   var want=null, as=document.querySelectorAll("a[href]"), i2;
   for(i2=0;i2<as.length;i2++){
     var h=as[i2].getAttribute("href")||"";
     if(h.indexOf(path)>=0){ want=as[i2]; break; }
   }
   if(!want) return false;
   want.click();
   for(var w=0;w<40;w++){
     await sleep(250);
     if((location.pathname||'').indexOf(path)>=0) return true;
   }
   return false;
 }
 function saveButton(){
   /* THE SAME VOCABULARY THE DRIVER'S OWN find_save USES, because that one
      has pressed Save on all three edit tabs for weeks while this one could
      only ever match a <button> or <a> reading exactly "save". The CREATE
      form's control is not that, so a filled new-employee form came back
      "Apex refused it -- no Save button on this page" and the whole run
      stopped there, parked on /employees/new (2026-12-12).
      Ordered, not substring: an exact match first, then a label that STARTS
      with one of the words ("Save and New"), so nothing is pressed because
      the word happened to appear inside it. */
   /* THE SAME ELEMENTS AND THE SAME VISIBILITY TEST clickableLabels USES.
      The widened version of this still missed it and the page's own label
      list gave it away: "It offers: ... employees, save, ..." -- so a
      control reading exactly "save" was RIGHT THERE while this returned
      null (2026-12-12). The two were looking at different things: the label
      list scans a,button,li,div[role=tab] and judges visibility by
      offsetParent, this scanned button,input[type=submit],a.btn,a and
      judged it by getBoundingClientRect. Whatever Apex renders its create
      save as, the label list could see it and this could not. */
   var sel='a,button,li,div[role="button"],input[type=submit],' +
           'input[type=button],[ng-click]';
   var words=['save','submit','update','create'];
   var b=document.querySelectorAll(sel), i, j, el, t, exact=[], starts=[];
   for(i=0;i<b.length;i++){
     el=b[i];
     if(el.offsetParent===null||el.disabled) continue;
     if(el.closest&&el.closest('#anspanel')) continue;   /* our own panel */
     t=norm((el.innerText||el.textContent||el.value||'')+' '+
            (el.getAttribute('aria-label')||''));
     if(!t||t.length>24) continue;
     for(j=0;j<words.length;j++){
       if(t===words[j]){ exact.push(el); break; }
       if(t.indexOf(words[j]+' ')===0){ starts.push(el); break; }
     }
   }
   var hit=exact[0]||starts[0];
   if(!hit) return null;
   /* A WRAPPER IS NOT THE CONTROL. Kendo and Bootstrap both render a
      toolbar button as <li><a>Save</a></li>, and clicking the <li> does
      nothing in either. Go to the innermost thing that carries the same
      text. */
   var inner=hit.querySelectorAll('a,button,input[type=submit]');
   for(i=0;i<inner.length;i++){
     if(inner[i].offsetParent===null) continue;
     t=norm(inner[i].innerText||inner[i].textContent||inner[i].value||'');
     for(j=0;j<words.length;j++){
       if(t===words[j]||t.indexOf(words[j]+' ')===0) return inner[i];
     }
   }
   return hit;
 }
 function shownValue(el){
   var w=kw(el);
   if(w&&w.text){ try{ return norm(String(w.text())); }catch(e){} }
   if(w&&w.value){ try{ return norm(String(w.value())); }catch(e){} }
   /* The <label> points at the HIDDEN input, which holds an id -- so reading
      .value off it compares "Sales Rep" against "31" and calls a correct page
      wrong. What a person reads is in the widget beside it. */
   var sp=widgetSpan(el);
   if(sp){
     var inner=sp.querySelector('select'), w2=kw(inner||sp);
     if(w2&&w2.text){ try{ return norm(String(w2.text())); }catch(e){} }
     if(inner&&inner.selectedIndex>=0&&inner.options[inner.selectedIndex])
       return norm(inner.options[inner.selectedIndex].text);
     var vi=visibleInput(sp,el);
     if(vi&&String(vi.value||'').trim()) return norm(vi.value);
     var t=norm(sp.innerText||sp.textContent);
     if(t) return t;
   }
   if(el.tagName==='SELECT'&&el.selectedIndex>=0)
     return norm(el.options[el.selectedIndex].text);
   return norm(el.value!==undefined&&el.value!==null?el.value:el.textContent);
 }
 function alreadyRight(p,which){
   /* Hands back the captions that do NOT already hold what we wanted. */
   var set=(p.pages||{})[which]||{}, k, off=[];
   for(k in set){
     var el=fieldFor(k);
     if(!el){ off.push(k); continue; }
     var want=norm(String(set[k])), got=shownValue(el);
     if(!want) continue;
     if(got.indexOf(want)<0&&want.indexOf(got)<0) off.push(k);
   }
   return off;
 }
 async function saveHere(){
   /* Apex reports a failed save with window.alert, which would stop a run
      dead behind a modal. Catch the text instead and hand it back. */
   var said=null, orig=window.alert;
   if(window.__ansNet) window.__ansNet.last=null;
   window.alert=function(m){ said=String(m||''); };
   try{
     var b=saveButton();
     /* THE NEAR MISSES COME FIRST. Put them after the label list and they
        fall off the end of it: the caller's log caps a line, and the list
        of what the page offers is long enough on its own to eat the cap --
        which is exactly what happened to the first copy of this message
        (2026-12-13), so the one thing worth reading never arrived. */
     /* A DISABLED SAVE IS A WAIT, NOT AN ABSENCE. The near-miss report
        settled this on 2026-12-13: the create form's Save is right there,
        79x38 and laid out, and DISABLED -- so saveButton skips it, which
        is right, because clicking a disabled button does nothing. Apex
        disables it while its own checks run (that form carries "new user
        name has not been used", an async uniqueness check) and re-enables
        it when they pass. Every run so far typed the whole record and hit
        Save in the same breath, which is too soon. */
     var slept=0;
     while(slept<15000&&!b){ await sleep(500); slept+=500; b=saveButton(); }
     if(!b){
       /* Still refusing: name the fields the FORM marks wrong, not the
          page's furniture. */
       return 'Save stayed disabled for 15s. Apex will not accept: '+
              (invalidFields(true).join(' | ')||'nothing it will name')+
              '. THE WHOLE FORM: '+(formDump().join(' | ')||'nothing')+
              '. Near misses: '+(saveNearMisses().join(' \u00b7 ')||'none'); }
     if(slept) said=null;
     b.click();
     var waited=0;
     while(waited<9000){ await sleep(300); waited+=300;
       if(said) break;
       var L=window.__ansNet&&window.__ansNet.last;
       if(L&&L.status>=400){ said='Apex refused it ('+L.status+')'; break; }
     }
   } finally { window.alert=orig; }
   return said;
 }
 async function doPage(p,which){
   var set=(p.pages||{})[which]||{}, done=[], miss=[], k;
   for(k in set){ var el=fieldFor(k);
     if(el&&await setVal(el,set[k])) done.push(k); else miss.push(k); }
   if(which==='profile'){
     var g=window.__ansGender[norm(p.name)];
     if(g){ var gb=genderBox(p); if(gb&&await setVal(gb,g)) done.push('Gender');
            else miss.push('Gender'); }
   }
   if(which==='tax'){
     var sec=window.__ansSSN[norm(p.name)];
     if(sec){ var bx=ssnBoxes();
       if(bx&&await setVal(bx[0],sec)&&await setVal(bx[1],sec)) done.push('Social');
       else miss.push('Social'); }
   }
   /* THE CREATE FORM EMAILS THE PERSON UNLESS YOU STOP IT. Apex renders
      "$ctrl.sendUserPassword" ALREADY TICKED on a fresh Add Employee form, so
      saving sends them their password -- this filled and saved that form for
      months without ever touching the box (found 2026-11-11; eco_run's
      FILL_JS has always set it deliberately and lists it in NEVER).
      Set, never left as found: a default that changes is a send nobody chose. */
   if(which==='new'){
     var pw=document.querySelector('[ng-model="$ctrl.sendUserPassword"]');
     if(pw){ if(pw.checked){ pw.click(); } done.push('password email OFF'); }
   }
   /* Security Roles is on the EMPLOYMENT record, and this was only ever
      attempting it on the tax tab -- so the whole-week run never ticked a role
      at all, and page 1 could not save. It read as fixed because the first
      record tried was one TeleMapper had already ticked (Megan, 2026-09-10:
      "didn't pick role again"). Ask the PAGE whether it wants one. */
   if(wantsRole()){
     if(role()) done.push('Sales Rep role');
     else miss.push('Sales Rep role \u2014 '+roleShape());
   }
   return {done:done,miss:miss};
 }
 function rowFor(person){
   var rows=document.querySelectorAll('tr'), i, c, nm;
   var want=norm(person.name), parts=want.split(' ');
   for(i=0;i<rows.length;i++){ c=rows[i].querySelectorAll('td');
     if(c.length<2) continue;
     nm=(norm(c[0].textContent)+' '+norm(c[1].textContent)).trim();
     if(nm===want) return rows[i]; }
   for(i=0;i<rows.length;i++){ c=rows[i].querySelectorAll('td');
     if(c.length<2) continue;
     nm=(norm(c[0].textContent)+' '+norm(c[1].textContent)).trim();
     if(nm.indexOf(parts[0])>=0&&nm.indexOf(parts[parts.length-1])>=0) return rows[i]; }
   return null;
 }
 function editControl(row){
   var els=row.querySelectorAll('a,button'), i;
   for(i=0;i<els.length;i++){ if(norm(els[i].textContent)==='edit') return els[i]; }
   return null;
 }
 async function openPerson(p){
   /* Do not read ids out of the page. The harvest looked for
      <a href="/employees/123/...">Edit</a> and the roster has NO such link --
      not one in the whole page -- so every person came back "not found" while
      sitting right there on screen. Filter to them, click their Edit, and read
      where the app lands. Nothing about the row's markup has to be guessed. */
   /* Already looking at the roster? Then do not route anywhere -- the filter
      row being on screen is the only thing that matters, and a needless route
      change is one more thing to go wrong. */
   var f=filterBoxes();
   if(!f){
     if(!(await goSpa('/roster'))) return null;
     /* Wait for the list to actually draw. A fixed second was a guess. */
     for(var w8=0;w8<40&&!f;w8++){ await sleep(250); f=filterBoxes(); }
   }
   var row=f? (await lookupRow(f,p)) : rowFor(p);
   if(!row) return null;
   var ed=editControl(row); if(!ed) return null;
   ed.click();
   var waited=0;
   while(waited<8000){
     await sleep(300); waited+=300;
     var m=(location.pathname||'').match(/\/employees\/(\d+)/);
     if(m){
       var map=knownIds(); map[norm(p.name)]=m[1];
       try{ localStorage.setItem(IDKEY,JSON.stringify(map)); }catch(e){}
       return m[1];
     }
   }
   return null;
 }
 /* exposed so the way in can be tested, and so a stuck run can be poked at
    from the console without re-reading this whole script */
 window.__ansOpen=openPerson;
 window.__ansAlreadyRight=alreadyRight;
 window.__ansDoPage=doPage;
 window.__ansRoleSection=roleSection;
 window.__ansStatus=statusOnPage;
 window.__ansRundown=rundown;
 window.__ansSetReport=function(r){ REPORT=r; };
 function statusOnPage(){
   /* The Status caption sits above its value with no control of its own, so
      read the text that follows the word. */
   var els=document.querySelectorAll('*'), i, t;
   for(i=0;i<els.length;i++){
     /* "Status *" sits in a div with the asterisk in its own span, so the
        caption is not a childless element. Read the element's own text. */
     t=norm(ownText(els[i]));
     if(t!=='status'&&!(els[i].children.length===0&&norm(els[i].textContent)==='status'))
       continue;
     var n=els[i].nextElementSibling, hop=0;
     while(n&&hop<3){
       var v=norm(n.textContent);
       if(v==='active'||v==='pending'||v==='terminated') return v;
       n=n.nextElementSibling; hop++;
     }
     var par=els[i].parentElement;
     if(par){
       var pv=norm(par.textContent).replace('status','').trim();
       if(pv.indexOf('active')===0) return 'active';
       if(pv.indexOf('pending')===0) return 'pending';
     }
   }
   return '';
 }
 var FLAGGED=[], REPORT=[];
 function rundown(){
   /* What actually happened, once, at the end -- the running log scrolls and
      only the last few lines survive, so there was no way to see the shape of
      a nineteen-person pass (Megan, 2026-09-10: "this should give me a full
      run down of what was done on completion"). */
   var done=[], pend=[], failed=[], missBy={}, i, k, r;
   for(i=0;i<REPORT.length;i++){
     r=REPORT[i];
     if(!r.ok) failed.push(r.name+(r.why?' \u2014 '+r.why:''));
     else if(r.status==='active') done.push(r.name);
     else pend.push(r.name);
     for(k=0;k<r.miss.length;k++){
       (missBy[r.miss[k]]=missBy[r.miss[k]]||[]).push(r.name);
     }
   }
   var out=['<b style="font-size:14px">'+REPORT.length+' of '+D.length+
            ' run \u00b7 %(week)s</b>'];
   /* NAMED, not counted. Whoever ran it has the OBCL open beside Apex and
      ticks "Added to APEX" as they go, so the list of who to tick is the
      useful thing (Megan, 2026-09-17). */
   if(done.length) out.push('<b style="color:#0F766E">'+done.length+
     ' now Active, off Pending \u2014 tick these on the OBCL:</b><br>'+
     done.join('<br>'));
   if(pend.length) out.push('<b style="color:#b00">NOT in yet ('+pend.length+
     '):</b> '+pend.join(', ')+' \u2014 Apex does not show them as Active. '+
     'Do not tick these on the OBCL.');
   if(failed.length) out.push('<b style="color:#b00">Did not finish ('+
     failed.length+'):</b><br>'+failed.join('<br>'));
   var names=[], every=[];
   for(k in missBy) names.push(k);
   names.sort();
   var some=[];
   for(i=0;i<names.length;i++){
     if(missBy[names[i]].length===REPORT.length) every.push(names[i]);
     else some.push(names[i]+' ('+missBy[names[i]].join(', ')+')');
   }
   if(every.length) out.push('<b>Never filled, for everybody:</b> '+
     every.join(', ')+' \u2014 these are the ones Apex will not let anyone '+
     'change from that screen');
   if(some.length) out.push('<b>Not filled for some:</b><br>'+some.join('<br>'));
   if(FLAGGED.length) out.push('<b style="color:#b00">Check in TeleMapper:'+
     '</b><br>'+FLAGGED.join('<br>'));
   out.push('<a href="#" id="anscopy" style="font-size:11px">copy this</a>');
   return out.join('<div style="height:6px"></div>');
 }
 async function runPerson(p,say){
   var id=idFor(p);
   if(!id){ say(p.name+': finding them…'); id=await openPerson(p); }
   if(!id){ say(p.name+': not on the Pending list — skipped');
     REPORT.push({name:p.name,ok:false,why:'not on the Pending list',miss:[]});
     return false; }
   var seen=[];
   var tabs=[['employment','/employees/'+id+'/edit/employment-record'],
             ['profile','/employees/'+id+'/edit/user-profile'],
             ['tax','/employees/'+id+'/edit/bank-info']];
   for(var t=0;t<tabs.length;t++){
     if(!(await goSpa(tabs[t][1]))){
       say(p.name+': could not move to '+tabs[t][0]+' without a reload — stopped');
       REPORT.push({name:p.name,ok:false,
         why:'could not reach the '+tabs[t][0]+' tab',miss:seen});
       return false;
     }
     await waitLoaded();
     var r=await doPage(p,tabs[t][0]);
     var err=await saveHere();
     if(err==='no Save button on this page'){
       /* Apex maintains the employment record through TeleMapper for these
          people and offers no Save at all. Stopping the whole week on that is
          wrong when the page already holds what we wanted -- but moving on
          without looking would be worse, so look (Megan, 2026-09-10). */
       var off=alreadyRight(p,tabs[t][0]);
       if(!off.length){
         say(p.name+' · '+tabs[t][0]+': already correct, and Apex offers no '+
             'Save here — moved on');
       } else {
         /* No Save means this page is not ours to change: TeleMapper owns it.
            Halting the whole week over something nobody can fix from here
            helps no one, so say it loudly, carry on, and list it again at the
            end (Megan, 2026-09-10). */
         say('<span style="color:#b00">'+p.name+' · '+tabs[t][0]+
             ': no Save here and these look wrong: '+off.join(', ')+
             ' — check in TeleMapper</span>');
         FLAGGED.push(p.name+' · '+tabs[t][0]+': '+off.join(', '));
       }
       continue;
     }
     if(err){
       /* A save that names a field is worth reporting the SHAPE of that
          field for -- otherwise the next round is another guess. */
       var shape='';
       try{
         var L=window.__ansNet&&window.__ansNet.last;
         var body=L&&L.body?String(L.body):'';
         var m2=body.match(/([A-Za-z]+)ID/);
         if(m2){
           var human=m2[1].replace(/([a-z])([A-Z])/g,'$1 $2');
           shape=fieldShape(human);
         }
       }catch(e2){}
       say(p.name+' · '+tabs[t][0]+': '+err+
                  (r.miss.length?' — missed '+r.miss.join(', '):'')+
                  (shape?'<div style="font-size:11px;margin-top:4px;'+
                         'background:#f6f6f6;padding:4px">'+shape+'</div>':''));
       REPORT.push({name:p.name,ok:false,why:tabs[t][0]+': '+err,
                    miss:seen.concat(r.miss)});
       return false; }
     seen=seen.concat(r.miss);
     say(p.name+' · '+tabs[t][0]+': saved'+
         (r.miss.length?' — missed '+r.miss.join(', '):''));
   }
   /* Did they actually come off the Pending list? Apex flips Status to Active
      once the registration is complete, and that field is on page 1 -- so go
      back and read it rather than leaving anybody to guess (Megan,
      2026-09-10: "I can't tell if they are moving off of the pending list").
      It is an in-page route, so it costs no reload. */
   var status='';
   if(await goSpa(tabs[0][1])){
     await sleep(700);
     status=statusOnPage();
   }
   if(status==='active') say('<b>'+p.name+': done \u2014 now Active, off Pending</b>');
   else if(status==='pending')
     say('<span style="color:#b00">'+p.name+
         ': all three saved but Apex still says Pending \u2014 something on the '+
         'record is still incomplete</span>');
   else say('<span style="color:#b00">'+p.name+': could not read a Status '+
            'back, so this is NOT counted as done \u2014 check them on the '+
            'Pending tab</span>');
   REPORT.push({name:p.name,ok:true,status:status,miss:seen});
   /* ONLY ACTIVE IS DONE. The save step hears nothing back from a page that
      ignored it and calls that saved, so a whole week read "done" while every
      one of them sat on Pending with no Social (Alisson, 2026-12-31). The
      Status Apex shows is the one thing here that is not our own opinion. */
   return status==='active';
 }
 /* THE WHOLE OF ONE PERSON, as an entry point. runPerson walks the three
    tabs, saves each, and reads the Status back -- the orchestration that
    has been doing Raf's weeks since September. It was the only part of
    this file NOT on window, so a driven page could reach doPage and
    openPerson but had to re-assemble the loop around them in Python.
    Re-assembling it is exactly how two fillers came to disagree about the
    same form (2026-11-11). One copy, called from either side. */
 window.__ansRunPerson=runPerson;

 var old=document.getElementById('anspanel'); if(old) old.remove();
 var p=D[Math.min(I,D.length-1)];
 var box=document.createElement('div'); box.id='anspanel';
 box.style.cssText='position:fixed;top:14px;right:14px;z-index:2147483647;background:#fff;border:2px solid #0F766E;border-radius:10px;padding:14px 16px;font:14px -apple-system,Helvetica,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.25);max-width:330px';
 var found=learnIds();
 /* Only ask for a Social we do not already have. This box predates the setup
    table and asked regardless, so the panel sat there saying "17 Socials held
    in this tab" above an empty Social box for one of the seventeen
    (Megan, 2026-09-17). */
 var ssn=(ssnBoxes()&&!window.__ansSSN[norm(p.name)])?ssnBoxes():null;
 var gnd=needGender(p), nav=idFor(p);
 /* On somebody's record, name them. On the roster -- which is where the
    whole-week run is started from -- naming one person reads as though the
    button is about to do only them (Megan, 2026-09-10). */
 /* Hide the per-person controls only where we can POSITIVELY see a roster --
    the filter row, or the roster url. Keying off "can I name this page" hid
    them on every screen the button does not recognise, which took away the
    "Just this page" escape hatch exactly where somebody would need it. */
 var RUNNING=false;
 box.innerHTML='<div id="anshd" style="font-weight:700;font-size:16px"></div>'+
   '<div id="ansub" style="color:#555;margin:2px 0 4px"></div>'+
   '<div id="ansage" style="font-size:12px;font-weight:600"></div>'+
   '<div id="anssrc" style="font-size:12px;font-weight:600;color:#a56a00"></div>'+
   '<div id="anshold" style="font-size:11px;font-weight:600;color:#0F766E"></div>'+
   (NOTICE? '<div style="font-size:12px;font-weight:700;color:#b00;margin:6px 0;'+
            'background:#fff4f4;border-left:3px solid #b00;padding:6px 8px">'+
            NOTICE+'</div>':'')+
   (gnd?'<div style="margin-bottom:8px"><div style="font-size:12px;color:#555">Gender <span style="color:#b00">(required, not on the board)</span></div>'+
        '<select id="ansgender" style="width:100%%;padding:6px;font-size:15px">'+
        '<option value="">Pick one</option><option>Female</option><option>Male</option></select></div>':'')+
   (ssn?'<div style="margin-bottom:8px"><div style="font-size:12px;color:#555">Social Security number</div>'+
        '<input id="ansssn" type="password" style="width:100%%;padding:6px;font-size:15px">'+
        '<div style="margin-top:6px"><a href="'+blueink(p)+'" target="_blank" rel="noopener" id="ansbi" style="font-size:12px;color:#0F766E">Open their Blue Ink packet →</a>'+
        '<span style="font-size:11px;color:#888"> (I-9 → Quick View)</span></div></div>':'')+
   (nav?'<div id="ansnav" style="margin-bottom:8px;font-size:12px;display:none">'+
        '<a href="#" id="ansg1">1 Employment</a> · <a href="#" id="ansg2">2 Profile</a>'+
        ' · <a href="#" id="ansg3">3 Tax</a></div>':
        '<div id="anshnt" style="margin-bottom:8px;font-size:11px;color:#b00">Click this once on the '+
        '<b>Pending</b> list and it will learn where everyone is, then jump you straight to them.</div>')+
   '<button id="ansrun" style="background:#0F766E;color:#fff;border:0;border-radius:6px;padding:9px 14px;font-size:14px;font-weight:700;cursor:pointer;width:100%%;margin-bottom:6px">Run the whole week</button>'+
   /* Both of these are about ONE person, so they only belong on that person's
      record. On the roster they read as clutter you have to think about
      (Megan, 2026-09-10). */
   '<span id="anspr">'+
   '<button id="ansfill" style="background:#eee;border:0;border-radius:6px;padding:8px 12px;font-size:13px;cursor:pointer">Just this page</button> '+
   '<button id="ansnext" style="background:#eee;border:0;border-radius:6px;padding:8px 12px;cursor:pointer">Saved \u2192 next</button></span>'+
   '<div id="ansout" style="margin-top:9px;font-size:12px;color:#333"></div>'+
   /* One button, and everything else out of the way. Seven controls on a
      panel is not something somebody uses once a week without stopping to
      think (Megan, 2026-09-13). */
   '<div id="ansmore" style="display:none">'+
   '<button id="ansnew" style="background:#fff;border:1px solid #0F766E;'+
   'color:#0F766E;border-radius:6px;padding:8px 12px;font-size:13px;'+
   'cursor:pointer;width:100%%;margin-top:6px">Load a different setup</button>'+
   '<div style="margin-top:8px"><a href="#" id="anserr" style="font-size:11px;color:#b00">what did Apex say?</a> · <a href="#" id="ansreset" style="font-size:11px;color:#888">start the week again</a></div>'+
   '</div>'+
   '<div style="margin-top:8px"><a href="#" id="ansmoretoggle" '+
   'style="font-size:11px;color:#888">something wrong?</a></div>';
 document.body.appendChild(box);
 function refreshChrome(){
   /* The panel is built once and the app never reloads, so anything decided at
      build time goes stale the moment the run moves. It sat on the roster with
      one person's name at the top saying "2 of 23" while the line below it was
      looking up number 4 (Megan, 2026-09-10). Name a person only while that
      person's record is the thing on screen. */
   var path=(location.pathname||'');
   var here=(/\/roster(\/|$)/.test(path)||!!filterBoxes());
   /* The filter row vanishes for a moment every time Angular repaints the
      table, and re-deciding on that flickers the caption while a lookup runs.
      Same page, same answer. */
   if(window.__ansWas&&window.__ansWas.path===path) here=window.__ansWas.here||here;
   window.__ansWas={path:path,here:here};
   var list=(here||RUNNING||(window.__ansNow&&window.__ansNow.running));
   var h=document.getElementById('anshd'); if(!h) return;
   /* On window, not in this closure. Clicking the button again while a run is
      going makes a SECOND script, and its panel was naming whoever the count
      happened to point at -- "David Silva" over a page reading Franyerd Marti
      (Megan, 2026-09-10). Whoever is actually being filled says so here, and
      every instance reads the same note. */
   var now=window.__ansNow;
   /* A banner across the top while it is typing. The run fills the same boxes
      a person would, so a keystroke landing in the middle of it goes into
      whatever field it is on (Megan, 2026-09-17). Pointer events off, so it
      never swallows a click meant for the page underneath. */
   var busy=!!(RUNNING||(now&&now.running));
   var bar=document.getElementById('ansblock');
   if(busy&&!bar){
     bar=document.createElement('div'); bar.id='ansblock';
     bar.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483646;'+
       'background:#b00020;color:#fff;font:700 20px/1.3 -apple-system,'+
       'Helvetica,sans-serif;text-align:center;padding:14px 16px;'+
       'letter-spacing:.02em;pointer-events:none;'+
       'box-shadow:0 2px 12px rgba(0,0,0,.35)';
     document.body.appendChild(bar);
   }
   if(bar){
     if(!busy){ bar.remove(); }
     else {
       var who=(now&&now.name)? now.name : '';
       var txt='DO NOT TYPE IN THIS SCREEN \u2014 LUCY IS WORKING'+
               (who? '  \u00b7  '+who+' ('+now.at+' of '+D.length+')':'');
       if(bar.textContent!==txt) bar.textContent=txt;
     }
   }
   /* `p` was captured when the panel was built, so after the run moved on the
      header still said the FIRST person over a page showing the fourth
      (Megan, 2026-09-17). Whoever the count points at NOW. */
   var atNow=D[Math.min(I,D.length-1)];
   var head=(RUNNING||(now&&now.running))? 'Running the week \u00b7 %(week)s'
     : (here? 'Ready to run \u00b7 %(week)s'
            : ((now&&now.name)||(atNow&&atNow.name)||p.name));
   if(h.textContent!==head) h.textContent=head;
   /* Which setup is loaded, in the one place it will be looked at. The
      bookmark runs whatever was last pasted, so "is this this week's list?"
      has to be answerable without clicking anything (Megan, 2026-09-10). */
   var sub=((now&&now.running)
     ? now.name+' \u00b7 '+now.at+' of '+D.length
     : (list
        ? D.length+' new starts'+(doneCount()? ' \u00b7 '+doneCount()+' done already':'')
        : (I+1)+' of '+D.length+' \u00b7 %(week)s'))+
     ' \u00b7 board read '+BUILD;
   var sb=document.getElementById('ansub');
   if(sb.textContent!==sub) sb.textContent=sub;
   /* This list is a SNAPSHOT of the New Starts box, taken when the setup was
      generated. The button cannot re-read a Google Sheet from inside Apex, so
      the only honest thing it can do is say how old the snapshot is and when
      that is old enough to matter (Megan, 2026-09-10). */
   var src=document.getElementById('anssrc');
   if(src){
     /* One blunt line. Five lines of amber at the moment somebody is trying
        to get on with a run is a paragraph to read past, and it was
        (Megan, 2026-09-17). */
     var m=(window.__ansSetupFrom==='saved')
       ? 'OLD LIST \u2014 saved here, read '+BUILD+'. Press Get this week\u0027s '+
         'setup on the Hub, then click this again.'
       : '';
     if(src.textContent!==m){ src.textContent=m; src.style.margin=m?'6px 0':''; }
   }
   /* How many Socials are held, and the one thing that throws them away.
      They live in this tab and are never written down, so a reload loses
      them -- she typed seventeen twice (Megan, 2026-09-17). Loading a new
      setup does NOT: same page, same memory. */
   var held=document.getElementById('anshold');
   if(held){
     var hn=0, hk;
     for(hk in (window.__ansSSN||{})) if(window.__ansSSN[hk]) hn++;
     var hm=hn? hn+' Social'+(hn===1?'':'s')+' held in this tab \u2014 do not '+
                'reload the page. Loading a new setup is fine.' : '';
     if(held.textContent!==hm){ held.textContent=hm;
       held.style.margin=hm?'6px 0':''; }
   }
   var age=document.getElementById('ansage');
   if(age){
     var hrs=(Date.now()-BUILT_AT)/3600000, msg='', col='';
     if(hrs>=12){ msg='This list was read off the board '+Math.round(hrs)+
       ' hours ago. Rebuild it on the Hub before running \u2014 anyone added or '+
       'marked T since is not in it.'; col='#b00'; }
     else if(hrs>=3){ msg='Read off the board '+Math.round(hrs)+
       ' hours ago. Rebuild it if the board has moved since.'; col='#a56a00'; }
     if(age.textContent!==msg){ age.textContent=msg; age.style.color=col;
       age.style.margin=msg?'6px 0':''; }
   }
   var want=list?'none':'';
   var per=document.getElementById('anspr');
   if(per&&per.style.display!==want) per.style.display=want;
   var hint=document.getElementById('anshnt');
   if(hint&&hint.style.display!==want) hint.style.display=want;
 }
 refreshChrome();
 /* Every load of a setup started ANOTHER ticker, and the old one kept
    writing to the new panel -- so the caption alternated between what the
    previous script thought and what this one does, twice a second
    (Megan, 2026-09-10: "it's like blinking now with when it was built").
    One ticker, and the previous one goes. */
 /* clearInterval only reaches tickers this code started. A script loaded
    before that existed keeps its own going until the page reloads -- which is
    why the captions kept alternating even after the fix. So the panel's parts
    are named afresh: the old ticker looks for the names it knew, finds
    nothing, and gives up on its own. */
 if(window.__ansTick) clearInterval(window.__ansTick);
 window.__ansTick=setInterval(refreshChrome,700);
 if(nav){
   document.getElementById('ansg1').onclick=function(e){e.preventDefault();go(nav,'employment-record');};
   document.getElementById('ansg2').onclick=function(e){e.preventDefault();go(nav,'user-profile');};
   document.getElementById('ansg3').onclick=function(e){e.preventDefault();go(nav,'bank-info');};
 }
 /* The Pending list is PAGINATED. One click only sees the rows on screen, so
    with the week spread over five pages the run would stop at the first person
    it has no id for. Say how many are still missing, plainly. */
 var lack=0, li;
 for(li=0;li<D.length;li++){ if(!idFor(D[li])) lack++; }
 if(found||lack){
   var tell=function(m){ document.getElementById('ansout').innerHTML=m; };
   if(!lack){
     tell('<b>All '+D.length+' found.</b> Ready to run the week.');
   } else if(filterBoxes()){
     /* On the list, with people still to place: just look. Printing a link
        and waiting to be clicked is asking somebody to notice a job and then
        ask for it (Megan, 2026-09-13: "shouldn't it just start searching").
        It only looks up the ones it has no id for, so this is seconds once
        the week is mostly placed, not the 23-surname grind that made it a
        link in the first place. */
     tell((found?'Learned '+found+' more. ':'')+'Looking up '+lack+' of '+
          D.length+'\u2026');
     findEveryone(tell);
   } else {
     /* Not on the list, so there is nothing to look them up ON. Say where to
        go rather than offering a button that cannot work from here. */
     tell('<b style="color:#b00">'+lack+' of '+D.length+' not placed yet.</b><br>'+
          'Open <b>Roster \u2192 Employees</b> and click the <b>Pending</b> tab, '+
          'then click this button again \u2014 it will look them up there. '+
          '<a href="#" id="ansfind">look anyway</a>');
     var fb=document.getElementById('ansfind');
     if(fb) fb.onclick=function(e){ e.preventDefault(); findEveryone(tell); };
   }
 }
 document.getElementById('ansrun').onclick=async function(){
   /* One form for the whole week, then one pass. The alternative -- filling
      every field and leaving a person to click Save 69 times -- was not
      saving anybody meaningful time. */
   var needG=[], i;
   for(i=0;i<D.length;i++){
     var pp=D[i], has=(pp.pages&&pp.pages.profile&&pp.pages.profile.Gender);
     needG.push({n:pp.name,g:!has});
   }
   var w=document.createElement('div'); w.id='anssetup';
   w.style.cssText='position:fixed;inset:0;z-index:2147483647;background:rgba(0,0,0,.45);overflow:auto;padding:30px';
   var rows='', pickOpts='';
   for(i=0;i<D.length;i++)
     pickOpts+='<option value="'+i+'"'+(i===Math.min(I,D.length-1)?' selected':'')+
       '>'+D[i].name+'</option>';
   /* Everything already answered comes BACK into the form. Nineteen Socials
      and nineteen genders were typed in, the run stopped on the first person,
      and restarting showed a blank table -- so it read as though the lot had
      been thrown away and had to be done again (Megan, 2026-09-10). */
   function opt(v,cur){ return '<option'+(v===cur?' selected':'')+'>'+v+'</option>'; }
   for(i=0;i<D.length;i++){
     var gh=window.__ansGender[norm(D[i].name)]||'';
     var sh=window.__ansSSN[norm(D[i].name)]||window.__ansDraft[norm(D[i].name)]||'';
     rows+='<tr><td style="padding:4px 8px">'+(i+1)+'</td>'+
       /* Untick anybody who should not go in. On by default: the board has
          already decided who is here (Megan, 2026-09-17). */
       '<td style="padding:4px 8px"><input type="checkbox" data-add="'+i+'" '+
       (SKIP[norm(D[i].name)]?'':'checked')+'></td>'+
       '<td style="padding:4px 8px">'+D[i].name+'</td>'+
       '<td style="padding:4px 8px">'+(needG[i].g?
         '<select data-g="'+i+'"><option value="">\u2014</option>'+
         opt('Female',gh)+opt('Male',gh)+'</select>'
         :'<span style="color:#888">on the board</span>')+'</td>'+
       '<td style="padding:4px 8px"><input data-s="'+i+'" type="password" size="12" '+
       'autocomplete="off" value="'+sh+'"> '+
       /* Opens their signed W-4 in the pane beside this table. Searching Blue
          Ink, opening the envelope and finding Quick View, 23 times over, is
          the slow part -- the document and the box belong on one screen
          (Megan, 2026-09-10). */
       '<a href="#" data-doc="'+i+'" style="font-size:11px;color:#0F766E">'+
       'packet</a></td></tr>';
   }
   w.innerHTML='<div style="background:#fff;max-width:1500px;margin:0 auto;border-radius:12px;padding:22px;font:14px -apple-system,Helvetica,sans-serif;display:flex;gap:18px">'+
     '<div style="flex:1;min-width:420px;max-height:82vh;overflow:auto">'+
     '<div style="font-size:20px;font-weight:700">Set up %(week)s</div>'+
     '<div style="color:#555;margin:4px 0 14px">Fill these once. Everything else '+
     'comes from Blue Ink and the board. Genders are remembered. Socials are '+
     'held in this tab only, for this run, and are never written down -- so '+
     'do not reload the page until the run is done.</div>'+
     '<table style="width:100%%;border-collapse:collapse;font-size:13px">'+
     '<tr><th></th><th style="text-align:left">Add?</th>'+
     '<th style="text-align:left">Name</th><th style="text-align:left">Gender</th>'+
     '<th style="text-align:left">Social</th></tr>'+rows+'</table>'+
     '<div id="anssnwarn" style="margin-top:10px;font-size:13px;color:#b00"></div>'+
     '<div style="margin-top:16px"><button id="ansgo" style="background:#0F766E;color:#fff;border:0;border-radius:8px;padding:11px 22px;font-weight:700;cursor:pointer">Start the run</button> '+
     '<button id="anstest" style="background:#fff;border:1px solid #0F766E;'+
     'color:#0F766E;border-radius:8px;padding:11px 18px;font-weight:700;'+
     'cursor:pointer">Try one person</button> '+
     '<select id="anspick" style="font:inherit;padding:10px 8px;'+
     'border-radius:8px;border:1px solid #ccc">'+pickOpts+'</select> '+
     '<button id="anscancel" style="background:#eee;border:0;border-radius:8px;padding:11px 18px;cursor:pointer">Cancel</button> '+
     '<button id="ansclear" style="background:#fff;border:1px solid #b00;'+
     'color:#b00;border-radius:8px;padding:11px 18px;cursor:pointer">Clear '+
     'all answers</button>'+
     '<div style="font-size:12px;color:#666;margin-top:8px">'+
     '<b>Try one person</b> does whoever is picked beside it and stops \u2014 so '+
     'a fault costs one row instead of nineteen. <b>Start the run</b> goes '+
     'straight through everybody, three tabs each, without stopping to ask. '+
     'Anyone left blank is still filled, just without a Social.</div></div>'+
     '</div>'+
     '<div style="flex:1.2;min-width:420px;display:flex;flex-direction:column">'+
     '<div id="ansdocname" style="font-size:13px;color:#555;margin-bottom:6px">'+
     'Click <b>packet</b> beside a name and their signed W-4 opens here.</div>'+
     '<iframe id="ansdoc" style="flex:1;min-height:70vh;border:1px solid #ddd;'+
     'border-radius:8px;background:#fafafa"></iframe></div>'+
     '</div>';
   document.body.appendChild(w);
   /* Warm Blue Ink up straight away, in the tab the packet links will reuse,
      so the first click is not also paying for the dashboard booting. */
   var docs=w.querySelectorAll('[data-doc]'), dq;
   for(dq=0;dq<docs.length;dq++) docs[dq].onclick=function(e){
     e.preventDefault();
     var k=+this.getAttribute('data-doc'), person=D[k];
     var frame=document.getElementById('ansdoc'), nm=document.getElementById('ansdocname');
     if(person.doc){ frame.src=person.doc;
       nm.innerHTML='<b>'+person.name+'</b> \u2014 signed W-4'; }
     else { frame.removeAttribute('src');
       nm.innerHTML='<b>'+person.name+'</b> \u2014 no signed packet. '+
         '<a href="'+blueink(person)+'" target="blueinkpacket">look in Blue Ink</a>'; }
     var box=w.querySelector('[data-s="'+k+'"]'); if(box) box.focus();
   };
   /* Hold each answer AS IT IS TYPED. Capturing only on "Start the run" meant
      Cancel -- or anything that redrew the panel -- threw away nineteen
      Socials and nineteen genders (Megan, 2026-09-10). */
   function ssnProblems(){
     /* Names only. The numbers are compared here and never leave here --
        nothing about a Social is shown, logged or stored (Megan, 2026-09-10:
        "there should also be some kind of alert here if any of the socials
        are the exact same since we can't see them"). */
     var byVal={}, k, i, out={dups:[], bad:[]};
     for(i=0;i<D.length;i++){
       var nm=norm(D[i].name), v=window.__ansSSN[nm];
       if(SKIP[nm]) continue;              /* not going in, so not asked for */
       var draft=(window.__ansDraft[nm]||'').replace(/-/g,'');
       if(!v){ if(draft) out.bad.push(D[i].name); continue; }
       (byVal[v]=byVal[v]||[]).push(D[i].name);
     }
     for(k in byVal){ if(byVal[k].length>1) out.dups.push(byVal[k]); }
     return out;
   }
   function showProblems(){
     var box=document.getElementById('anssnwarn'); if(!box) return;
     var pr=ssnProblems(), bits=[], i;
     for(i=0;i<pr.dups.length;i++)
       bits.push('<b>Same Social typed for '+pr.dups[i].join(' and ')+'.</b>');
     if(pr.bad.length)
       bits.push('Not nine digits yet: '+pr.bad.join(', ')+'.');
     box.innerHTML=bits.join('<br>');
   }
   var keepA=w.querySelectorAll('[data-add]'), ka;
   for(ka=0;ka<keepA.length;ka++) keepA[ka].onchange=function(){
     setSkip(norm(D[+this.getAttribute('data-add')].name), !this.checked);
     showProblems();
   };
   var keepG=w.querySelectorAll('[data-g]'), keepS=w.querySelectorAll('[data-s]'), kq;
   for(kq=0;kq<keepG.length;kq++) keepG[kq].onchange=function(){
     var nm=norm(D[+this.getAttribute('data-g')].name);
     if(this.value) window.__ansGender[nm]=this.value; else delete window.__ansGender[nm];
     try{ localStorage.setItem(GKEY,JSON.stringify(window.__ansGender)); }catch(e){}
   };
   for(kq=0;kq<keepS.length;kq++) keepS[kq].oninput=function(){
     var nm=norm(D[+this.getAttribute('data-s')].name);
     var v=(this.value||'').replace(/-/g,'');
     window.__ansDraft[nm]=this.value||'';
     if(/^\d{9}$/.test(v)) window.__ansSSN[nm]=v; else delete window.__ansSSN[nm];
     showProblems();
   };
   showProblems();
   document.getElementById('ansclear').onclick=function(){
     /* On purpose, and only on purpose. Everything else about this form now
        holds on to what was typed, so there has to be a way to say no. */
     if(!confirm('Clear every gender and Social typed in here?')) return;
     window.__ansSSN={}; window.__ansGender={}; window.__ansDraft={};
     try{ localStorage.removeItem(GKEY); }catch(e){}
     var cg=w.querySelectorAll('[data-g]'), cs=w.querySelectorAll('[data-s]'), cq;
     for(cq=0;cq<cg.length;cq++) cg[cq].value='';
     for(cq=0;cq<cs.length;cq++) cs[cq].value='';
   };
   document.getElementById('anscancel').onclick=function(){ w.remove(); };
   async function begin(onlyOne){
     var pr=ssnProblems(), pi;
     if(pr.dups.length){
       var who=[]; for(pi=0;pi<pr.dups.length;pi++) who.push(pr.dups[pi].join(' and '));
       alert('The same Social is typed for '+who.join('; ')+'.\n\nTwo people '+
             'cannot share one, so one of them is off. Fix it before starting.');
       return;
     }
     if(pr.bad.length){
       alert('Not a full nine digits: '+pr.bad.join(', ')+'.\n\nApex will '+
             'refuse the save, so finish or clear those first.');
       return;
     }
     /* Read the picker while the form is still HERE -- it was being read
        after the form had been removed, so it always fell back to the top
        of the list. */
     /* The whole week starts at the TOP, every time. It used to start at a
        saved position that moved past people who FAILED as well as people
        who were done -- so after one run where everybody read "not on the
        Pending list", the position sat at the end of the list and "Run the
        whole week" did nothing at all: one person would go in through "Try
        one", the full run would not (Megan, 2026-10-23). Finished people are
        skipped by isDone() below; everybody else gets their turn. */
     var from=0, stop=D.length;
     if(onlyOne){
       var pk=document.getElementById('anspick');
       from=pk? +pk.value : I;
       stop=from+1;
       /* Running a person with nothing answered just walks into Apex refusing
          the save. Say which piece is missing and let it be a choice
          (Megan, 2026-09-10: "it didn't stop even though I didn't enter in
          any info and it didn't let me select who"). */
       var who=D[from], nm2=norm(who.name), lack=[];
       if(isDone(who)&&!confirm(who.name+' is already in Apex.\n\nRun them '+
           'again anyway?')) return;
       if(!window.__ansGender[nm2]&&!((who.pages||{}).profile||{})['Gender'])
         lack.push('gender');
       if(!window.__ansSSN[nm2]) lack.push('Social');
       if(lack.length&&!confirm(who.name+' has no '+lack.join(' and ')+' entered.'+
           '\n\nApex will refuse to save '+(lack.length>1?'those pages':'that page')+
           '. Try anyway?')) return;
     }
     var gs=w.querySelectorAll('[data-g]'), ss=w.querySelectorAll('[data-s]'), j;
     for(j=0;j<gs.length;j++){ if(gs[j].value)
       window.__ansGender[norm(D[+gs[j].getAttribute('data-g')].name)]=gs[j].value; }
     try{ localStorage.setItem(GKEY,JSON.stringify(window.__ansGender)); }catch(e){}
     for(j=0;j<ss.length;j++){ var v=(ss[j].value||'').replace(/-/g,'');
       if(/^\d{9}$/.test(v)) window.__ansSSN[norm(D[+ss[j].getAttribute('data-s')].name)]=v;
       ss[j].value=''; }
     /* The drafts have served their purpose; the complete ones are held. */
     window.__ansDraft={};
     w.remove();
     var log=[], out=document.getElementById('ansout');
     function say(m){ log.push(m); out.innerHTML=log.slice(-9).join('<br>'); }
     /* NO pre-sweep. It filtered to all nineteen, then the run filtered to
        each of them again -- the same search twice over, in front of somebody
        watching (Megan, 2026-09-10). The sweep could never save the second
        one either: it only remembers an id when the row carries an
        /employees/ link, and Apex's roster has none, so every person was
        looked up from scratch when their turn came anyway. Whoever is missing
        is named at the end, from the run itself. The "Find them all for me"
        link is still there to check the list before starting, on purpose. */
     RUNNING=true; FLAGGED=[]; REPORT=[]; refreshChrome();
     for(j=from;j<stop;j++){
       if(skipped(D[j])&&!onlyOne){
         say(D[j].name+': unticked — left out');
         continue;
       }
       if(isDone(D[j])&&!onlyOne){
         say(D[j].name+': already in Apex — skipped');
         if(j===I){ I=j+1; try{ localStorage.setItem(KEY,String(I)); }catch(e){} }
         continue;
       }
       window.__ansNow={running:true,name:D[j].name,at:j+1}; refreshChrome();
       say('<b>'+D[j].name+'</b> ('+(j+1)+' of '+D.length+')…');
       var ok=await runPerson(D[j],say);
       if(!ok){
         /* CARRY ON. One field Apex will not take was stopping all seventeen
            people, so every attempt at it cost a whole re-run -- which is
            what made this so miserable (Megan, 2026-09-17). The one that
            failed is named in the rundown at the end and left for a person;
            everybody behind them still goes in. */
         say('<span style="color:#b00">'+D[j].name+' needs a hand \u2014 moving '+
             'on to the next one.</span>');
         if(j===I){ I=j+1; try{ localStorage.setItem(KEY,String(I)); }catch(e){} }
         continue;
       }
       markDone(D[j]);
       if(j===I){ I=j+1; try{ localStorage.setItem(KEY,String(I)); }catch(e){} }
       /* Trying one person is a check, not a run: say what happened and get
          out of the way. Asking "carry on?" would be asking the question the
          button already answered (Megan, 2026-09-10: filling in nineteen
          Socials to find out the first record fails is a waste of time). */
       if(onlyOne){ say('<b>'+D[j].name+' is done, all three tabs.</b> Open the '+
                        'record and check it, then Run the whole week.'); break; }
       /* No prompt in the middle. "Try one person" IS the checkpoint now, and
          asking again after number one only stands between the operator and
          the other eighteen (Megan, 2026-09-10: "it should just automatically
          move through the 3 pages of each person and nav to the next person
          automatically"). */
     }
     window.__ansNow=null;
     if(REPORT.length){
       /* Back to the machine, so the OBCL gets marked without anybody
          re-typing what just happened (Megan, 2026-09-17). Same hand-off as
          the setup, in the other direction. */
       var fnd=[], add=[], ri;
       for(ri=0;ri<REPORT.length;ri++){
         fnd.push(REPORT[ri].name);
         if(REPORT[ri].ok&&REPORT[ri].status==='active') add.push(REPORT[ri].name);
       }
       var blob='APEX-OBCL '+JSON.stringify({week:'%(week)s',start:START,
                                             found:fnd,added:add});
       try{ navigator.clipboard.writeText(blob); }catch(e){}
       out.innerHTML=rundown()+
         '<div style="margin-top:8px;background:#effaf7;border-left:3px solid '+
         '#0F766E;padding:6px 8px;font-weight:700">Ticking these on the OBCL '+
         'now \u2014 give it a few seconds. (If it does not, press <b>Mark the '+
         'OBCL</b> on the Hub.)</div>';
       var cp=document.getElementById('anscopy');
       if(cp) cp.onclick=function(e){ e.preventDefault();
         var txt=out.innerText.replace(/\ncopy this$/,'');
         try{ navigator.clipboard.writeText(txt); this.textContent='copied'; }
         catch(err){ this.textContent='select it and copy'; } };
     }
     RUNNING=false; refreshChrome();
   }
   document.getElementById('ansgo').onclick=function(){ return begin(false); };
   document.getElementById('anstest').onclick=function(){ return begin(true); };
 };
 document.getElementById('ansfill').onclick=async function(){
   document.getElementById('ansout').innerHTML='filling...';
   var r=await fill(p);
   /* Nothing matched at all = not an Apex form. Saying so beats a wall of red
      listing every field the page was never going to have, which is what it
      did the first time somebody clicked it on the wrong tab. NOTE: block
      comments only in here -- build_js collapses this to ONE line, so a
      line comment would swallow the entire rest of the script. */
   if(r.offpage){
     document.getElementById('ansout').innerHTML=
       '<b>Nothing on this page belongs to '+p.name+'.</b><br>Open one of '+
       'their three tabs: Employment Record, User Profile \u0026 Account, or '+
       'Tax \u0026 Bank Information.';
     return;
   }
   if(!r.found && !ssnBoxes()){
     document.getElementById('ansout').innerHTML=
       '<b>This isn\'t an Apex form.</b><br>Open <b>Roster → Employees → '+
       'Pending</b>, click <b>Edit</b> on '+p.name+', then click the button '+
       'on each of the three tabs.';
     return;
   }
   var msg='Filled: '+(r.done.join(', ')||'nothing on this page');
   var g=document.getElementById('ansgender');
   if(g&&g.value){ var gb=genderBox(p);
     if(gb&&await setVal(gb,g.value)){ msg+='; gender '+g.value; }
     else msg+='; <span style="color:#b00">gender would not set — '+
       (gb?TRACE.join(' / '):'no Gender box found')+'</span>'; }
   else if(gnd) msg+='<br><span style="color:#b00">Gender is required and '+
     'still empty — pick one above and Fill again, or Apex will refuse to '+
     'save this page.</span>';
   var s=document.getElementById('ansssn');
   if(s&&s.value){ var b=ssnBoxes(); if(b){ await setVal(b[0],s.value); await setVal(b[1],s.value); s.value=''; msg+='; Social entered'; } }
   if(r.miss.length) msg+='<br><span style="color:#b00">Not found here: '+r.miss.join(', ')+'</span>'+
     ' <a href="#" id="answhy" style="font-size:11px">why?</a>';
   var bad=invalidFields();
   if(bad.length) msg+='<br><span style="color:#b00">Apex still says these are '+
     'invalid: '+bad.join(', ')+'</span>';
   document.getElementById('ansout').innerHTML=msg+'<br><b>Check it, then click Save in Apex.</b>';
   var w=document.getElementById('answhy');
   if(w) w.onclick=function(e){ e.preventDefault();
     /* Show the markup around the FIRST field we could not place, so the
        shape of the page can be fixed once instead of guessed at twice. */
     /* Skip our OWN panel: it lists every missing field name, so the first
        scan matched its own red text and reported the panel's markup. And
        diagnose a field that is actually ON this page -- 'Street Address'
        belongs to the profile screen and being absent here is correct. */
     var panel=document.getElementById('anspanel'), want=null;
     for(var m=0;m<r.miss.length&&!want;m++){
       var cand=r.miss[m], probe=document.querySelectorAll('*');
       for(var q=0;q<probe.length;q++){
         if(probe[q].children.length||panel.contains(probe[q])) continue;
         if(norm(probe[q].textContent)===norm(cand)){ want=cand; break; }
       }
     }
     if(!want) want=r.miss[0];
     var out=['<b>'+want+'</b>'], seen=0;
     var all=document.querySelectorAll('*');
     for(var i=0;i<all.length&&seen<3;i++){
       var el=all[i];
       if(el.children.length||panel.contains(el)) continue;
       if(norm(el.textContent).indexOf(norm(want))<0) continue;
       seen++;
       var chain=[], n=el, d=0;
       while(n&&d<4){ chain.push(n.tagName.toLowerCase()+(n.id?'#'+n.id:'')); n=n.parentElement; d++; }
       var par=el.parentElement, sibs=[], sb=par?par.children:[];
       for(var j=0;j<sb.length&&j<8;j++) sibs.push(sb[j].tagName.toLowerCase()+(sb[j].id?'#'+sb[j].id:''));
       out.push('text in: '+chain.join(' \u003c ')+'<br>parent kids: '+sibs.join(', '));
     }
     if(seen===0) out.push('that caption text is not on this page at all');
     var lab=null, ls=document.querySelectorAll('label');
     for(var z=0;z<ls.length;z++) if(norm(ls[z].innerText)===norm(want)) lab=ls[z];
     if(lab){
       var tgt=lab.htmlFor?document.getElementById(lab.htmlFor):null;
       var $$=window.jQuery||window.$;
       out.push('label for='+(lab.htmlFor||'(none)')+
         '<br>target: '+(tgt?tgt.tagName.toLowerCase()+'[type='+(tgt.type||'')+']':'(missing)')+
         '<br>jQuery: '+(!!$$)+' kendo: '+(!!window.kendo)+
         ' widgetInstance: '+(!!(window.kendo&&kendo.widgetInstance))+
         '<br>kw(): '+(tgt?(kw(tgt)?'FOUND '+(kw(tgt).options?'has options':'no options'):'null'):'n/a')+
         '<br>siblings: '+(tgt&&tgt.parentElement?Array.prototype.slice.call(tgt.parentElement.children).map(function(c){return c.tagName.toLowerCase()+'.'+(c.className||'').split(' ')[0];}).join(', '):''));
     }
     document.getElementById('ansout').innerHTML=out.join('<hr style="border:0;border-top:1px solid #eee">')+
       '<div style="margin-top:6px;font-size:11px">screenshot this</div>';
   };
 };
 document.getElementById('ansnext').onclick=function(){
   I++; try{ localStorage.setItem(KEY,String(I)); }catch(e){}
   box.remove();
   if(I>=D.length){ alert('That was the last one.'); return; }
   var nid=idFor(D[I]);
   if(nid){ go(nid,'employment-record'); }        /* straight to the next person */
   else alert('Next: '+D[I].name+'\n\nOpen their record and click the button again.');
 };
 document.getElementById('ansmoretoggle').onclick=function(e){
   e.preventDefault();
   var m=document.getElementById('ansmore'), nv=document.getElementById('ansnav');
   var open=(m.style.display==='none');
   m.style.display=open?'':'none';
   if(nv) nv.style.display=open?'':'none';
   this.textContent=open?'hide':'something wrong?';
 };
 document.getElementById('ansnew').onclick=function(e){
   if(e&&e.preventDefault) e.preventDefault();
   /* Hand back to the loader. This is how a fix reaches somebody now: the
      bookmark never changes, the setup behind it does. */
   var pan=document.getElementById('anspanel'); if(pan) pan.remove();
   if(window.__ansPaste) window.__ansPaste();
   else alert('Click Fill Apex again and paste the new setup.');
 };
 document.getElementById('anserr').onclick=function(e){ e.preventDefault();
   var L=window.__ansNet&&window.__ansNet.last;
   if(!L){
     document.getElementById('ansout').innerHTML=
       'Nothing failed yet. Click Save in Apex first, then come back here.';
     return;
   }
   /* The shape of whatever field Apex named goes HERE, not only in the run's
      log line -- the end-of-run summary replaces that log, so it never
      reached anybody (Megan, 2026-09-17). This is the button people press. */
   var extra='';
   try{
     var body=String(L.body||''), m=body.match(/([A-Za-z]+?)ID"\s*:/);
     if(!m) m=body.match(/([A-Za-z]+)ID/);
     if(m){
       var human=m[1].replace(/([a-z0-9])([A-Z])/g,'$1 $2')
                     .replace(/^employee bank info\.?\s*/i,'').trim();
       extra=fieldShape(human);
     }
   }catch(e2){ extra='could not read the shape: '+e2.message; }
   document.getElementById('ansout').innerHTML=
     '<b>'+L.status+'</b> '+String(L.url).slice(0,70)+
     '<div style="font-size:11px;white-space:pre-wrap;max-height:160px;overflow:auto;'+
     'background:#f6f6f6;padding:6px;margin-top:4px">'+
     String(L.body).replace(/</g,'\u0026lt;')+'</div>'+
     (extra?'<div style="font-size:11px;white-space:pre-wrap;max-height:220px;'+
            'overflow:auto;background:#fff4e6;padding:6px;margin-top:4px">'+
            String(extra).replace(/</g,'\u0026lt;')+'</div>':'')+
     '<div style="font-size:11px">screenshot this</div>';
 };
 document.getElementById('ansreset').onclick=function(e){ e.preventDefault();
   if(!confirm('Forget that any of them are done, and start from the top?')) return;
   try{ localStorage.setItem(KEY,'0'); localStorage.removeItem(DONEKEY); }catch(err){}
   box.remove(); alert('Back to the first person.'); };
})();
"""


def _now_ms() -> int:
    import datetime as _dt
    return int(_dt.datetime.now().timestamp() * 1000)


def _now_stamp() -> str:
    import datetime as _dt
    return _dt.datetime.now().strftime("%b %d %H:%M")


def _guard(out: str) -> str:
    """A bookmarklet is served inside an href, and the browser DECODES HTML
    entities before running it. A single "&#39;" turned into a real apostrophe
    inside a single-quoted string -- a syntax error, and the whole script
    silently did nothing when clicked. Unicode escapes survive; entities must
    never appear.
    """
    import re as _re
    # Named entities only from the ones a browser actually decodes here, plus
    # numeric. A loose [a-z]+ pattern matched "&&n;" in `for(var k=0;k<3&&n;`.
    bad = _re.findall(r"&(?:#\d+|amp|lt|gt|quot|apos|nbsp);", out)
    if bad:
        raise RuntimeError(
            "the bookmarklet contains HTML entities, which the browser will "
            f"decode and break: {sorted(set(bad))[:5]}")
    return out


_STUB = r"""
(async function(){
 /* The LOADER. This is the thing that gets bookmarked, and it is the only
    part that must never change: everything real lives under CODEKEY in this
    browser and arrives by paste. A saved bookmarklet freezes whatever was
    inside it, so shipping a fix used to mean asking for the bookmark to be
    deleted, re-copied and re-dragged -- which happened four times in one
    afternoon, and three of those the old button was still what ran
    (Megan, 2026-09-10). */
 var CODEKEY='apexNewStarts.code';
 function panel(msg){
   var old=document.getElementById('ansload'); if(old) old.remove();
   var b=document.createElement('div'); b.id='ansload';
   b.style.cssText='position:fixed;top:14px;right:14px;z-index:2147483647;'+
     'background:#fff;border:2px solid #0F766E;border-radius:10px;'+
     'padding:14px 16px;font:14px -apple-system,Helvetica,sans-serif;'+
     'box-shadow:0 6px 24px rgba(0,0,0,.25);width:320px';
   b.innerHTML='<div style="font-weight:700;font-size:16px">Load this week</div>'+
     '<div style="color:#555;margin:4px 0 8px;font-size:12px">'+msg+'</div>'+
     '<textarea id="ansblob" style="width:100%;height:64px;font-size:11px"></textarea>'+
     '<div style="margin-top:8px">'+
     '<button id="ansloadgo" style="background:#0F766E;color:#fff;border:0;'+
     'border-radius:6px;padding:9px 14px;font-weight:700;cursor:pointer">Load it</button> '+
     '<button id="ansloadno" style="background:#eee;border:0;border-radius:6px;'+
     'padding:9px 12px;cursor:pointer">Cancel</button></div>'+
     '<div id="ansloadmsg" style="margin-top:8px;font-size:12px;color:#b00"></div>';
   document.body.appendChild(b);
   document.getElementById('ansloadno').onclick=function(){ b.remove(); };
   document.getElementById('ansloadgo').onclick=function(){
     var t=(document.getElementById('ansblob').value||'').trim();
     if(t.indexOf('javascript:')===0) t=t.slice(11);
     var say=document.getElementById('ansloadmsg');
     if(!looksLikeSetup(t)){
       say.textContent='That is not the setup. Build it on the Hub, then '+
         'click this button again.'; return; }
     try{ localStorage.setItem(CODEKEY,t); }
     catch(e){ say.textContent='This browser would not store it: '+e.message; return; }
     b.remove(); exec(t);
   };
   document.getElementById('ansblob').focus();
 }
 /* The loaded script offers "load a new setup"; this is what it calls. */
 window.__ansPaste=function(){
   try{ localStorage.removeItem(CODEKEY); }catch(e){}
   panel('Paste the new setup here.');
 };
 function exec(c){
   /* Apex serves no Content-Security-Policy, so this is allowed to run. */
   try{ (new Function(c))(); return true; }
   catch(e){ panel('That setup would not run ('+e.message+').'); return false; }
 }
 function looksLikeSetup(t){
   return t.length>2000&&t.indexOf('apexNewStarts')>=0&&t.indexOf('function')>=0;
 }
 async function fromClipboard(){
   /* The Hub puts this week's setup on the clipboard when it builds it, so
      clicking the button is the whole job -- no page to find, nothing to
      copy, nothing to paste (Megan, 2026-09-13). Only text shaped like our
      own setup is ever touched; anything else is ignored and the saved one
      runs instead. */
   try{
     if(!navigator.clipboard||!navigator.clipboard.readText) return null;
     var t=(await navigator.clipboard.readText()||'').trim();
     if(t.indexOf('javascript:')===0) t=t.slice(11);
     if(looksLikeSetup(t)) return t;
   }catch(e){}
   return null;
 }
 async function run(){
   var fresh=await fromClipboard();
   if(fresh){
     try{ localStorage.setItem(CODEKEY,fresh); }catch(e){}
     window.__ansSetupFrom='clipboard';
     exec(fresh); return;
   }
   var c=null; try{ c=localStorage.getItem(CODEKEY); }catch(e){}
   /* Anything copied between the Hub and here -- a phone number, a name --
      and the clipboard no longer holds the setup. Falling back to the saved
      one is right, but doing it SILENTLY would run whatever week was loaded
      last (Megan, 2026-09-13). The panel says so, in amber. */
   if(c){ window.__ansSetupFrom='saved'; exec(c); return; }
   panel('Build it on the Hub \u2014 it lands on your clipboard and this '+
     'button picks it up. Or paste it here.');
 }
 await run();
})()
"""


def build_stub() -> str:
    """The bookmarklet that gets saved ONCE and never again.

    It carries no report logic and no data -- only enough to run whatever was
    last pasted in. Every fix and every new week then ships through the paste
    that already happened weekly, instead of through a re-drag that kept not
    happening.
    """
    return _guard("javascript:" + " ".join(_STUB.split()))


def build_js(people=None, week: str = "", build: str = "",
             notice: str = "", start: str = "") -> str:
    """The bookmarklet.

    With `people` it embeds them (what the tests use). Without, it is CODE ONLY
    and reads the week's list out of localStorage -- which is what the page
    ships, so the bookmark is saved once and never again. A saved bookmarklet
    freezes whatever was inside it, so carrying the data meant every change to
    either the data or the code cost a delete, a copy and a re-drag.
    """
    js = _JS % {"data": json.dumps(people, separators=(",", ":"))
                        if people is not None else "null",
                "week": week.replace("'", ""),
                "build": (build or _now_stamp()).replace("'", ""),
                "notice": json.dumps(notice) if notice else "null",
                "start": str(start or "").replace("'", ""),
                "built_at": str(int(_now_ms())),
                "role": json.dumps(SECURITY_ROLE_LABEL.lower())}
    return _guard("javascript:" + " ".join(js.split()))


def data_json(people: List[Dict]) -> str:
    """The week's list, for the page's copy button."""
    return json.dumps(people, separators=(",", ":"))


def rows_for(values: Dict[str, str]) -> Dict[str, Dict[str, str]]:
    """{page: {Apex label: value}} -- only the fields we have, per page."""
    out: Dict[str, Dict[str, str]] = {}
    for page, keys in PAGE_OF.items():
        got = {LABEL_FOR[k]: values[k] for k in keys
               if k in LABEL_FOR and values.get(k)}
        if got:
            out[page] = got
    return out


PAGE = """<!doctype html><meta charset="utf-8">
<title>Fill Apex — {week}</title>
<style>
 body{{font:17px/1.6 -apple-system,Helvetica,sans-serif;max-width:640px;
      margin:60px auto;padding:0 20px;color:#111}}
 h1{{font-size:28px;margin:0 0 6px}} .sub{{color:#666;margin-bottom:30px}}
 .btn{{display:inline-block;background:#0F766E;color:#fff;text-decoration:none;
      padding:14px 28px;border-radius:10px;font-weight:700;font-size:18px}}
 .drag{{background:#f4f7f7;border:2px dashed #0F766E;border-radius:12px;
       padding:24px;text-align:center;margin:24px 0}}
 .ok{{background:#effaf7;border-left:4px solid #0F766E;padding:14px 18px;
     margin:24px 0}}
 ol{{padding-left:22px}} li{{margin:12px 0}}
 table{{border-collapse:collapse;width:100%;font-size:14px;margin-top:10px}}
 td,th{{border-bottom:1px solid #eee;padding:6px 8px;text-align:left}}
 .warn{{color:#b00}} .quiet{{color:#888;font-size:14px}}
</style>
<h1>Fill Apex — {week}</h1>
<div class="sub">{n} new start{s} · read off the board {build}</div>

{notice_html}
<div class="ok">
  <b>This week is already on your clipboard.</b> Open Apex and press
  <b>Fill Apex</b>, bottom right of the page. That is the whole job — there is
  nothing to copy and nothing to paste.
</div>

<div class="ok" style="background:#f4f7f7;border-left-color:#555">
  <b>No Fill Apex button on the Apex page?</b> The extension is not installed
  on this computer yet. Chrome → <b>chrome://extensions</b> → turn on
  <b>Developer mode</b> → <b>Load unpacked</b> → pick the
  <b>extension/apex-new-starts</b> folder in the Hub's folder. Once, ever —
  and every later fix arrives with the rest of the Hub.
</div>

<details class="drag" style="text-align:left">
  <summary style="cursor:pointer;font-size:15px;color:#555">The old bookmark
  (only if the extension is not installed yet)</summary>
  <div style="margin:14px 0;font-size:16px">Drag it to your bookmarks bar:</div>
  <a class="btn" href="{js}" id="thebtn">Fill Apex</a>
  <div style="margin-top:16px;font-size:14px;color:#555">
    No bookmarks bar? <button id="copybtn" style="font:inherit;padding:6px 12px;
    border:1px solid #0F766E;background:#fff;color:#0F766E;border-radius:6px;
    cursor:pointer">Copy the button</button>
    <span id="copied" style="color:#0F766E;display:none">copied ✓</span>
    then <b>Bookmarks → Open Bookmarks Manager → ⋮ → Add new bookmark</b>,
    and paste into the URL box.
  </div>
  <div style="margin-top:14px;font-size:13px;color:#888">
    Clicking it does <b>nothing at all</b>? That is an old copy of the button.
    A current one is <b>{stublen} characters</b> — check it in Bookmarks →
    Open Bookmarks Manager, or just drag this one over the top. The extension
    cannot fail this way, which is why it replaced this.
  </div>
</details>

<ol>
  <li>Log into Apex yourself, with the code it texts you.</li>
  <li>Open <b>Roster → Employees</b> and click the <b>Pending</b> tab.</li>
  <li>Press <b>Fill Apex</b>, bottom right. Fill in the Socials it asks
      for, then <b>Start the run</b>.</li>
</ol>

<p class="quiet">Clipboard empty? Click <b>Get this week's setup</b> on the Hub
card again, or use the button below.
<button id="databtn" style="font:inherit;padding:6px 12px;border:1px solid #0F766E;
background:#fff;color:#0F766E;border-radius:6px;cursor:pointer">Copy this week's
setup</button>
<span id="datacopied" style="color:#0F766E;display:none"> copied ✓</span>
<textarea id="thedata" style="position:absolute;left:-9999px"
readonly>{data}</textarea></p>

<script>
function copier(btn, get, flag) {{
  document.getElementById(btn).onclick = function(){{
    var text = get();
    var done = function(){{
      var c = document.getElementById(flag);
      c.style.display = 'inline'; setTimeout(function(){{c.style.display='none';}}, 4000);
    }};
    if (navigator.clipboard) {{ navigator.clipboard.writeText(text).then(done, back); }}
    else back();
    function back(){{
      var t = document.createElement('textarea');
      t.value = text; document.body.appendChild(t); t.select();
      try {{ document.execCommand('copy'); done(); }} catch(e) {{}}
      t.remove();
    }}
  }};
}}
copier('copybtn', function(){{ return document.getElementById('thebtn').getAttribute('href'); }}, 'copied');
copier('databtn', function(){{ return document.getElementById('thedata').value; }}, 'datacopied');
</script>

<h2 style="font-size:19px;margin-top:38px">Who's in this batch</h2>
<table>
<tr><th>#</th><th>Name</th><th>Hire date</th><th>Needs a hand</th></tr>
{rows}
</table>

<p class="quiet">The people and their answers come from the <b>New Starts/Raf</b>
box on <b>{week}</b> and their signed Blue Ink packets. Nobody is created in
Apex — they are already on the Pending tab, so their name, user name and email
are left exactly as they are. Socials are never stored anywhere: they live in
the tab you type them into, for that run only.</p>
"""


def build_page(people, week: str, stamp: str, notes=None,
               notice: str = "", start: str = "") -> str:
    """The whole page: the draggable button, the steps, and who is in it."""
    notes = notes or {}
    rows = []
    for i, p in enumerate(people, 1):
        gap = notes.get(p["name"], "")
        rows.append(
            "<tr><td>%d</td><td>%s</td><td>%s</td><td class=\"%s\">%s</td></tr>"
            % (i, p["name"], p.get("hire") or "—",
               "warn" if gap else "", gap or "—"))
    build = _now_stamp()
    notice_html = (
        "<div style='background:#fff4f4;border-left:4px solid #b00;"
        "padding:14px 18px;margin:24px 0;font-weight:600;color:#7a1414'>"
        + notice + "</div>") if notice else ""
    return PAGE.format(
        notice_html=notice_html,
        week=week, n=len(people), s="" if len(people) == 1 else "s", build=build,
        # CODE ONLY -- the people are copied separately, so the saved bookmark
        # never goes stale.
        # A LOADER, saved once and never again. Everything that changes --
        # the week's people and every fix to the code -- rides in on the
        # paste below, which was already a weekly step.
        js=build_stub().replace('"', "&quot;"),
        # & FIRST, then < -- the other order turns "&lt;" into "&amp;lt;"
        # and the textarea hands back the wrong characters.
        data=build_js(people, week, build, notice, start)[len("javascript:"):]
             .replace("&", "&amp;").replace("<", "&lt;"),
        rows="\n".join(rows), stamp=stamp,
        # "Nothing happens when I click it" has cost us two rounds now. A
        # bookmarklet that will not parse cannot report anything -- no code of
        # ours runs at all -- so the only check is the text itself.
        stublen=f"{len(build_stub()):,}")
