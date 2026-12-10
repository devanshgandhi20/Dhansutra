'use strict';
// PH2.8B D1 synthetic component tests. No application bootstrap, network, or database.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const names = ['templates/user_dashboard.html','static/js/fun-bridge.js','static/js/fun.js'];
const source = typeof PH28_INPUT !== 'undefined' ? PH28_INPUT : Object.fromEntries(names.map(n => [n,fs.readFileSync(path.join(__dirname,'..',n),'utf8').replace(/\r\n/g,'\n')]));
const dashboard = source[names[0]], bridge = source[names[1]], fun = source[names[2]];
// Syntax-check complete scripts without evaluating application bootstrap.
const inlineScripts=[...dashboard.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script\s*>/gi)].map(m=>m[1]).filter(x=>x.includes('async function refreshData('));
assert.equal(inlineScripts.length,1);new vm.Script(inlineScripts[0]);new vm.Script(bridge);new vm.Script(fun);
const results=[];
function test(id,fn) {try {fn();results.push({id,status:'PASS'});} catch(e){results.push({id,status:e instanceof assert.AssertionError?'ASSERTION_FAIL':'ERROR'});}}
function section(s,start,end){const a=s.indexOf(start),b=s.indexOf(end,a+start.length);if(a<0||b<0||s.indexOf(start,a+start.length)>=0)throw Error('source boundary');return s.slice(a,b);}
function element(){return {style:{},textContent:'',innerHTML:'',className:'',children:[],attrs:{},classList:{add(){},remove(){}},setAttribute(k,v){this.attrs[k]=v;},removeAttribute(k){delete this.attrs[k];},appendChild(n){this.children.push(n);},addEventListener(){}};}
function context(budgets, fresh=true, month='2026-12'){
 const nodes=new Map();const get=id=>{if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);};
 const c=vm.createContext({budgets, dataFreshness:{budgets:fresh,budgetList:fresh},budgetEditorState:{month}, selectedMonth:new Date(2026,11,1),formatMonthStr:d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`,document:{getElementById:get},getEmergencyStatus:()=>({months:3}),sanitize:String,arr:v=>Array.isArray(v)?v:[]});
 const helper=dashboard.includes('function getBudgetUsageContext()')?section(dashboard,'        function getBudgetUsageContext()','        function renderHealthScore('):'';
 vm.runInContext(helper+section(dashboard,'        function renderHealthScore(','        function renderLedger(')+section(bridge,'  function budgetUsedPct()','  const catName'),c,{timeout:1000});
 return {get,usage:()=>vm.runInContext('budgetUsedPct()',c,{timeout:1000}),health:()=>vm.runInContext('renderHealthScore(20,100,80)',c,{timeout:1000})};
}
const b=(limit,spent)=>[{category_id:1,limit_amount:limit,effective_limit_amount:limit,spent_amount:spent}];
test('D1-valid-effective',()=>{const c=context(b(12000,8000));assert.equal(c.usage(),67);c.health();assert.equal(c.get('lblBudgetUsage').textContent,'67%');assert.equal(c.get('healthScoreDisplay').textContent,'85 / 100');});
test('D1-zero-spend',()=>{const c=context(b(12000,0));assert.equal(c.usage(),0);c.health();assert.equal(c.get('lblBudgetUsage').textContent,'0%');});
test('D1-overspend',()=>{const c=context(b(10000,12000));assert.equal(c.usage(),120);c.health();assert.equal(c.get('healthScoreDisplay').textContent,'67 / 100');});
test('D1-no-cap-preserve-score',()=>{const c=context([]);assert.equal(c.usage(),null);c.health();assert.equal(c.get('lblBudgetUsage').textContent,'No Cap');assert.equal(c.get('healthScoreDisplay').textContent,'70 / 100');});
test('D1-stale-weather',()=>assert.equal(context(b(10000,2000),false).usage(),null));
test('D1-wrong-month-weather',()=>assert.equal(context(b(10000,2000),true,'2026-11').usage(),null));
test('D1-stale-health',()=>{const c=context(b(10000,2000),false);c.health();assert.equal(c.get('lblBudgetUsage').textContent,'Unavailable');assert.equal(c.get('healthScoreDisplay').textContent,'?');});
test('D1-wrong-month-health',()=>{const c=context(b(10000,2000),true,'2026-11');c.health();assert.equal(c.get('healthGradePill').textContent,'Unavailable');});
function funContext(){const body=element();const doc={body,readyState:'loading',querySelector:()=>null,addEventListener(){},createElement:()=>element()};const win={};const c=vm.createContext({document:doc,window:win,localStorage:{getItem:()=>null},sessionStorage:{getItem:()=>null},setTimeout:()=>0,clearTimeout(){}});vm.runInContext(fun,c,{timeout:1000});return {api:win.DhanFun,body};}
test('D1-mascot-no-budget',()=>{const {api,body}=funContext();api.update({budgetUsedPct:10});api.update({budgetUsedPct:null});const mascot=body.children.find(n=>n.className.includes('fun-mascot'));assert.equal(mascot.style.display,'none');});
test('D1-mascot-valid',()=>{const {api,body}=funContext();api.update({budgetUsedPct:110});const mascot=body.children.find(n=>n.className.includes('fun-mascot'));assert.equal(mascot.attrs['data-state'],'fainted');assert.equal(mascot.style.display,'');});
test('D1-pending-refresh-invalidation',()=>{const {api,body}=funContext();api.update({budgetUsedPct:10});assert.equal(typeof api.invalidateBudget,'function');api.invalidateBudget();assert.equal(body.children.find(n=>n.className.includes('fun-mascot')).style.display,'none');});
// Execute the actual editor render/save functions with a minimal fieldset DOM model.
// The model implements only the controls generated by the pinned render function.
function control(attrs={}) {
 const events={};let text='',html='';const e={...element(),...attrs,events,disabled:false,value:attrs.value||'',checked:!!attrs.checked,
  addEventListener(k,fn){(events[k]||(events[k]=[])).push(fn);},
  fire(k){for(const fn of events[k]||[])fn({target:e});},focus(){this.focused=true;},
  checkValidity(){return this.value!=='' && Number.isFinite(Number(this.value)) && Number(this.value)>=0.01 && Number(this.value)<=999999999999.99;}};
 Object.defineProperty(e,'textContent',{get:()=>text,set:v=>{text=String(v);e.children=[];html='';}});
 Object.defineProperty(e,'innerHTML',{configurable:true,get:()=>html,set:v=>{html=String(v);e.children=[];text='';}});
 return e;
}
function editorModel(){
 const nodes=new Map();let rows=[];const editor=control();
 Object.defineProperty(editor,'innerHTML',{configurable:false,get(){return this.markup||'';},set(html){this.markup=String(html);rows=[];
  for(const m of this.markup.matchAll(/<fieldset\s+data-budget-cid="(\d+)"([^>]*)>([\s\S]*?)<\/fieldset>/g)){
   const find=name=>{const a=m[3].match(new RegExp('<input\\b[^>]*\\b'+name+'\\b[^>]*>'));if(!a)throw Error('missing editor control');const tag=a[0];const val=tag.match(/\bvalue="([^"]*)"/);const c=control({checked:/\bchecked(?:\s|>)/.test(tag),value:val?val[1]:''});c.disabled=/\bdisabled(?:\s|>)/.test(tag);return c;};
   const en=find('data-budget-enabled'),base=find('data-budget-base'),roll=find('data-budget-rollover');
   const row={dataset:{budgetCid:m[1]},disabled:/\bdisabled\b/.test(m[2]),querySelector:s=>s==='[data-budget-enabled]'?en:s==='[data-budget-base]'?base:s==='[data-budget-rollover]'?roll:null};rows.push(row);
  }
 }});
 editor.querySelectorAll=()=>rows;nodes.set('budgetEditorFields',editor);
 const get=id=>{if(!nodes.has(id))nodes.set(id,control());return nodes.get(id);};
 return {get,editor,rows:()=>rows,document:{getElementById:get,querySelectorAll:s=>s.startsWith('#budgetEditorFields')?rows:[],createElement:()=>control()}};
}
function config(id,base,enabled=true,carry=false,month='2026-12'){return {category_id:id,is_enabled:enabled,rollover_enabled:carry,limit_amount:String(base),source_month:month,rollover_amount:0,effective_limit_amount:Number(base)};}
function state(month='2026-12',revision='1',configs=[config(1,100)]){return {month,revision,configs,statuses:[],editable:true,projected:false};}
function monthDate(m){const [y,n]=m.split('-').map(Number);return new Date(y,n-1,1);}
function monthStr(d){return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`;}
function editorContext(initial=state()){
 const model=editorModel(),calls=[],messages=[],confirms=[];
 let response={ok:false,status:400},refreshPlan=async()=>false,approve=false;
 const c=vm.createContext({document:model.document,window:{confirm:m=>{confirms.push(m);return approve;}},budgetSaveInProgress:false,budgetEditorState:initial,selectedMonth:monthDate(initial.month),formatMonthStr:monthStr,dataFreshness:{budgetList:true,budgets:true},lastBudgetList:initial.configs,budgets:initial.statuses,categories:[{id:1,name:'Food',type:'EXPENSE'},{id:2,name:'Travel',type:'EXPENSE'}],startOfMonth:d=>new Date(d.getFullYear(),d.getMonth(),1),formatINR:v=>String(v),sanitize:String,pctOf:()=>0,API:{saveBudgets:async payload=>{calls.push(JSON.parse(JSON.stringify(payload)));return typeof response==='function'?response():response;}},okOrToast:async r=>!!r?.ok,refreshData:async()=>refreshPlan(),showToast:m=>messages.push(m)});
 const helper=dashboard.includes('function getBudgetUsageContext()')?section(dashboard,'        function getBudgetUsageContext()','        function renderHealthScore('):'';
 const start=dashboard.includes('        const budgetDrafts = new Map();')?'        const budgetDrafts = new Map();':'        function renderBudgetsUI(';
 vm.runInContext(helper+section(dashboard,start,'        function renderGoals('),c,{timeout:1000});
 const run=s=>vm.runInContext(s,c,{timeout:1000});
 const render=()=>run('renderBudgetsUI(lastBudgetList)');
 const setState=(s,fresh=true)=>{c.selectedMonth=monthDate(s.month);c.budgetEditorState=s;c.lastBudgetList=s.configs;c.budgets=s.statuses;c.dataFreshness.budgetList=fresh;c.dataFreshness.budgets=fresh;render();};
 const row=id=>{const r=model.rows().find(x=>x.dataset.budgetCid===String(id));if(!r)throw Error('fixture row missing');return r;};
 const base=(id=1)=>row(id).querySelector('[data-budget-base]');
 const edit=(val,id=1)=>{const b=base(id);b.value=String(val);b.fire('input');};
 const enable=(id,value)=>{const e=row(id).querySelector('[data-budget-enabled]');e.checked=value;e.fire('change');};
 const rollover=(id,value)=>{const e=row(id).querySelector('[data-budget-rollover]');e.checked=value;e.fire('change');};
 render();
 return {c,model,calls,messages,confirms,render,setState,row,base,edit,enable,rollover,save:()=>run('saveBudgetLimits()'),response:v=>{response=v;},refresh:v=>{refreshPlan=v;},approve:v=>{approve=v;}};
}
async function asyncTest(id,fn){try{await fn();results.push({id,status:'PASS'});}catch(e){if(process.env.PH28_HARNESS_DEBUG==='1')console.error(id,e.stack);results.push({id,status:e instanceof assert.AssertionError?'ASSERTION_FAIL':'ERROR'});}}
async function editorTests(){
 await asyncTest('D2-validation-preserved',async()=>{const e=editorContext();e.edit('');await e.save();assert.equal(e.calls.length,0);assert.equal(e.base().value,'');});
 await asyncTest('D2-definitive-failure-draft',async()=>{const e=editorContext();e.edit('125.00');await e.save();assert.equal(e.calls.length,1);assert.equal(e.base().value,'125.00');assert.equal(e.model.get('saveBudgetBtn').disabled,false);});
 await asyncTest('D2-revision-conflict-review',async()=>{const e=editorContext();e.edit('125.00');e.response({ok:false,status:409});e.refresh(async()=>{e.setState(state('2026-12','2',[config(1,110)]));return true;});await e.save();assert.equal(e.base().value,'125.00');assert.match(e.model.editor.markup,/Saved: base 110/);await e.save();assert.equal(e.calls.length,1);assert.equal(e.confirms.length,1);e.approve(true);e.response({ok:false,status:400});await e.save();assert.equal(e.calls.length,2);assert.equal(e.calls[1].expected_revision,'2');assert.equal(e.calls[1].changes[0].limit_amount,'125.00');});
 await asyncTest('D2-uncertain-reload-matching',async()=>{const e=editorContext();e.edit('125.00');e.response(null);await e.save();assert.equal(e.base().value,'125.00');assert.equal(e.model.get('saveBudgetBtn').disabled,true);assert.ok(e.model.get('budgetPolicyHint').children.some(n=>n.textContent==='Reload budget data'));await e.save();assert.equal(e.calls.length,1);e.setState(state('2026-12','2',[config(1,125)]));await e.save();assert.equal(e.calls.length,1);assert.equal(e.confirms.length,0);});
 await asyncTest('D2-uncertain-reload-different',async()=>{const e=editorContext();e.edit('125.00');e.response(null);await e.save();e.setState(state('2026-12','1',[config(1,100)]));assert.equal(e.base().value,'125.00');await e.save();assert.equal(e.calls.length,1);assert.equal(e.confirms.length,1);});
 await asyncTest('D2-confirmed-save-refresh-false',async()=>{const e=editorContext();e.edit('125');e.response({ok:true,status:200});e.refresh(async()=>false);await e.save();assert.ok(e.messages.some(m=>/saved/i.test(m)&&/refresh incomplete/i.test(m)));assert.equal(e.model.get('saveBudgetBtn').disabled,true);});
 await asyncTest('D2-confirmed-save-refresh-throws',async()=>{const e=editorContext();e.edit('125');e.response({ok:true,status:200});e.refresh(async()=>{throw Error('synthetic refresh failure');});await e.save();assert.ok(e.messages.some(m=>/saved/i.test(m)&&/refresh incomplete/i.test(m)));assert.ok(!e.messages.some(m=>/could not be confirmed|outcome.*uncertain/i.test(m)));});
 await asyncTest('D2-month-scoped-drafts',async()=>{const e=editorContext();e.edit('125.00');e.render();assert.equal(e.base().value,'125.00');e.setState(state('2027-01','1',[config(1,200,true,false,'2027-01')]));assert.equal(e.base().value,'200');e.edit('250');e.setState(state());assert.equal(e.base().value,'125.00');e.setState(state('2027-01','1',[config(1,200,true,false,'2027-01')]));assert.equal(e.base().value,'250');});
 await asyncTest('D2-old-month-uncertainty',async()=>{const e=editorContext();let finish;e.edit('125.00');e.response(()=>new Promise(r=>{finish=r;}));const saving=e.save();assert.equal(e.calls.length,1);e.setState(state('2027-01','2',[config(1,200,true,false,'2027-01')]));finish(null);await saving;assert.equal(e.c.dataFreshness.budgetList,true);assert.equal(e.base().value,'200');e.setState(state());assert.equal(e.base().value,'125.00');});
 await asyncTest('D2-duplicate-click',async()=>{const e=editorContext();let finish;e.edit('125');e.response(()=>new Promise(r=>{finish=r;}));const first=e.save();await e.save();assert.equal(e.calls.length,1);finish({ok:false,status:400});await first;});
 await asyncTest('D2-closed-month-readonly',async()=>{const s=state();s.editable=false;const e=editorContext(s);assert.equal(e.model.get('saveBudgetBtn').disabled,true);await e.save();assert.equal(e.calls.length,0);});
 await asyncTest('D2-noop-no-submit',async()=>{const e=editorContext();await e.save();assert.equal(e.calls.length,0);});
 await asyncTest('D2-enable-carry-preserved',async()=>{const e=editorContext();e.enable(2,true);e.edit('300',2);e.rollover(2,true);e.render();assert.equal(e.base(2).value,'300');assert.equal(e.row(2).querySelector('[data-budget-rollover]').checked,true);await e.save();assert.equal(e.calls[0].changes[0].rollover_enabled,true);assert.equal(e.base(2).value,'300');});
 await asyncTest('D2-orphan-draft-block',async()=>{const e=editorContext();e.edit('125');e.c.categories=[{id:2,name:'Travel',type:'EXPENSE'}];e.render();assert.equal(e.model.get('saveBudgetBtn').disabled,true);assert.match(e.model.get('budgetPolicyHint').textContent,/no longer available/);await e.save();assert.equal(e.calls.length,0);});
 await asyncTest('D2-discard-draft-explicit',async()=>{const e=editorContext();e.edit('125');const discard=e.model.get('budgetPolicyHint').children.find(n=>n.textContent==='Discard draft');assert.ok(discard);e.approve(true);discard.fire('click');assert.equal(e.base().value,'100');assert.equal(e.calls.length,0);});
}
(async()=>{await editorTests();console.log(JSON.stringify(results));if(typeof PH28_INPUT==='undefined'&&results.some(r=>r.status!=='PASS'))process.exitCode=1;})().catch(()=>{process.exitCode=2;});
