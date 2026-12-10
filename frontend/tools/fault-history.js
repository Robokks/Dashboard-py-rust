import {$,api,node} from '../common.js';
const stamp=value=>{if(!value)return '—';const d=new Date(value);return Number.isFinite(d.getTime())?new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).format(d):'—'};
const duration=v=>v===null||v===undefined?'—':(Math.floor(v/3600)?Math.floor(v/3600)+'h ':'')+Math.floor(v%3600/60)+'m '+Math.floor(v%60)+'s';
const display=v=>v===null||v===undefined||v===''?'—':typeof v==='boolean'?(v?'Yes':'No'):String(v);
const dateIST=(days=0)=>{const parts=Object.fromEntries(new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date(Date.now()+days*86400000)).map(p=>[p.type,p.value]));return parts.year+'-'+parts.month+'-'+parts.day};
function message(e){return e.message==='Not Found'?'Fault history service is unavailable. The running dashboard backend may be older than the interface. Update the complete application and restart it.':e.message||'Unable to load fault data. Retry using Refresh.'}
function empty(prefix,title,description){$(prefix).hidden=false;$(prefix+'Title').textContent=title;$(prefix+'Text').textContent=description}
function cellWith(main,sub){const td=node('td');td.append(node('span',display(main)));if(sub!==null&&sub!==undefined)td.append(node('small',display(sub)));return td}
export function bindFaultHistory(){
    const modal=$('faultHistoryDialog'),pageSize=100;let offset=0,more=false,generation=0,tab='history',controller;
    function details(row,tr){
        for(const item of $('fhRows').children)item.dataset.selected=String(item===tr);
        $('fhSelected').textContent=row.name+' · #'+row.fault_id;
        const g=row.general||{};
        const items=[['Fault ID',row.fault_id],['Status',row.status],['Occurred (IST)',stamp(row.captured)],['Cleared (IST)',stamp(row.cleared)],['Time to clear',duration(row.duration_s)],['Feedback gap',row.uncertain?'Yes — uncertain':'No recorded gap'],['Operator',g.operator],['Shift',g.shift],['Serial no.',g.serial],['Model',g.model],['Part no.',g.part],['Repeat no.',g.repeat_no],['Machine mode',g.mode],['Bench status',g.bench_status],['Sequence running',g.sequence_on],['PLC step',g.step],['Cause',row.cause,true],['Remedy',row.remedy,true],['Definition source',row.definition_source]];
        $('fhDetails').replaceChildren(...items.map(([k,v,wide])=>{const el=node('div');el.className='fh-detail-item';if(wide)el.dataset.wide='true';el.append(node('dt',k),node('dd',display(v)));return el}));
    }
    function clearDetails(){$('fhDetails').replaceChildren();$('fhSelected').textContent='Select a fault above'}
    function metric(k,v){const el=node('div');el.className='fh-metric';el.append(node('small',k),node('strong',v));return el}
    async function load(){
        controller?.abort();controller=new AbortController();const current=++generation,mode=tab;
        const params=new URLSearchParams({from_date:$('fhFrom').value,to_date:$('fhTo').value});
        if(mode==='history'){
            more=false;$('fhNext').disabled=true;$('fhPrevious').disabled=true;$('fhEmpty').hidden=true;$('fhRows').replaceChildren();clearDetails();$('fhPage').textContent='';$('fhStatus').textContent='Loading fault history…';
            params.set('offset',String(offset));params.set('limit',String(pageSize));
        }else{$('fhAnalysisEmpty').hidden=true;$('fhAnalysisRows').replaceChildren();$('fhMetrics').replaceChildren();$('fhAnalysisStatus').textContent='Loading fault analysis…'}
        try{
            if($('fhFrom').value&&$('fhTo').value&&$('fhFrom').value>$('fhTo').value)throw Error('From date must not be after To date.');
            const a=await api((mode==='history'?'/api/fault-history?':'/api/fault-analysis?')+params,'GET',undefined,controller.signal);
            if(current!==generation)return;
            if(mode==='history'){
                more=a.has_more;
                for(const row of a.rows){
                    const tr=node('tr'),g=row.general||{},name=node('button',row.name),first=node('td');name.className='fh-fault-name';name.type='button';name.onclick=()=>details(row,tr);first.append(name,node('small','#'+row.fault_id+(g.serial?' · '+g.serial:'')));
                    const state=node('span',row.status);state.className='fh-state';state.dataset.kind=row.uncertain?'uncertain':row.cleared?'closed':row.status==='Unknown (legacy)'?'legacy':'open';
                    const stateTd=node('td');stateTd.append(state);
                    tr.append(first,cellWith(...stamp(row.captured).split(', ')),cellWith(...stamp(row.cleared).split(', ')),node('td',duration(row.duration_s)),stateTd,cellWith(g.operator,g.shift?'Shift '+g.shift:null));
                    tr.onclick=()=>details(row,tr);$('fhRows').append(tr);
                }
                $('fhStatus').textContent=a.rows.length?'Select a fault to inspect its recorded details.':'No occurrences for selected dates.';
                $('fhPage').textContent=a.rows.length?'Records '+(offset+1)+'–'+(offset+a.rows.length):'0 records';
                if(a.rows.length)details(a.rows[0],$('fhRows').firstElementChild);
                else empty('fhEmpty','No faults recorded','Choose another date range or select All dates.');
            }else{
                $('fhMetrics').replaceChildren(...[['Occurrences',a.total],['Cleared',a.closed],['Open / unconfirmed',a.open],['Mean clearance',duration(a.avg_s)],['Observed duration',duration(a.total_s)]].map(([k,v])=>metric(k,v)));
                $('fhAnalysisStatus').textContent='Uncertain: '+a.uncertain+' · Legacy without clearance: '+a.unknown;
                for(const g of a.groups){
                    const tr=node('tr'),bar=node('progress');bar.max=Math.max(1,a.total);bar.value=g.count;bar.setAttribute('aria-label','Frequency for '+g.name);
                    const td=node('td'),wrap=node('div');wrap.className='fh-frequency';wrap.append(bar,node('span',(a.total?100*g.count/a.total:0).toFixed(1)+'%'));td.append(wrap);
                    tr.append(cellWith(g.name,'#'+g.fault_id),node('td',g.count),td,...[g.closed,g.open,duration(g.total_s),duration(g.avg_s),duration(g.max_s)].map(v=>node('td',display(v))));$('fhAnalysisRows').append(tr);
                }
                if(!a.groups.length)empty('fhAnalysisEmpty','No fault analysis available','Choose a date range containing recorded faults.');
            }
        }catch(e){
            if(current!==generation||e.name==='AbortError')return;
            if(mode==='history'){$('fhStatus').textContent='Unable to retrieve fault history';empty('fhEmpty','Unable to load data',message(e))}
            else{$('fhAnalysisStatus').textContent='Unable to retrieve fault analysis';empty('fhAnalysisEmpty','Unable to load data',message(e))}
        }finally{if(current===generation&&mode==='history'){$('fhPrevious').disabled=offset===0;$('fhNext').disabled=!more}}
    }
    function switchTab(value){tab=value;$('fhHistory').setAttribute('aria-selected',String(value==='history'));$('fhAnalysis').setAttribute('aria-selected',String(value==='analysis'));$('fhHistoryPanel').hidden=value!=='history';$('fhAnalysisPanel').hidden=value!=='analysis';load()}
    function range(days){$('fhFrom').value=days===null?'':dateIST(-days);$('fhTo').value=days===null?'':dateIST();offset=0;load()}
    $('faultHistory').onclick=()=>{offset=0;modal.showModal();$('fhFrom').value=dateIST();$('fhTo').value=dateIST();switchTab('history')};
    $('fhClose').onclick=()=>modal.close();
    $('fhHistory').onclick=()=>switchTab('history');$('fhAnalysis').onclick=()=>switchTab('analysis');
    $('fhToday').onclick=()=>range(0);$('fhWeek').onclick=()=>range(6);$('fhAll').onclick=()=>range(null);
    $('fhFilters').onsubmit=e=>{e.preventDefault();offset=0;load()};
    $('fhPrevious').onclick=()=>{if(offset>=pageSize){offset-=pageSize;load()}};
    $('fhNext').onclick=()=>{if(more){offset+=pageSize;load()}};
    modal.addEventListener('close',()=>{generation++;controller?.abort()});
}
