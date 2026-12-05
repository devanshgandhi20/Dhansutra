/* PH2.7B: presentation only. All financial totals come from the dashboard summary. */
(function (root) {
    'use strict';
    const types = [
        ['BANK','Bank Accounts','🏦'], ['INVESTMENT','Investments','📈'],
        ['CASH','Cash','💵'], ['CREDIT_CARD','Credit & Liabilities','💳'],
        ['GOAL_RESERVE','Goal Reserves','🎯']
    ];
    const compare = (a,b) => a < b ? -1 : a > b ? 1 : 0;
    function cents(v) {
        if (typeof v !== 'number' && typeof v !== 'string') return null;
        const m = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(String(v).trim());
        if (!m) return null;
        const n = BigInt(m[2])*100n + BigInt((m[3] || '').padEnd(2,'0'));
        return m[1] ? -n : n;
    }
    const abs = v => v < 0n ? -v : v;
    const money = v => v === null ? 'Unavailable' : (v < 0n ? '−' : '') + '₹' + (abs(v)/100n).toLocaleString('en-IN') + '.' + String(abs(v)%100n).padStart(2,'0');
    function model(summary) {
        if (!summary || !Array.isArray(summary.accounts)) return null;
        const groups = types.map(([key,label,icon])=>({key,label,icon,rows:[],total:0n,debt:0n,credit:0n,valid:true}));
        const by = new Map(groups.map(g=>[g.key,g]));
        const other = {key:'OTHER',label:'Other Accounts',icon:'🏛️',rows:[],total:0n,debt:0n,credit:0n,valid:true};
        let assets=0n, liabilities=0n, complete=true;
        for (const a of summary.accounts) {
            const type=String(a?.type || '').toUpperCase();
            const g=by.get(type)||other;
            const v=cents(type==='INVESTMENT' ? a?.current_market_value : a?.current_balance);
            const row={id:String(a?.id ?? ''),name:String(a?.name ?? 'Unnamed account'),type,value:v};
            g.rows.push(row);
            if (v===null) {g.valid=false; complete=false; continue;}
            if (type==='CREDIT_CARD') {
                if(v>0n){g.debt+=v; liabilities+=v;}
                else {g.credit+=abs(v); assets+=abs(v);}
                g.total+=v;
            } else {g.total+=v; assets+=v;}
            if(g===other) complete=false; // unknown semantics: show balance, do not assert reconciliation
        }
        if(other.rows.length)groups.push(other);
        for(const g of groups)g.rows.sort((a,b)=>compare(a.name.toLowerCase(),b.name.toLowerCase())||compare(a.name,b.name)||compare(a.id,b.id));
        const totalAssets=cents(summary.total_assets), totalLiabilities=cents(summary.total_liabilities), net=cents(summary.net_worth);
        const reconciled=complete && totalAssets!==null && totalLiabilities!==null && net!==null && totalLiabilities>=0n && assets===totalAssets && liabilities===totalLiabilities && totalAssets-totalLiabilities===net;
        const composition=[['Bank + cash',by.get('BANK').total+by.get('CASH').total,'var(--palace-teal)'],['Investments',by.get('INVESTMENT').total,'var(--gold)'],['Goal reserves',by.get('GOAL_RESERVE').total,'var(--emerald)'],['Card credits',by.get('CREDIT_CARD').credit,'var(--palace-teal)'],['Liabilities',liabilities,'var(--terracotta)']];
        const pool=assets+liabilities;
        // Negative asset balances are signed in the server total. Do not invent a percentage for them.
        const shares=reconciled && groups.every(g=>g.key==='CREDIT_CARD'||g.rows.every(r=>r.value>=0n)) && pool>0n;
        return {groups,totalAssets,totalLiabilities,net,reconciled,composition,pool,shares};
    }
    function percent(n,d){return d>0n ? Number(n)*100/Number(d) : null;}
    function create(doc) {
        const expanded=new Set();
        function element(tag,cls,text){const e=doc.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
        function show(container,summary,fresh) {
            const m=model(summary), active=doc.activeElement;
            const focused=active && container.contains(active) ? active.getAttribute('data-ph27-group') : null;
            const out=element('div','ph27-groups');
            if(!m){out.append(element('p','caption-text','Account balances unavailable.'));container.replaceChildren(out);return;}
            for(const g of m.groups){
                const card=element('div','ph27-group');
                const button=element('button','ph27-group-toggle'); button.type='button';
                button.id='ph27-toggle-'+g.key;button.setAttribute('data-ph27-group',g.key);
                const panel=element('div','ph27-group-panel');panel.id='ph27-panel-'+g.key;
                panel.setAttribute('role','region');panel.setAttribute('aria-labelledby',button.id);
                button.setAttribute('aria-controls',panel.id);
                const icon=element('span','ph27-group-icon',g.icon);icon.setAttribute('aria-hidden','true');
                const label=element('span','ph27-group-label');label.append(element('strong','',g.label),element('span','caption-text',g.rows.length+' '+(g.rows.length===1?'account':'accounts')));
                const amount=element('span','ph27-group-amount'+(!fresh?' is-stale-value':''));
                if(!g.valid)amount.append(element('strong','','Unavailable'));
                else if(g.key==='CREDIT_CARD'){
                    amount.append(element('strong',g.debt?'amount-neg':'','Due '+money(g.debt)));
                    if(g.credit)amount.append(element('span','amount-pos','Credit '+money(g.credit)));
                }else amount.append(element('strong','',money(g.total)));
                const arrow=element('span','ph27-group-arrow','⌄');arrow.setAttribute('aria-hidden','true');
                button.append(icon,label,amount,arrow);
                function sync(){const open=expanded.has(g.key);button.setAttribute('aria-expanded',String(open));panel.hidden=!open;arrow.textContent=open?'⌃':'⌄';}
                button.addEventListener('click',()=>{if(expanded.has(g.key))expanded.delete(g.key);else expanded.add(g.key);sync();});sync();
                if(!g.rows.length)panel.append(element('p','caption-text','No accounts configured.'));
                for(const r of g.rows){
                    const row=element('div','ph27-account-row');const left=element('div','ph27-account-name');left.append(element('strong','',r.name));
                    let note=r.type==='INVESTMENT'?'Effective market value':r.type==='CREDIT_CARD'?(r.value===null?'Balance unavailable':r.value>0n?'Outstanding debt':r.value<0n?'Overpayment credit':'No dues'):r.type==='GOAL_RESERVE'?'Reserved balance':g.key==='OTHER'?(r.type||'Unknown type'):'Reconciled balance';
                    const credit=r.type==='CREDIT_CARD', debt=credit&&r.value!==null&&r.value>0n;
                    const value=r.value===null?null:credit?abs(r.value):r.value;
                    const denom=debt?m.totalLiabilities:m.totalAssets;
                    if(m.shares&&value!==null&&value>0n&&denom!==null&&denom>0n)note+=' · '+percent(value,denom).toFixed(1)+'% of '+(debt?'liabilities':'assets');
                    if(!fresh)note+=' · Stale';left.append(element('span','caption-text',note));
                    row.append(left,element('strong',(debt?'amount-neg':credit&&value>0n?'amount-pos':'')+(!fresh?' is-stale-value':''),money(value)));panel.append(row);
                }
                card.append(button,panel);out.append(card);
            }
            if(!m.reconciled)out.append(element('p','caption-text','Account breakdown could not be reconciled to the server totals. Unavailable or unknown values are not assumed to be zero.'));
            container.replaceChildren(out);
            if(focused){const target=doc.getElementById('ph27-toggle-'+focused);if(target)target.focus({preventScroll:true});}
        }
        function totals(box,pill,summary,fresh){
            const m=model(summary); const stale=fresh?'':' is-stale-value';
            const out=element('div','ph27-totals');const grid=element('div','al-summary-grid');
            for(const [label,value,cls] of [['Total Assets',m?.totalAssets??null,'assets'],['Total Liabilities',m?.totalLiabilities??null,'liabs']]){
                const cell=element('div','al-summary-box '+cls);cell.append(element('span','caption-text',label),element('div','ph27-total-value '+(cls==='assets'?'amount-pos':'amount-neg')+stale,money(value)));grid.append(cell);
            }
            out.append(grid);
            if(pill){pill.className='pill';pill.textContent='Unavailable';if(m&&m.reconciled){if(m.totalLiabilities===0n&&m.totalAssets>0n)pill.textContent='Debt-Free';else if(m.totalAssets>0n){const p=percent(m.totalLiabilities,m.totalAssets);pill.textContent=p.toFixed(1)+'% Debt Ratio';pill.className='pill'+(p>40?' danger':p>20?' warning':'');}else pill.textContent='No positive assets';}}
            if(m?.shares){const bar=element('div','al-ratio-bar');bar.setAttribute('aria-hidden','true');const legend=element('div','ph27-composition');for(const [label,value,color] of m.composition){const p=percent(value,m.pool);const seg=element('div');seg.style.width=p.toFixed(4)+'%';seg.style.background=color;bar.append(seg);legend.append(element('span','caption-text',label+' '+money(value)+' ('+p.toFixed(1)+'%)'));}out.append(bar,legend);}
            else if(m)out.append(element('p','caption-text','Composition shares unavailable for this balance breakdown.'));
            if(!fresh)out.append(element('p','caption-text',m?'Last known server totals · refresh failed':'Server totals unavailable.'));
            box.replaceChildren(out);
        }
        return {show,totals};
    }
    const api={model,money,create};
    if(typeof module==='object'&&module.exports)module.exports=api;
    else root.DhanSutraAccountsOverview=create(root.document);
})(typeof window!=='undefined'?window:globalThis);
