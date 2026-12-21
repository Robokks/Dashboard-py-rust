import {applicationSession} from './session.js';
import {$,api,node,warn,download,applyTheme} from '../common.js';
applyTheme();window.addEventListener('storage',applyTheme);$('closeTool').onclick=()=>window.close();
let rows=[],selected=null,mode='reports',activeFilters={},summaryData=null,request=0,busy=false,demo=false,advancedFilters={},summaryReturn=null,detailPage=0;
let curveAbort=null;
let filterTimer=null,filterPending=false,filterError=false,queryAbort=null,assistantBusy=false,choices={};
const keys={from_date:'fromDate',to_date:'toDate',model:'reportModel',serial:'search',shift:'reportShift',operator:'reportOperator',result:'reportResult',repeat_no:'repeatNumber',group_by:'groupBy',metric:'metric',lsl:'lsl',usl:'usl',presentation:'presentation'};
const general=[['serial','Serial number'],['model','Model number'],['started','Test start (IST)'],['ended','Test end (IST)'],['shift','Shift'],['operator','Operator name'],['cycle_seconds','Duration (s)']];
const shown=v=>v===null||v===undefined||v===''?'Not available':typeof v==='number'?Number(v.toFixed(3)).toLocaleString('en-IN',{maximumFractionDigits:3}):String(v).replace(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.\d+)?(?:\+05:30)?$/, '$1 $2');
const state=v=>v==='OK'?'report-ok':v==='NOT OK'?'report-nok':'';
function cell(v){const td=node('td',shown(v));td.className=state(v);return td}
function tr(values){const row=node('tr');row.append(...values.map(cell));return row}
function feedbackRow(lh,rh){const row=tr(['Result',lh,rh]);row.className='report-feedback-row';[lh,rh].forEach((value,i)=>{const td=row.children[i+1],badge=node('span',shown(value));badge.className='feedback-status '+(state(value)||'report-unknown');td.replaceChildren(badge)});return row}
function reportOption(r){const date=(r.started||'').slice(0,10).split('-').reverse().join('-');const option=new Option([r.serial,date,'#'+(r.repeat_no??'—'),r.overall_result].filter(Boolean).join(' · '),r.id);option.title=[r.serial,r.model,r.started,'Repeat '+(r.repeat_no??'—'),r.overall_result].filter(Boolean).join(' | ');return option}
function box(label,value){const d=node('div');const strong=node('strong',shown(value));strong.className=state(value);d.append(node('small',label),strong);return d}
function readFilters(){const f={...advancedFilters};for(const [k,id] of Object.entries(keys)){if((k==='presentation'&&mode==='reports')||(k==='group_by'&&mode!=='summary')||(['metric','lsl','usl'].includes(k)&&mode!=='spc'))continue;const v=$(id).value.trim();if(v!=='')f[k]=['repeat_no','lsl','usl'].includes(k)?Number(v):v}return f}
function filterLabel(k,v){if(k==='date_shift_pairs')return 'Date/shift: '+v.map(p=>p.date+' / Shift '+p.shift).join(' OR ');if(k==='measure_groups')return v.map(g=>'('+g.map(c=>c.field.replaceAll('_',' ')+' '+({gt:'>',ge:'≥',lt:'<',le:'≤',eq:'=',ne:'≠'})[c.op]+' '+c.value+' '+(c.field==='cycle_seconds'?'s':c.field.endsWith('_load')?'N':'mm')).join(' AND ')+')').join(' OR ');return k.replaceAll('_',' ')+': '+(Array.isArray(v)?v.join(', '):v)}
function assignFilter(id,value){const el=$(id);const v=String(value??'');if(el.tagName==='SELECT'&&v&&!Array.from(el.options).some(o=>o.value===v))el.add(new Option(v,v));el.value=v}
function setFilters(f){advancedFilters=Object.fromEntries(Object.entries(f).filter(([k])=>k.startsWith('include_')||k.startsWith('exclude_')||k==='date_shift_pairs'||k==='measure_groups'||k==='analysis'||k==='failure_metric'));$('advancedFilters').textContent=Object.entries(advancedFilters).map(([k,v])=>filterLabel(k,v)).join(' · ');$('advancedSelection').hidden=!Object.keys(advancedFilters).length;for(const [k,id] of Object.entries(keys))assignFilter(id,f[k]??(k==='group_by'?'date':k==='metric'?'lh_press_position':k==='presentation'?'both':''))}
function controls(){const blocked=busy||filterPending||assistantBusy||filterError;for(const id of Object.values(keys))$(id).disabled=assistantBusy;for(const id of ['reportModelArrow','searchArrow','reportOperatorArrow','clearReport','clearAdvanced'])$(id).disabled=assistantBusy;$('reportRepeat').disabled=blocked;$('detailSearch').disabled=busy;$('detailClear').disabled=busy;for(const btn of $('summaryDetailBody').querySelectorAll('button'))btn.disabled=busy;$('backToSummary').hidden=mode!=='reports'||!summaryReturn;for(const id of ['reportExcel','reportPdf','reportPrint'])$(id).disabled=blocked||!(mode==='reports'?rows.length:summaryData);$('displayReport').disabled=busy||assistantBusy;$('nlpSend').disabled=busy||filterPending||assistantBusy;$('demoToggle').disabled=busy||filterPending||assistantBusy}
function renderIndividual(r){selected=r||null;$('generalReport').replaceChildren(...general.map(([k,label])=>box(label,r?.[k])));$('reportData').replaceChildren(tr(['Press position (mm)',r?.lh_press_position,r?.rh_press_position]),tr(['Load (N)',r?.lh_press_load,r?.rh_press_load]),feedbackRow(r?.lh_result,r?.rh_result));const v=r?.overall_result??'Not available';$('overallResult').textContent=v;$('overallResult').className=state(v);$('reportHint').textContent=r?(r.status_detail||'Recorded test'):'No matching report';loadServoCurves(r);controls()}
const NS='http://www.w3.org/2000/svg';
function svgEl(tag,attrs={},text){const el=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attrs))el.setAttribute(k,String(v));if(text!==undefined)el.textContent=text;return el}
function svg(){return svgEl('svg',{viewBox:'0 0 440 205',role:'img'})}
function legend(container,items){const line=node('p');line.className='muted';line.textContent=items.join('  ·  ');container.append(line)}
function curvePanel(side,data){
    const panel=node('div');panel.append(node('h3',side+' Servo Press'));
    const points=data?.points||[];
    if(!points.length){panel.append(node('p',data?.status||'No matching drive data'));return panel}
    let xmin=Infinity,xmax=-Infinity,ymin=Infinity,ymax=-Infinity;
    for(const [x,y] of points){xmin=Math.min(xmin,x);xmax=Math.max(xmax,x);ymin=Math.min(ymin,y);ymax=Math.max(ymax,y)}
    if(xmin===xmax){xmin-=.5;xmax+=.5}if(ymin===ymax){ymin-=.5;ymax+=.5}
    const s=svgEl('svg',{viewBox:'0 0 440 220',role:'img','aria-label':side+' press distance in mm versus load in N'});
    const X=x=>76+(x-xmin)/(xmax-xmin)*348,Y=y=>176-(y-ymin)/(ymax-ymin)*150;
    for(let i=0;i<=4;i++){
        const x=xmin+(xmax-xmin)*i/4,y=ymin+(ymax-ymin)*i/4;
        s.append(svgEl('line',{x1:X(x),y1:26,x2:X(x),y2:176,stroke:'currentColor',opacity:.12}),
            svgEl('line',{x1:76,y1:Y(y),x2:424,y2:Y(y),stroke:'currentColor',opacity:.12}),
            svgEl('text',{x:X(x),y:191,'text-anchor':'middle',fill:'currentColor','font-size':10},x.toFixed(2)),
            svgEl('text',{x:69,y:Y(y)+3,'text-anchor':'end',fill:'currentColor','font-size':10},Number(y.toFixed(1)).toLocaleString('en-IN')));
    }
    s.append(svgEl('line',{x1:76,y1:26,x2:76,y2:176,stroke:'currentColor'}),
        svgEl('line',{x1:76,y1:176,x2:424,y2:176,stroke:'currentColor'}),
        svgEl('text',{x:250,y:212,'text-anchor':'middle',fill:'currentColor','font-size':12},'Distance (mm)'),
        svgEl('text',{x:14,y:101,transform:'rotate(-90 14 101)','text-anchor':'middle',fill:'currentColor','font-size':12},'Load (N)'));
    const color=side==='LH'?'#1769b0':'#b56b16';
    if(points.length===1)s.append(svgEl('circle',{cx:X(points[0][0]),cy:Y(points[0][1]),r:3,fill:color}));
    else s.append(svgEl('polyline',{points:points.map(([x,y])=>X(x).toFixed(2)+','+Y(y).toFixed(2)).join(' '),fill:'none',stroke:color,'stroke-width':1.6,'stroke-linejoin':'round'}));
    panel.append(s,node('small',(data.status==='Synthetic demo data'?'Synthetic demo · ':'')+points.length+' samples'));return panel;
}
async function loadServoCurves(r){
    curveAbort?.abort();curveAbort=null;
    const section=$('servoCurveSection'),target=$('servoCurves');
    section.hidden=!r;target.replaceChildren();
    if(section.hidden)return;
    const abort=new AbortController();curveAbort=abort;
    target.replaceChildren(node('p',demo?'Loading synthetic demo curves…':'Reading drive sampling data…'));
    try{
        const data=await api('/api/reports/'+encodeURIComponent(r.id)+'/servo-curves'+(demo?'?demo=true':''),'GET',undefined,abort.signal);
        if(curveAbort!==abort||abort.signal.aborted)return;
        target.replaceChildren(curvePanel('LH',data.lh),curvePanel('RH',data.rh));
    }catch(e){
        if(curveAbort===abort&&!abort.signal.aborted){console.error('Servo curve load failed',e);target.replaceChildren(node('p',(demo?'Unable to load demo curves: ':'Unable to read drive sampling data: ')+(e.message||'Unknown error')));}
    }
}
function graphQuality(c){const target=$('qualityGraph');target.replaceChildren();const s=svg();const colors=['#21875d','#d84f4f','#8794a4','#c69028','#64748b'];const vals=[c.ok,c.nok,c.unknown,c.incomplete,c.not_tested];let off=0;const circ=2*Math.PI*62;s.append(svgEl('circle',{cx:220,cy:98,r:62,fill:'none',stroke:'#8794a433','stroke-width':24}));if(c.total)vals.forEach((v,i)=>{const len=circ*v/c.total;if(v)s.append(svgEl('circle',{cx:220,cy:98,r:62,fill:'none',stroke:colors[i],'stroke-width':24,'stroke-dasharray':len+' '+circ,'stroke-dashoffset':-off,transform:'rotate(-90 220 98)'}));off+=len});s.append(svgEl('text',{x:220,y:96,'text-anchor':'middle',fill:'currentColor','font-size':25,'font-weight':'bold'},c.pass_rate===null?'—':c.pass_rate.toFixed(2)+'%'),svgEl('text',{x:220,y:115,'text-anchor':'middle',fill:'currentColor','font-size':11},'PASS RATE'));target.append(s);const l=node('div');l.className='quality-legend';vals.forEach((v,i)=>{const item=node('span');const dot=node('i');dot.style.backgroundColor=colors[i];item.append(dot,node('span',['OK','NOT OK','Unknown','Incomplete','Not tested'][i]+' '+v));l.append(item)});target.append(l)}
function graphProduction(groups){const target=$('productionGraph');target.replaceChildren();const s=svg();const selected=groups.slice(0,30);const mx=Math.max(1,...selected.map(g=>g.total)),w=380/Math.max(1,selected.length);for(let i=0;i<=4;i++){let y=174-145*i/4;s.append(svgEl('line',{x1:40,y1:y,x2:420,y2:y,stroke:'currentColor',opacity:.14}),svgEl('text',{x:34,y:y+3,'text-anchor':'end',fill:'currentColor','font-size':9},(mx*i/4).toFixed(mx<4?1:0)))}s.append(svgEl('line',{x1:40,y1:174,x2:420,y2:174,stroke:'currentColor',opacity:.4}));selected.forEach((g,i)=>{let y=174;for(const [k,color] of [['ok','#21875d'],['nok','#d84f4f'],['unknown','#8794a4'],['incomplete','#c69028'],['not_tested','#64748b']]){let h=145*g[k]/mx;y-=h;const bar=svgEl('rect',{x:40+i*w+2,y,width:Math.max(1,w-4),height:h,fill:color});bar.append(svgEl('title',{},g.label+' '+k+': '+g[k]));s.append(bar)}if(selected.length<=12)s.append(svgEl('text',{x:40+i*w+w/2,y:Math.max(12,y-4),'font-size':10,'text-anchor':'middle',fill:'currentColor'},g.total));if(selected.length<=8)s.append(svgEl('text',{x:40+i*w+w/2,y:190,'font-size':9,'text-anchor':'middle',fill:'currentColor'},String(g.label).slice(-10)))});target.append(s);legend(target,['OK / NOT OK / unknown / incomplete / not tested',groups.length>30?'First 30 groups':'All groups'])}
function spcChart(m){const d=node('div');d.append(node('h3',m.label+' ('+m.unit+')'));const s=svg();const points=m.points;if(!points.length){d.append(node('p','No recorded measurements'));return d}
const values=points.map(p=>p.value),limits=['mean','lcl','ucl','lsl','usl'].filter(k=>m[k]!==null);let lo=Math.min(...values,...limits.map(k=>m[k])),hi=Math.max(...values,...limits.map(k=>m[k]));const span=hi-lo||1;lo-=span*.08;hi+=span*.08;const x=i=>50+375*i/Math.max(1,points.length-1),y=v=>176-150*(v-lo)/(hi-lo);
s.append(svgEl('rect',{x:50,y:26,width:375,height:150,fill:'none',stroke:'#8794a4',opacity:.5}));for(const k of limits){const color=k==='mean'?'#21875d':k==='lsl'||k==='usl'?'#c69028':'#d84f4f';s.append(svgEl('line',{x1:50,x2:425,y1:y(m[k]),y2:y(m[k]),stroke:color,'stroke-dasharray':'5 4'}),svgEl('text',{x:4,y:y(m[k])+3,fill:color,'font-size':9},k.toUpperCase()))}
if(points.length>1)s.append(svgEl('polyline',{points:points.map((p,i)=>x(i)+','+y(p.value)).join(' '),stroke:'#3b82c4','stroke-width':1.5,fill:'none'}));
points.forEach((p,i)=>{if(points.length>300&&i%Math.ceil(points.length/300)!==0&&!(m.ucl!==null&&(p.value>m.ucl||p.value<m.lcl)))return;const dot=svgEl('circle',{cx:x(i),cy:y(p.value),r:2.5,fill:m.ucl!==null&&(p.value>m.ucl||p.value<m.lcl)?'#d84f4f':'#3b82c4'});dot.append(svgEl('title',{},p.serial+' · '+shown(p.started)+' · '+shown(p.value)+' '+m.unit));s.append(dot)});s.append(svgEl('text',{x:50,y:193,fill:'currentColor','font-size':10},'Chronological test sequence · '+m.n+' values'));d.append(s);legend(d,['Mean '+shown(m.mean),'LCL '+shown(m.lcl),'UCL '+shown(m.ucl),'Outside limits '+shown(m.out_of_control)]);return d}

const detailFields=['serial','model','started','ended','shift','operator','repeat_no','cycle_seconds','lh_press_position','rh_press_position','lh_press_load','rh_press_load','lh_result','rh_result','overall_result'];
function renderDetailTable(){
    const term=$('detailSearch').value.trim().toLocaleLowerCase();const matching=term?rows.filter(r=>detailFields.some(k=>[String(r[k]??''),shown(r[k])].some(v=>v.toLocaleLowerCase().includes(term)))):rows;
    const size=Number($('detailPageSize').value)||25,total=matching.length,pages=Math.max(1,Math.ceil(total/size));
    detailPage=Math.max(0,Math.min(detailPage,pages-1));const start=detailPage*size,visible=matching.slice(start,start+size),body=$('summaryDetailBody');
    body.replaceChildren(...visible.map((r,i)=>{
        const line=tr([start+i+1,...detailFields.map(k=>r[k])]);line.dataset.reportId=r.id;
        const action=node('td'),btn=node('button','View report');btn.className='quiet';btn.type='button';btn.disabled=busy;btn.setAttribute('aria-label','View report '+r.serial+' repeat '+r.repeat_no);btn.onclick=()=>openIndividual(r.id);
        action.append(btn);line.append(action);return line;
    }));
    if(!total){const line=node('tr'),empty=node('td','No matching test records');empty.colSpan=detailFields.length+2;line.append(empty);body.append(line)}
    $('detailCount').textContent=(total?((start+1)+'–'+(start+visible.length)+' of '+total+' records'):'0 records')+(term?' · '+rows.length+' in summary':'');
    $('detailPageLabel').textContent='Page '+(detailPage+1)+' of '+pages;
    $('detailPrev').disabled=detailPage===0;$('detailNext').disabled=detailPage>=pages-1;
}
$('detailSearch').oninput=()=>{detailPage=0;renderDetailTable()};
$('detailClear').onclick=()=>{$('detailSearch').value='';detailPage=0;renderDetailTable();$('detailSearch').focus()};
$('detailPrev').onclick=()=>{detailPage--;renderDetailTable()};
$('detailNext').onclick=()=>{detailPage++;renderDetailTable()};
$('detailPageSize').onchange=()=>{detailPage=0;renderDetailTable()};
function failureGraph(m){
    const d=node('div');d.append(node('h3',m.label+' — final measurement trend ('+m.unit+')'));
    if(!m.points.length){d.append(node('p','No recorded measurements'));return d}
    const s=svg();const pts=m.points,all=pts.flatMap(p=>[p.value,p.lower,p.upper].filter(v=>v!==null&&v!==undefined));
    let lo=Math.min(...all),hi=Math.max(...all);const span=hi-lo||1;lo-=span*.08;hi+=span*.08;
    const x=i=>56+365*i/Math.max(1,pts.length-1),y=v=>176-147*(v-lo)/(hi-lo);
    for(let i=0;i<=4;i++){const v=lo+(hi-lo)*i/4;const yy=y(v);s.append(svgEl('line',{x1:56,x2:421,y1:yy,y2:yy,stroke:'currentColor',opacity:.13}),svgEl('text',{x:51,y:yy+3,'text-anchor':'end',fill:'currentColor','font-size':9},Number(v.toFixed(2)).toLocaleString('en-IN')))}
    const pathFor=k=>{let path='',connected=false;pts.forEach((p,i)=>{if(p[k]===null||p[k]===undefined){connected=false;return}path+=(connected?'L':'M')+x(i)+' '+y(p[k])+' ';connected=true});return path};
    for(const key of ['lower','upper'])s.append(svgEl('path',{d:pathFor(key),stroke:'#b58a22','stroke-dasharray':'5 4',fill:'none'}));
    s.append(svgEl('path',{d:pathFor('value'),stroke:'#347db7',fill:'none','stroke-width':1.2}));
    pts.forEach((p,i)=>{if(pts.length>300&&i%Math.ceil(pts.length/300)&&p.feedback!=='NOT OK'&&!p.outside)return;const dot=svgEl('circle',{cx:x(i),cy:y(p.value),r:p.feedback==='NOT OK'||p.outside?3.5:2,fill:p.feedback==='NOT OK'?'#c2413a':p.outside?'#b8860b':p.feedback==='OK'?'#21875d':'#8794a4'});dot.append(svgEl('title',{},p.serial+' · '+shown(p.started)+' · '+shown(p.value)+' '+m.unit+' · '+p.feedback+(p.outside?' · outside recorded limits':'')));s.append(dot)});
    s.append(svgEl('text',{x:56,y:193,fill:'currentColor','font-size':10},'Chronological test sequence · '+pts.length+' measurements'));d.append(s);
    legend(d,['Green: Recorded OK','Red: NOT OK','Amber: outside limits','Grey: no parameter result','Dashed: recorded limits']);return d;
}
function failureCountTrend(a){
    const d=node('div');d.append(node('h3','Daily parameter failure trend'));const dates=[...new Set(a.parameters.flatMap(m=>m.daily.map(p=>p.date)))].sort();
    if(!dates.length){d.append(node('p','No completed tests'));return d}
    const s=svg(),max=Math.max(1,...dates.map(day=>a.parameters.reduce((n,m)=>n+(m.daily.find(v=>v.date===day)?.confirmed||0),0))),w=370/dates.length,colors=['#be3a40','#cf7840','#7e62b6','#277d9d'];
    dates.forEach((day,i)=>{let y=174;a.parameters.forEach((m,j)=>{const n=m.daily.find(v=>v.date===day)?.confirmed||0,h=140*n/max;y-=h;const rect=svgEl('rect',{x:48+i*w,y,width:Math.max(1,w-2),height:h,fill:colors[j%4]});rect.append(svgEl('title',{},day+' · '+m.label+' · NOT OK '+n));s.append(rect)});if(dates.length<=12||i===0||i===dates.length-1)s.append(svgEl('text',{x:48+i*w+w/2,y:190,'font-size':8,fill:'currentColor','text-anchor':'middle'},day.slice(5)))});
    for(let i=0;i<=4;i++){const y=174-i*35;s.append(svgEl('line',{x1:48,x2:418,y1:y,y2:y,stroke:'currentColor',opacity:.13}),svgEl('text',{x:43,y:y+3,'font-size':9,'text-anchor':'end',fill:'currentColor'},Number((max*i/4).toFixed(1))))}
    d.append(s);legend(d,a.parameters.map((m,i)=>m.label+' ('+m.confirmed+')'));return d;
}
function renderFailure(a){
    $('failurePanel').hidden=!a;if(!a){$('failureGraphs').replaceChildren();$('failureEvents').replaceChildren();return}
    $('failureNote').textContent=a.note;
    $('failureKpis').replaceChildren(...[['Overall NOT OK',a.overall_nok],['Parameter failures',a.parameters.reduce((n,m)=>n+m.confirmed,0)],['Recorded-limit violations',a.parameters.reduce((n,m)=>n+m.outside,0)],['Cause not recorded',a.unidentified.length]].map(([l,v])=>box(l,v)));
    $('failureGraphs').replaceChildren(failureCountTrend(a),...a.parameters.map(failureGraph));
    $('failureCounts').replaceChildren(...a.parameters.map(m=>tr([m.label,m.recorded,m.assessed,m.confirmed,m.outside])));
    const events=a.events.slice(0,250).map(r=>{const line=tr([r.serial,r.shift,r.parameter,r.value===null?'Not available':shown(r.value)+' '+r.unit,r.lower,r.upper,r.feedback,r.limit_result,r.evidence_note]);const td=node('td'),btn=node('button','View report');btn.type='button';btn.className='quiet';btn.onclick=()=>openIndividual(r.id);td.append(btn);line.append(td);return line});
    $('failureEvents').replaceChildren(...events);
    if(!events.length){const line=node('tr'),td=node('td','No parameter-specific failure evidence in this selection');td.colSpan=10;line.append(td);$('failureEvents').append(line)}
    $('failureUnknown').textContent=(a.events.length>250?'Showing first 250 events; full evidence in exports. ':'')+a.unidentified.length+' overall NOT OK tests have no recorded parameter cause. '+a.unidentified.slice(0,10).map(r=>r.serial+' ('+r.side+')').join(', ');
}
$('clearFailure').onclick=()=>{delete advancedFilters.analysis;delete advancedFilters.failure_metric;search()};
function renderQualityTrend(a){
    $('qualityTrendPanel').hidden=!a;$('qualityTrendRows').replaceChildren();$('qualityTrendGraphs').replaceChildren();if(!a)return;
    const failed=a.outcome==='nok',label=failed?'Failure':'Pass',color=failed?'#c2413a':'#21875d';
    $('qualityTrendTitle').textContent=label+' trend — '+(a.interval==='hour'?'hourly':'daily');
    $('qualityTrendNote').textContent=a.note;
    $('qualityTrendRows').replaceChildren(...a.groups.map(g=>tr([g.label,g.total,g.ok,g.nok,g.unknown,g.incomplete,g.not_tested,g.pass_rate,g.failure_rate])));
    for(const rate of [false,true]){
        const key=rate?(failed?'failure_rate':'pass_rate'):a.outcome;
        const d=node('div');d.append(node('h3',rate?label+' rate (%)':(failed?'Failed tests':'Passed tests')));
        const s=svg(),g=a.groups,n=g.length,mx=rate?100:Math.max(1,...g.map(v=>v[key])),w=365/Math.max(1,n);
        const x=i=>48+(i+.5)*w,y=v=>174-140*v/mx;
        for(let i=0;i<=4;i++){const v=mx*i/4;s.append(svgEl('line',{x1:48,x2:413,y1:y(v),y2:y(v),stroke:'currentColor',opacity:.15}),svgEl('text',{x:43,y:y(v)+3,'text-anchor':'end',fill:'currentColor','font-size':9},Number(v.toFixed(1))))}
        let path='',connected=false;g.forEach((v,i)=>{const value=v[key];if(value===null){connected=false;return}
            if(rate){path+=(connected?'L':'M')+x(i)+' '+y(value)+' ';connected=true;const dot=svgEl('circle',{cx:x(i),cy:y(value),r:3,fill:color});dot.append(svgEl('title',{},v.label+' · '+value.toFixed(2)+'%'));s.append(dot)}
            else{const bar=svgEl('rect',{x:x(i)-w*.36,y:y(value),width:w*.72,height:174-y(value),fill:color});bar.append(svgEl('title',{},v.label+' · '+value));s.append(bar);if(n<=12)s.append(svgEl('text',{x:x(i),y:y(value)-4,'text-anchor':'middle','font-size':10,fill:'currentColor'},value))}
        });if(rate)s.append(svgEl('path',{d:path,stroke:color,fill:'none','stroke-width':1.5}));
        g.forEach((v,i)=>{if(i%Math.max(1,Math.ceil(n/8))===0||i===n-1)s.append(svgEl('text',{x:x(i),y:191,'font-size':8,'text-anchor':'middle',fill:'currentColor'},a.interval==='hour'?v.label.slice(-5):v.label.slice(5)))});
        d.append(s);if(!n)d.append(node('p','No matching records'));$('qualityTrendGraphs').append(d);
    }
}
$('clearQualityTrend').onclick=()=>{delete advancedFilters.analysis;delete advancedFilters.failure_metric;search()};
function showPresentation(){const p=activeFilters.presentation||'both';$('summaryGraphs').hidden=p==='table';$('summaryTable').hidden=p==='graph';$('summaryDetails').hidden=p==='graph';$('qualityTrendGraphs').hidden=p==='table';$('qualityTrendTable').hidden=p==='graph';$('failureGraphs').hidden=p==='table';$('failureTables').hidden=p==='graph';$('spcGraphs').hidden=p==='table';$('spcTable').hidden=p==='graph'}
function renderSummary(s){summaryData=s;renderDetailTable();renderFailure(s.failure);renderQualityTrend(s.quality_trend);showPresentation();const c=s.counts;$('summaryKpis').replaceChildren(...[['Master records',c.total],['Tested',c.tested],['Not tested',c.not_tested],['OK',c.ok],['NOT OK',c.nok],['Unknown',c.unknown],['Incomplete',c.incomplete],['Pass rate',c.pass_rate===null?'Not available':c.pass_rate.toFixed(2)+'%']].map(([l,v])=>{const el=box(l,v);el.dataset.kpi=l==='OK'?'ok':l==='NOT OK'?'nok':'';return el}));graphQuality(c);graphProduction(s.groups);$('summaryData').replaceChildren(...s.groups.map(g=>tr([g.label,g.total,g.ok,g.nok,g.unknown,g.incomplete,g.not_tested,g.pass_rate])));$('summaryNotes').textContent='Repeated serials: '+s.repeated_serials+' · Average test duration: '+shown(s.cycle_seconds.mean)+' s · LH: '+JSON.stringify(s.side_results.lh)+' · RH: '+JSON.stringify(s.side_results.rh);controls()}
function renderSPC(s){summaryData=s;showPresentation();const ms=Object.values(s.measurements);$('spcKpis').replaceChildren(...[['Tests selected',s.counts.total],['Measurements',ms.reduce((n,m)=>n+m.n,0)],['Parameters',ms.length],['Outside control limits',ms.reduce((n,m)=>n+(m.out_of_control||0),0)]].map(([l,v])=>box(l,v)));$('measurementStats').replaceChildren(...ms.map(m=>tr([m.label+' ('+m.unit+')',m.n,m.min,m.mean,m.max,m.lcl,m.ucl,m.lsl,m.usl,m.cp,m.cpk,m.out_of_control])));$('spcGraphs').replaceChildren(...ms.map(spcChart));controls()}
function switchMode(next){if(mode!==next){summaryData=null;selected=null}mode=next;$('printReportTitle').textContent=({reports:'Bearing Press Test Report',summary:'Production Summary Report',spc:'SPC Analysis Report'})[mode];$('summaryPanel').hidden=mode!=='summary';$('spcPanel').hidden=mode!=='spc';$('individualPanel').hidden=mode!=='reports';$('summaryFilters').hidden=mode!=='summary';$('spcFilters').hidden=mode!=='spc';$('repeatLabel').hidden=mode!=='reports';$('presentationLabel').hidden=mode==='reports';for(const [id,m] of [['individualMode','reports'],['summaryMode','summary'],['spcMode','spc']])$(id).setAttribute('aria-pressed',String(mode===m));$('displayReport').textContent=mode==='spc'?'Generate SPC':mode==='summary'?'Generate summary':'Search reports';controls()}
const comboFields={reportModel:'model',search:'serial',reportOperator:'operator'};
let openedCombo=null,choiceIndex=-1;
function hideCombo(){if(openedCombo){$(openedCombo+'Choices').hidden=true;$(openedCombo).setAttribute('aria-expanded','false');$(openedCombo).removeAttribute('aria-activedescendant')}openedCombo=null;choiceIndex=-1}
function chooseCombo(id,value){$(id).value=value;hideCombo();$(id).focus();scheduleFilters(0)}
function paintCombo(){if(!openedCombo)return;const list=$(openedCombo+'Choices');[...list.children].forEach((el,i)=>el.setAttribute('aria-selected',String(i===choiceIndex)));if(choiceIndex>=0){const el=list.children[choiceIndex];$(openedCombo).setAttribute('aria-activedescendant',el.id);el.scrollIntoView({block:'nearest'})}}
function showCombo(id,all=false){hideCombo();openedCombo=id;const list=$(id+'Choices'),term=$(id).value.toLocaleLowerCase();const values=(choices[comboFields[id]]||[]).map(String).filter(v=>all||v.toLocaleLowerCase().includes(term)).slice(0,300);
    const option=(label,value,i)=>{const el=node('div',label);el.id=id+'Option'+i;el.dataset.value=value;el.setAttribute('role','option');el.setAttribute('aria-selected','false');el.onmousedown=e=>e.preventDefault();el.onclick=()=>chooseCombo(id,value);return el};
    list.replaceChildren(option('All values','',0),...values.map((v,i)=>option(v,v,i+1)));
    if(!values.length){const empty=node('p','No matching choices');empty.className='muted';list.append(empty)}
    list.hidden=false;$(id).setAttribute('aria-expanded','true')
}
for(const id of Object.keys(comboFields)){
    const field=$(id);$(id+'Arrow').onmousedown=e=>e.preventDefault();$(id+'Arrow').onclick=()=>{if(openedCombo===id){hideCombo();return}field.focus();showCombo(id,true)};
    field.addEventListener('input',()=>{showCombo(id);scheduleFilters(300)});
    field.addEventListener('keydown',e=>{
        if(e.key==='Escape'){hideCombo();return}
        if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();if(openedCombo!==id)showCombo(id,true);const n=$(id+'Choices').querySelectorAll('[role=option]').length;choiceIndex=(choiceIndex+(e.key==='ArrowDown'?1:choiceIndex<0?0:-1)+n)%n;paintCombo()}
        if(e.key==='Enter'){e.preventDefault();if(openedCombo===id&&choiceIndex>=0){chooseCombo(id,$(id+'Choices').children[choiceIndex].dataset.value)}else{hideCombo();scheduleFilters(0)}}
    });
    field.addEventListener('blur',()=>{if(openedCombo===id)hideCombo()})
}
document.addEventListener('mousedown',e=>{if(openedCombo&&!e.target.closest('.report-combo'))hideCombo()});
function updateChoices(data,f){choices=data.choices||{};for(const [id,key,label] of [['reportShift','shift','All shifts'],['repeatNumber','repeat_no','All repeats']]){const el=$(id),current=String(f[key]??'');const vals=(choices[key]||[]).map(String);el.replaceChildren(new Option(label,''),...vals.map(v=>new Option(v,v)));assignFilter(id,current)}
    if(openedCombo)showCombo(openedCombo);
    $('filterStatus').textContent=data.limited_choices?.length?'Choices limited: narrow the date range.':'Filters update automatically.'
}
function cancelFilterTimer(){clearTimeout(filterTimer);filterTimer=null;filterPending=false}
function scheduleFilters(delay=0){cancelFilterTimer();filterPending=true;filterError=false;queryAbort?.abort();request++;busy=false;controls();$('filterStatus').textContent='Updating reports…';filterTimer=setTimeout(()=>{filterTimer=null;search(readFilters(),mode,{automatic:true})},delay)}
for(const id of ['fromDate','toDate','reportShift','repeatNumber','reportResult','groupBy','metric'])$(id).addEventListener('change',()=>scheduleFilters());
for(const id of ['lsl','usl'])$(id).addEventListener('input',()=>scheduleFilters(300));
async function search(f=readFilters(),next=mode,{automatic=false}={}){cancelFilterTimer();summaryReturn=null;const id=++request;queryAbort?.abort();const abort=new AbortController();queryAbort=abort;busy=true;filterError=false;controls();$('error').textContent='';$('filterStatus').textContent='Updating reports…';
    try{const d=await api('/api/reports/query','POST',{filters:f,demo,choices:true},abort.signal);if(id!==request)return false;const oldSelected=selected?.id;activeFilters=f;rows=d.rows;detailPage=0;$('detailSearch').value='';$('detailScroll').scrollLeft=0;switchMode(next);updateChoices(d,f);
        $('reportRepeat').replaceChildren(...rows.map(reportOption));
        $('matchCount').textContent=rows.length+' matching tests';
        if(next==='summary')renderSummary(d.summary);else if(next==='spc')renderSPC(d.summary);else{const item=rows.find(r=>r.id===oldSelected)||rows[0];if(item)$('reportRepeat').value=item.id;renderIndividual(item)}return true
    }catch(e){if(id===request&&e.name!=='AbortError'){warn(e);if(automatic){filterError=true;$('filterStatus').textContent='Update failed — previous results shown';}else {filterError=true;$('filterStatus').textContent='Search failed — previous results shown'}}return false}
    finally{if(id===request){busy=false;queryAbort=null;controls()}}
}
async function exportFile(fmt,scope='selected'){if(!demo&&mode==='reports'&&scope==='selected'&&selected){download('/api/reports/'+encodeURIComponent(selected.id)+'/export/'+fmt);return}
const response=await fetch('/api/reports/bulk/'+fmt,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({filters:demo&&mode==='reports'&&scope==='selected'&&selected?{serial:selected.serial,repeat_no:selected.repeat_no}:activeFilters,mode,demo})});if(!response.ok){let msg='Export failed';try{msg=(await response.json()).detail||msg}catch{}throw Error(msg)}const url=URL.createObjectURL(await response.blob());const a=node('a');a.href=url;const filename=response.headers.get('Content-Disposition')?.match(/filename=([A-Za-z0-9_.-]+)/)?.[1];a.download=filename||(demo?'DEMO_':'')+'bearing_'+mode+'.'+fmt;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)}
function printReport(){window.print()}
$('reportRepeat').onchange=()=>renderIndividual(rows.find(r=>r.id===$('reportRepeat').value));

function openIndividual(id){if(busy||mode!=='summary')return;const r=rows.find(x=>x.id===id);if(!r)return;summaryReturn={rows,filters:{...activeFilters},summary:summaryData,detailPage,detailSearch:$('detailSearch').value,detailScroll:$('detailScroll').scrollLeft,scroll:document.querySelector('.report-content').scrollTop};const stamp=(r.started||'').slice(0,10);activeFilters={serial:r.serial,repeat_no:r.repeat_no,...(stamp?{from_date:stamp,to_date:stamp}:{})};setFilters(activeFilters);switchMode('reports');rows=[r];$('reportRepeat').replaceChildren(reportOption(r));$('matchCount').textContent='1 selected test';renderIndividual(r);document.querySelector('.report-content').scrollTop=0}

$('backToSummary').onclick=()=>{if(!summaryReturn||busy)return;const previous=summaryReturn;summaryReturn=null;rows=previous.rows;detailPage=previous.detailPage||0;$('detailSearch').value=previous.detailSearch||'';activeFilters=previous.filters;setFilters(activeFilters);switchMode('summary');$('matchCount').textContent=rows.length+' matching tests';renderSummary(previous.summary);$('detailScroll').scrollLeft=previous.detailScroll||0;document.querySelector('.report-content').scrollTop=previous.scroll};
$('presentation').onchange=()=>{if(mode==='reports')return;activeFilters={...activeFilters,presentation:$('presentation').value};showPresentation()};
$('clearAdvanced').onclick=()=>{advancedFilters={};$('advancedSelection').hidden=true;search()};
$('displayReport').onclick=()=>{hideCombo();search()};
for(const [id,next] of [['individualMode','reports'],['summaryMode','summary'],['spcMode','spc']])$(id).onclick=()=>{if(assistantBusy)return;hideCombo();switchMode(next);search(readFilters(),next)};
$('clearReport').onclick=()=>{hideCombo();setFilters({});search()};
let suggestionIndex=-1,suggestions=[];
const commandExamples=[...$('assistantHelpPanel').querySelectorAll('[data-command]')].map(b=>b.dataset.command);
const suggestionRules=[
 [/\b(?:shift|shifts)\s*$/i,['A','B','C','A and B','all']],
 [/\b(?:today|yesterday|day before yesterday|days?)\s*$/i,['all shifts','A shift','B shift','C shift','summary','pass trend','failure trend','graph and table','cycle time greater than 30 seconds']],
 [/\b(?:lh|rh)\s*$/i,['position','distance','load']],
 [/\b(?:position|distance|load|cycle time|duration)\s*$/i,['above','below','between','greater than','less than']],
 [/\b(?:include|exclude)\s*$/i,['shift A','shift B','NOT OK','OK','Not tested','model','operator name']],
 [/\b(?:export|download)\s*$/i,['current summary to Excel','current summary to PDF','current summary to Excel and PDF']],
 [/\b(?:to|export to)\s*$/i,['Excel','PDF','Excel and PDF']],
 [/\b(?:generate|show)\s*$/i,['summary','graph','table','failure trend','pass trend','LH position SPC']],
 [/\b(?:pass|failure)\s*$/i,['trend','graph']],
 [/\b(?:and|or)\s*$/i,['shift A','shift B','LH load','RH load','cycle time','yesterday','today']]
];
const suffixes=['all shifts','A shift','B shift','C shift','summary','pass trend','failure trend','graph and table','include shifts A and B','exclude NOT OK','cycle time greater than 30 seconds','LH distance above 125 mm','RH load less than 12000 N','export to Excel','export to PDF'];
function closeSuggestions(){suggestions=[];suggestionIndex=-1;$('nlpSuggestions').hidden=true;$('nlpSuggestions').replaceChildren();$('nlpQuery').setAttribute('aria-expanded','false');$('nlpQuery').removeAttribute('aria-activedescendant')}
function paintSuggestionSelection(){[...$('nlpSuggestions').children].forEach((el,i)=>el.setAttribute('aria-selected',String(i===suggestionIndex)));if(suggestionIndex>=0){const el=$('nlpSuggestions').children[suggestionIndex];$('nlpQuery').setAttribute('aria-activedescendant',el.id);el.scrollIntoView({block:'nearest'})}else $('nlpQuery').removeAttribute('aria-activedescendant')}
function acceptSuggestion(i){if(busy||!suggestions[i])return;$('nlpQuery').value=suggestions[i];closeSuggestions();$('nlpQuery').focus()}
function refreshSuggestions(){
 const field=$('nlpQuery'),raw=field.value,trim=raw.trim(),low=trim.toLowerCase();
 if(busy||$('assistantPanel').hidden||field.selectionStart!==raw.length||field.selectionEnd!==raw.length||(raw.match(/"/g)||[]).length%2){closeSuggestions();return}
 const out=[],add=v=>{if(v.length<=500&&v.toLowerCase()!==low&&!out.some(x=>x.toLowerCase()===v.toLowerCase()))out.push(v)};
 if(!trim)commandExamples.slice(0,6).forEach(add);
 else{
   commandExamples.filter(c=>c.toLowerCase().startsWith(low)).forEach(add);
   for(const [pattern,words] of suggestionRules)if(pattern.test(trim))words.forEach(w=>add(trim+' '+w));
   const match=trim.match(/^(.*\s)([A-Za-z][A-Za-z-]*)$/);
   if(match&&!/\s$/.test(raw)){
     const head=match[1],prefix=match[2].toLowerCase();
     for(const [pattern,words] of suggestionRules)if(pattern.test(head.trim()))words.filter(w=>w.toLowerCase().startsWith(prefix)).forEach(w=>add(head+w));
     if(/\b(?:today|yesterday|days?|shift\s+[ABC])\b/i.test(head))suffixes.filter(w=>w.toLowerCase().startsWith(prefix)).forEach(w=>add(head+w));
   }
   if(/\s$/.test(raw)&&/\b(?:today|yesterday|days?|shift\s+[ABC])\b/i.test(trim))suffixes.forEach(w=>add(trim+' '+w));
 }
 suggestions=out.slice(0,8);suggestionIndex=-1;const target=$('nlpSuggestions');
 target.replaceChildren(...suggestions.map((v,i)=>{const el=node('div',v);el.id='nlpOption'+i;el.setAttribute('role','option');el.setAttribute('aria-selected','false');el.onmousedown=e=>e.preventDefault();el.onclick=()=>acceptSuggestion(i);return el}));
 target.hidden=!suggestions.length;field.setAttribute('aria-expanded',String(!!suggestions.length));field.removeAttribute('aria-activedescendant')
}
$('nlpQuery').addEventListener('input',refreshSuggestions);
$('nlpQuery').addEventListener('keydown',e=>{
 if(e.isComposing)return;
 if(e.key==='Escape'){closeSuggestions();return}
 if(e.key==='ArrowDown'||e.key==='ArrowUp'){if(!suggestions.length)refreshSuggestions();if(!suggestions.length)return;e.preventDefault();suggestionIndex=(suggestionIndex+(e.key==='ArrowDown'?1:suggestionIndex<0?0:-1)+suggestions.length)%suggestions.length;paintSuggestionSelection()}
 else if(suggestions.length&&(e.key==='Tab'&&!e.shiftKey||e.key==='Enter'&&suggestionIndex>=0)){e.preventDefault();acceptSuggestion(Math.max(0,suggestionIndex))}
});
$('nlpQuery').addEventListener('blur',closeSuggestions);
function showAssistantHelp(open){closeSuggestions();$('assistantHelpPanel').hidden=!open;$('assistantHelp').setAttribute('aria-expanded',String(open));if(open){$('assistantPanel').hidden=false;$('askAI').setAttribute('aria-expanded','true');$('closeAssistantHelp').focus()}}
$('askAI').onclick=()=>{$('assistantPanel').hidden=!$('assistantPanel').hidden;$('askAI').setAttribute('aria-expanded',String(!$('assistantPanel').hidden));if($('assistantPanel').hidden)showAssistantHelp(false);else $('nlpQuery').focus()};
$('assistantHelp').onclick=()=>{const open=$('assistantHelpPanel').hidden;showAssistantHelp(open);if(!open)$('nlpQuery').focus()};
$('closeAssistantHelp').onclick=()=>{showAssistantHelp(false);$('assistantHelp').focus()};
$('assistantHelpPanel').addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();showAssistantHelp(false);$('assistantHelp').focus()}});
for(const btn of $('assistantHelpPanel').querySelectorAll('[data-command]'))btn.onclick=()=>{if(busy)return;$('nlpQuery').value=btn.dataset.command;showAssistantHelp(false);$('nlpQuery').focus()};
$('demoToggle').onclick=()=>{if(busy)return;summaryReturn=null;rows=[];selected=null;summaryData=null;$('reportRepeat').replaceChildren();renderIndividual(null);for(const id of ['spcKpis','summaryKpis','qualityGraph','productionGraph','summaryData','summaryDetailBody','failureGraphs','failureEvents','failureCounts','failureKpis','qualityTrendRows','qualityTrendGraphs','measurementStats','spcGraphs'])$(id).replaceChildren();$('summaryNotes').textContent='';demo=!demo;$('demoToggle').textContent=demo?'Return to production':'Load demo data';$('demoToggle').setAttribute('aria-pressed',String(demo));$('demoBanner').hidden=!demo;setFilters({});search({},mode)};
$('reportExcel').onclick=()=>exportFile('xlsx').catch(warn);$('reportPdf').onclick=()=>exportFile('pdf').catch(warn);$('reportPrint').onclick=printReport;
$('nlpForm').onsubmit=async e=>{e.preventDefault();closeSuggestions();if(busy||filterPending)return;assistantBusy=true;busy=true;controls();$('error').textContent='';$('nlpStatus').textContent='Interpreting request…';try{const d=await api('/api/reports/nlp','POST',{query:$('nlpQuery').value,previous:{filters:activeFilters,mode}});const oldMode=mode;$('nlpStatus').textContent='Recognized: '+d.mode+' · '+(Object.entries(d.filters).map(([k,v])=>filterLabel(k,v)).join(' · ')||'All tests');if(!d.reuse||oldMode!==d.mode||!rows.length||mode!=='reports'&&!summaryData){if(!await search(d.filters,d.mode)){$('nlpStatus').textContent='Request failed — previous results retained';return}setFilters(d.filters)}else{setFilters(d.filters);showPresentation()}for(const action of d.actions){if(action==='print'){if(mode==='reports'&&rows.length>1&&!d.reuse){await exportFile('pdf','all');$('nlpStatus').textContent+=' · Multiple reports: open PDF for printing'}else printReport()}else await exportFile(action,d.reuse?'selected':'all')} $('nlpStatus').textContent+=' · '+rows.length+' matches'}catch(err){warn(err);$('nlpStatus').textContent='Unable to complete request: '+err.message}finally{assistantBusy=false;busy=false;controls()}};
await applicationSession();
async function refreshNlpPolicy(){
    let enabled=false;
    try{enabled=(await api('/api/features')).nlp_enabled===true}catch{}
    $('askAI').hidden=!enabled;$('assistantHelp').hidden=!enabled;
    if(!enabled){$('assistantPanel').hidden=true;showAssistantHelp(false);$('askAI').setAttribute('aria-expanded','false')}
}
await refreshNlpPolicy();setInterval(refreshNlpPolicy,3000);
document.title='Report Viewer | SML Mahindra';
try{const history=await api('/api/reports');if(history.length){const now=new Date();const local=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(now);const p=Object.fromEntries(local.map(x=>[x.type,x.value]));$('fromDate').value=p.year+'-'+p.month+'-01';$('toDate').value=p.year+'-'+p.month+'-'+p.day}await search()}catch(e){warn(e)}
