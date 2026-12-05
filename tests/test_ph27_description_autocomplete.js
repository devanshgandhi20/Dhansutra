/* PH2.7A deterministic DOM/event/fetch harness. No browser, app startup, or network. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
class Element {
    constructor() { this.attrs = {}; this.children = []; this.listeners = {}; this.value = ''; this.textContent = ''; this.isConnected = true; }
    setAttribute(k,v) { this.attrs[k] = v; }
    removeAttribute(k) { delete this.attrs[k]; }
    matches(s) { return s === '[data-description-autocomplete]' && !!this.isEditor; }
    getClientRects() { return this.isConnected ? [{}] : []; }
    after(...nodes) { this.afterNodes = nodes; }
    replaceChildren() { this.children = []; }
    append(n) { this.children.push(n); }
    contains(n) { return n === this || this.children.includes(n); }
    addEventListener(k,fn) { this.listeners[k] = fn; }
    scrollIntoView() {}
}
const doc = new Element(); doc.createElement = () => new Element(); doc.activeElement = null;
const manual = new Element(), recurring = new Element(), gmail = new Element(), other = new Element();
for (const e of [manual, recurring, gmail]) e.isEditor = true;
doc.querySelectorAll = () => [manual, recurring];
const requests = [], timers = new Map(); let timerId = 0;
const context = {
    document: doc, window: {}, AbortController,
    setTimeout: (fn, ms) => { const id = ++timerId; timers.set(id, {fn,ms}); return id; },
    clearTimeout: id => timers.delete(id),
    fetch: (url, opts) => new Promise((resolve, reject) => requests.push({url,opts,resolve,reject})),
    API: {refreshSession: async () => true},
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../static/js/description-autocomplete.js'),'utf8'), context);
const ui = context.window.DhanSutraDescriptionAutocomplete;
function fire(type, target, extra={}) {
    const e = {target, prevented:false, stopped:false, preventDefault(){this.prevented=true;}, stopPropagation(){this.stopped=true;}, ...extra};
    doc.listeners[type]?.(e); return e;
}
function focus(e) { if (doc.activeElement) fire('focusout',doc.activeElement); doc.activeElement=e; fire('focusin',e); }
function type(e,v) { e.value=v; fire('input',e); }
function tick(ms) { for (const [id,t] of [...timers]) if (t.ms===ms && timers.delete(id)) t.fn(); }
function resp(r,values,status=200) { r.resolve({ok:status===200,status,json:async()=>({suggestions:values})}); }
async function flush() { for(let i=0;i<12;i++) await Promise.resolve(); }
function last() { return requests.at(-1); }
function list(e) { return e.afterNodes[0]; }
function status(e) { return e.afterNodes[1].textContent; }
(async()=>{
    focus(manual); tick(0);
    assert.equal(last().url,'/api/finance/transactions/description-suggestions');
    assert.equal(last().opts.method,'POST'); assert.equal(last().opts.headers['X-Requested-With'],'XMLHttpRequest');
    assert.deepEqual(JSON.parse(last().opts.body),{query:'',limit:8});
    resp(last(),['Rent','Salary']); await flush(); assert.equal(list(manual).children.length,2);
    assert.equal(manual.attrs['aria-expanded'],'true');
    assert(fire('keydown',manual,{key:'ArrowDown'}).prevented);
    assert.equal(manual.attrs['aria-activedescendant'],list(manual).children[0].id);
    assert(fire('keydown',manual,{key:'Enter'}).prevented); assert.equal(manual.value,'Rent'); assert(list(manual).hidden);
    console.log('PASS empty focus, CSRF headers, keyboard and ARIA');
    type(manual,'s'); assert.equal(requests.length,1); tick(250);
    assert.equal(requests.length,2); assert.deepEqual(JSON.parse(last().opts.body),{query:'s',limit:10});
    resp(last(),['Salary','Swiggy']); await flush();
    assert.equal(list(manual).children.length,2); assert.equal(manual.value,'s');
    type(manual,'S'); tick(250); const firstCharacter=last();
    assert.deepEqual(JSON.parse(firstCharacter.opts.body),{query:'S',limit:10});
    type(manual,'sw'); tick(250); const stale=last(); assert(firstCharacter.opts.signal.aborted);
    type(manual,'swig'); tick(250); const fresh=last(); assert(stale.opts.signal.aborted);
    resp(fresh,['Swiggy']); await flush(); resp(stale,['WRONG']); resp(firstCharacter,['WRONG SINGLE']); await flush();
    assert.equal(list(manual).children[0].textContent,'Swiggy'); assert.equal(manual.value,'swig');
    assert(fire('keydown',manual,{key:'Escape'}).stopped); assert(list(manual).hidden);
    console.log('PASS first character, debounce, cancellation, stale rejection, escape');
    type(manual,'~'); tick(250); resp(last(),[]); await flush(); assert(list(manual).hidden); assert.equal(manual.value,'~');
    type(manual,''); tick(250); assert.deepEqual(JSON.parse(last().opts.body),{query:'',limit:8});
    resp(last(),['Rent']); await flush(); assert.equal(list(manual).children.length,1);
    console.log('PASS single character no match, custom input, empty restore');
    focus(recurring); tick(0); resp(last(),['Old Rent']); await flush();
    list(recurring).children[0].listeners.click(); assert.equal(recurring.value,'Old Rent'); assert.equal(manual.value,'');
    type(recurring,'o'); tick(250); assert.deepEqual(JSON.parse(last().opts.body),{query:'o',limit:10}); resp(last(),['Old Rent']); await flush(); assert.equal(list(recurring).children[0].textContent,'Old Rent');
    type(recurring,'custom'); tick(250); last().reject(new Error('synthetic offline')); await flush();
    assert(status(recurring).includes('unavailable')); assert.equal(recurring.value,'custom');
    console.log('PASS recurring selection and manual fallback');
    focus(gmail); gmail.value='Original'; type(gmail,'o'); tick(250); assert.deepEqual(JSON.parse(last().opts.body),{query:'o',limit:10}); resp(last(),['Original']); await flush(); assert.equal(list(gmail).children[0].textContent,'Original'); type(gmail,'orig'); tick(250);
    const original=last(); resp(original,['<img src=x onerror=alert(1)>']); await flush();
    assert.equal(list(gmail).children[0].textContent,'<img src=x onerror=alert(1)>');
    list(gmail).children[0].listeners.click(); assert.equal(gmail.value,'<img src=x onerror=alert(1)>');
    assert.equal(recurring.value,'custom'); assert.equal(other.value,'');
    type(gmail,'new'); tick(250); const closed=last(); ui.close(); assert(closed.opts.signal.aborted);
    resp(closed,['WRONG']); await flush(); assert(list(gmail).hidden); assert.equal(gmail.value,'new');
    console.log('PASS dynamic Gmail field, literal rendering, modal cleanup');
    type(gmail,'ab'); tick(250); const auth=last(); resp(auth,[],401); await flush();
    assert.notEqual(last(),auth); resp(last(),['AB']); await flush(); assert.equal(list(gmail).children[0].textContent,'AB');
    assert(!fire('keydown',gmail,{key:'Enter'}).prevented); // no highlighted option; normal form behavior
    type(gmail,'timeout'); tick(250); const timed=last(); tick(10000); assert(timed.opts.signal.aborted);
    timed.reject(new Error('aborted')); await flush(); assert(status(gmail).includes('unavailable'));
    fire('compositionstart',gmail); type(gmail,'test'); tick(250); assert.equal(last(),timed);
    fire('compositionend',gmail); tick(250); assert.notEqual(last(),timed);
    ui.close(); console.log('PASS shared auth refresh, unselected Enter, timeout, composition');
})().catch(e=>{ console.error(e); process.exitCode=1; });
